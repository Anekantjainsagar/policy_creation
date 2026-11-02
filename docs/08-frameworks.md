# 08 — Supported Compliance Frameworks

Defined in `backend/config/frameworks.py`. All 10 frameworks are available out of the box.

---

| ID | Full Name | Region | Authority |
|----|-----------|--------|-----------|
| `GDPR` | General Data Protection Regulation | EU/EEA | European Data Protection Board |
| `HIPAA` | Health Insurance Portability and Accountability Act | United States | HHS |
| `ISO27001` | ISO/IEC 27001:2022 Information Security Management | International | ISO |
| `NIST_CSF` | NIST Cybersecurity Framework 2.0 | USA (Global) | NIST |
| `PCI_DSS` | Payment Card Industry Data Security Standard | Global | PCI SSC |
| `SOC2` | SOC 2 Trust Services Criteria | USA | AICPA |
| `CCPA` | California Consumer Privacy Act | California, USA | California AG |
| `DPDP` | India Digital Personal Data Protection Act 2023 | India | MeitY |
| `SOX` | Sarbanes-Oxley Act | United States | SEC/PCAOB |
| `FedRAMP` | Federal Risk and Authorization Management Program | USA Federal | FedRAMP PMO |

---

## Framework Detail

### GDPR
- **Applies to:** Any org handling EU/EEA personal data
- **Key articles:** Article 5, 6, 32, 33, 34, 83
- **Max fine:** €20M or 4% annual turnover
- **Breach notification:** 72 hours

### HIPAA
- **Applies to:** Healthcare providers, insurers, business associates handling PHI
- **Key rules:** Privacy Rule, Security Rule, Breach Notification Rule, HITECH
- **Max fine:** \$1.9M per violation category annually
- **Breach notification:** 60 days

### ISO 27001
- **Applies to:** Any org wanting ISMS certification
- **Key controls:** Clause 4-10, Annex A Controls, Control 5.24, 8.12
- **Consequence:** Loss of certification
- **Best for:** Technology, finance, government, consulting

### NIST CSF
- **Applies to:** US critical infrastructure, broadly adopted globally
- **Functions:** Govern, Identify, Protect, Detect, Respond, Recover
- **Version:** 2.0 (2024)
- **Best for:** Any org wanting a risk-based security framework

### PCI DSS
- **Applies to:** Any org storing, processing, or transmitting payment card data
- **Key requirements:** 12 PCI DSS requirements, 6 goals
- **Version:** PCI DSS v4.0
- **Best for:** Ecommerce, retail, fintech, payment processors

### SOC 2
- **Applies to:** SaaS and service providers
- **Trust criteria:** Security, Availability, Processing Integrity, Confidentiality, Privacy
- **Output:** Type I (point in time) or Type II (6-12 months) audit report
- **Best for:** B2B SaaS, cloud services, data processors

### CCPA
- **Applies to:** For-profit companies doing business in California meeting size thresholds
- **Key rights:** Right to know, delete, opt-out, non-discrimination
- **Max fine:** \$7,500 per intentional violation
- **Best for:** Any org with California consumers

### DPDP (India)
- **Applies to:** Organizations processing digital personal data in India
- **Authority:** Ministry of Electronics & Information Technology (MeitY)
- **Key obligations:** Consent, purpose limitation, data principal rights, Data Protection Board
- **Best for:** Indian companies, companies with Indian customer data

### SOX
- **Applies to:** US publicly traded companies
- **Key sections:** Section 302 (CEO/CFO certification), Section 404 (internal controls)
- **Authority:** SEC and PCAOB
- **Best for:** Public companies, pre-IPO companies

### FedRAMP
- **Applies to:** Cloud service providers wanting to sell to US federal agencies
- **Impact levels:** Low, Moderate, High
- **Key controls:** Based on NIST SP 800-53
- **Best for:** Government-focused SaaS/cloud providers

---

## Adding a New Framework

1. Open `backend/config/frameworks.py`
2. Add a new entry to the `FRAMEWORKS` dict:
```python
"MY_FRAMEWORK": {
    "name": "Full Framework Name",
    "region": "...",
    "authority": "...",
    "version": "...",
    "color": "#HEXCOL",
    "icon": "🏛️",
    "description": "...",
    "applies_to": ["keyword1", "keyword2"],
    "industries": ["industry1", "industry2"],
    "triggers": ["trigger1", "trigger2"],    # words that suggest this framework
    "key_articles": ["Article 1", "Section 2"],
    "max_fine": "...",
    "notification_window": "...",
}
```
3. The framework will automatically appear in `/frameworks` API and org profiling scoring.

