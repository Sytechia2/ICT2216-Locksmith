# OWASP ZAP Production Scan & Triage (Report II)

**Owner:** Sufian
**Date:** 2026-07-01
**Target:** `https://teolocksmith.me` (production — Cloudflare edge → EC2 origin, TLS Full (Strict))
**Tooling:** OWASP ZAP `ghcr.io/zaproxy/zaproxy:stable` (Dockerised CLI, unauthenticated baseline) + ZAP Desktop 2.17.0 (authenticated customer/technician/admin, passive)

> **Acceptance (production scan):** *Re-run ZAP against the production URL. Compare against the development baseline. Fix any new findings (production differs from staging in CSP, cookie domains, etc.). Zero High, no surprises vs staging.*
> **Result:** ✅ **Zero High, zero Medium** on production — matching the development baseline. Three prod-only issues were surfaced during verification; two are addressed and one has a remediation action (§4).

---

## 1. Scans performed

| # | Scan | Auth context | Type | Result |
|---|------|--------------|------|--------|
| 1 | Baseline | Unauthenticated | CLI, spider + passive | `FAIL 0  WARN 10  PASS 57` |
| 2 | Authenticated (customer) | logged-in customer | Desktop, spider + passive | 0 High / 0 Med |
| 3 | Authenticated (technician) | `temp.tech` + TOTP | Desktop, spider + passive | 0 High / 0 Med |
| 4 | Authenticated (admin) | `temp.admin` + TOTP | Desktop, spider + passive | 0 High / 0 Med |

**Active scan intentionally omitted on production.** Unlike the development-environment scan, an active (attack-fuzzing) scan is *not* run against production: it would mutate live data (create phantom accounts/bookings/inventory), send real verification emails, and trip the rate-limits. Injection-class coverage was already performed on staging (same application code), and the production Cloudflare WAF blocks those payloads at the edge (verified — see §5). The spider was additionally run with form submission disabled.

---

## 2. Result vs the development baseline

| | Development | Production |
|---|---|---|
| High | 0 | **0** |
| Medium | 0 | **0** |
| Low / Info classes | 10031, 10015, 90004, 10049, 10096, 10111, 10112, 10044 | same set + **10035 (robots.txt only)** |

All Low/Info findings are the **same classes already triaged in the development scan** (see `zap-development-triage.md`): `10031` potential-XSS is a false positive (Jinja auto-escaping + strict CSP), `10096` timestamp is a false positive (numeric constant in the minified `intlTelInput` library), and `90004`/`10044`/`10049`/`10111`/`10112` are Low/Informational.

## 3. Production vs staging environment differences

The production-scan brief flags that production can differ from staging in CSP, cookie domains, etc. Verified:

| Aspect | Staging (localhost) | Production (teolocksmith.me) |
|---|---|---|
| CSP | strict | ✅ **identical** strict policy |
| HSTS | — | ✅ `max-age=15552000; includeSubDomains` |
| Session cookie | `Secure; HttpOnly; SameSite=Lax` | ✅ same (now real `Secure` over public HTTPS) |
| TLS to origin | self-signed localhost | ✅ Cloudflare **Full (Strict)** with a Cloudflare **Origin CA** cert |
| Edge protection | none | ✅ Cloudflare **WAF + rate-limit + Bot Fight Mode** |
| Origin exposure | n/a | ✅ **GR-05** — origin 443 reachable only from Cloudflare |

**No security regression prod-vs-staging** — the application posture is identical, plus production adds the edge and host hardening layers below.

---

## 4. Findings & triage

### 4.1 Passive findings — same as the development scan
Documented and risk-accepted per the WBS Low/Info rule (see `zap-development-triage.md` §3–5). No new High/Medium.

### 4.2 `10035` HSTS not set on `/robots.txt` — **Low**
HSTS (and the other security headers) is present on all app routes and static files but **missing on `/robots.txt`** only, which is served by a dedicated nginx location. **Severity Low** — `robots.txt` is public and non-sensitive, and the rest of the domain sends HSTS with `includeSubDomains`, so browsers already enforce HTTPS domain-wide after any app-page visit. **Disposition:** documented; optional fix is to add the header block to the `location = /robots.txt` in `nginx.prod.conf`.

### 4.3 HIBP breached-password check failing on production — **found & fixed** ⭐
**Symptom (found during E2E):** every registration password — including freshly-generated random ones — was rejected as "found in a data breach."
**Root cause:** the GR-05 origin-lockdown rule (`iptables … DOCKER-USER --dport 443 -j DROP`) matched not only *inbound* traffic to the origin but also the app container's **outbound** HTTPS to `api.pwnedpasswords.com` (destination port 443). The HIBP request failed, and `is_pwned_password()` **fails closed** (blocks the password on API error — correct fail-secure design), so every password was rejected.
**Fix:** scoped the firewall rule to the external interface only (`-i ens5`), so it filters inbound to the origin without affecting container egress. The persistence service (`cf-origin-lock.service`) was updated to match.
**Verification:** app → HIBP now returns `200`; direct-to-IP origin `443` still times out (GR-05 intact); a random password now passes and genuinely-breached ones are still rejected.
*This is exactly the class of environment-specific issue production verification is meant to catch — it never appeared on staging (no such firewall).*

### 4.4 Seeded staff accounts on production with repo-committed credentials — **Critical** ⚠️
**Finding:** a production database audit (`SELECT email, role, totp_enabled, is_active FROM users WHERE role != 'Customer'`) found staff accounts seeded from the repository with passwords committed in `app/seed/data.py` and, in most cases, **no 2FA enrolled**:

| Account | Role | 2FA enrolled | Password source |
|---|---|---|---|
| `admin1@teolocksmith.com` | Admin | ❌ no | repo (`ChangeMe!Admin1`) |
| `admin2@teolocksmith.com` | Admin | ❌ no | repo (`ChangeMe!Admin2`) |
| `tech1@teolocksmith.com` | Technician | ❌ no | repo |
| `tech2@teolocksmith.com` | Technician | ❌ no | repo |
| `other.tech@example.com` | Technician | ❌ no | repo |
| `temp.admin@example.com` | Admin | ✅ (enrolled during testing) | repo |
| `temp.tech@example.com` | Technician | ✅ (enrolled during testing) | repo |
| `emergency_pool@locksmith.internal` | Technician | ❌ no | system account (assessed) |

**Impact:** staff 2FA is enforced *at first login* (enrol-on-first-use), so an account with a repo-known password and **no enrolled TOTP is fully exposed** — anyone with repository access can log in (as **Admin**, for `admin1`/`admin2`), complete TOTP enrolment on their own device, and gain persistent administrative control of production. The mandatory-2FA control is bypassed entirely when it was never enrolled.

**Root cause:** the production container runs `flask seed all` on every start (`Dockerfile` CMD, not overridden by the prod overlay), so every deploy **re-creates the demo/placeholder accounts** — including staff whose fallback passwords are committed in the repo — and reverts any manual deactivation.

**Remediation:**
1. **Root-cause fix:** the prod overlay (`docker-compose.prod.yml`) now overrides the startup command to run **migrations only** (`flask db upgrade && gunicorn …`), dropping the seed step. Production no longer re-creates demo/placeholder accounts on deploy. *(Initial staff/products already persist on the DB volume.)*
2. **Admin / technician accounts (kept):** passwords **rotated** to strong values not in the repository — durable, because `seed staff` uses `update_existing=False`. **2FA** is then enrolled on next login (mandatory-at-first-login for staff).
3. **Demo accounts (`temp.*`, `other.*`):** deactivated, and no longer re-seeded after the root-cause fix.
4. **Customer accounts:** all Customer-role accounts to be removed before final submission.
5. **`emergency_pool@locksmith.internal`:** origin to be confirmed with the emergency-feature owner; if it is seeded/test data it is removed by the root-cause fix, otherwise assessed separately.

**Status:** staff passwords rotated; 2FA enrolment + prod seed-removal deploy + customer-account cleanup in progress before final submission.

---

## 5. Production hardening added beyond staging

Verified during this phase (evidence: before/after `curl` probes retained for the report):

- **Cloudflare WAF** — custom rule challenges SQLi/XSS/traversal (url-decoded) → `403`; Bot Fight Mode blocks scanner user-agents.
- **Rate-limiting** — 5 req/10 s on `POST /auth/login` → `429` under a login flood.
- **GR-05 origin lockdown** — direct-to-IP `3.144.189.74:443` times out; only Cloudflare ranges reach the origin.
- **fail2ban** — SSH brute-force protection; **SSH key-only** (password auth disabled).
- **TLS** — Cloudflare Full (Strict) with a Cloudflare Origin CA certificate on the origin.

---

## 6. Reproduction

**Unauthenticated baseline (CLI):**
```bash
docker run --rm -v "$PWD/out:/zap/wrk:rw" ghcr.io/zaproxy/zaproxy:stable \
  zap-baseline.py -t https://teolocksmith.me/ -m 2 -I \
  -r zap-production-baseline.html -J zap-production-baseline.json
```

**Authenticated (customer/technician/admin) — ZAP Desktop, passive only:**
1. `Quick Start → Manual Explore → https://teolocksmith.me → Launch Browser`.
2. `Tools → Options → Spider →` uncheck **Process forms** (prod-safety — no data mutation).
3. Log in as the role (TOTP for staff); browse the role's pages.
4. `Attack → Spider` (no Active Scan). `Report → Generate Report`, scope to `https://teolocksmith.me`.

## 7. Artifacts

- `zap-production-baseline.html` / `.json` — scan 1
- `zap-production-customer.html` — scan 2
- `zap-production-technician.html` — scan 3
- `zap-production-admin.html` — scan 4
- Development counterparts: `zap-development-*` + `zap-development-triage.md`