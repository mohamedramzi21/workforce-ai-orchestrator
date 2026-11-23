from typing import Any, TypedDict

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.core.config import settings
from app.saas.rules import deterministic_classification


class ShadowClassification(BaseModel):
    category: str = Field(min_length=2, max_length=64)
    tool_nature: str = Field(min_length=2, max_length=128)
    risk_summary: str = Field(min_length=2, max_length=1000)


class ShadowAgentState(TypedDict, total=False):
    observation: dict[str, Any]
    classification: dict[str, str]
    classification_source: str


_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            (
                "Classify the unknown SaaS app from technical metadata only. "
                "Do not infer employee names or identifiers. Never approve or execute actions. "
                "Return only the requested structured output."
            ),
        ),
        (
            "human",
            (
                "Application: {application_name}\nSource: {source}\nScopes: {scopes}\n"
                "AI tool: {is_ai_tool}\nUser count: {user_count}\n"
                "Previous validation error: {retry_hint}\n{format_instructions}"
            ),
        ),
    ]
)


async def classify_shadow_application(state: ShadowAgentState) -> dict[str, Any]:
    observation = state["observation"]
    fallback = deterministic_classification(observation)
    if not settings.enable_shadow_it_agent:
        return {"classification": fallback, "classification_source": "rules"}

    from app.core.llm import get_chat_model

    parser = PydanticOutputParser(pydantic_object=ShadowClassification)
    retry_hint = ""
    for _ in range(2):
        try:
            result = await (_PROMPT | get_chat_model() | parser).ainvoke(
                {
                    "application_name": observation.get("application_name", "unknown"),
                    "source": observation.get("source", "unknown"),
                    "scopes": observation.get("data_scopes", []),
                    "is_ai_tool": observation.get("is_ai_tool", False),
                    "user_count": len(observation.get("affected_users", [])),
                    "retry_hint": retry_hint,
                    "format_instructions": parser.get_format_instructions(),
                },
                config={
                    "run_name": "wao.shadow_it.classification",
                    "tags": ["wao", "shadow-it", "advisory"],
                    "metadata": {"component": "shadow-it-classifier", "mode": "simulation"},
                },
            )
            return {
                "classification": result.model_dump(),
                "classification_source": "llm",
            }
        except Exception as exc:  # noqa: BLE001 -- invalid model output must use deterministic fallback.
            retry_hint = f"Format invalide ({type(exc).__name__}); respecte strictement le schéma."
    return {"classification": fallback, "classification_source": "rules_fallback"}


def build_shadow_it_graph():
    graph = StateGraph(ShadowAgentState)
    graph.add_node("classify", classify_shadow_application)
    graph.add_edge(START, "classify")
    graph.add_edge("classify", END)
    return graph.compile()


shadow_it_graph = build_shadow_it_graph()
