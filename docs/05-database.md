# 05 — Database Schema

## Database Engine

**SQLite** (file: `backend/compliance.db`) for development. SQLAlchemy 2.x ORM.

For production, swap to PostgreSQL by setting `DATABASE_URL` in `.env`:
```env
DATABASE_URL="postgresql://user:password@localhost/compliance_db"
```

---

## Tables

### `users`
User accounts for authentication.

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `email` | VARCHAR(256) UNIQUE | login identifier |
| `username` | VARCHAR(128) UNIQUE | display name |
| `password_hash` | VARCHAR(256) | bcrypt hash |
| `full_name` | VARCHAR(256) | |
| `role` | ENUM | `admin`, `compliance_officer`, `security_lead`, `executive`, `auditor` |
| `is_active` | BOOLEAN | soft-disable account |
| `is_verified` | BOOLEAN | email verification (not implemented yet) |
| `is_approved` | BOOLEAN | **must be True before login** — admin approves new signups |
| `created_at` | DATETIME | |
| `updated_at` | DATETIME | auto-updated |
| `last_login` | DATETIME | nullable |

### `user_sessions`
Tracks active JWT sessions (for logout / token revocation).

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `user_id` | FK → users | |
| `access_token` | VARCHAR(512) UNIQUE | |
| `refresh_token` | VARCHAR(512) UNIQUE | |
| `expires_at` | DATETIME | |
| `ip_address` | VARCHAR(45) | |
| `user_agent` | VARCHAR(512) | |
| `is_active` | BOOLEAN | set False on logout |

### `organizations`
One row per unique organization description.

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `description` | VARCHAR(256) | raw user input |
| `name` | VARCHAR(256) | user-supplied or AI-extracted |
| `website` | VARCHAR(512) | |
| `country` | VARCHAR(128) | |
| `org_type` | VARCHAR(256) | AI-detected org type |
| `created_at` | DATETIME | |

### `sessions`
One row per "profiling run" — the central linking table.

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `org_id` | FK → organizations | |
| `industries_detected` | JSON | list of strings |
| `regions_detected` | JSON | list of strings |
| `analysis_summary` | TEXT | AI narrative summary |
| `selected_frameworks` | JSON | frameworks user picked, e.g. `["GDPR","ISO27001"]` |
| `recommended_frameworks` | JSON | full AI recommendation payload |
| `personalization_data` | JSON | extracted org context (CISO, DPO, tools, etc.) |
| `created_at` | DATETIME | |

### `policies`
Generated policy documents, linked to a session.

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `session_id` | FK → sessions | |
| `policy_id` | VARCHAR(128) | e.g. `POL-GDPR-DAT-001` |
| `framework` | VARCHAR(64) | e.g. `GDPR` |
| `policy_type` | VARCHAR(128) | e.g. `data_protection` |
| `title` | VARCHAR(512) | |
| `version` | VARCHAR(16) | default `1.0` |
| `effective_date` | VARCHAR(32) | date string |
| `review_date` | VARCHAR(32) | 1 year from effective |
| `applicable_to` | TEXT | scope statement |
| `owner` | VARCHAR(256) | e.g. `Chief Information Security Officer` |
| `classification` | VARCHAR(64) | e.g. `Internal — Confidential` |
| `sections` | JSON | list of `{title, content, references[]}` |
| `created_at` | DATETIME | |

### `procedures`
Generated procedure documents, linked to a session.

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `session_id` | FK → sessions | |
| `procedure_id` | VARCHAR(128) | e.g. `PROC-ISO270-INC-001` |
| `framework` | VARCHAR(64) | |
| `procedure_type` | VARCHAR(128) | e.g. `incident_response` |
| `title` | VARCHAR(512) | |
| `purpose` | TEXT | 2-3 para narrative |
| `scope` | TEXT | |
| `frequency` | VARCHAR(128) | e.g. `As required` |
| `owner` | VARCHAR(256) | |
| `escalation_path` | TEXT | full escalation chain |
| `steps` | JSON | list of step dicts `{step_number, title, description, responsible_role, timeline, tools_required[], documentation}` |
| `created_at` | DATETIME | |

### `master_policies`
Consolidated multi-framework master policy.

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `session_id` | FK → sessions | |
| `master_policy_id` | VARCHAR(128) UNIQUE | |
| `title` | VARCHAR(512) | |
| `version` | VARCHAR(16) | |
| `executive_summary` | TEXT | |
| `aligned_frameworks` | JSON | list of framework IDs |
| `consolidation_notes` | TEXT | AI notes on conflicts/overlaps |
| `domains` | JSON | list of domain objects with requirements |
| `compliance_matrix` | JSON | framework vs control matrix |
| `implementation_roadmap` | JSON | phased rollout plan |
| `created_at` | DATETIME | |
| `updated_at` | DATETIME | |

---

## Entity-Relationship

```
users ──< user_sessions

organizations ──< sessions ──< policies
                           ──< procedures
                           ──< master_policies
```

---

## Migrations

Migrations run automatically at startup in `main.py:_run_pending_migrations()`. Currently handles:

1. **`personalization_data` column** — added to `sessions` if missing
2. **`master_policies` table** — created if missing (with indexes)

To add a new migration, add an `if result == 0: db.execute(text("ALTER TABLE..."))` block in `_run_pending_migrations()`.

> **Note:** For production, replace inline migrations with [Alembic](https://alembic.sqlalchemy.org/).

---

## Switching to PostgreSQL

1. Install psycopg2: `pip install psycopg2-binary`
2. Add to `.env`:
   ```env
   DATABASE_URL="postgresql://user:password@localhost/compliance_db"
   ```
3. Update `db/database.py` to read `DATABASE_URL` from env (currently hardcoded to SQLite).
4. Run `init_db()` to create tables.

---

## Inspecting the Database

```powershell
# Using sqlite3 CLI
cd d:\policy_creation\backend
sqlite3 compliance.db

# Useful queries
.tables
SELECT id, email, role, is_approved FROM users;
SELECT id, org_id, created_at FROM sessions ORDER BY created_at DESC LIMIT 5;
SELECT id, framework, policy_type, title FROM policies WHERE session_id = 66;
```

Or use [DB Browser for SQLite](https://sqlitebrowser.org/) (GUI).

