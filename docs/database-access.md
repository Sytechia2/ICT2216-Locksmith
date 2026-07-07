# Local Database Access

Use this guide when teammates want to inspect what is inside their local PostgreSQL database.

The normal Docker Compose setup intentionally keeps PostgreSQL private inside the Docker network. That is the secure default. Use `docker compose exec db psql` for quick inspection, or temporarily expose the database to `localhost` if you want to use DBeaver or another GUI client.

## Prerequisites

Start the local stack:

```powershell
docker compose --env-file .env up
```

Apply migrations:

```powershell
docker compose --env-file .env exec app flask db upgrade
```

Your `.env` should contain the local database values:

```text
POSTGRES_DB=locksmith
POSTGRES_USER=locksmith_app
POSTGRES_PASSWORD=your-local-password
```

Do not commit `.env`.

## Option 1: Inspect With psql

This is the safest option because the database remains unexposed to the host.

Open a PostgreSQL shell inside the DB container:

```powershell
docker compose --env-file .env exec db psql -U locksmith_app -d locksmith
```

Useful commands inside `psql`:

```sql
\dt
\d users
SELECT id, email, username, is_verified, is_active, created_at FROM users;
SELECT * FROM alembic_version;
\q
```

If your `.env` uses different DB values, replace `locksmith_app` and `locksmith` with your own `POSTGRES_USER` and `POSTGRES_DB`.

## Option 2: Inspect With DBeaver

DBeaver cannot connect to the database unless PostgreSQL is temporarily exposed to the host. Use a local-only Compose override.

Create `docker-compose.db-view.yml`:

```yaml
services:
  db:
    ports:
      - "127.0.0.1:5432:5432"
```

Start the stack with the override:

```powershell
docker compose --env-file .env -f docker-compose.yml -f docker-compose.db-view.yml up
```

Apply migrations if needed:

```powershell
docker compose --env-file .env -f docker-compose.yml -f docker-compose.db-view.yml exec app flask db upgrade
```

Connect DBeaver with:

```text
Host: localhost
Port: 5432
Database: locksmith
Username: locksmith_app
Password: value from POSTGRES_PASSWORD in .env
SSL: disabled
```

Then browse:

```text
locksmith > Schemas > public > Tables
```


When finished, stop the stack:

```powershell
docker compose --env-file .env -f docker-compose.yml -f docker-compose.db-view.yml down
```

Keep DB exposure local-only with `127.0.0.1:5432:5432`. Do not expose PostgreSQL as `5432:5432` on all interfaces.

## Reset Local Database Data

Only do this when you intentionally want to delete your local PostgreSQL volume:

```powershell
docker compose --env-file .env down -v
```

After resetting, start the stack again and rerun migrations:

```powershell
docker compose --env-file .env up
docker compose --env-file .env exec app flask db upgrade
```
