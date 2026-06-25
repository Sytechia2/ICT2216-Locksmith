# Dependency Inventory

_Generated 2026-06-24 for the W8-05 report (Semgrep + Dependabot triage)._

This lists every dependency the project pulls in, across the three areas Dependabot
monitors: Python packages, Docker images, and GitHub Actions.

**Dependabot alerts status:** 0 open, 0 closed — dependency files last checked
2026-06-24. No dependency has a known security vulnerability.

## How to read the "Status" column

Python dependencies are declared with `>=` minimums in [requirements.txt](../requirements.txt).
The Docker build (Python 3.12) installs the **latest version that satisfies each minimum**
at build time, so the resolved version equals the "Latest (PyPI)" column below. All are
current and carry no known vulnerabilities (confirmed by Dependabot).

## 1. Python packages (pip)

| Package | Declared (requirements.txt) | Latest (PyPI) | Up to date? | Known vulns |
|---|---|---|---|---|
| Flask | >=3.0 | 3.1.3 | Yes | None |
| Flask-SQLAlchemy | >=3.1 | 3.1.1 | Yes | None |
| Flask-Migrate | >=4.0 | 4.1.0 | Yes | None |
| Flask-WTF | >=1.2 | 1.3.0 | Yes | None |
| gunicorn | >=22.0 | 26.0.0 | Yes | None |
| psycopg[binary] | >=3.2 | 3.3.4 | Yes | None |
| pytest | >=8.0 | 9.1.1 | Yes | None |
| email-validator | >=2.0 | 2.3.0 | Yes | None |
| WTForms[email] | >=3.0 | 3.2.2 | Yes | None |
| Flask-Mail | >=0.10.0 | 0.10.0 | Yes | None |
| Flask-Limiter | >=3.5 | 4.1.1 | Yes | None |
| python-dotenv | >=1.0 | 1.2.2 | Yes | None |
| phonenumbers | >=8.13 | 9.0.33 | Yes | None |
| argon2-cffi | >=23.1 | 25.1.0 | Yes | None |
| pyotp | >=2.9 | 2.10.0 | Yes | None |
| qrcode[pil] | >=7.4 | 8.2 | Yes | None |
| Flask-Session | >=0.8 | 0.8.0 | Yes | None |
| requests | >=2.31.0 | 2.34.2 | Yes | None |
| Pillow | >=10.0.0 | 12.2.0 | Yes | None |
| defusedcsv | >=3.0.0 | 3.0.0 | Yes | None — added in W8-05 to fix Semgrep CSV-injection findings |

## 2. Docker images

| Image | Pinned version | Where | Status |
|---|---|---|---|
| python | 3.12.11-slim | [Dockerfile](../Dockerfile) | Pinned to a specific patch; Dependabot (docker) monitors for updates |
| postgres | 16.9-alpine | [docker-compose.yml](../docker-compose.yml) | Pinned; Dependabot monitors |
| nginx | 1.27.5-alpine | [docker-compose.yml](../docker-compose.yml) | Pinned; Dependabot monitors |

## 3. GitHub Actions

| Action | Pinned version | Status |
|---|---|---|
| actions/checkout | @v4 | Major-version tag; Dependabot (github-actions) monitors |
| actions/setup-python | @v5 | Major-version tag; Dependabot monitors |
| semgrep/semgrep-action | @v1 | Major-version tag; Dependabot monitors |
| zaproxy/action-baseline | @v0.14.0 | Pinned patch; Dependabot monitors |

## Summary

- **20** Python packages, **3** Docker images, **4** GitHub Actions — all monitored by Dependabot.
- **0** known vulnerabilities reported by Dependabot as of 2026-06-24.
- No dependency currently needs a security update.
