# 09 — Known Issues & Improvement Areas

## Active Known Issues

### 🔴 Rate Limiting on Concurrent Generation (Partially Fixed)

**Problem:** With only 1 Mistral API key, 3 concurrent LLM calls often hit the rate limiter. The Mistral API returns a short error message (~500-700 chars) instead of content, causing a parse failure and retry.

**Current mitigation:**
- 3-second stagger between parallel workers (`stagger_index * 3.0s`)
- Rate-limit keyword detection with 10-25s backoff on retry
- Up to 3 retries per policy/procedure

**Proper fix:** Add more Mistral API keys (`MISTRAL_API_KEY_1`, `_2`, etc.) so each concurrent call uses a different key.

---

### 🟡 Server Restart Kills In-Flight LLM Tasks

**Problem:** If you run with `python main.py` (which uses uvicorn's `--reload` mode), saving any `.py` file restarts the server and kills all running LLM calls.

**Workaround:** Run without reload:
```powershell
venv\Scripts\uvicorn main:app --host 0.0.0.0 --port 8004
```
Or just use `python main.py` and don't edit files during active generation.

---

### 🟡 SQLite Concurrent Write Limitations

**Problem:** SQLite does not support concurrent writes. If multiple users generate policies simultaneously, writes to `compliance.db` may fail or serialize.

**Workaround:** Enable SQLite WAL mode (`PRAGMA journal_mode=WAL`) and keep Uvicorn at `--workers 1` (relying on async + `ThreadPoolExecutor` within a single process) to minimize write lock contention.

---

### 🟡 CORS `allow_origins=["*"]`

**Problem:** Backend allows all origins — appropriate for internal/dev use but not secure for public internet exposure.

**Fix:** Replace with specific frontend origin(s):
```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://your-frontend-domain.com"],
    ...
)
```

---

### 🟡 Demo/Admin Passwords Hardcoded in Source

**Problem:** `main.py` seeds `Demo1234!` and `Admin1234!` directly. If the repo is ever public or the `.py` file is shared, these are exposed.

**Fix:** Read seed passwords from env vars:
```python
demo_password = os.getenv("DEMO_USER_PASSWORD", "Demo1234!")
admin_password = os.getenv("ADMIN_USER_PASSWORD", "Admin1234!")
```

---

### 🟡 No Email Verification

**Problem:** `is_verified` column exists but email verification is not implemented. New signups go straight to `pending_approval` without email confirmation.

**Fix needed:** Integrate an email service (SendGrid, SES, Resend) to send a verification link before the account enters the approval queue.

---

### 🟡 JWT Secret Key Default

**Problem:** `config/auth.py` falls back to `"your-secret-key-change-in-production"` if `SECRET_KEY` is not set.

**Fix:** Raise an error if `SECRET_KEY` is not set (or is the default) in production:
```python
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY or SECRET_KEY == "your-secret-key-change-in-production":
    if os.getenv("ENV") == "production":
        raise RuntimeError("SECRET_KEY must be set in production!")
```

---

### 🟡 No Alembic Migrations

**Problem:** Database migrations are inline in `main.py:_run_pending_migrations()`. This is fragile for production schema changes.

**Fix:** Set up [Alembic](https://alembic.sqlalchemy.org/):
```bash
pip install alembic
alembic init alembic
alembic revision --autogenerate -m "initial"
alembic upgrade head
```

---

### 🟡 `org_context` Not Always Passed to Generation

**Problem:** When generating via the history "regenerate" endpoint, `org_context` (from personalization chat) must be passed explicitly in the request body. If the frontend forgets to include it, policies are generated without personalization data.

**Fix:** Read `personalization_data` from the session record automatically in the regenerate endpoint if `org_context` is not provided.

---

### 🟢 Minor: `groq_*` Fields in Status Response

**Status:** Cosmetic. `SystemStatus` schema still returns `groq_keys`, `groq_models`, `groq_total_slots` as backward-compatibility aliases for Mistral values. These should be cleaned up but cause no functional issues.

---

## Improvement Ideas

### Performance
- Add a **Redis cache** for org profiling results — same org description profiled repeatedly hits the LLM every time
- **Streaming responses** for generation endpoints — send partial results as policies complete instead of waiting for all 3
- **Background task queue** (Celery + Redis) for very long jobs — avoids HTTP timeout issues entirely

### Features
- **PDF export** in addition to `.docx`
- **Policy version control** — track changes when a policy is regenerated
- **Comments & review workflow** — allow security leads to annotate and approve policies
- **Scheduled policy review reminders** — email when `review_date` is approaching
- **Multi-tenancy** — isolate sessions/data by organization/team

### Developer Experience
- **Pytest test suite** — currently zero tests
- **Docker Compose** — containerize backend + frontend + DB for easy setup
- **Pre-commit hooks** — ruff, mypy, prettier
- **OpenAPI client generation** — generate frontend API client from Swagger spec automatically

### Security
- **Rate limiting on auth endpoints** — prevent brute force on login
- **API key scoping** — separate read vs. write API keys for machine-to-machine use
- **Audit logging** — log all write operations (policy generation, user approval) to an immutable audit table

