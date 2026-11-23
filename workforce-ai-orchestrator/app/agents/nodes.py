import logging
from time import perf_counter
from typing import Any
from uuid import uuid4

from app.agents.state import WorkflowState
from app.connectors.simulated import get_simulated_connectors
from app.core.config import settings
from app.core.observability import log_event

logger = logging.getLogger(__name__)


async def discovery_node(state: WorkflowState) -> dict:
    resources = []
    if state.get("event_type") != "LICENSE_REVIEW":
        for connector in get_simulated_connectors():
            resources.extend(
                await connector.discover_resources(state["employee_id"], state["email"])
            )
    resources.extend(state.get("license_resources", []))
    return {
        "discovered_resources": resources,
        "messages": [
            f"Discovery found {len(resources)} resources (simulation fixtures)."
        ],
    }


async def planning_node(state: WorkflowState) -> dict:
    event = state["event_type"]
    actions = []
    for resource in state.get("discovered_resources", []):
        if resource.get("resource_type") == "SAAS_LICENSE":
            verb = "REVIEW_LICENSE" if event == "LICENSE_REVIEW" else "RECLAIM_LICENSE"
        else:
            verb = "PROVISION_ACCESS" if event == "ONBOARDING" else "REVOKE_ACCESS"
        actions.append(
            {
                "action": verb,
                "provider": resource["provider"],
                "resource_id": resource["external_id"],
                "resource_type": resource["resource_type"],
                "requires_approval": True,
            }
        )
    return {
        "proposed_actions": actions,
        "messages": [
            f"Prepared {len(actions)} proposed actions; no external changes made."
        ],
    }


async def risk_node(state: WorkflowState) -> dict:
    resources = state.get("discovered_resources", [])
    findings = []
    if any(resource.get("access_level") == "ADMIN" for resource in resources):
        findings.append("Privileged access detected.")
    if any(
        resource.get("ownership_type") in ("SHARED", "OWNED_BY_EMPLOYEE")
        for resource in resources
    ):
        findings.append("Shared or owned resources require handover review.")
    level = "HIGH" if findings else "LOW"
    return {
        "risk_findings": findings,
        "risk_level": level,
        "messages": [f"Risk assessment completed: {level}."],
    }


async def approval_node(state: WorkflowState) -> dict:
    required = settings.require_approval or any(
        action.get("requires_approval")
        for action in state.get("proposed_actions", [])
    )
    if required and not state.get("approval_granted", False):
        return {
            "status": "NEEDS_APPROVAL",
            "messages": ["Human approval required before any execution."],
        }
    return {
        "status": "APPROVED",
        "messages": ["Approval condition satisfied."],
    }


async def execution_node(state: WorkflowState) -> dict:
    results = []
    connectors = {connector.provider: connector for connector in get_simulated_connectors()}
    for action in state.get("proposed_actions", []):
        if action["action"] in {"RECLAIM_LICENSE", "REVIEW_LICENSE"}:
            results.append(
                {
                    "provider": action["provider"],
                    "action": action["action"],
                    "resource_id": action["resource_id"],
                    "mode": "simulation",
                    "status": "SIMULATED",
                }
            )
            continue
        connector = connectors[action["provider"]]
        results.append(await connector.simulate_action(action))
    return {
        "execution_results": results,
        "status": "SIMULATED",
        "messages": [
            "All proposed actions were simulated; no external systems were changed."
        ],
    }


async def verification_node(state: WorkflowState) -> dict:
    results = state.get("execution_results", [])
    verified = all(result.get("status") == "SIMULATED" for result in results)
    return {
        "status": "SIMULATION_VERIFIED" if verified else "VERIFICATION_FAILED",
        "messages": [
            "Simulation results checked. Real provider state has not been verified."
        ],
    }


async def audit_node(state: WorkflowState) -> dict:
    event = {
        "id": str(uuid4()),
        "workflow_id": state["workflow_id"],
        "employee_id": state["employee_id"],
        "event_type": state["event_type"],
        "status": state.get("status", "UNKNOWN"),
        "execution_mode": "simulation",
    }
    return {
        "audit_events": [event],
        "messages": ["Audit event prepared for transactional persistence."],
    }


async def llm_advisor_node(state: WorkflowState) -> dict:
    """Persist advisory metadata without passing employee identifiers to the model."""
    prompt_summary = (
        "Advisory context contains event type, resource counts and non-identifying "
        "resource attributes; employee identifiers and external IDs are excluded."
    )
    resource_context = [
        {
            "provider": resource.get("provider"),
            "resource_type": resource.get("resource_type"),
            "access_level": resource.get("access_level"),
            "ownership_type": resource.get("ownership_type"),
            "status": resource.get("status"),
        }
        for resource in state.get("discovered_resources", [])
    ]
    if state.get("event_type") == "LICENSE_REVIEW" or not settings.enable_llm_advisor:
        analysis: dict[str, Any] = {
            "provider": settings.llm_provider,
            "model": settings.deepseek_model,
            "prompt_summary": prompt_summary,
            "status": "SKIPPED",
        }
        return {
            "ai_analysis": analysis,
            "llm_advisory": "LLM advisor disabled; deterministic policies remain authoritative.",
        }

    from app.core.llm import get_chat_model

    prompt = (
        "You are an advisory assistant for an employee lifecycle workflow. "
        "Do not authorize actions or execute operations. Do not invent permissions. "
        "Identify ambiguities and handover risks. Return concise recommendations.\n"
        f"Event type: {state.get('event_type')}\n"
        f"Resource count: {len(resource_context)}\n"
        f"Resources without external IDs: {resource_context}\n"
        f"Rule-based risk findings: {state.get('risk_findings', [])}"
    )

    started_at = perf_counter()
    try:
        response = await get_chat_model().ainvoke(
            prompt,
            config={
                "run_name": "wao.llm_advisory",
                "tags": ["wao", "llm-advisory"],
                "metadata": {
                    "component": "llm-advisory",
                    "event_type": state.get("event_type"),
                    "provider": settings.llm_provider,
                    "model": settings.deepseek_model,
                },
            },
        )
    except Exception as exc:  # noqa: BLE001 -- advisor failures must not stop deterministic workflow processing.
        duration_ms = round((perf_counter() - started_at) * 1000, 2)
        log_event(
            logger,
            "llm.advisory.failed",
            level=logging.ERROR,
            workflow_id=state.get("workflow_id"),
            provider=settings.llm_provider,
            model=settings.deepseek_model,
            duration_ms=duration_ms,
            error_type=type(exc).__name__,
            http_status=getattr(exc, "status_code", None),
        )
        analysis = {
            "provider": settings.llm_provider,
            "model": settings.deepseek_model,
            "prompt_summary": prompt_summary,
            "duration_ms": duration_ms,
            "status": "FAILED",
            "error_message": type(exc).__name__,
        }
        return {
            "ai_analysis": analysis,
            "llm_advisory": "AI advisory unavailable; deterministic policies remain authoritative.",
            "messages": ["AI advisory failed; workflow continued using deterministic controls."],
        }

    usage = getattr(response, "usage_metadata", None) or {}
    if not usage:
        metadata = getattr(response, "response_metadata", {}) or {}
        usage = metadata.get("token_usage") or metadata.get("usage") or {}

    duration_ms = round((perf_counter() - started_at) * 1000, 2)
    log_event(
        logger,
        "llm.advisory.completed",
        workflow_id=state.get("workflow_id"),
        provider=settings.llm_provider,
        model=settings.deepseek_model,
        duration_ms=duration_ms,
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

    analysis = {
        "provider": settings.llm_provider,
        "model": settings.deepseek_model,
        "prompt_summary": prompt_summary,
        "advisory": advisory,
        "input_tokens": usage.get("input_tokens", usage.get("prompt_tokens")),
        "output_tokens": usage.get("output_tokens", usage.get("completion_tokens")),
        "total_tokens": usage.get("total_tokens"),
        "duration_ms": duration_ms,
        "status": "COMPLETED",
    }
    return {
        "ai_analysis": analysis,
        "llm_advisory": advisory,
        "messages": ["DeepSeek advisory generated; it has no execution authority."],
    }
