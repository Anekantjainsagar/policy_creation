# 04 — Frontend Deep Dive

## Framework & Structure

**Next.js 16** with the **App Router** (`app/` directory). All pages use React Server Components by default; interactive pages use `"use client"` directive.

```
frontend/
├── app/                     # Next.js App Router
│   ├── layout.tsx           # Root layout (fonts, providers)
│   ├── page.tsx             # Root → redirects to /wizard or /auth
│   ├── landing.tsx          # Marketing landing page
│   ├── auth/page.tsx        # Login + Signup tabs
│   ├── wizard/              # Main compliance generation wizard
│   │   ├── page.tsx         # Wizard entry (phase routing)
│   │   ├── WizardShell.tsx  # Shell with progress bar + step switcher
│   │   ├── ProgressBar.tsx  # Step progress indicator
│   │   ├── chat/            # Personalization chat UI
│   │   └── steps/           # One component per wizard step
│   ├── history/page.tsx     # Past sessions browser
│   ├── admin/page.tsx       # Admin: user approval & role management
│   └── settings/page.tsx    # System status, API key info
│
├── api/                     # Axios-based API client modules
│   ├── client.ts            # Axios instance with auth interceptor
│   ├── auth.ts              # login, logout, signup, refresh
│   ├── profile.ts           # POST /profile
│   ├── policies.ts          # POST /policies/generate
│   ├── procedures.ts        # POST /procedures/generate
│   ├── history.ts           # GET /history, GET /history/{id}
│   ├── frameworks.ts        # GET /frameworks
│   ├── export.ts            # GET /export/docx/{session_id}
│   ├── masterPolicy.ts      # POST /master-policy/generate
│   ├── personalization.ts   # POST /personalization/chat
│   ├── status.ts            # GET /status
│   └── admin.ts             # Admin user management endpoints
│
├── store/                   # Zustand global state
│   ├── wizardStore.ts       # Main wizard state (persisted to localStorage)
│   ├── authStore.ts         # JWT tokens + user info (persisted)
│   └── appStore.ts          # App-wide UI state (not persisted)
│
├── types/index.ts           # All shared TypeScript types
├── hooks/
│   ├── useAuth.ts           # Auth state + login/logout helpers
│   └── useApi.ts            # Generic loading/error state hook
└── lib/utils.ts             # clsx helper, date formatters, etc.
```

---

## Wizard Flow (6 Phases)

The wizard is the core UX. State is managed by `wizardStore.ts` (Zustand, persisted to `localStorage`).

| Phase | Component | What happens |
|-------|-----------|-------------|
| `org_info` | `steps/OrgInfoStep` | User types company name, description, website, country |
| `profiling` | `steps/ProfilingStep` | Calls `POST /profile`, shows AI-detected industry & frameworks |
| `framework_select` | `steps/FrameworkSelectStep` | User picks which frameworks to comply with (multi-select) |
| `doc_types` | `steps/DocTypesStep` | Per-framework: pick which policy/procedure types to generate |
| `personalize` | `chat/` | Conversational chat collects CISO name, tools, etc. |
| `results` | `steps/ResultsStep` | Shows generated policies/procedures; export buttons |

Navigation is controlled by `wizardStore.phase`. The `WizardShell.tsx` renders the correct step component based on current phase.

---

## State Management (Zustand)

### `wizardStore.ts` — Main Wizard State

```typescript
// Key state slices:
orgName, orgDescription, orgWebsite, orgCountry   // Step 1 inputs
profile: OrgProfileResponse | null               // AI profiling result
sessionId: number | null                         // DB session ID (links all data)
selectedFrameworks: string[]                     // e.g. ["GDPR", "ISO27001"]
frameworkDocConfigs: Record<string, {            // per-framework doc selection
  policies: string[], procedures: string[]
}>
convPersonalizeAnswers: Record<string, string>   // extracted from chat
policies: GeneratedPolicy[]                      // final generated policies
procedures: GeneratedProcedure[]                 // final generated procedures
masterPolicy: MasterPolicyResponse | null        // consolidated master doc
```

**Persistence:** most state is persisted to `localStorage` under key `wizard-store` (version 3). Phase is intentionally NOT persisted — always resets to `org_info` on page load.

### `authStore.ts` — Auth State

```typescript
accessToken: string | null
refreshToken: string | null
user: UserResponse | null
isAuthenticated: boolean
```

### `appStore.ts` — UI State

Sidebar open/closed, global loading states, notifications — NOT persisted.

---

## API Client (`api/client.ts`)

```typescript
// Axios instance
const apiClient = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL,
  timeout: Number(process.env.NEXT_PUBLIC_API_TIMEOUT) || 300_000,  // 5 min
});

// Request interceptor — injects Bearer token automatically
apiClient.interceptors.request.use((config) => {
  const token = authStore.getState().accessToken;
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

// Response interceptor — handles 401 token refresh
```

All API modules (`api/policies.ts`, `api/procedures.ts`, etc.) import and use this shared instance.

---

## Key Components

### `components/Header.tsx`
Top navigation bar with user name, role badge, settings link, logout button.

### `components/Sidebar.tsx`
Left navigation: Wizard, History, Admin (admin-only), Settings.

### `components/ComplianceMatrix.tsx`
Visual matrix showing which controls map to which frameworks — used in Master Policy view.

### `components/ImplementationRoadmap.tsx`
Phased roadmap view (Phase 1, 2, 3) from Master Policy consolidation.

### `components/MasterPolicyViewer.tsx`
Renders the full consolidated master policy with tabs for each domain.

### `app/wizard/chat/`
Conversational personalization UI — chat bubble interface, sends messages to `POST /personalization/chat`, extracts structured data on each response.

---

## Frontend Environment Variables

| Variable | Example | Purpose |
|----------|---------|---------|
| `NEXT_PUBLIC_API_URL` | `http://10.4.32.170:8004` | Backend base URL |
| `NEXT_PUBLIC_API_TIMEOUT` | `300000` | Axios timeout in ms (5 min) |

> Use `http://localhost:8004` if frontend and backend are on the same machine.

---

## Building for Production

```bash
npm run build     # compiles to .next/
npm run start     # serves from compiled output
```

For production, put Nginx in front of Next.js (port 3004) and FastAPI (port 8004).

