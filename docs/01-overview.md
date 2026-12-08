# 01 — Product Overview & Architecture

## What Is This?

**Compliance Intelligence Platform** is an AI-powered web application that helps organizations generate, manage, and export compliance policy and procedure documents across multiple regulatory frameworks (GDPR, HIPAA, ISO 27001, etc.).

A user describes their organization, picks their relevant frameworks, answers a few personalization questions via a chat interface, and the platform generates complete, legally-structured policy and procedure documents — ready to be reviewed by counsel and exported to `.docx`.

---

## High-Level User Flow

```
1. Org Info Input        → user types company name, description, website, country
         ↓
2. AI Profiling          → LLM analyzes org, recommends applicable frameworks
         ↓
3. Framework Selection   → user picks which frameworks to comply with
         ↓
4. Doc Type Selection    → user picks policy/procedure types per framework
         ↓
5. Personalization Chat  → conversational AI collects CISO name, tools used, etc.
         ↓
6. Generation            → AI agents generate all policies & procedures in parallel
         ↓
7. Review & Export       → user reads docs, exports to Word (.docx)
         ↓
8. Master Policy         → optional: consolidate all frameworks into one unified policy
```

---

## Architecture Diagram

```
┌─────────────────────────────────────┐
│           FRONTEND (Next.js 16)     │
│  Browser → localhost:3004           │
│  - Wizard (6 steps)                 │
│  - History dashboard                │
│  - Admin panel                      │
│  - Zustand state management         │
│  - Axios API client (→ :8004)       │
└────────────────┬────────────────────┘
                 │ HTTP/REST (JSON)
                 ▼
┌─────────────────────────────────────┐
│           BACKEND (FastAPI)         │
│  Python 3.x → localhost:8004        │
│  - JWT auth (bcrypt + PyJWT)        │
│  - SQLite database (compliance.db)  │
│  - ThreadPoolExecutor (10 workers)  │
│  - CORS: allow_origins=["*"]        │
└──────┬─────────────┬────────────────┘
       │             │
       ▼             ▼
┌────────────┐  ┌──────────────────────┐
│  SQLite DB │  │   CrewAI Agents      │
│ (via ORM)  │  │                      │
│            │  │  org_profiler        │
│ users      │  │  policy_generator    │
│ sessions   │  │  procedure_generator │
│ policies   │  │  policy_consolidator │
│ procedures │  └───────────┬──────────┘
│ master_pol │              │
└────────────┘              ▼
                    ┌──────────────────┐
                    │   Mistral API    │
                    │  (via LiteLLM)  │
                    │  mistral-small  │
                    └──────────────────┘
                           +
                    ┌──────────────────┐
                    │   Tavily API     │
                    │ (web search for  │
                    │  org profiling)  │
                    └──────────────────┘
```

---

## Tech Stack

### Backend

| Component     | Technology       | Version              |
| ------------- | ---------------- | -------------------- |
| Web framework | FastAPI          | latest               |
| ASGI server   | Uvicorn          | latest               |
| Auth          | PyJWT + bcrypt   | ≥2.8, ≥4.0         |
| ORM           | SQLAlchemy       | ≥2.0                |
| Database      | SQLite (dev)     | —                   |
| AI agents     | CrewAI + LiteLLM | latest               |
| LLM provider  | Mistral AI       | mistral-small-latest |
| Web search    | Tavily           | latest               |
| Doc export    | python-docx      | latest               |
| JSON repair   | json-repair      | latest               |

### Frontend

| Component  | Technology      | Version |
| ---------- | --------------- | ------- |
| Framework  | Next.js         | ^16.2.9 |
| UI         | React           | ^19.2.7 |
| Styling    | Tailwind CSS    | ^4      |
| State      | Zustand         | ^4.5    |
| HTTP       | Axios           | ^1.6.0  |
| Icons      | Lucide React    | ^0.400  |
| Toasts     | react-hot-toast | ^2.4.1  |
| Date utils | date-fns        | ^3.0.0  |

---

## Repository Structure

```
d:\policy_creation\
├── backend\
│   ├── main.py                    # FastAPI app entry point (2200+ lines)
│   ├── requirements.txt
│   ├── .env                       # Active secrets (DO NOT COMMIT)
│   ├── .env.example               # Template for new devs
│   ├── compliance.db              # SQLite database file
│   ├── agents\
│   │   ├── org_profiler.py        # Framework recommendation agent
│   │   ├── policy_generator.py    # Policy doc generation agent
│   │   ├── procedure_generator.py # Procedure doc generation agent
│   │   └── policy_consolidator.py # Master policy consolidation agent
│   ├── config\
│   │   ├── llm_config.py          # Mistral key rotation, LLM factory
│   │   ├── frameworks.py          # All 10 framework definitions
│   │   ├── auth.py                # JWT helpers
│   │   └── dependencies.py        # FastAPI dependency injectors
│   ├── db\
│   │   ├── database.py            # SQLAlchemy engine + session
│   │   ├── models.py              # ORM table models
│   │   ├── crud.py                # Data access layer
│   │   └── auth_crud.py           # Auth-specific CRUD
│   ├── models\
│   │   ├── schemas.py             # Pydantic request/response schemas
│   │   └── auth_schemas.py        # Auth-specific schemas
│   └── export\
│       └── docx_builder.py        # Word document generator
│
└── frontend\
    ├── app\                       # Next.js App Router pages
    │   ├── page.tsx               # Root redirect
    │   ├── auth\page.tsx          # Login / signup
    │   ├── wizard\                # Main 6-step wizard
    │   ├── history\page.tsx       # Session history browser
    │   ├── admin\page.tsx         # Admin user management
    │   └── settings\page.tsx      # System status & settings
    ├── api\                       # Axios API client modules
    ├── store\                     # Zustand stores
    │   ├── wizardStore.ts         # Main wizard state
    │   ├── appStore.ts            # App-wide UI state
    │   └── authStore.ts           # Auth tokens & user
    ├── types\index.ts             # Shared TypeScript types
    └── hooks\                     # Custom React hooks
```
