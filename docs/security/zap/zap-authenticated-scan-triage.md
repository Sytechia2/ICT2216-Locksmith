# OWASP ZAP Authenticated Scan & Triage

**Owner:** Sufian
**Date:** 2026-06-26 / 27
**Target:** `https://localhost` (nginx TLS termination → Flask app), local Docker deployment of current `main`
**Tooling:** OWASP ZAP `ghcr.io/zaproxy/zaproxy:stable` (Dockerised CLI, passive) + ZAP Desktop 2.17.0 (authenticated active scan for TOTP-gated staff roles)

> **Acceptance (WBS):** *Final ZAP report with zero High findings, all Medium addressed or documented.*
> **Result:** ✅ **Zero genuine High, zero Medium.** The authenticated **active** scan (admin + technician) raised 3 High alerts — all **verified false positives** against the code (see §4). No Medium findings on the application. All remaining items are Low/Informational and documented as risk-accepted per the WBS.

---

## 1. Scans performed

| # | Scan | Auth context | Type | Result |
|---|------|--------------|------|--------|
| 1 | Baseline | Unauthenticated | Spider + passive | `FAIL: 0  WARN: 7  PASS: 60` |
| 2 | Authenticated (customer) | `temp.customer@example.com` (no TOTP), session cookie injected on every request | Spider + passive, seeded from `/auth/profile` | `FAIL: 0  WARN: 7  PASS: 60` |
| 3 | Authenticated (technician) | `temp.tech@example.com` (manual TOTP login via ZAP Desktop) | Spider + **active** | High 2, Med 0, Low 3, Info 8 — *Highs = false positives (§4)* |
| 4 | Authenticated (admin) | `temp.admin@example.com` (manual TOTP login via ZAP Desktop) | Spider + **active** | High 1, Med 0, Low 3, Info 8 — *High = false positive (§4)* |

Both staff scans were run in ZAP Desktop because Admin/Technician require mandatory TOTP (SR-02), which the CLI flow cannot satisfy — the analyst logs in manually through ZAP's proxy browser, entering the TOTP code, then spiders + active-scans the authenticated session. Reports were scoped to the `https://localhost` context, so browser-extension background traffic (Bitwarden, Coupert, Firefox sync, Google Fonts) is excluded.

**Scope note:** scans 1–2 are **passive** (`zap-baseline`). Scans 3–4 are full **active** scans that fire injection payloads (SQLi, path traversal, etc.) — so the false-positive triage in §4 is the result of genuine attack probing, not merely a quiet passive pass.

---

## 2. Headline result

```
FAIL-NEW: 0   FAIL-INPROG: 0   WARN-NEW: 7   INFO: 0   IGNORE: 0   PASS: 60
```

The application ships a strong security baseline that pre-empts ZAP's most common findings:

| Control | Status |
|---|---|
| Content-Security-Policy | ✅ Strict — `default-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, **no `unsafe-inline`** |
| Strict-Transport-Security | ✅ `max-age=31536000; includeSubDomains` |
| X-Frame-Options | ✅ `DENY` |
| X-Content-Type-Options | ✅ `nosniff` |
| Referrer-Policy | ✅ `strict-origin-when-cross-origin` |
| Permissions-Policy | ✅ comprehensive feature lockdown |
| Session cookie | ✅ `Secure; HttpOnly; SameSite=Lax` |
| CSRF on state-changing POSTs | ✅ Enforced — ZAP's tokenless POSTs to `/auth/profile/email`, `/auth/login` returned **400** |

---

## 3. Passive scan findings & triage (baseline + customer)

These are the **passive** findings (scans 1–2). All are **WARN (Low/Informational)** — no High or Medium. Per the WBS rule (*High/Med → fix this week; Low/Info → document risk acceptance*), every item below is **documented and risk-accepted**. (The active-scan High alerts from the staff scans are triaged separately in §4.)

| ID | Finding | ZAP risk | Verdict | Disposition |
|----|---------|----------|---------|-------------|
| **10031** | User-Controllable HTML Element Attribute (Potential XSS) — `?next=`, `?category=` | Low | **False positive** | Closed — see §3.1 |
| **10015** | Re-examine Cache-control Directives (`/auth/login`, `/auth/profile`, `/orders/`) | Low | Valid (minor) | **Risk-accepted** — no sensitive data is cached in page bodies; pages already require an authenticated session. Tracked for future hardening (`Cache-Control: no-store`). |
| **90004** | Cross-Origin-Embedder-Policy header missing | Low | Valid (defence-in-depth) | **Risk-accepted** — no cross-origin isolation requirement; framing/embedding already blocked by `X-Frame-Options: DENY` + CSP `frame-ancestors 'none'`. |
| **10049** | Non-Storable Content | Info | Informational | No action |
| **10096** | Timestamp Disclosure – Unix (in `intlTelInputWithUtils.min.js`) | Info | **False positive** — numeric constant in a minified 3rd-party lib | No action |
| **10111** | Authentication Request Identified | Info | Informational (ZAP noting the login endpoint) | No action |
| **10112** | Session Management Response Identified | Info | Informational | No action |

### 3.1 Why 10031 (Potential XSS) is a false positive

ZAP flags that the `next` query parameter is reflected into an HTML attribute. Manual verification shows the value is **fully HTML-entity-encoded** by Jinja auto-escaping:

```
Request:  /auth/login?next="><script>alert(1)</script>
Response: <input type="hidden" name="next"
                 value="&#34;&gt;&lt;script&gt;alert(1)&lt;/script&gt;">
```

The double-quote becomes `&#34;` and the angle brackets `&gt;`/`&lt;`, so attribute breakout is impossible. Even if escaping were bypassed, the strict CSP (`script-src 'self'`, no `unsafe-inline`) blocks inline script execution. The `category` parameter does not reflect into an attribute at all. **Not exploitable — defence in depth (output encoding + CSP).**

---

## 4. Authenticated active-scan findings — High alert triage (admin + technician)

The ZAP Desktop active scans (logged in as admin and technician) raised **3 High alerts**. Each was investigated against the source code. **All three are false positives.**

| # | Alert | Endpoint / param | ZAP confidence | Verdict |
|---|-------|------------------|----------------|---------|
| 1 | SQL Injection | `POST /admin/staff/new` — `username` | Medium | **False positive** |
| 2 | SQL Injection | `POST /auth/totp-challenge` — `token` | Medium | **False positive** |
| 3 | Path Traversal | `POST /auth/login` | Low | **False positive** |

### 4.1 SQL Injection (×2) — false positive

ZAP's detection is **boolean-based**: it submits `…AND 1=1 --` vs `…AND 1=2 --` / `…OR 1=1 --` and flags injection when the two responses differ.

- **`/auth/totp-challenge` (`token`):** the token is passed to **`pyotp.TOTP(secret).verify(token)`** — it never reaches a database query. The responses differ because invalid codes increment the failed-attempt/lockout counter and rotate the CSRF token, not because of SQL logic.
- **`/admin/staff/new` (`username`):** the handler performs an ORM **uniqueness check** (`User.query.filter_by(username=…)`). Different username strings legitimately yield different results (taken vs available → different response), which is exactly what ZAP's boolean comparison misreads as injection.

**Code evidence:** every query on these paths uses the **SQLAlchemy ORM** (`User.query.filter_by(...)`, `db.session.get(User, ...)`) — fully parameterized. A repository-wide sweep for raw SQL (`.execute(`, `text(`, string-built queries) found **no** string-concatenated SQL anywhere; the only `db.session.execute()` calls use parameterized `select()` Core constructs, none on these endpoints. ZAP rated both **Confidence: Medium** — its own uncertainty signal. *(The variable response sizes and ~10 s `/admin/inventory` responses — see §4.3 — make these endpoints especially prone to boolean/timing false positives.)*

### 4.2 Path Traversal — false positive

Flagged on `POST /auth/login` via the `%2e%2e%2f` (`../`) heuristic. The login handler does an ORM user lookup (`User.query.filter_by(email=…)`) and a **validated** redirect (`next` is parsed and constrained to the same host) — it never opens, reads, or includes a filesystem path derived from user input. ZAP's generic file-content heuristic misfired on the standard login response. ZAP rated it **Confidence: Low**.

### 4.3 `/admin/inventory` 15 MB response — confirmed **scan artifact, not a defect**

During the scan `GET /admin/inventory` grew to **~15 MB / ~10 s** per request. This was investigated and is **caused by the active scan itself**, not a pre-existing bug:

| Table | After scan | Seed baseline |
|---|---|---|
| `products` | 1,368 | ~19 |
| `inventory_requests` (pending) | 7,730 | ~0 |

ZAP's form fuzzing mass-created ~1,349 phantom products and ~7,730 pending inventory requests. The page renders **all** products and **all** pending requests un-paginated (`inventory.py` lines 26-33; `inventory.html` lines 29, 66), so at that artificial volume the HTML ballooned. At normal seed volumes the page renders in a few KB and responds instantly — **it is not broken**.

The controller is otherwise well-bounded (`recent_movements` is `LIMIT 10`). The only legitimate, minor observation is that the product / pending-request lists lack pagination — a **scalability nicety, not a security finding**, suitable for the backlog only. No action; the polluted local data is cleared with `docker compose down -v`.

---

## 5. Risk acceptance (Low / Informational)

Per the WBS, only High/Medium are fixed in-week; the 3 active-scan Highs are **false positives** (§4, no fix needed), and there are **no Medium findings**. Low/Informational items are documented here:

- **10031, 10096** — verified false positives (output encoding + CSP; numeric constant in a 3rd-party minified lib).
- **10015, 90004** — genuine Low items, neutralised in practice by existing controls (authenticated-only pages; `X-Frame-Options: DENY` + CSP `frame-ancestors 'none'`). Noted for future hardening, not fixed this week per the WBS.
- **Active-scan Lows** (`Big Redirect Detected`, `Private IP Disclosure` — internal Docker `172.20.0.x` only visible in this test topology, masked by nginx in prod) — risk-accepted.
- **10049, 10111, 10112** and active-scan Informational items — inherent to how ZAP labels normal request/response traffic.

**No genuine High or Medium findings exist to accept or defer.**

---

## 6. Remaining work

All four scans (unauthenticated, customer, technician, admin) are complete and triaged. No outstanding High/Medium remediation. Optional, out of scope:

- The Low items (10015, 90004) are documented, not fixed, per the WBS.
- The `/admin/inventory` 15 MB response was confirmed a **scan artifact** (§4.3), not a defect — no action. Optional backlog nicety: paginate the product / pending-request lists.

---

## 7. Reproduction

App must be running (`docker compose up -d`) and reachable at `https://localhost`.

**Unauthenticated baseline:**
```bash
docker run --rm --network ict2216-locksmith_default \
  -v "$PWD/out:/zap/wrk:rw" ghcr.io/zaproxy/zaproxy:stable \
  zap-baseline.py -t https://nginx/ -I -r baseline.html -J baseline.json
```

**Authenticated (customer)** — capture a session cookie, then inject it on every request:
```bash
# 1. Log in (Flask-WTF requires a Referer header on HTTPS for CSRF)
#    GET /auth/login -> extract csrf_token -> POST email/password/csrf_token
#    -> save the `session` cookie value as $SESS

# 2. Scan with the cookie injected via the ZAP replacer add-on
docker run --rm --network ict2216-locksmith_default \
  -v "$PWD/out:/zap/wrk:rw" ghcr.io/zaproxy/zaproxy:stable \
  zap-baseline.py -t https://nginx/auth/profile -m 3 -I \
  -r authed.html -J authed.json \
  -z "-config replacer.full_list(0).description=auth \
      -config replacer.full_list(0).enabled=true \
      -config replacer.full_list(0).matchtype=REQ_HEADER \
      -config replacer.full_list(0).matchstr=Cookie \
      -config replacer.full_list(0).regex=false \
      -config replacer.full_list(0).replacement=session=$SESS"
```

**Authenticated active scan (technician / admin)** — via ZAP Desktop 2.17.0:
1. `Quick Start → Manual Explore → https://localhost → Launch Browser` (auto-trusts ZAP's CA, needed because of HSTS on localhost).
2. Log in as the staff account, entering the TOTP code at the 2FA challenge; browse all staff views.
3. Add `https://localhost` to the Default Context; right-click the site node → **Attack → Spider**, then **Active Scan** (in context).
4. Exclude `https://localhost/admin/inventory.*` (Session → Exclude from Scanner) to avoid the 15 MB tarpit; **stop and restart** the scan so the exclusion applies.
5. `Report → Generate Report`, scope **Sites** to `https://localhost` only (excludes browser-extension noise), HTML template.

## 8. Artifacts

- `zap-baseline-unauthenticated.html` / `.json` — scan 1
- `zap-authenticated-customer.html` / `.json` — scan 2
- `zap-authenticated-technician.html` — scan 3 (active)
- `zap-authenticated-admin.html` — scan 4 (active)