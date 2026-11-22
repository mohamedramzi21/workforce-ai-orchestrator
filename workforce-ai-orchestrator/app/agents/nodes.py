import logging
from time import perf_counter
from uuid import uuid4

from app.agents.state import WorkflowState
from app.connectors.simulated import get_simulated_connectors
from app.core.config import settings
from app.core.observability import log_event

logger = logging.getLogger(__name__)

async def discovery_node(state: WorkflowState) -> dict:
    resources = []
    for connector in get_simulated_connectors():
        resources.extend(await connector.discover_resources(state["employee_id"], state["email"]))
    return {"discovered_resources": resources,
            "messages": [f"Discovery found {len(resources)} resources (simulation fixtures)."]}

async def planning_node(state: WorkflowState) -> dict:
    event = state["event_type"]
    verb = "PROVISION_ACCESS" if event == "ONBOARDING" else "REVOKE_ACCESS"
    actions = [{
        "action": verb,
        "provider": r["provider"],
        "resource_id": r["external_id"],
        "resource_type": r["resource_type"],
        "requires_approval": True
    } for r in state.get("discovered_resources", [])]
    return {"proposed_actions": actions,
            "messages": [f"Prepared {len(actions)} proposed actions; no external changes made."]}

async def risk_node(state: WorkflowState) -> dict:
    findings = []
    if any(r.get("access_level") == "ADMIN" for r in state.get("discovered_resources", [])):
        findings.append("Privileged access detected.")
    if any(r.get("ownership_type") in ("SHARED", "OWNED_BY_EMPLOYEE") for r in state.get("discovered_resources", [])):
        findings.append("Shared or owned resources require handover review.")
    level = "HIGH" if findings else "LOW"
    return {"risk_findings": findings, "risk_level": level,
            "messages": [f"Risk assessment completed: {level}."]}

async def approval_node(state: WorkflowState) -> dict:
    required = settings.require_approval or any(a.get("requires_approval") for a in state.get("proposed_actions", []))
    if required and not state.get("approval_granted", False):
        return {"status": "NEEDS_APPROVAL",
                "messages": ["Human approval required before any execution."]}
    return {"status": "APPROVED",
            "messages": ["Approval condition satisfied."]}

async def execution_node(state: WorkflowState) -> dict:
    results = []
    connectors = {c.provider: c for c in get_simulated_connectors()}
    for action in state.get("proposed_actions", []):
        connector = connectors[action["provider"]]
        # This starter intentionally always simulates. Real execution needs a separate security review.
        results.append(await connector.simulate_action(action))
    return {"execution_results": results,
            "status": "SIMULATED",
            "messages": ["All proposed actions were simulated; no external systems were changed."]}

async def verification_node(state: WorkflowState) -> dict:
    results = state.get("execution_results", [])
    verified = all(r.get("status") == "SIMULATED" for r in results)
    return {"status": "SIMULATION_VERIFIED" if verified else "VERIFICATION_FAILED",
            "messages": ["Simulation results checked. Real provider state has not been verified."]}

async def audit_node(state: WorkflowState) -> dict:
    event = {
        "id": str(uuid4()),
        "workflow_id": state["workflow_id"],
        "employee_id": state["employee_id"],
        "event_type": state["event_type"],
        "status": state.get("status", "UNKNOWN"),
        "execution_mode": "simulation"
    }
    return {"audit_events": [event], "messages": ["Audit event prepared. Persist it through the audit repository in production."]}



async def llm_advisor_node(state: WorkflowState) -> dict:
    """DeepSeek advisory. It cannot authorize or execute actions."""

    if not settings.enable_llm_advisor:
        return {
            "llm_advisory": (
                "LLM advisor disabled; deterministic policies remain authoritative."
            )
        }

    from app.core.llm import get_chat_model

    model = get_chat_model()

    prompt = (
        "You are an advisory assistant for an employee lifecycle workflow. "
        "Do not authorize actions or execute operations. "
        "Do not invent permissions. "
        "Identify ambiguities and handover risks from this structured context. "
        "Return concise recommendations.\n"
        f"Event: {state.get('event_type')}\n"
        f"Employee: {state.get('employee_id')}\n"
        f"Resources: {state.get('discovered_resources', [])}\n"
        f"Rule-based risk findings: {state.get('risk_findings', [])}"
    )

    started_at = perf_counter()
    try:
        response = await model.ainvoke(prompt)
    except Exception as exc:
        log_event(
            logger,
            "llm.advisory.failed",
            level=logging.ERROR,
            workflow_id=state.get("workflow_id"),
            provider=settings.llm_provider,
            model=settings.deepseek_model,
            duration_ms=round((perf_counter() - started_at) * 1000, 2),
            error_type=type(exc).__name__,
            http_status=getattr(exc, "status_code", None),
        )
        raise

    usage = getattr(response, "usage_metadata", None) or {}
    if not usage:
        response_metadata = getattr(response, "response_metadata", {}) or {}
        usage = response_metadata.get("token_usage") or response_metadata.get("usage") or {}

    log_event(
        logger,
        "llm.advisory.completed",
        workflow_id=state.get("workflow_id"),
        provider=settings.llm_provider,
        model=settings.deepseek_model,
        duration_ms=round((perf_counter() - started_at) * 1000, 2),
        input_tokens=usage.get("input_tokens", usage.get("prompt_tokens")),
        output_tokens=usage.get("output_tokens", usage.get("completion_tokens")),
        total_tokens=usage.get("total_tokens"),
    )

    content = response.content

    if isinstance(content, str):
        advisory = content

    elif isinstance(content, list):
        advisory = "\n".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )

    else:
        advisory = str(content)

    return {
        "llm_advisory": advisory,
        "messages": [
            "DeepSeek advisory generated; it has no execution authority."
        ]
    }
