# Production Deployment — AWS EC2 + Cloudflare + Nginx + Gunicorn (W9-01)

This runbook deploys the Locksmith app to an Ubuntu EC2 instance behind Cloudflare.

```
client ──TLS──▶ Cloudflare (WAF + TLS) ──TLS (Full strict)──▶ EC2 :443
                                                               └▶ nginx ──▶ gunicorn (app) ──▶ postgres
```

**Acceptance criteria (from W9-01):**
- `https://<your-domain>` serves the app.
- SSL Labs grade **A or better**.
- Connecting **directly to the EC2 IP on :443 from a non-Cloudflare host times out** (origin hidden, GR-05).

---

## 0. Constraints / prerequisites for *this* deployment

- **EC2 is provided by the profs; SSH only, no AWS web console.** We therefore enforce
  origin protection at the **host firewall (UFW)** instead of an EC2 Security Group.
  If the profs can also restrict the Security Group's inbound :443 to Cloudflare ranges,
  do that too (defense in depth) — but UFW alone satisfies the acceptance test.
- **You need a domain you control** to put in front of Cloudflare (Cloudflare requires
  delegating the domain's nameservers to it). A subdomain delegated by the profs works.
  Until you have one, everything below uses the placeholder
  `team29-locksmith.example.com` — change it in `nginx/nginx.prod.conf` and
  `docker-compose.prod.yml`.

---

## 1. SSH hardening (EC2)

SSH in with your key, then:

```bash
sudo apt update && sudo apt upgrade -y

# Disable password auth — keys only
sudo sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
sudo sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sudo systemctl restart ssh
```

## 2. UFW firewall — open 22 + 443 only, and restrict 443 to Cloudflare

```bash
sudo apt install -y ufw

sudo ufw default deny incoming
sudo ufw default allow outgoing

# SSH (consider restricting to your admin IP: `sudo ufw allow from <YOUR_IP> to any port 22`)
sudo ufw allow 22/tcp

# Port 80 is intentionally NOT opened — Cloudflare connects over 443 (Full strict).

# Allow 443 ONLY from Cloudflare's published ranges. This is what hides the origin:
# a direct connection from any non-Cloudflare IP is dropped.
for cidr in $(curl -s https://www.cloudflare.com/ips-v4) $(curl -s https://www.cloudflare.com/ips-v6); do
  sudo ufw allow from "$cidr" to any port 443 proto tcp
done

sudo ufw enable
sudo ufw status verbose
```

> Keep these ranges in sync with `set_real_ip_from` in `nginx/nginx.prod.conf`.
> Cloudflare changes them rarely; re-run the loop above if they do.

## 3. fail2ban (SSH brute-force protection)

```bash
sudo apt install -y fail2ban
sudo tee /etc/fail2ban/jail.local >/dev/null <<'EOF'
[sshd]
enabled = true
maxretry = 5
bantime = 1h
findtime = 10m
EOF
sudo systemctl enable --now fail2ban
sudo fail2ban-client status sshd
```

## 4. Docker + Compose

```bash
sudo apt install -y docker.io docker-compose-v2 git
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"   # log out/in for this to take effect
```

## 5. Clone & configure

```bash
git clone <repo-url> locksmith && cd locksmith

cp .env.example .env
```

Edit `.env` with **real production values** — never commit it:

```bash
# Generate strong secrets:
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_hex(32))"
python3 -c "from cryptography.fernet import Fernet; print('DB_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```

Set in `.env`: `SECRET_KEY`, `DB_ENCRYPTION_KEY`, a strong `POSTGRES_PASSWORD`,
real `MAIL_*` credentials, and
`PUBLIC_BASE_URL=https://team29-locksmith.example.com`.

## 6. Cloudflare Origin certificate

In the Cloudflare dashboard (after step 7 adds the domain):
**SSL/TLS → Origin Server → Create Certificate** (default 15-year). Save the two PEM
blocks onto the server (these paths are git-ignored):

```bash
mkdir -p nginx/certs
nano nginx/certs/cloudflare-origin.crt   # paste the certificate
nano nginx/certs/cloudflare-origin.key   # paste the private key
chmod 600 nginx/certs/cloudflare-origin.key
```

## 7. Cloudflare DNS, TLS & WAF

1. Add your domain to Cloudflare; update the registrar's nameservers to Cloudflare's.
2. **DNS** → add an **A record**: `team29-locksmith` → `<EC2 public IP>`,
   **Proxy status: Proxied (orange cloud)**. The orange cloud is what hides the origin IP.
3. **SSL/TLS → Overview** → set mode to **Full (strict)**.
4. **SSL/TLS → Edge Certificates** → enable **Always Use HTTPS** and **Minimum TLS 1.2**.
5. **Security → WAF** → enable the Cloudflare Managed Ruleset.

## 8. Launch the stack

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f nginx app
```

The app container runs `flask db upgrade && flask seed all` then Gunicorn (see `Dockerfile`).

---

## 9. Verify the acceptance criteria

```bash
# 1. App is reachable through Cloudflare
curl -I https://team29-locksmith.example.com/healthz        # expect 200

# 2. Origin is hidden — direct hit on the EC2 IP must TIME OUT from a
#    non-Cloudflare network (run this from your laptop, NOT from the EC2 box):
curl -v --connect-timeout 10 https://<EC2_PUBLIC_IP>/        # expect: connection timed out
```

- **SSL Labs:** run https://www.ssllabs.com/ssltest/ against the domain → expect **A/A+**
  (TLS 1.2/1.3 + HSTS are configured in `nginx/nginx.prod.conf`).
- **Real client IP:** trigger a few requests, then check `docker compose ... logs app` /
  the app audit log shows genuine client IPs (not Cloudflare edge IPs) — confirms the
  `real_ip`/ProxyFix chain.

## 10. Updates / redeploy

```bash
git pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```
