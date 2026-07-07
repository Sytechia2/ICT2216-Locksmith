# Teo Locksmith — Security Foundation & Architecture

Secure Software Development project for ICT2216 Team 29 Lab P2. This document describes the security architecture of the application and the CI/CD gates that protect the codebase. Setup and run instructions live in the [project README](../README.md).

## Stack

- Flask application factory with blueprints
- Flask-SQLAlchemy ORM + Flask-Migrate/Alembic migrations
- PostgreSQL 16 in Docker (internal network only)
- Gunicorn app server behind an Nginx TLS reverse proxy
- Pytest, Semgrep, and OWASP ZAP in GitHub Actions; Dependabot for dependency monitoring

## Security Controls

**Authentication & sessions**

- Argon2id password hashing (12-char minimum policy, no composition rules)
- Have I Been Pwned breached-password screening on registration and password change
- Email verification with single-use, hashed, expiring tokens (same pattern for password reset, staff invites, and account unlock)
- TOTP 2FA with QR provisioning; per-action TOTP step-up re-auth for sensitive admin actions with replay guard (`last_totp_counter`)
- Account lockout with progressive delays after repeated failed logins
- Server-side sessions (Flask-Session) with idle and absolute expiry, revocation support, and `session_version` for global logout

**Authorization**

- `login_required` and `role_required` decorators (RBAC: Customer, Technician, Admin)
- Object-level authorization: customer-owned records are queried by ID + owner in one lookup, returning a generic 404 (see [security-patterns.md](security-patterns.md))
- Four-eyes controls: technician-raised job cancellation and inventory requests require admin review

**Data protection**

- AES-256 encryption at rest for PII columns (names, phone, address, TOTP secret, shipping/service addresses) — key lifecycle in [encryption-key-management.md](encryption-key-management.md)
- UUIDv4 primary keys on all entities (IDOR/enumeration mitigation)
- PostgreSQL never exposed beyond localhost; app container runs as non-root
- Secure image-upload validation and re-encoding; uploads stored outside app code paths

**Application hardening**

- Flask-WTF CSRF protection globally
- Security headers and Content-Security-Policy (report-only rollout via `CSP_REPORT_ONLY`, then enforced)
- Rate limiting (Flask-Limiter) on authentication and sensitive endpoints
- Centralised input length limits and validation; profanity filtering with admin moderation queue
- Custom error handlers that avoid information leakage

**Accountability**

- Audit log service recording actor, action, target, source IP, and user agent, with sensitive-field redaction
- Append-only job logs; immutable inventory-movement ledger
- Async notification dispatcher with failure isolation; Telegram alerts for emergency lockouts

## Local TLS Certificates

The Docker stack expects local TLS files at:

```text
nginx/certs/localhost.crt
nginx/certs/localhost.key
```

Generate them with OpenSSL:

```powershell
openssl req -x509 -nodes -days 365 -newkey rsa:2048 `
  -keyout nginx/certs/localhost.key `
  -out nginx/certs/localhost.crt `
  -subj "/CN=localhost"
```

Certificate files and private keys are ignored by Git.

## CI/CD Gates

GitHub Actions (`.github/workflows/ci.yml`) runs on every PR and push to `main`:

- Pytest (functional + security suites)
- Semgrep `p/python` and `p/owasp-top-ten`
- Docker Compose config validation and image build
- OWASP ZAP baseline scan (reports and triage in [security/zap/](security/zap/))

Dependabot (`.github/dependabot.yml`) monitors Python packages, Docker images, and GitHub Actions — inventory in [dependency-inventory.md](dependency-inventory.md).

Deployment is reviewer-gated via `.github/workflows/deploy.yml`; runbook in [deploy-ec2.md](deploy-ec2.md).

### Branch protection

`main` is protected in GitHub with:

- Pull request required before merging, with at least 1 approving review
- Required status checks, up-to-date branch required: `Pytest`, `Semgrep`, `Docker Compose`, `ZAP Baseline`
- No bypassing of these settings for normal team members

Deployment secrets, SSH keys, and API tokens live in GitHub Actions encrypted secrets (environment: production) — never committed to workflow YAML or source files.

## Secrets Handling

- Secrets belong in `.env` locally (never committed) or GitHub encrypted secrets in CI/CD.
- The committed `.env.example` contains throwaway dev/CI placeholders only.
- Do not commit TLS private keys, generated databases, or unsanitised scan reports.
