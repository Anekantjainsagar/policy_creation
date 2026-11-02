# 10 — Deployment Guide

## Current Setup (Dev/Internal)

| Component | How it's running |
|-----------|-----------------|
| Backend | `python main.py` on Windows, port 8001 |
| Frontend | `npm run dev` on Windows, port 3000 |
| Database | SQLite file: `backend/compliance.db` |
| LLM | Mistral API (cloud, 1 key) |

---

## Production Deployment Checklist

### Security

- [ ] Change `SECRET_KEY` to a random 32+ char string:
  ```python
  python -c "import secrets; print(secrets.token_urlsafe(32))"
  ```
- [ ] Change demo and admin seed passwords (or disable the seed entirely)
- [ ] Lock down CORS origins to your actual frontend domain
- [ ] Put HTTPS in front (Nginx + Let's Encrypt, or a load balancer)
- [ ] Set `LITELLM_LOG=ERROR`, `CREWAI_TRACING_ENABLED=false`, `OTEL_SDK_DISABLED=true`

### Database

- [ ] Switch from SQLite to PostgreSQL:
  ```env
  DATABASE_URL="postgresql://user:password@db-host:5432/compliance_db"
  ```
- [ ] Run `init_db()` once to create tables on the Postgres instance
- [ ] Set up regular database backups

### LLM & API Keys

- [ ] Add multiple Mistral API keys for parallel throughput:
  ```env
  MISTRAL_API_KEY="primary"
  MISTRAL_API_KEY_1="key2"
  MISTRAL_API_KEY_2="key3"
  ```
- [ ] Consider upgrading to `mistral-medium-latest` or `mistral-large-latest` for better quality (update `MISTRAL_MODEL`)
- [ ] Store all secrets in a secrets manager (AWS Secrets Manager, Azure Key Vault, HashiCorp Vault) — not in `.env` files

### Backend Deployment

**Option A: systemd (Linux)**
```ini
# /etc/systemd/system/compliance-backend.service
[Unit]
Description=Compliance Platform Backend
After=network.target

[Service]
Type=simple
User=appuser
WorkingDirectory=/app/backend
ExecStart=/app/backend/venv/bin/uvicorn main:app --host 0.0.0.0 --port 8001 --workers 2
Restart=always
EnvironmentFile=/app/backend/.env

[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl enable compliance-backend
sudo systemctl start compliance-backend
```

**Option B: Docker**
```dockerfile
# backend/Dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "2"]
```

> ⚠️ **Do NOT use `--reload` in production.** It watches files and restarts the server, killing in-flight LLM tasks.

> ⚠️ **Workers:** Set `--workers 2` or more for multi-user load, but note SQLite doesn't support concurrent writes — use PostgreSQL first.

### Frontend Deployment

**Option A: Next.js standalone**
```bash
npm run build
npm run start   # runs on port 3000
```

**Option B: Docker**
```dockerfile
FROM node:20-alpine AS builder
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:20-alpine
WORKDIR /app
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static
EXPOSE 3000
CMD ["node", "server.js"]
```

### Nginx Reverse Proxy (Recommended)

```nginx
# /etc/nginx/sites-available/compliance
server {
    listen 80;
    server_name your-domain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name your-domain.com;

    ssl_certificate /etc/letsencrypt/live/your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.com/privkey.pem;

    # Frontend
    location / {
        proxy_pass http://localhost:3000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_cache_bypass $http_upgrade;
    }

    # Backend API
    location /api/ {
        rewrite ^/api/(.*)$ /$1 break;
        proxy_pass http://localhost:8001;
        proxy_read_timeout 300s;     # 5 min — needed for LLM generation
        proxy_connect_timeout 10s;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

---

## Environment Variables (Production `.env`)

```env
# ─── LLM ────────────────────────────────────────────────────────────────────
MISTRAL_API_KEY="prod_key_1"
MISTRAL_API_KEY_1="prod_key_2"
MISTRAL_API_KEY_2="prod_key_3"
MISTRAL_MODEL="mistral-medium-latest"

# ─── Search ──────────────────────────────────────────────────────────────────
TAVILY_API_KEY="prod_tavily_key"

# ─── Auth ────────────────────────────────────────────────────────────────────
SECRET_KEY="<random 32-char string>"
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=7

# ─── Database ────────────────────────────────────────────────────────────────
DATABASE_URL="postgresql://user:password@db-host:5432/compliance_db"

# ─── Telemetry (disable) ─────────────────────────────────────────────────────
LITELLM_LOG=ERROR
CREWAI_TRACING_ENABLED=false
OTEL_SDK_DISABLED=true
CREWAI_TELEMETRY_OPT_OUT=true
```

---

## Monitoring

There is no built-in monitoring. Recommended additions:
- **Sentry** for error tracking (add `sentry-sdk[fastapi]` to `requirements.txt`)
- **Uptime monitoring** — ping `/health` every 60s
- **Log aggregation** — ship logs to Datadog, CloudWatch, or Loki
- **Mistral API usage** — check `backend/api_usage_monitor.py` (standalone script, not wired into main app)

