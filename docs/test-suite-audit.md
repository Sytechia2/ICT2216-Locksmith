# Test Suite Audit — Functional vs Security (W8-03)

This document is the audit artifact for W8-03 and the primary TDD evidence for
Report II (W9-05). It records how the existing Pytest suite was reorganised into
clearly separated **functional** and **security** tests, maps every test file to
the requirement(s) it covers, and shows that every Security Requirement (SR),
Non-Functional Security Requirement (NSFR), and testable General Security
Requirement (GSR) in **Report I §3** has at least one covering security test —
or, where a control is not application-testable or not yet implemented, says so
plainly.

The full suite is already discovered and run by the Pytest CI job on every PR.
Pytest discovers `tests/` recursively, so moving files into `tests/functional/`
and `tests/security/` needs **no CI change**.

- **Result:** 267 tests pass (137 security, 130 functional).
- **Coverage:** 74% line coverage of `app/` — see
  [test-coverage-summary.txt](test-coverage-summary.txt).

## 1. Directory layout

```text
tests/
  conftest.py            # shared fixtures: app/client (default) + secure_app/secure_client (hardened)
  factories.py           # shared data builders + session-login helper
  _review_helpers.py     # review-specific builders (not collected)
  functional/            # "does the feature work?"
  security/              # "does the control hold?"
```

Shared fixtures and builders stay at the `tests/` package root so both subtrees
import them as `tests.conftest` / `tests.factories` unchanged. Each subdirectory
is a package (`__init__.py`) so duplicate test-module basenames never collide.

## 2. The `secure_app` fixture (closing the false-pass hole)

The default `app`/`client` fixtures set `WTF_CSRF_ENABLED = False` and
`RATELIMIT_ENABLED = False` so feature tests can POST freely. The danger the
audit specifically guards against: a CSRF "rejection" test or a rate-limit test
written against that fixture **passes even if the control is removed**, because
the control is globally off — worse than no test.

`tests/conftest.py` now adds a hardened `secure_app` (and `secure_client`)
fixture built from `SecureTestConfig`, which turns **both** controls on
(`WTF_CSRF_ENABLED = True`, `RATELIMIT_ENABLED = True`, in-memory limiter reset
per test). Only the security tests that must observe real enforcement use it
(`security/test_csrf.py`, `security/test_rate_limiting.py`).
`test_rate_limiting.py` also includes a guard test proving the **default**
fixture does *not* rate-limit, so any 429 elsewhere is real enforcement.

## 3. Requirement → security-test coverage matrix (Report I §3)

### 3.1 Security Requirements (SR)

| Req | Control (abridged) | Covering security test(s) | Status |
| --- | --- | --- | --- |
| SR-01 | 12-char min password; breached-password rejection | `test_hibp.py` (unit + register/reset/change routes); `test_auth.py::test_hibp_blocks_breached_password`, `test_hibp_check_on_reset_password`, `TestPasswordLengthPolicy` (11-char rejected / 12-char accepted on register, reset, and change) | ✅ |
| SR-02 | TOTP 2FA (RFC 6238): mandatory Admin/Tech, optional Customer | `test_auth.py::TestW502Login` (admin/tech forced to TOTP, customer without, challenge accept/reject) | ✅ |
| SR-03 | No account enumeration via register/login/reset messages | `test_auth.py` register/reset/resend generic-message tests | ✅ |
| SR-04 | Exponential back-off / lockout after 5 failed logins | `test_auth.py::TestW504Lockout` (8 tests) | ✅ |
| SR-05 | Reset tokens random, single-use, ≤60 min | `test_auth.py::TestW503PasswordReset` (sha256 hash, single-use, expired, 60-min) | ✅ |
| SR-06 | Audit log append-only at application layer | `test_audit.py::test_audit_service_is_append_only_at_application_layer`; `functional/test_job_detail.py::test_no_edit_or_delete_route_for_job_logs` | ✅ |
| SR-07 | Sensitive data never logged | `test_auth.py::test_password_never_logged`; `test_audit.py` (redaction); `functional/test_checkout.py` (no card/cvv in audit) | ✅ |
| SR-08 | Email verification with UUID tokens | `test_auth.py::TestW501Registration` (unverified start, token hashed, verify route, expired, single-use) | ✅ |
| SR-09 | Login response times identical for valid/invalid accounts | `test_login_timing.py` (dummy-hash Argon2 verify on unknown-email path) | ✅ |
| SR-10 | Deny-by-default authorization | `test_security_foundation.py` (anonymous → 302/401, wrong role → 403) | ✅ |
| SR-11 | Object-level (row-level) authz for customer data | `test_idor.py`; `test_order_history.py`; `test_support_security.py` | ✅ |
| SR-12 | Technician address access only when assigned + active | `test_address_gate.py` (8 tests) | ✅ |
| SR-13 | Privilege changes require admin re-authentication | `test_totp_replay.py`; `functional/test_admin_dashboard.py` (suspend/role/invite gated by TOTP, invalid TOTP blocks) | ✅ |
| SR-14 | Server-side validation; generic error on invalid input | `test_input_validation.py`; `test_support_security.py` (oversized body) | ✅ |
| SR-15 | Review profanity filter (reject/flag) | `test_reviews_profanity.py` | ✅ |
| SR-16 | Security events logged (actor/action/target/time/IP) | `test_audit.py`; `test_address_gate.py` (ADDRESS_ACCESSED); `test_auth.py` (ACCOUNT_LOCKED) | ✅ |
| SR-17 | Rate-limit public auth endpoints (register/login/reset/2FA) per IP | `test_rate_limiting.py` (register, forgot-password under `secure_app`); login/2FA-challenge limits present in code | ✅ |
| SR-18 | Per-account rate limit: booking / review / support | `functional/test_service_booking.py` (10/day); `test_reviews_profanity.py` (5/hr); `functional/test_support_tickets.py` + `test_support_security.py` | ✅ |
| SR-19 | Upload extension **and** magic bytes in {jpeg,png,webp} | `test_upload_validation.py` (extension + magic); `test_reviews_images.py`; `functional/test_service_jobs.py` | ✅ |
| SR-20 | Max upload 5 MB and 4000×4000 px | `test_upload_validation.py` (oversize file, oversize dimensions) | ✅ |
| SR-21 | Re-encode via Pillow; strip all metadata/EXIF | `test_upload_validation.py` (EXIF stripped); `test_reviews_images.py`; `functional/test_service_jobs.py` | ✅ |
| SR-22 | DB role has only INSERT/SELECT on audit table | DB-grant / infra — not pytest-testable; app-layer backstop = SR-06 test | ⚙️ infra |
| SR-23 | Emergency booking accepted only when deposit validated server-side | **No covering test — control appears unimplemented** (see §5) | ❌ gap |
| SR-24 | Admin payloads validated against type/format/field allow-list; unknown params discarded | `functional/test_admin_dashboard.py` (role allow-list, customer cannot be promoted, invalid TOTP); `functional/test_support_tickets.py` (form `customer_id` ignored, authenticated user used) | ✅ |
| SR-25 | Technician role barred from customer workflows | `test_role_separation.py` (cart/checkout/booking/review → 403; support via ownership) | ✅ * |

\* SR-25 note: customer routes for cart/checkout/booking/review use
`role_required("Customer")` (true 403). The **support** ticket route is gated by
`login_required` + ownership rather than an explicit role check, so a Technician
is blocked only because they own no order/booking — a weaker enforcement that is
flagged in §5.

### 3.2 Non-Functional Security Requirements (NSFR)

| Req | Control | Covering security test(s) | Status |
| --- | --- | --- | --- |
| NSFR-01 | TLS 1.2+; HTTP→HTTPS redirect | Nginx/infra; HSTS asserted in `test_security_foundation.py::test_hsts_is_added_for_https` | ⚙️ infra |
| NSFR-02 | Access control enforced server-side | `test_security_foundation.py`; `test_idor.py`; RBAC across suites | ✅ |
| NSFR-03 | UUIDv4 ids + server-side authz per request | `functional/test_models.py` (UUIDv4); `test_idor.py` (authz + malformed-UUID 404); `test_order_history.py` | ✅ |
| NSFR-04 | Parameterised ORM queries; no raw SQL concat | `functional/test_catalogue.py::test_products_search_resists_sql_injection_patterns`; `docs/input-validation-audit.md` (static sweep) | ✅ |
| NSFR-05 | User content escaped via Jinja autoescape | `functional/test_catalogue.py` (XSS escape); `functional/test_admin_reviews.py`; `functional/test_support_queue.py` | ✅ |
| NSFR-06 | Security response headers on every response | `test_security_foundation.py::test_security_headers_are_added` | ✅ |
| NSFR-07 | Strict CORS; no wildcard for authenticated endpoints | `test_security_foundation.py::test_no_wildcard_cors_on_responses` | ✅ |
| NSFR-08 | CSRF synchroniser tokens on state-changing requests | `test_csrf.py` (real enforcement under `secure_app`); `functional/test_reviews_submission.py::test_csrf_protection_blocks_tokenless_post` | ✅ |

### 3.3 General Security Requirements (GSR) — testable subset

| Req | Control | Covering test / disposition | Status |
| --- | --- | --- | --- |
| GSR-02 | Uploads stored outside source tree, system-generated random filenames | `test_upload_validation.py` (random UUID filename, `secure_filename`); storage path = config/instance dir | ✅ * |
| GSR-07 | Argon2id + 16-byte salt; CSPRNG for tokens | `test_auth.py::test_argon2id_owasp_params`, `test_password_stored_as_argon2id` (`$argon2id$`, m=19456/t=2/p=1) | ✅ |
| GSR-10 | Cookies Secure / HttpOnly / SameSite=Lax | `test_auth.py::TestW505Sessions` (httponly, samesite, secure-in-prod, secure-off-dev) | ✅ |
| GSR-11 | Session expiry: 30 min idle / 12 h absolute | `test_auth.py::test_idle_timeout_redirects_to_login`, `test_absolute_timeout_redirects_to_login` | ✅ |
| GSR-13 | New session on login/privilege change; old invalidated | `test_auth.py::test_session_rotation_on_login`, `test_session_version_mismatch_logs_out` | ✅ |
| GSR-14 | Server-side "logout everywhere" | `test_auth.py::test_logout_everywhere_increments_session_version` | ✅ |
| GSR-15 | Successful reset terminates other sessions | `test_auth.py::test_session_version_incremented_on_reset`; `functional/test_profile.py::test_password_change_increments_session_version` | ✅ |
| GSR-01,03,04,05,06,08,09,12 | Secrets in env, upload serving headers, non-root container, WAF, encryption at rest, CI scanning, framework session RNG, safe error pages | Infrastructure / configuration / CI — not unit-testable in pytest (enforced in `config.py`, Docker, Nginx, CI workflow, `app/errors.py`) | ⚙️ infra |

\* GSR-02 note: the random-filename and `secure_filename` rules are asserted by
`test_upload_validation.py`; "outside the source tree" is a deployment-path
concern set by `UPLOAD_DIR` / the Flask instance folder, not asserted in unit
tests.

## 4. Per-file audit (every test file → category → requirement)

### tests/security/ — control tests

| File | Category | Primary requirement(s) |
| --- | --- | --- |
| `test_auth.py` | security | SR-01..05, SR-08, SR-16; GSR-07, GSR-10/11/13/14/15 |
| `test_security_foundation.py` | security | SR-10, NSFR-02, NSFR-06, NSFR-07 |
| `test_address_gate.py` | security | SR-12, SR-16 |
| `test_support_security.py` | security | SR-11, SR-14, SR-16, SR-18 |
| `test_input_validation.py` | security | SR-14, NSFR-06 (CSP rollout) |
| `test_reviews_images.py` | security | SR-19, SR-21 |
| `test_reviews_profanity.py` | security | SR-15, SR-18 |
| `test_hibp.py` | security | SR-01 |
| `test_audit.py` | security | SR-06, SR-07, SR-16 |
| `test_order_history.py` | security | SR-11, NSFR-03 |
| `test_csrf.py` *(new)* | security | NSFR-08 |
| `test_rate_limiting.py` *(new)* | security | SR-17 |
| `test_login_timing.py` *(new)* | security | SR-09 |
| `test_totp_replay.py` *(new)* | security | SR-13 |
| `test_idor.py` *(new)* | security | SR-11, NSFR-03 |
| `test_upload_validation.py` *(new)* | security | SR-19, SR-20, SR-21, GSR-02 |
| `test_role_separation.py` *(new)* | security | SR-25 |

### tests/functional/ — feature behaviour (embedded control checks noted)

| File | Category | Feature (embedded controls) |
| --- | --- | --- |
| `test_catalogue.py` | functional | catalogue browse/search/detail (NSFR-04 SQLi, NSFR-05 XSS) |
| `test_checkout.py` | functional | cart + checkout (SR-07 no card persisted, SR-11 cart auth) |
| `test_profile.py` | functional | profile/email/password/2FA/delete (GSR-15 version bump, PII anonymise) |
| `test_service_booking.py` | functional | booking lifecycle + auto-assign (owner gate, SR-18 booking limit) |
| `test_service_jobs.py` | functional | technician jobs/status/photo (SR-11 IDOR, SR-19/21 upload) |
| `test_technician_schedule.py` | functional | schedule + availability (technician-owned gate 404) |
| `test_inventory.py` | functional | inventory adjust/request/fulfil (SR-11 IDOR) |
| `test_admin_dashboard.py` | functional | admin user/staff/product/service mgmt (SR-13 step-up, SR-24 allow-list, SR-25 admin) |
| `test_admin_moderation.py` | functional | reassignment + review edit (SR-12 grant/revoke, SR-16 audit) |
| `test_admin_reviews.py` | functional | moderation queue (RBAC, NSFR-05 XSS) |
| `test_admin_reports.py` | functional | report export (RBAC, SR-16 audit) |
| `test_reviews_submission.py` | functional | verified-purchase reviews (SR-25 separation, NSFR-08 CSRF) |
| `test_support_tickets.py` | functional | ticket lifecycle (SR-11 ownership, SR-18 limit, SR-24) |
| `test_support_queue.py` | functional | staff queue (RBAC, PII masking, SR-16 audit, NSFR-05 XSS) |
| `test_job_detail.py` | functional | job log + cancel request (SR-06 append-only, SR-11 IDOR) |
| `test_main_controller.py` | functional | home redirects + `/users` auth gating |
| `test_models.py` | functional | UUIDv4 primary keys (NSFR-03) |
| `test_notify.py` | functional | async notification dispatch + failure isolation |

## 5. Gap analysis — what was missing, what was added, what remains open

### Closed by new `tests/security/` modules

| Gap (Report I §3) | Why it was a gap | Closed by |
| --- | --- | --- |
| NSFR-08 CSRF rejection | Only one per-file CSRF test; nothing under a shared hardened fixture (default fixture disables CSRF → false-pass risk) | `secure_app` + `test_csrf.py` |
| SR-17 rate limiting | Enforcement only tested for review/support; auth limits untested; default fixture disables limiting | `secure_app` + `test_rate_limiting.py` |
| SR-09 login timing equality | Generic *message* tested, but not the dummy-hash *timing* equalisation | `test_login_timing.py` |
| SR-13 step-up replay | `last_totp_counter` guard exercised only incidentally inside an admin feature test | `test_totp_replay.py` |
| SR-11 / NSFR-03 IDOR | IDOR checks scattered across feature suites with no security-categorised contract test | `test_idor.py` |
| SR-19/20/21 upload guard | Endpoints tested magic-byte/EXIF, but bad-extension, oversize, and dimension caps were never asserted directly | `test_upload_validation.py` |
| SR-25 role separation | Only the review case was covered; cart/checkout/booking untested | `test_role_separation.py` |
| SR-06 audit append-only | No application-layer assertion that the audit service has no update/delete path | `test_audit.py` (new test) |
| NSFR-07 CORS | No assertion that responses avoid wildcard `Access-Control-Allow-Origin` | `test_security_foundation.py` (new test) |

### Open findings (control weakness, not just a missing test)

- **SR-23 — emergency-booking deposit is not validated server-side.**
  `service/emergency.py::emergency_lockout` creates a `pending_payment` booking
  after only an address check; no deposit/payment is validated or required before
  the booking is accepted (payment is deferred to checkout). No honest passing
  security test can assert SR-23 until the control is implemented. **Recommend:**
  validate a deposit/payment intent server-side before persisting the booking,
  then add a `security/` test asserting rejection when the deposit is absent.
- **SR-25 (support channel) — role enforced by ownership, not by role.** The
  support ticket route uses `login_required` + customer-owned order/booking
  rather than `role_required("Customer")`. A Technician is blocked today only
  because they own no order/booking. **Recommend:** add an explicit Customer role
  gate to the consumer support routes and tighten the test to assert 403.

### Not unit-testable (enforced elsewhere)

SR-22 (DB grants), NSFR-01 (TLS/redirect), and GSR-01/03/04/05/06/08/09/12
(secrets, upload serving, non-root container, WAF, encryption at rest, CI
scanning, framework RNG, safe error pages) are infrastructure/configuration/CI
controls verified outside pytest (Docker, Nginx, `config.py`, the CI workflow).
They are listed for completeness and pointed at their enforcement location.

## 6. Reproducing

```powershell
# full suite
python -m pytest

# by category
python -m pytest tests/security
python -m pytest tests/functional

# coverage (summary saved to docs/test-coverage-summary.txt)
python -m pytest --cov=app --cov-report=term-missing
```
