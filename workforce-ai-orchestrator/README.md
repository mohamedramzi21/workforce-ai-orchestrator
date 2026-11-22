# Workforce AI Orchestrator (WAO)

Starter repository for an internal employee lifecycle platform using LangGraph and DeepSeek.

## Scope of this starter

- Onboarding and offboarding workflow skeletons
- Central LangGraph orchestrator with specialist nodes
- DeepSeek advisory model with deterministic approval and simulation controls
- GitHub, Google Workspace and Slack connector interfaces with **simulation-first** implementations
- Pydantic workflow contracts
- SQLAlchemy data models and Alembic-ready database setup
- Approval gate, policy checks, verification and audit event generation

> Safety default: `EXECUTION_MODE=simulation`. No connector performs a real change. Real execution is intentionally left behind explicit connector methods and must be enabled only after provider scopes, approval policies, tests and secret management are reviewed.

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs`.

Run a simulated offboarding workflow:

```bash
curl -X POST http://127.0.0.1:8000/workflows \
  -H "Content-Type: application/json" \
  -d '{
    "employee_id": "EMP-1024",
    "event_type": "OFFBOARDING",
    "effective_at": "2026-12-01T09:00:00Z",
    "department": "Engineering",
    "job_title": "Backend Developer",
    "approval_granted": false
  }'
```

The first response should have `status: "NEEDS_APPROVAL"` because the starter policy requires approval before provisioning/revocation actions. Re-submit with `"approval_granted": true` to see the simulation proceed.

## DeepSeek API configuration

WAO uses DeepSeek as an optional adviser through its OpenAI-compatible API. Set these values in `.env`:

```dotenv
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=your_key_here
DEEPSEEK_MODEL=deepseek-flash
ENABLE_LLM_ADVISOR=true
ALLOW_PAID_API=true
```

DeepSeek calls may incur charges. Keep `ALLOW_PAID_API=false` until you intend to make a paid call. The adviser can identify ambiguities and risks, but deterministic backend rules and human approval remain authoritative. Do not send real employee personal data until privacy and contractual requirements have been reviewed.

## Observability

Workflow and adviser calls emit compact JSON log events. Workflow records include the workflow ID, event type, final status, duration, and action counts. DeepSeek records include provider, model, duration, outcome, and token usage when the provider returns it. Prompts, model responses, API keys, and employee identifiers are not written to these events.

## Architecture

```text
HR event -> FastAPI -> LangGraph orchestrator
                         |
                         +-- discovery agent (GitHub / Google / Slack)
                         +-- access planning agent
                         +-- risk assessment agent
                         +-- policy + human approval gate
                         +-- execution agent (simulation by default)
                         +-- verification agent
                         +-- audit agent
```

## Important design rules

1. The LLM does not receive API credentials and cannot call providers directly.
2. Connectors expose narrow, typed operations.
3. `simulation` is the default execution mode.
4. Approval is checked by deterministic backend policy, not by the model.
5. All operations should be idempotent and recorded with workflow/task IDs.
6. Do not hard-delete mailboxes, repositories, shared resources or employee records as part of basic offboarding. Preserve/transfer data under company policy first.
7. Use dedicated service identities and least-privilege OAuth scopes for each integration.

## Project structure

```text
app/
  agents/          # LangGraph node implementations
  api/             # FastAPI routes
  connectors/      # provider interfaces and simulation adapters
  core/            # config, LLM factory, logging
  db/               # SQLAlchemy models and session
  workflows/        # LangGraph state, graph builder
tests/
```

## Next implementation milestones

- Add OAuth installation flows and encrypted secret storage.
- Implement provider-specific read-only discovery first.
- Add provider API contract tests against sandbox/test tenants.
- Add LangGraph persistent checkpointer and durable workflow execution.
- Add RBAC, tenant isolation, immutable audit storage and security review.
