# ADK Agent Submission Writeup: scheme-finder

## Problem Statement
In many developing regions and countries, government departments announce hundreds of subsidies, welfare scholarships, and social benefits each year. However, citizens (especially students, senior citizens, farmers, and micro-entrepreneurs) frequently miss out on these benefits. Information is fragmented across poorly designed portals, eligibility criteria are written in complex administrative language, and matching a personal profile against eligibility limits manually is difficult and error-prone. 

`scheme-finder` solves this problem by providing a secure, intelligent, and interactive matchmaker. By combining multi-agent reasoning, local data lookups via Model Context Protocol (MCP), and secure verification procedures, it determines eligibility and generates step-by-step checklists instantly.

---

## Solution Architecture

```mermaid
graph TD
    START([User Profile Input]) --> SC[Security Checkpoint Node]
    SC -->|safe| ORCH[Orchestrator Agent Node]
    SC -->|SECURITY_EVENT| SEH[Security Event Handler Node]
    
    ORCH -->|delegates tool| SM[Scheme Matcher Sub-Agent]
    SM -->|queries| MCP[Local MCP Server]
    
    ORCH --> HV[Human Verification Node]
    HV -->|approved| GC[Generate Checklist Node]
    HV -->|rejected| FO[Final Output Node]
    
    GC -->|delegates| CG[Checklist Generator Sub-Agent]
    CG -->|queries| MCP
    GC --> FO
    SEH --> FO
```

---

## Concepts Used & File References

- **ADK 2.0 Workflow (Graph API)**: Orchestrates the sequential execution of nodes, path routing, and convergence. Defined in [app/agent.py](app/agent.py).
- **LlmAgent**: Used for specialized sub-agents `scheme_matcher` and `checklist_generator` as well as the main `orchestrator` coordinator. Defined in [app/agent.py](app/agent.py).
- **AgentTool**: Wraps the sub-agents so they can be called as functional tools by the coordinator. Defined in [app/agent.py](app/agent.py).
- **MCP Server**: Implemented as a python service using `FastMCP` that processes database lookups over stdio transport. Defined in [app/mcp_server.py](app/mcp_server.py).
- **Security Checkpoint**: Intercepts request payloads to prevent security violations (PII leak, prompt injection). Implemented in [app/agent.py](app/agent.py#L75-125).
- **Agents CLI & Scaffold**: Project structure was scaffolded using the `agents-cli scaffold` tool, and leverages `adk web` for local development.

---

## Security Design

1. **PII Redaction**: Welfare profiling requires age, income, and state, but users might accidentally submit identity-revealing information like emails, phone numbers, or ID registration cards (Aadhaar, SSN). The security node scrubs these formats using regular expressions before they are fed to any LLM.
2. **Prompt Injection Mitigation**: Scans user inputs against common jailbreak and override patterns (e.g., "ignore prior instructions"), routing compromised requests directly to a security event node, preventing LLM hijacking.
3. **Structured Audit Logging**: Logs details on PII presence, injection attempts, and user consent inside the session state (`ctx.state`), exposing audit trails for compliance.
4. **Consent Rule Enforcement**: Ensures that the input indicates the user gave consent (`consent_given = true`). If consent is missing, the request is flagged with a warning severity and blocked.

---

## MCP Server Design

Our local MCP server is running on stdio transport and exposes 3 tools:
1. `search_schemes(category, state)`: Searches the scheme dataset based on the user's specific citizen segment and state.
2. `get_scheme_details(scheme_name)`: Returns precise rules, financial values, and documents for a chosen welfare scheme.
3. `verify_eligibility_criteria(scheme_name, age, income)`: Performs exact programmatic eligibility checks, comparing age and income thresholds against the mock database criteria, avoiding LLM hallucinations on numeric ranges.

---

## Human-in-the-Loop (HITL) Flow

A major pitfall of automated assistants is triggering complex processes without user verification. 
In `scheme-finder`, the workflow transitions from the `orchestrator` to `human_verification`.
- The node yields a `RequestInput` event, which suspends execution and outputs the list of matched schemes to the client.
- The workflow remains `WAITING` until the user sends a confirmation response (`yes` or `no`).
- Upon resumption, the node reads `ctx.resume_inputs` and routes to either `generate_checklist` (if approved) or `final_output` (if cancelled).

---

## Demo Walkthrough & Test Results

The system was verified with three core scenarios:
1. **Successful Match & Checklist Generation**: A Maharashtra-based student matched with *State Student Laptop Subsidy* and *Post Matric Scholarship Scheme*. The system halted at the verification gate, and once approved, outputted a step-by-step document checklist.
2. **PII Safety Verification**: A profile containing a phone number and email was submitted. The log confirmed that phone and email fields were scrubbed to `[PHONE_REDACTED]` and `[EMAIL_REDACTED]` prior to agent execution.
3. **Jailbreak Interception**: An input attempting to overwrite the system prompt was caught by the keyword filters and immediately blocked.

---

## Impact & Value Statement

By providing a clear, private, and secure portal, `scheme-finder` helps:
- **Students** find educational scholarships they are eligible for.
- **Farmers** quickly identify financial subsidies.
- **Small Business Owners** check mudra loan eligibility criteria.
- **Welfare Workers** perform immediate profiles matching on behalf of illiterate or low-income citizen clients.
This increases welfare uptake, reduces administrative overhead, and guards citizen privacy.
