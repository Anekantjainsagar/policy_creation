# 02 — Local Development Setup

## Prerequisites

| Tool    | Version | Notes                                                                                         |
| ------- | ------- | --------------------------------------------------------------------------------------------- |
| Python  | 3.10+   | 3.14 tested                                                                                   |
| uv      | latest  | Recommended fast Python package/venv manager (`irm https://astral.sh/uv/install.ps1 \| iex`) |
| Node.js | 18+     | 20 recommended                                                                                |
| npm     | 9+      | comes with Node                                                                               |
| Git     | any     | —                                                                                            |

---

## Backend Setup

### 1. Create & activate virtual environment

**Using `uv` (Recommended — much faster):**

```powershell
cd d:\policy_creation\backend
uv venv venv
venv\Scripts\activate
```

<details>
<summary>Alternative: using standard Python venv</summary>

```powershell
cd d:\policy_creation\backend
python -m venv venv
venv\Scripts\activate
```

</details>

### 2. Install dependencies

**Using `uv`:**

```powershell
uv pip install -r requirements.txt
```

<details>
<summary>Alternative: using standard pip</summary>

```powershell
pip install -r requirements.txt
```

</details>

> **Note:** `crewai[litellm]` installs LiteLLM which proxies requests to Mistral. If `uv` is not installed yet, install it with `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` (Windows) or `curl -LsSf https://astral.sh/uv/install.sh | sh` (macOS/Linux).

### 3. Configure environment variables

Copy the example and fill in real values:

```powershell
copy .env.example .env
```

Edit `.env`:

```env
# ─── Mistral LLM (required) ───────────────────────────────────────────────────
MISTRAL_API_KEY="your_mistral_api_key_here"
MISTRAL_MODEL="mistral-small-latest"

# Optional: add more keys for parallel generation (rotated round-robin)
# MISTRAL_API_KEY_1="key_one"
# MISTRAL_API_KEY_2="key_two"

# ─── Tavily Search (for org profiling web research) ──────────────────────────
TAVILY_API_KEY="your_tavily_api_key_here"

# ─── Auth & Security (CHANGE in production!) ─────────────────────────────────
SECRET_KEY="generate-with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
JWT_ALGORITHM="HS256"
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=7

# ─── Telemetry (keep disabled) ───────────────────────────────────────────────
LITELLM_LOG=ERROR
CREWAI_TRACING_ENABLED=false
OTEL_SDK_DISABLED=true
```

### 4. Run the backend

```powershell
# Option A — direct (recommended for dev, no auto-reload)
python main.py

# Option B — uvicorn without reload (prevents mid-task restarts)
venv\Scripts\uvicorn main:app --host 0.0.0.0 --port 8004

# Option C — uvicorn WITH reload (use only when editing code, NOT during LLM tasks)
venv\Scripts\uvicorn main:app --host 0.0.0.0 --port 8004 --reload
```

> ⚠️ **Never run with `--reload` while generation tasks are in-flight.** Watchfiles restarts the process and kills running LLM calls.

### 5. Verify backend is running

```
GET http://localhost:8004/health    → {"status": "healthy"}
GET http://localhost:8004/status    → LLM key count, frameworks, etc.
GET http://localhost:8004/docs      → Swagger UI (all endpoints)
```

---

## Frontend Setup

### 1. Install dependencies

```powershell
cd d:\policy_creation\frontend
npm install
```

### 2. Configure frontend environment

Edit `frontend/.env`:

```env
NEXT_PUBLIC_API_URL=http://10.4.32.170:8004
NEXT_PUBLIC_API_TIMEOUT=300000
```

> Change `NEXT_PUBLIC_API_URL` to your backend server's IP. The 5-minute timeout is needed because policy generation can take 2-3 minutes for 3 parallel calls.

### 3. Run the frontend

```powershell
# Development
npm run dev          # starts on http://0.0.0.0:3004

# Production build
npm run build
npm run start
```

---

## Default Seed Accounts

These are created automatically on first backend startup:

| Role                      | Email                      | Password       |
| ------------------------- | -------------------------- | -------------- |
| Demo (Compliance Officer) | `demo@example.com`       | `Demo1234!`  |
| Admin                     | `admin@complianceiq.com` | `Admin1234!` |

> Change these passwords immediately in a production deployment.

---

## API Keys You Need

| Key                 | Where to get                | Required?                                               |
| ------------------- | --------------------------- | ------------------------------------------------------- |
| `MISTRAL_API_KEY` | https://console.mistral.ai/ | **Yes**                                           |
| `TAVILY_API_KEY`  | https://tavily.com/         | Recommended (enables website research during profiling) |

---

## Multiple Mistral API Keys (for parallel generation)

With only 1 key, 3 concurrent LLM calls can hit rate limits. Add more keys for better throughput:

```env
MISTRAL_API_KEY="primary_key"
MISTRAL_API_KEY_1="second_key"
MISTRAL_API_KEY_2="third_key"
```

Keys are rotated round-robin across parallel calls. The stagger mechanism (3s delay between workers) also helps reduce rate-limit errors even with a single key.

---

## First Run Checklist

- [ ] `uv` installed (or Python `venv` / `pip`)
- [ ] `venv` created and activated
- [ ] `uv pip install -r requirements.txt` (or `pip install -r requirements.txt`) succeeded
- [ ] `.env` has real `MISTRAL_API_KEY`
- [ ] Backend starts and `/health` returns 200
- [ ] Frontend `.env` has correct `NEXT_PUBLIC_API_URL`
- [ ] `npm install` succeeded
- [ ] Frontend starts and login page loads
- [ ] Login works with `demo@example.com` / `Demo1234!`
- [ ] Org profiling completes (tests Tavily + Mistral)
