from langgraph.graph import END, START, StateGraph

from app.agents.nodes import (
    approval_node,
    audit_node,
    discovery_node,
    execution_node,
    llm_advisor_node,
    planning_node,
    risk_node,
    verification_node,
)
from app.agents.state import WorkflowState


def route_after_approval(state: WorkflowState) -> str:
    return "execute" if state.get("status") == "APPROVED" else "audit"

def build_workflow():
    graph = StateGraph(WorkflowState)
    graph.add_node("discovery", discovery_node)
    graph.add_node("planning", planning_node)
    graph.add_node("risk_assessment", risk_node)
    graph.add_node("llm_advisor", llm_advisor_node)
    graph.add_node("approval", approval_node)
    graph.add_node("execute", execution_node)
    graph.add_node("verify", verification_node)
    graph.add_node("audit", audit_node)

    graph.add_edge(START, "discovery")
    graph.add_edge("discovery", "planning")
    graph.add_edge("planning", "risk_assessment")
    graph.add_edge("risk_assessment", "llm_advisor")
    graph.add_edge("llm_advisor", "approval")
    graph.add_conditional_edges("approval", route_after_approval, {
        "execute": "execute",
        "audit": "audit"
    })
    graph.add_edge("execute", "verify")
    graph.add_edge("verify", "audit")
    graph.add_edge("audit", END)
    return graph.compile()

workflow_graph = build_workflow()
