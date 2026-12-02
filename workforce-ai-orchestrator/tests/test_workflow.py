from datetime import UTC, datetime

import pytest

from app.workflows.graph import workflow_graph


@pytest.mark.asyncio
async def test_workflow_stops_for_approval():
    state = {
        "workflow_id": "wf-test",
        "employee_id": "EMP-1",
        "email": "test@example.com",
        "full_name": "Test User",
        "event_type": "OFFBOARDING",
        "effective_at": datetime.now(UTC).isoformat(),
        "department": "Engineering",
        "job_title": "Developer",
        "approval_granted": False,
        "messages": []
    }
    result = await workflow_graph.ainvoke(state)
    assert result["status"] == "NEEDS_APPROVAL"
    assert result.get("execution_results", []) == []

@pytest.mark.asyncio
async def test_workflow_simulates_after_approval():
    state = {
        "workflow_id": "wf-test-approved",
        "employee_id": "EMP-2",
        "email": "approved@example.com",
        "full_name": "Approved User",
        "event_type": "ONBOARDING",
        "effective_at": datetime.now(UTC).isoformat(),
        "department": "Engineering",
        "job_title": "Developer",
        "approval_granted": True,
        "messages": []
    }
    result = await workflow_graph.ainvoke(state)
    assert result["status"] == "SIMULATION_VERIFIED"
    assert len(result["execution_results"]) == 3


@pytest.mark.asyncio
async def test_invalid_plan_blocks_approval_and_execution():
    from app.agents.nodes import approval_node, execution_node, plan_validation_node

    state = {
        "event_type": "ONBOARDING",
        "discovered_resources": [{
            "provider": "github",
            "external_id": "github:test-user",
            "resource_type": "USER_ACCOUNT",
        }],
        "proposed_actions": [{
            "action": "REVOKE_ACCESS",
            "provider": "github",
            "resource_id": "github:test-user",
            "resource_type": "USER_ACCOUNT",
            "requires_approval": True,
        }],
        "approval_granted": True,
    }

    validation = await plan_validation_node(state)
    approval = await approval_node({**state, **validation})
    execution = await execution_node({**state, **validation})

    assert validation["plan_validated"] is False
    assert approval["status"] == "PLAN_REJECTED"
    assert execution["status"] == "EXECUTION_BLOCKED"
    assert execution["execution_results"] == []


@pytest.mark.asyncio
async def test_advisor_prompt_excludes_direct_identifiers(monkeypatch):
    from app.agents import nodes
    from app.core import llm
    from app.core.config import settings

    captured = []
    class FakeResponse:
        def __init__(self):
            self.content = "Review the access context."
            self.usage_metadata = {"input_tokens": 12, "output_tokens": 5, "total_tokens": 17}

    class FakeModel:
        async def ainvoke(self, prompt, config=None):
            captured.append(prompt)
            return FakeResponse()

    monkeypatch.setattr(settings, 'enable_llm_advisor', True)
    monkeypatch.setattr(llm, 'get_chat_model', lambda: FakeModel())
    result = await nodes.llm_advisor_node({
        'workflow_id': 'wf-safe-test',
        'employee_id': 'EMP-PRIVATE-007',
        'email': 'private.person@example.invalid',
        'full_name': 'Private Person',
        'event_type': 'ONBOARDING',
        'risk_findings': ['Privileged access detected.'],
        'discovered_resources': [{
            'provider': 'github',
            'external_id': 'github:private.person',
            'resource_type': 'USER_ACCOUNT',
            'access_level': 'ADMIN',
            'ownership_type': 'PERSONAL',
            'status': 'ACTIVE',
        }],
    })
    prompt = captured[0]
    assert 'ONBOARDING' in prompt
    assert 'github' in prompt
    assert 'EMP-PRIVATE-007' not in prompt
    assert 'private.person@example.invalid' not in prompt
    assert 'Private Person' not in prompt
    assert 'github:private.person' not in prompt
    assert result['ai_analysis']['status'] == 'COMPLETED'
    assert result['ai_analysis']['total_tokens'] == 17
