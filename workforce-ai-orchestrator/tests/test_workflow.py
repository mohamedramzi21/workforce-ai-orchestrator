from datetime import datetime, timezone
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
        "effective_at": datetime.now(timezone.utc).isoformat(),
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
        "effective_at": datetime.now(timezone.utc).isoformat(),
        "department": "Engineering",
        "job_title": "Developer",
        "approval_granted": True,
        "messages": []
    }
    result = await workflow_graph.ainvoke(state)
    assert result["status"] == "SIMULATION_VERIFIED"
    assert len(result["execution_results"]) == 3
