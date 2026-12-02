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


def _expected_action(event: str, resource_type: str) -> str | None:
    if resource_type == "USER_ACCOUNT":
        return {
            "ONBOARDING": "PROVISION_ACCESS",
            "OFFBOARDING": "REVOKE_ACCESS",
        }.get(event)
    if resource_type == "SAAS_LICENSE":
        return {
            "OFFBOARDING": "RECLAIM_LICENSE",
            "LICENSE_REVIEW": "REVIEW_LICENSE",
        }.get(event)
    return None


async def plan_validation_node(state: WorkflowState) -> dict:
    """Check the deterministic plan against discovered resources and policy before approval."""
    resources = state.get("discovered_resources", [])
    actions = state.get("proposed_actions", [])
    event = state.get("event_type", "")
    connector_providers = {
        connector.provider for connector in get_simulated_connectors()
    }
    expected: set[tuple[str, str, str, str]] = set()
    errors: list[str] = []

    for resource in resources:
        if not isinstance(resource, dict):
            errors.append("A discovered resource has an invalid shape.")
            continue
        provider = resource.get("provider")
        external_id = resource.get("external_id")
        resource_type = resource.get("resource_type")
        if not all(
            isinstance(value, str) and value
            for value in (provider, external_id, resource_type)
        ):
            errors.append("A discovered resource is missing required identifiers.")
            continue
        verb = _expected_action(event, resource_type)
        if verb is None:
            errors.append("A resource type is not supported for this workflow event.")
            continue
        if resource_type == "USER_ACCOUNT" and provider not in connector_providers:
            errors.append("An account provider is not supported by the configured executor.")
            continue
        expected.add((verb, provider, external_id, resource_type))

    actual: list[tuple[str, str, str, str]] = []
    for action in actions:
        if not isinstance(action, dict):
            errors.append("A proposed action has an invalid shape.")
            continue
        verb = action.get("action")
        provider = action.get("provider")
        resource_id = action.get("resource_id")
        resource_type = action.get("resource_type")
        if not all(
            isinstance(value, str) and value
            for value in (verb, provider, resource_id, resource_type)
        ):
            errors.append("A proposed action is missing required identifiers.")
            continue
        if action.get("requires_approval") is not True:
            errors.append("Every proposed action must require human approval.")
        actual.append((verb, provider, resource_id, resource_type))

    if len(expected) != len(resources):
        errors.append("The discovered resource set contains duplicate or unsupported entries.")
    if len(actual) != len(set(actual)):
        errors.append("The plan contains duplicate actions.")
    if set(actual) != expected or len(actual) != len(expected):
        errors.append("The plan does not match the discovered resources and workflow policy.")

    if errors:
        return {
            "plan_validated": False,
            "plan_validation_errors": errors,
            "status": "PLAN_REJECTED",
            "messages": [
                "Plan validation rejected the proposed actions; approval and execution are blocked."
            ],
        }
    return {
        "plan_validated": True,
        "plan_validation_errors": [],
        "messages": ["Plan validation passed; human approval is still required."],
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
    if state.get("plan_validated") is not True:
        return {
            "status": "PLAN_REJECTED",
            "messages": ["Approval is blocked because the plan did not pass validation."],
        }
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
    if state.get("plan_validated") is not True or not state.get("approval_granted", False):
        return {
            "execution_results": [],
            "status": "EXECUTION_BLOCKED",
            "messages": ["Execution was blocked because validation or human approval is missing."],
        }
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
    verified = state.get("status") != "EXECUTION_BLOCKED" and all(
        result.get("status") == "SIMULATED" for result in results
    )
    return {
        "status": "SIMULATION_VERIFIED" if verified else "VERIFICATION_FAILED",
        "messages": [
            "Simulation results checked. Real provider state has not been verified."
        ],
    }


async def audit_node(state: WorkflowState) -> dict:
    status = state.get("status", "UNKNOWN")
    event = {
        "id": str(uuid4()),
        "workflow_id": state["workflow_id"],
        "employee_id": state["employee_id"],
        "event_type": state["event_type"],
        "status": status,
        "action": (
            "WORKFLOW_PLAN_REJECTED"
            if status == "PLAN_REJECTED"
            else "WORKFLOW_COMPLETED"
        ),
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
