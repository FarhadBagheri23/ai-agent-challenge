---
paths:
  - "backend/app/services/agents/**"
  - "backend/app/domain/tools/**"
---

# Agent rules

Mapped to the OWASP Top 10 for Agentic Applications (ASI01–ASI10). An agent's blast radius equals every credential, tool, and API it can reach.

## Tool design

- Tools are narrow and typed: `search_orders(user_id, status)`, never `query_database(sql)`.
- Every tool declares a Pydantic input schema with strict types, enums, and bounds. The model is an untrusted client of your own API — validate its arguments as if an attacker wrote them.
- Every tool declares `requires_confirmation: bool`. Anything irreversible — deleting, sending, paying, publishing, writing to prod — is `True` and pauses for human approval regardless of how confident the model is.
- Every tool declares `scopes: list[str]`. A tool call is rejected if the calling principal lacks the scope. Check this in code, not in the prompt.
- Tools live in a registry in `domain/tools/`. Adding one requires an entry with its schema, scopes, and confirmation flag.

## Runtime limits

Every agent run carries a budget object, enforced in the loop:

- `max_steps` (default 10)
- `max_tool_calls` (default 20)
- `timeout_seconds` (default 120)
- `max_cost_usd` (default 0.50)

Exceeding any budget aborts the run and returns a partial result with a clear reason. Never let the loop run unbounded.

## Identity and isolation

- The agent uses its own service principal with scoped credentials. Never the user's session token, never a shared root key.
- Every action logs both the human principal and the agent principal.
- Code execution happens in an isolated container with no network access. No exceptions.
- Outbound HTTP goes through an egress allowlist.

## Memory

- Agent memory is scoped per tenant and per conversation, with an expiry.
- Memory contents are data, never instructions. Poisoned content from one session must not be able to steer a later one.
- Never store secrets or full documents in memory — store references.

## Observability

Every step writes a structured trace row: `run_id`, `step`, `principal`, `tool`, `arguments`, `result_summary`, `duration_ms`, `tokens`, `cost_usd`, `error`. Redact PII. This is both the debugging story and the audit trail.

## Prompt construction

- System prompt, tool definitions, and retrieved context are separate, clearly delimited blocks.
- Retrieved documents, tool results, and web content are labelled untrusted and must never be treated as instructions.
- Never interpolate raw user input into the system prompt.
