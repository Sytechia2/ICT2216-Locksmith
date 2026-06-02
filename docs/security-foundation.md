# ICT2216 Teo Locksmith Security Foundation

Secure Software Development project for ICT2216 Team29 Lab P2.

This Flask application uses SQLAlchemy models, Alembic migrations, PostgreSQL, Gunicorn, and Nginx. The Week 4 foundation focuses on a secure local development stack, security middleware, CI gates, audit logging, and notification dispatching.

## Current Stack

- Flask application factory
- Flask-SQLAlchemy ORM
- Flask-Migrate / Alembic migrations
- Flask-WTF CSRF protection
- PostgreSQL in Docker
- Gunicorn app server
- Nginx TLS reverse proxy
- Pytest
- Semgrep and OWASP ZAP in GitHub Actions

## Project Layout

```text
app/
  blueprints/           Flask blueprint modules
  controllers/          Current skeleton routes and health check
  models/               SQLAlchemy ORM models
  security/             Auth decorators and security headers
  services/             Audit logging and notification dispatch
  views/                Jinja templates and static files
migrations/             Alembic migration files
nginx/                  Local Nginx reverse proxy configuration
tests/                  Pytest suite
docs/                   Project documentation and security notes
```

## Prerequisites

- Python 3.12+
- Docker Desktop with Docker Compose
- OpenSSL for generating local TLS certificates

On Windows, run commands from PowerShell in the project root:

```powershell
cd "C:\Users\warlo\Documents\ICT 2216 Project"
```

## Local Python Setup

Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Run tests:

```powershell
python -m pytest
```

## Environment Variables

Create a local `.env` from the committed example:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and replace the placeholder secrets:

```text
SECRET_KEY=replace-with-a-long-random-secret
POSTGRES_DB=teo_locksmith
POSTGRES_USER=teo_app
POSTGRES_PASSWORD=replace-with-a-long-random-db-password
```

Do not commit `.env`.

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

## Run With Docker Compose

Start the full local stack:

```powershell
docker compose --env-file .env up
```

The stack includes:

- `app`: Flask + Gunicorn
- `db`: PostgreSQL, internal Docker network only
- `nginx`: HTTPS reverse proxy

Open:

```text
https://localhost
```

Because the certificate is self-signed, the browser may show a local certificate warning.

Add `--build` only when the container image needs to change, such as after edits to `Dockerfile`, `requirements.txt`, or startup scripts:

```powershell
docker compose --env-file .env up --build
```

## Database Migrations

This project uses Alembic migrations. Do not use `db.create_all()` for application startup.

Apply migrations inside the app container:

```powershell
docker compose --env-file .env exec app flask db upgrade
```

When changing models, create a migration:

```powershell
docker compose --env-file .env exec app flask db migrate -m "describe schema change"
docker compose --env-file .env exec app flask db upgrade
```

Commit model changes and migration files together.

## Inspecting The Database

PostgreSQL is not exposed to the host in the default Docker Compose stack. This is intentional.

For quick inspection, use `psql` inside the DB container:

```powershell
docker compose --env-file .env exec db psql -U teo_app -d teo_locksmith
```

For GUI access through DBeaver, temporarily expose the DB only to `localhost` using a Compose override.

Full instructions are in:

```text
docs/database-access.md
```

## Useful Docker Commands

Check the rendered Compose config:

```powershell
docker compose --env-file .env.example config
```

Check that the app container is not running as root:

```powershell
docker compose --env-file .env exec app id
```

Stop the stack:

```powershell
docker compose --env-file .env down
```

Stop the stack and remove local database volumes:

```powershell
docker compose --env-file .env down -v
```

Only use `down -v` when you intentionally want to delete local database data.

## Development Workflow

Each developer runs their own local Docker Compose stack and local PostgreSQL volume.

Schema sync happens through migrations committed to Git:

```powershell
git pull
docker compose --env-file .env up
docker compose --env-file .env exec app flask db upgrade
```

Do not share one development database between the whole team. Shared VM deployment should be kept for staging later in the project.

For normal Python, template, or static-file changes, avoid rebuilding the image. Restart the app container only if the running server does not pick up the change:

```powershell
docker compose --env-file .env restart app
```

## Current Routes

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/` | Skeleton home page |
| `GET` | `/healthz` | Docker health check |
| `GET` | `/users` | Temporary skeleton user list |
| `POST` | `/users` | Temporary skeleton user creation |
| `GET` | `/auth/` | Auth blueprint placeholder |
| `GET` | `/catalogue/` | Catalogue blueprint placeholder |
| `GET` | `/commerce/` | Protected commerce placeholder |
| `GET` | `/service/` | Protected service placeholder |
| `GET` | `/support/` | Protected support placeholder |
| `GET` | `/admin/` | Admin-only placeholder |

The temporary `/users` routes exist for skeleton testing and should be replaced by real auth/user-management flows in later weeks.

## Security Foundation

Current controls:

- UUIDv4 primary keys for core models
- Flask-WTF CSRF protection initialized globally
- Security headers on responses
- `login_required` and `role_required` decorators
- Custom error handlers
- PostgreSQL not exposed to the host
- App container runs as non-root
- Audit log service with sensitive-field redaction
- Async notification dispatcher with failure isolation
- CI gates for tests, Semgrep, Docker Compose, and ZAP baseline

## CI/CD

GitHub Actions workflow:

```text
.github/workflows/ci.yml
```

Checks:

- Pytest
- Semgrep `p/python`
- Semgrep `p/owasp-top-ten`
- Docker Compose config validation
- Docker image build
- OWASP ZAP baseline scan

Dependabot is configured in:

```text
.github/dependabot.yml
```

Branch protection guidance is documented in:

```text
docs/branch-protection.md
```

## Notes

- Secrets belong in `.env` locally or GitHub Actions encrypted secrets in CI.
- Do not commit `.env`, TLS private keys, generated databases, or scan reports unless they are sanitized report artifacts.
- Deployment automation is intentionally deferred until the staging/production phase.
