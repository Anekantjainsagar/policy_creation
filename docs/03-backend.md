# 03 — Backend Deep Dive

## Entry Point: `main.py`

`main.py` is the entire FastAPI application in one file (~2200 lines). It handles:
- App startup / shutdown lifecycle (`lifespan` context manager)
- Inline database migrations
- All route definitions
- Async offloading of blocking LLM calls via `ThreadPoolExecutor`

### Startup Sequence

```
python main.py
  └─ logging configured
  └─ FastAPI app created
  └─ CORS middleware added (allow_origins=["*"])
  └─ lifespan() fires:
       ├─ init_db()          → creates SQLite tables
       ├─ _run_pending_migrations()  → adds columns/tables if missing
       ├─ Creates demo user  → demo@example.com / Demo1234!
       ├─ Creates admin user → admin@complianceiq.com / Admin1234!
       └─ Logs available frameworks
  └─ uvicorn starts serving on :8001
```

### Thread Pool

```python
executor = ThreadPoolExecutor(max_workers=10)
```

All blocking LLM agent calls are offloaded:
```python
result = await asyncio.get_running_loop().run_in_executor(
    executor, generate_policies, org_description, org_name, framework, ...
)
```

This prevents blocking the async event loop during 60-120 second LLM operations.

---

## Authentication System

### JWT Flow

```
POST /auth/login  →  {access_token, refresh_token}
  │
  ├─ access_token  expires in 30 min  (Bearer token in Authorization header)
  └─ refresh_token expires in 7 days  (POST /auth/refresh to get new access_token)
```

### Roles & Permissions

| Role | Can do |
|------|--------|
| `admin` | Everything + user management |
| `compliance_officer` | Create/generate policies & procedures (write access) |
| `security_lead` | View & approve policies (read access) |
| `executive` | Read-only reports & dashboard |
| `auditor` | Read-only history & generated docs |

### FastAPI Dependency Injectors (`config/dependencies.py`)

```python
require_admin        # role == admin
require_write_access # role in [admin, compliance_officer]
require_read_access  # any authenticated user
get_current_user     # any authenticated user (raises 401 if not)
```

Used via `Depends()`:
```python
@app.post("/policies/generate")
async def generate_policy(
    body: dict,
    current_user: User = Depends(require_write_access),  # 401/403 if insufficient
    db: DBSession = Depends(get_db),
):
```

### New User Signup Flow

1. `POST /auth/signup` → account created with `is_approved=False`
2. Admin logs in → `GET /admin/users/pending` → sees new account
3. Admin approves → `POST /admin/users/{id}/approve`
4. User can now log in

---

## AI Agents (`agents/`)

### Overview

All agents use [CrewAI](https://crewai.com/) which orchestrates LLM calls through a structured Agent → Task → Crew pattern.

```python
agent = Agent(role="...", goal="...", backstory="...", llm=get_fresh_llm())
task  = Task(description="...", expected_output="...", agent=agent)
crew  = Crew(agents=[agent], tasks=[task], process=Process.sequential, verbose=False)
result = crew.kickoff()   # blocking — must run in thread pool
```

### 1. `org_profiler.py` — Framework Recommendation

- **Input:** org description (text), website URL, country
- **Tools:** Tavily search + extractor (reads real website content)
- **Output:** `OrgProfileResponse` with list of `FrameworkMatch` (each with relevance score 0.0–1.0, reasoning, is_mandatory flag)
- **Retries:** 3 attempts with 2-5s backoff

### 2. `policy_generator.py` — Policy Document Generation

- **Input:** org name, description, framework ID, list of policy types, org context dict
- **Parallel:** uses `ThreadPoolExecutor(max_workers=4)` internally — all 3 policy types generate concurrently
- **Stagger:** each worker waits `index * 3.0s` before starting to avoid simultaneous rate-limit hits
- **Output:** `GeneratedPolicy` with 9 sections (Purpose, Statement, Definitions, Requirements, Roles, Monitoring, Exceptions, Review, References)
- **Retries:** 3 attempts; detects rate-limit keywords and backs off 10-25s
- **Fallback:** `_create_placeholder_policy()` — substantive template used if all retries fail

### 3. `procedure_generator.py` — Procedure Document Generation

- **Input:** org name, description, framework ID, list of procedure types, org context dict
- **Parallel:** same `ThreadPoolExecutor(max_workers=4)` + stagger pattern as policy generator
- **Output:** `GeneratedProcedure` with 10 steps (each with role, timeline, tools, documentation)
- **Retries:** same 3-attempt pattern
- **Fallback:** `_create_fallback_procedure()` — 10-step template

### 4. `policy_consolidator.py` — Master Policy

- **Input:** all generated policies across all selected frameworks
- **Output:** `MasterPolicyResponse` — a single unified policy with compliance matrix and implementation roadmap
- **Purpose:** produces a single document that satisfies multiple frameworks simultaneously

### LLM Config (`config/llm_config.py`)

```python
# Primary key from .env
MISTRAL_API_KEY="xxx"

# Optional rotation keys
MISTRAL_API_KEY_1="yyy"
MISTRAL_API_KEY_2="zzz"

# Model
MISTRAL_MODEL="mistral-small-latest"   # → "mistral/mistral-small-latest" for LiteLLM
```

Key functions:
- `get_fresh_llm(temperature, rotate)` — creates a new `LLM` instance; rotates key on each call
- `get_llm_with_fallback(temperature)` — uses current (non-rotating) key
- `max_tokens=16384` — set high to prevent truncated responses

---

## Database Layer (`db/`)

### `database.py`
- SQLite connection via SQLAlchemy (`compliance.db` in backend folder)
- `init_db()` — creates all tables via `Base.metadata.create_all()`
- `get_db()` — FastAPI dependency that yields a `Session` and closes it after request

### `crud.py`
Key functions:
```python
get_or_create_org(db, description, name, ...)    → Organization
create_session(db, org_id, ...)                  → Session
save_policies(db, session_id, policies_response) → list[Policy]
save_procedures(db, session_id, ...)             → list[Procedure]
get_full_history(db, limit)                      → list[dict]
get_session(db, session_id)                      → Session
```

### `auth_crud.py`
```python
create_user(db, email, username, password, ...)  → User
authenticate_user(db, email, password)           → User | None
get_pending_users(db)                            → list[User]
approve_user(db, user_id)                        → User
```

---

## Document Export (`export/docx_builder.py`)

`build_compliance_docx(session_data, policy_ids, procedure_ids)` returns a `bytes` object representing a `.docx` file. The route at `GET /export/docx/{session_id}` streams it as a download.

---

## Personalization Chat

`POST /personalization/chat` — a conversational endpoint backed by the LLM. It maintains a conversation history (passed in the request body) and extracts structured info (CISO name, DPO name, security tools, industry-specific details) to inject into policy generation as `org_context`.

---

## Key Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `MISTRAL_API_KEY` | — | Primary LLM key (required) |
| `MISTRAL_MODEL` | `mistral-small-latest` | Model name |
| `MISTRAL_API_KEY_1..9` | — | Additional rotation keys |
| `TAVILY_API_KEY` | — | Web search for org profiling |
| `SECRET_KEY` | — | JWT signing key (must be secret) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | JWT access token TTL |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | JWT refresh token TTL |
| `LITELLM_LOG` | `ERROR` | Suppress LiteLLM verbose output |
| `CREWAI_TRACING_ENABLED` | `false` | Disable outbound telemetry |
| `OTEL_SDK_DISABLED` | `true` | Disable OpenTelemetry |

