# Input Validation and Output Encoding Audit

## Scope and method

A cross-cutting review of every input and output path across the application
(authentication, catalogue, commerce, bookings, jobs, inventory, reviews,
support and admin). Two techniques were used together:

1. **Automated grep** for the dangerous patterns that static scanners can miss
   in context (raw SQL formatting, `|safe`, `eval`, `pickle.loads`, etc.).
2. **Manual review** of every request handler that reads `request.form`,
   `request.args`, or a JSON payload directly, to confirm a documented
   type/length/format/range rule is enforced server-side.

The validation contract follows NSFR-04 (server-side validation of all input)
and SR-14 (reject malformed or oversized input before it reaches the model).

## Output encoding and dangerous-pattern findings

| Check | Result |
| --- | --- |
| SQL string concatenation / f-string SQL / `%` formatting in queries | None. All database access goes through SQLAlchemy ORM expressions with bound parameters. |
| `\|safe` on user-generated content | None. The only occurrence is inside a Jinja comment in `admin/reviews.html` documenting that the review body is rendered with auto-escaping. |
| `render_template_string`, `Markup(...)`, manual `autoescape` off | None. |
| `eval`, `exec`, `pickle.loads`, `os.system`, `subprocess` | None in application code. |
| Jinja auto-escaping | Enabled by default; all dynamic values render escaped. |

Output encoding therefore meets the "no SQL concatenation" and "no `|safe` on
user content" acceptance criteria with no code change required.

## Input validation matrix

### WTForms-backed inputs (`app/forms.py`)

These fields are validated declaratively by Flask-WTF (CSRF enforced globally)
and were confirmed adequate.

| Form | Field | Rule |
| --- | --- | --- |
| Registration / Profile | username | required, length 3 to 80 |
| Registration / Profile | email | required, RFC email format |
| Registration / Profile | first/last name | optional, length to 50 |
| Registration / Profile | phone | required, `validate_phone` format check |
| Registration / Profile | address | length to 255 |
| Registration / Profile | date_of_birth | date format `%Y-%m-%d` |
| Registration / Reset / Change | password | required, length 12 to 128 |
| TOTP forms | token | exactly 6 digits |
| Review | rating | integer, range 1 to 5 |
| Review | body | required, length 10 to 2000 |
| Product admin | name / category | required, bounded length |
| Product admin | price / stock_quantity | numeric, `NumberRange(min=0)` |
| Staff invite / role | role | choice restricted to the staff allowlist |

### Raw form / JSON inputs (validated in the handler)

These bypass the WTForms layer, so the limits are enforced in code. The
documented limits live in one place: `app/security/input_limits.py`.

| Endpoint | Input | Rule (after this work) |
| --- | --- | --- |
| `POST /service/bookings` | service_type | length to 80 (`BOOKING_SERVICE_TYPE_MAX`) |
| `POST /service/bookings` | customer_address | length to 255 (`BOOKING_ADDRESS_MAX`) |
| `POST /service/bookings` | lock_specification | length to 1000 (`BOOKING_LOCK_SPEC_MAX`) |
| `POST /service/bookings/<id>/reschedule` | customer_address | length to 255 |
| `POST /admin/reviews/<id>/edit` | body | non-empty, length to 2000 (`REVIEW_BODY_MAX`) |
| `POST /admin/inventory/<id>/adjust` | quantity_delta | integer within +/- 1,000,000 (`INVENTORY_ADJUST_ABS_MAX`) |
| `POST /admin/inventory/<id>/adjust` | notes | required, length to 1000 (`INVENTORY_NOTES_MAX`) |
| `POST /admin/inventory/bulk-adjust` | quantity_delta / notes | as above, per line item |
| `POST /admin/inventory/requests/<id>/reject` | notes | length to 1000 |
| `POST /service/jobs/<id>/inventory/request` | quantity | integer 1 to 10,000 (`INVENTORY_REQUEST_QTY_MAX`) |
| `POST /service/jobs/<id>/inventory/request` | notes | length to 1000 |

### Already-enforced inputs confirmed during review

| Endpoint | Input | Existing control |
| --- | --- | --- |
| `POST /service/jobs/<id>/logs` | body | required, truncated to 2000 |
| `POST /service/jobs/<id>/cancel-request` | reason | required, truncated to 2000 |
| `POST /service/jobs/<id>/status` | status | allowlisted state-machine transition |
| `POST /admin/staff/<id>/role` | role | allowlist (`STAFF_ROLES`) |
| `POST /admin/bookings/<id>/assign` and `/reassign` | technician_id | resolved against the database and role-checked |
| `POST /support/...` | subject / message | length-capped (`MAX_SUBJECT_LENGTH`, `MAX_MESSAGE_LENGTH`) |
| Resource path parameters | `<id>` | UUID format validated, returns 404 on mismatch |
| Catalogue / audit-log filters | q, category, page | parameterised queries; `page` coerced to int |

## Content Security Policy

The CSP was tightened from the development baseline and made configurable for a
safe production rollout (`app/security/headers.py`, `config.py`).

**Before:** `default-src 'self'; img-src 'self' data:; frame-ancestors 'none'`

**After:**

```
default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:;
font-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'self';
object-src 'none'; frame-src 'none'; frame-ancestors 'none'
```

Additional response headers: `Permissions-Policy` (camera, microphone,
geolocation and other unused features disabled), retained `Referrer-Policy`,
`X-Content-Type-Options`, `X-Frame-Options` and HSTS over HTTPS.

There are no inline scripts and no third-party script or style origins, so
every fetch directive is pinned to `'self'`. `'unsafe-inline'` and
`'unsafe-eval'` are deliberately omitted.

### Rollout (report-only first)

To satisfy "report-only mode runs clean for 24 hrs" before enforcing:

1. In production set `CSP_REPORT_ONLY=true` (optionally `CSP_REPORT_URI`).
   The policy is then sent as `Content-Security-Policy-Report-Only`: violations
   are reported but nothing is blocked.
2. Watch reports / the browser console for 24 hours.
3. Unset `CSP_REPORT_ONLY` to enforce.

## Recommendations (out of scope for this change)

These were noted during the sweep but are deliberately not changed here, to
keep the diff bounded and avoid altering existing behaviour:

- **`service_type` allowlist.** Booking `service_type` is length-bounded but
  not yet restricted to the canonical `DEFAULT_SERVICE_TYPES` set. Validating
  against that allowlist would tighten the format rule further.
- **Inline `style` attributes.** A small number of templates use inline
  `style="..."` attributes. These are already inert under the existing
  `style-src 'self'` policy; moving them into CSS classes would let the
  report-only soak run completely clean.

## Tests

`tests/test_input_validation.py` exercises the new server-side guards (booking
free-text caps, admin review-edit body cap, inventory range/length caps) and
the report-only CSP toggle. `tests/test_security_foundation.py` was updated to
assert the hardened policy. The full suite passes (236 tests).
