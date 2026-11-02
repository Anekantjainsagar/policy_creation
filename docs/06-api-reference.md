# 06 — API Reference

Base URL: `http://<server-ip>:8001`

All endpoints (except health/status) require `Authorization: Bearer <access_token>` header.

Interactive docs (Swagger UI): `http://localhost:8001/docs`

---

## Health & Status

### `GET /`
No auth required.
```json
{ "message": "Compliance Intelligence Platform API", "status": "running", "version": "2.0.0" }
```

### `GET /health`
No auth required.
```json
{ "status": "healthy", "shutting_down": false }
```

### `GET /status`
No auth required. Returns LLM config, framework list.
```json
{
  "status": "operational",
  "mistral_keys": 1,
  "mistral_models": ["mistral/mistral-small-latest"],
  "mistral_total_slots": 1,
  "tavily_available": true,
  "supported_frameworks": ["GDPR", "HIPAA", "ISO27001", ...],
  "version": "2.0.0"
}
```

### `POST /shutdown`
Admin only. Sets `_is_shutting_down = True`; new requests get 503.

---

## Authentication

### `POST /auth/signup`
Register a new account (starts unapproved).
```json
// Request
{ "email": "user@acme.com", "username": "john", "password": "Secure123!", "full_name": "John Doe" }

// Response 201
{ "id": 5, "email": "user@acme.com", "status": "pending_approval", "message": "..." }
```

### `POST /auth/login`
```json
// Request
{ "email": "demo@example.com", "password": "Demo1234!" }

// Response 200
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 1800,
  "user": { "id": 1, "email": "...", "username": "demo", "role": "compliance_officer" }
}
```

### `POST /auth/refresh`
```json
// Request
{ "refresh_token": "eyJ..." }
// Response: same shape as login
```

### `POST /auth/logout`
Revokes all active sessions for current user.
```json
// Response
{ "message": "Logged out successfully", "status": "success" }
```

### `GET /auth/me`
Returns current user's profile.

### `POST /auth/change-password`
```json
{ "old_password": "...", "new_password": "...", "confirm_password": "..." }
```

---

## Admin — User Management

All require Admin role.

### `GET /admin/users/pending`
Lists accounts awaiting approval.

### `GET /admin/users`
Lists all users.

### `POST /admin/users/{user_id}/approve`
Approves a pending account.

### `DELETE /admin/users/{user_id}/reject`
Rejects and deletes a pending account.

### `PATCH /admin/users/{user_id}/role`
```json
{ "role": "security_lead" }
// Valid roles: admin, compliance_officer, security_lead, executive, auditor
```

---

## Frameworks

### `GET /frameworks`
No auth. Returns all 10 frameworks with metadata.

### `GET /frameworks/{framework_id}`
Single framework detail. `framework_id` examples: `GDPR`, `HIPAA`, `ISO27001`.

### `GET /policy-types`
Returns available policy type keys and titles.

### `GET /procedure-types`
Returns available procedure type keys and titles.

---

## Organization Profiling

### `POST /profile`
Requires write access. Long-running (~20-60s, uses Tavily + Mistral).

```json
// Request
{
  "name": "Acme Corp",
  "description": "A US-based fintech company handling payment processing for SMBs",
  "website": "https://acme.com",
  "country": "United States"
}

// Response
{
  "org_description": "US-based fintech company...",
  "org_type": "Financial Technology Company",
  "industries_detected": ["fintech", "payments", "saas"],
  "regions_detected": ["United States"],
  "analysis_summary": "Acme Corp operates in the US fintech space...",
  "recommended_frameworks": [
    {
      "id": "PCI_DSS",
      "name": "Payment Card Industry Data Security Standard",
      "relevance_score": 0.98,
      "is_mandatory": true,
      "reasoning": "Handles payment card data...",
      "priority": 1
    },
    ...
  ],
  "session_id": 67
}
```

---

## Policy Generation

### `POST /policies/generate`
Requires write access. Long-running (~60-120s per framework, parallel across policy types).

```json
// Request
{
  "framework": "GDPR",
  "org_name": "Acme Corp",
  "org_description": "US-based fintech company...",
  "policy_types": ["data_protection", "incident_response", "access_control"],
  "session_id": 67,
  "org_context": {
    "ciso_name": "Jane Smith",
    "dpo_name": "Bob Lee",
    "security_tools": ["Splunk", "Okta", "CrowdStrike"]
  }
}

// Response
{
  "org_name": "Acme Corp",
  "framework": "GDPR",
  "timestamp": "2026-11-02T12:00:00",
  "summary": "Generated 3 GDPR policies for Acme Corp...",
  "policies": [
    {
      "policy_id": "POL-GDPR-DAT-001",
      "framework": "GDPR",
      "policy_type": "data_protection",
      "title": "Data Protection & Privacy Policy",
      "version": "1.0",
      "effective_date": "2026-11-02",
      "review_date": "2027-11-02",
      "applicable_to": "All employees, contractors...",
      "owner": "Chief Information Security Officer",
      "classification": "Internal — Confidential",
      "sections": [
        { "title": "1. Purpose and Scope", "content": "...", "references": ["Article 5", "Article 6"] },
        ...9 sections total
      ]
    }
  ]
}
```

**Available `policy_types`:**
- `data_protection` — Data Protection & Privacy Policy
- `incident_response` — Information Security Incident Response Policy
- `access_control` — Access Control & Identity Management Policy
- `data_retention` — Data Retention & Disposal Policy
- `third_party_risk` — Third-Party & Vendor Risk Management Policy
- `acceptable_use` — Acceptable Use Policy
- `business_continuity` — Business Continuity & Disaster Recovery Policy
- `encryption` — Encryption & Key Management Policy

---

## Procedure Generation

### `POST /procedures/generate`
Requires write access. Long-running (similar to policies).

```json
// Request
{
  "framework": "ISO27001",
  "org_name": "Acme Corp",
  "org_description": "...",
  "procedure_types": ["incident_response", "data_breach", "access_review"],
  "session_id": 67,
  "org_context": { ... }
}

// Response
{
  "procedures": [
    {
      "procedure_id": "PROC-ISO270-INC-001",
      "framework": "ISO27001",
      "procedure_type": "incident_response",
      "title": "Security Incident Response Procedure",
      "purpose": "...",
      "scope": "...",
      "frequency": "As required",
      "owner": "CISO",
      "escalation_path": "...",
      "steps": [
        {
          "step_number": 1,
          "title": "Detection and Initial Triage",
          "description": "...",
          "responsible_role": "Security Analyst",
          "timeline": "Within 15 minutes",
          "tools_required": ["SIEM", "Jira"],
          "documentation": "Incident ticket"
        },
        ...10 steps total
      ]
    }
  ]
}
```

**Available `procedure_types`:**
- `incident_response` — Security Incident Response Procedure
- `data_breach` — Data Breach Notification Procedure
- `access_review` — Periodic Access Review Procedure
- `change_management` — IT Change Management Procedure
- `backup_recovery` — Backup and Recovery Procedure
- `vulnerability_management` — Vulnerability Management Procedure

---

## History

### `GET /history?limit=50`
Requires read access. Returns list of all sessions with org info + policy/procedure counts.

### `GET /history/{session_id}`
Full session detail including all policies and procedures.

### `PATCH /history/{session_id}/frameworks`
Update which frameworks are selected for a session.
```json
{ "selected_frameworks": ["GDPR", "ISO27001", "SOC2"] }
```

### `POST /history/{session_id}/regenerate`
Re-run generation for an existing session without re-entering org info.
```json
{
  "framework": "NIST_CSF",
  "policy_types": ["data_protection"],
  "procedure_types": ["incident_response"],
  "org_context": {}
}
```

---

## Personalization Chat

### `POST /personalization/chat`
Requires read access. Conversational endpoint for collecting org context.

```json
// Request
{
  "message": "Our CISO is Jane Smith",
  "session_id": 67,
  "history": [
    { "role": "assistant", "content": "Who is your CISO?" },
    { "role": "user", "content": "Our CISO is Jane Smith" }
  ]
}

// Response
{
  "response": "Thanks! And who is your Data Protection Officer?",
  "extracted_info": { "ciso_name": "Jane Smith" }
}
```

---

## Master Policy

### `POST /master-policy/generate`
Requires write access. Consolidates all policies across frameworks into one document.

```json
// Request
{ "session_id": 67 }

// Response: MasterPolicyResponse with domains, compliance_matrix, implementation_roadmap
```

### `GET /master-policy/{session_id}`
Retrieve saved master policy for a session.

---

## Export

### `GET /export/docx/{session_id}?policy_ids=1,2,3&procedure_ids=4,5`
Requires read access. Downloads a `.docx` file containing selected policies and procedures.

Response: `application/vnd.openxmlformats-officedocument.wordprocessingml.document`

