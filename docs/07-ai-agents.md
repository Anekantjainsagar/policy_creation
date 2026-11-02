# 07 — AI Agents

## How Agents Work

All AI agents use [CrewAI](https://crewai.com/) — a framework that wraps LLM calls in a structured **Agent → Task → Crew** pattern.

```python
# Pattern used by every agent
agent = Agent(
    role="...",        # agent persona
    goal="...",        # what it's trying to achieve
    backstory="...",   # context that shapes its responses
    tools=[...],       # optional tools (e.g., Tavily search)
    llm=get_fresh_llm(temperature=0.2, rotate=True),
    verbose=False,
    allow_delegation=False,
)
task = Task(
    description="...",        # full prompt with org context, JSON schema
    expected_output="...",    # what format we expect back
    agent=agent,
)
crew = Crew(agents=[agent], tasks=[task], process=Process.sequential, verbose=False, tracing=False)
result = crew.kickoff()       # blocking call — must run in ThreadPoolExecutor
```

---

## LLM Configuration

**Provider:** Mistral AI via LiteLLM (model string: `mistral/mistral-small-latest`)  
**Max tokens:** 16384 (high to prevent truncated responses)  
**Temperature:** 0.2 (low — consistent, structured output)

### Key Rotation

When multiple `MISTRAL_API_KEY_N` env vars are set, `get_fresh_llm(rotate=True)` cycles through them round-robin across parallel calls. This increases throughput and avoids rate-limit errors.

### Staggered Start (Concurrency Fix)

When 3 policies generate in parallel from a single API key, all 3 threads hit the Mistral API within milliseconds → rate limit → short error responses.

**Fix:** each parallel worker sleeps `stagger_index * 3.0s` before starting:
```python
# index 0 → starts immediately
# index 1 → starts after ~3s
# index 2 → starts after ~6s
```
This staggers API calls so only 1 request is in-flight per time window.

---

## Agent 1: Organization Profiler

**File:** `backend/agents/org_profiler.py`

**Purpose:** Analyzes an organization and recommends which compliance frameworks apply.

**Tools:** 
- `TavilySearchTool` — searches the web for org context
- `TavilyExtractorTool` — extracts content from the org's website

**Input:**
```
org_description: "A US-based fintech company handling payments..."
website: "https://acme.com"
country: "United States"
```

**Output (JSON):**
```json
{
  "org_name": "Acme Corp",
  "org_type": "Financial Technology Company",
  "industries_detected": ["fintech", "payments"],
  "regions_detected": ["United States"],
  "analysis_summary": "...",
  "recommended_frameworks": [
    { "id": "PCI_DSS", "relevance_score": 0.98, "is_mandatory": true, "reasoning": "...", "priority": 1 }
  ]
}
```

**Retries:** 3 attempts, 2-5s backoff.

---

## Agent 2: Policy Generator

**File:** `backend/agents/policy_generator.py`

**Purpose:** Generates complete, legally-structured compliance policy documents.

**No external tools** — pure LLM reasoning (Tavily not needed; org context is in the prompt).

**Parallel generation:**
```python
# All 3 policy types run concurrently
with ThreadPoolExecutor(max_workers=4) as pool:
    futures = {
        pool.submit(_generate_single_policy, pt, ..., stagger_index=idx): pt
        for idx, pt in enumerate(valid_types)
    }
```

**Prompt structure:**
- Organization name, description, framework metadata
- Specific instructions: 9 sections, 10+ requirements, 8+ definitions, no placeholders
- JSON schema with 3 example sections + `...continue sections 4-9...` instruction

**Output validation:**
1. Raw output must be > 500 chars (else likely rate-limited)
2. Must parse to valid JSON
3. Total section content must be > 1500 chars (else placeholder content)

**On failure:** falls back to `_create_placeholder_policy()` — a substantive 9-section template (not a stub).

### Policy Sections Generated

1. Purpose and Scope
2. Policy Statement
3. Definitions (8+ terms)
4. Policy Requirements (10+ numbered)
5. Roles and Responsibilities (5+ roles)
6. Compliance Monitoring and Enforcement
7. Exception Management
8. Policy Review and Maintenance
9. Related Documents and References

---

## Agent 3: Procedure Generator

**File:** `backend/agents/procedure_generator.py`

**Purpose:** Generates step-by-step operational procedures.

**Same parallel + stagger pattern as policy generator.**

**Output validation:**
1. Raw output > 500 chars
2. Valid JSON
3. Must have ≥ 5 steps AND total step content > 800 chars

**On failure:** falls back to `_create_fallback_procedure()` — a 10-step template.

### Procedure Fields Per Step

```json
{
  "step_number": 1,
  "title": "Detection and Initial Triage",
  "description": "3-4 sentence detailed description...",
  "responsible_role": "Security Analyst",
  "timeline": "Within 15 minutes of alert",
  "tools_required": ["SIEM", "Jira"],
  "documentation": "Initial incident ticket with timestamp and source"
}
```

---

## Agent 4: Policy Consolidator

**File:** `backend/agents/policy_consolidator.py`

**Purpose:** Takes all generated policies (across multiple frameworks) and creates one unified "Master Policy" that satisfies all selected frameworks simultaneously.

**Output includes:**
- `executive_summary` — narrative overview
- `domains` — logical domains (e.g., Data Protection, Access Control) with cross-framework requirements
- `compliance_matrix` — mapping of controls to frameworks (shown as a table in UI)
- `implementation_roadmap` — phased rollout (Phase 1: immediate, Phase 2: 90 days, Phase 3: 6 months)

---

## Rate Limit Handling

The system detects rate-limit errors in short LLM responses by checking for keywords:
```python
["rate limit", "rate_limit", "429", "quota", "too many requests", "capacity", "overloaded", "try again"]
```

On rate-limit detection:
- Logs the first 300 chars of the response for diagnosis
- Backs off 10-25 seconds (longer than the standard 1-3s backoff)
- Retries up to 3 times total

---

## JSON Parsing & Repair

LLMs sometimes produce nearly-valid JSON with small errors. The `_sanitize_json()` function:
1. Strips markdown fences (` ```json `)
2. Removes preamble text before first `{`
3. Trims everything after last `}`
4. Escapes unescaped newlines/tabs inside string values
5. Removes trailing commas before `}` or `]`

If standard `json.loads()` fails, it falls back to `json_repair.repair_json()`.

---

## Adding a New Agent

1. Create `backend/agents/my_agent.py`
2. Follow the `Agent → Task → Crew → crew.kickoff()` pattern
3. Call `get_fresh_llm()` for the LLM instance
4. Add a route in `main.py` that calls your agent via `run_in_executor(executor, ...)`
5. Add Pydantic schemas in `models/schemas.py`

