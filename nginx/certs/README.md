# Local TLS certificates

Place local development certificates here before running the full Docker stack:

- `localhost.crt`
- `localhost.key`

These files are intentionally ignored by Git because private keys must not be committed.

Example using OpenSSL:

```powershell
openssl req -x509 -nodes -days 365 -newkey rsa:2048 `
  -keyout nginx/certs/localhost.key `
  -out nginx/certs/localhost.crt `
  -subj "/CN=localhost"
```
