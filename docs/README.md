# Compliance Intelligence Platform — Documentation

> **Handover docs for incoming developers.** Start here, then follow the links in order.

---

## 📂 Documentation Index

| File | What it covers |
|------|---------------|
| [README.md](./README.md) | This file — start here |
| [01-overview.md](./01-overview.md) | What the product does, high-level architecture, tech stack |
| [02-setup.md](./02-setup.md) | Local dev setup — backend, frontend, env vars, first run |
| [03-backend.md](./03-backend.md) | Backend deep dive — FastAPI routes, agents, DB, auth |
| [04-frontend.md](./04-frontend.md) | Frontend deep dive — Next.js pages, stores, API clients |
| [05-database.md](./05-database.md) | Database schema, migrations, SQLite → Postgres guide |
| [06-api-reference.md](./06-api-reference.md) | All REST API endpoints with request/response shapes |
| [07-ai-agents.md](./07-ai-agents.md) | CrewAI agents — how they work, prompts, retry/fallback logic |
| [08-frameworks.md](./08-frameworks.md) | All 10 supported compliance frameworks |
| [09-known-issues.md](./09-known-issues.md) | Known bugs, workarounds, and improvement areas |
| [10-deployment.md](./10-deployment.md) | Production deployment checklist |

---

## Quick Start (returning dev)

```bash
# Backend
cd d:\policy_creation\backend
venv\Scripts\activate
python main.py        # starts on port 8001

# Frontend (separate terminal)
cd d:\policy_creation\frontend
npm run dev           # starts on port 3000
```

Default credentials (dev only):
- **Demo:** `demo@example.com` / `Demo1234!`
- **Admin:** `admin@complianceiq.com` / `Admin1234!`

