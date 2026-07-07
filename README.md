# Teo Locksmith — ICT2216 Secure Software Development (Team 29, Lab P2)

A locksmith e-commerce and service-booking web application built with Flask, developed for ICT2216 Secure Software Development. Customers browse and order security products, book locksmith services, and raise support tickets; technicians manage assigned jobs, job logs, and inventory requests; admins run catalogue, inventory, user, review-moderation, and reporting workflows.

Production: https://teolocksmith.me (AWS EC2 + Cloudflare + Nginx + Gunicorn)

---

## Features

**Customer** — registration with email verification, TOTP 2FA, product catalogue and cart checkout, service bookings, emergency lockout requests (Telegram-alerted), verified-purchase reviews, support tickets.

**Technician** — job dashboard, append-only job logs, completion photo upload, job cancellation requests (admin-approved), inventory requests, availability scheduling.

**Admin** — user and role management with staff invites, catalogue and inventory management with stock-movement ledger, booking assignment, review moderation with profanity filtering, support queue, audit log viewer, financial reports with CSV export.

**Security highlights** — Argon2id password hashing with HIBP breached-password screening, account lockout with progressive delays, server-side sessions with idle/absolute expiry and revocation, AES-256 encryption at rest for PII fields, UUID identifiers (IDOR mitigation), CSRF protection, CSP and security headers, rate limiting, per-action admin TOTP step-up re-auth, comprehensive audit logging.

---

## Architecture

MVC with Flask blueprints and the application-factory pattern:

| Layer | Location | Notes |
| --- | --- | --- |
| Models | `app/models/` | SQLAlchemy ORM entities (see [class diagram reference](class_diagram_reference.md)) |
| Views | `app/views/` | Jinja2 templates + static assets, grouped by feature |
| Controllers | `app/blueprints/`, `app/controllers/` | Flask blueprints: auth, catalogue, commerce, service, jobs, reviews, support, admin |
| Services | `app/services/` | Audit logging, availability, image-upload validation, notifications, profanity |
| Security | `app/security/` | Decorators (RBAC), AES-256 column encryption, headers/CSP, input limits |

```
ICT 2216 Project/
├── app/
│   ├── __init__.py          # App factory: config, extensions, blueprints, CLI
│   ├── extensions.py        # db, migrate, csrf, limiter, mail
│   ├── blueprints/          # Route handlers (auth, commerce, service/, admin/, ...)
│   ├── controllers/         # Main + auth controllers
│   ├── models/              # ORM entities (user, catalogue, commerce, service, ...)
│   ├── forms.py             # WTForms definitions
│   ├── security/            # RBAC decorators, encryption, headers, input limits
│   ├── services/            # Audit, availability, uploads, notify, profanity
│   ├── seed/                # `flask seed` CLI (staff, products, demo jobs)
│   ├── utils/               # HIBP, identifiers, slugs, telegram, urls
│   └── views/               # templates/ + static/
├── migrations/              # Alembic schema migrations
├── nginx/                   # Nginx config + local dev certs
├── tests/                   # pytest suite: functional/ + security/
├── docs/                    # Security runbooks and audits (see below)
├── config.py                # Env-driven configuration
├── docker-compose.yml       # Dev stack: app + Postgres 16 + Nginx (443)
├── docker-compose.prod.yml  # Production overrides
├── Dockerfile               # Non-root image; migrates + seeds on start
└── run.py                   # Dev entry point
```

---

## Getting Started (Docker — recommended)

Prerequisites: Docker Desktop, Git.

```bash
git clone https://github.com/Sytechia2/ICT2216-Locksmith.git
cd ICT2216-Locksmith
cp .env.example .env      # then fill in real values (see below)
docker compose up --build
```

Visit **https://localhost** (self-signed cert in dev — accept the browser warning). On startup the app container runs `flask db upgrade` (migrations) and `flask seed all` (staff accounts, product catalogue, demo data) automatically.

The Postgres port is bound to `127.0.0.1:5432` for local inspection only — see `docs/database-access.md`.

### .env values

Copy `.env.example` and replace the placeholders — the committed values are throwaway dev/CI values only. Generate secrets:

```bash
python -c "import secrets; print(secrets.token_hex(32))"                                    # SECRET_KEY
python -c "import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"     # DB_ENCRYPTION_KEY
```

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Session/CSRF signing |
| `DB_ENCRYPTION_KEY` | AES-256 key for PII columns (see `docs/encryption-key-management.md`) |
| `POSTGRES_DB/USER/PASSWORD` | Database credentials for the Compose stack |
| `MAIL_*` | SMTP for verification/reset emails (Gmail app password works) |
| `HIBP_API_KEY` | Have I Been Pwned API (optional; check skipped if unset) |
| `TELEGRAM_BOT_TOKEN/CHAT_ID` | Emergency lockout alerts (optional) |
| `RATELIMIT_STORAGE_URI` | `memory://` for dev |
| `SESSION_COOKIE_SECURE` | `true` behind HTTPS |
| `PUBLIC_BASE_URL` | Base URL used in email links and CSP |

**Gmail app password:** Google Account → Security → 2-Step Verification (must be on) → App passwords → create one for "Mail" and use the 16-character value as `MAIL_PASSWORD`.

---

## Getting Started (local venv, no Docker)

Runs against SQLite instead of Postgres — fine for quick UI work, not full parity.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  |  source .venv/bin/activate (macOS/Linux)
pip install -r requirements.txt
cp .env.example .env             # fill in values; SESSION_COOKIE_SECURE=false for http
flask db upgrade
flask seed all
python run.py                    # http://127.0.0.1:5000
```

First-time use: register at `/auth/register`, click the emailed verification link, log in at `/auth/login`.

### Seeding

```bash
flask seed staff      # initial staff/admin accounts (idempotent)
flask seed products   # product catalogue (upsert by slug)
flask seed jobs       # demo users, bookings/jobs, orders
flask seed all        # everything above
```

---

## Testing

```bash
pytest                    # full suite
pytest tests/functional   # feature/workflow tests
pytest tests/security     # auth, CSRF, IDOR, rate limiting, input validation, ...
```

The suite is audited in `docs/test-suite-audit.md`. CI (GitHub Actions) runs pytest, Semgrep, a Docker Compose build check, and an OWASP ZAP baseline scan on every PR; see `.github/workflows/ci.yml`.

---

## Deployment

Reviewer-gated CD deploys `main` to AWS EC2 via `.github/workflows/deploy.yml`; production secrets live in GitHub Environment secrets, never in the repo. Full runbook: `docs/deploy-ec2.md`.

---

## Documentation

| Doc | Contents |
| --- | --- |
| [`class_diagram_reference.md`](class_diagram_reference.md) | Entity class diagram: classes, attributes, relationships |
| [`docs/security-foundation.md`](docs/security-foundation.md) | Security architecture, controls, CI/CD gates, branch protection |
| [`docs/security-patterns.md`](docs/security-patterns.md) | Reusable patterns (object-level authz, 404-vs-403, ...) |
| [`docs/encryption-key-management.md`](docs/encryption-key-management.md) | `DB_ENCRYPTION_KEY` lifecycle and rotation |
| [`docs/input-validation-audit.md`](docs/input-validation-audit.md) | Input validation / output encoding audit |
| [`docs/test-suite-audit.md`](docs/test-suite-audit.md) | Functional vs security test audit (TDD evidence) |
| [`docs/dependency-inventory.md`](docs/dependency-inventory.md) | Dependency inventory (Semgrep + Dependabot triage) |
| [`docs/database-access.md`](docs/database-access.md) | Inspecting the local Postgres DB |
| [`docs/deploy-ec2.md`](docs/deploy-ec2.md) | Production deployment runbook |

---

## Tech Stack

Python 3.12 · Flask 3 · SQLAlchemy 2 + Alembic (Flask-Migrate) · PostgreSQL 16 (SQLite for bare-metal dev) · WTForms + Flask-WTF · Flask-Session (server-side) · Flask-Limiter · Flask-Mail · argon2-cffi · pyotp + qrcode · cryptography (AES-256-GCM columns) · Gunicorn · Nginx · Docker Compose · GitHub Actions (pytest, Semgrep, ZAP, Dependabot)


