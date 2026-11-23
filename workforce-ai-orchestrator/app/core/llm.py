
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import SecretStr

from app.core.config import settings


def get_chat_model(provider: str | None = None) -> BaseChatModel:
    """Create the official DeepSeek chat model for WAO."""

    selected = (provider or settings.llm_provider).lower()

    if selected != "deepseek":
        raise ValueError(
            f"Unsupported LLM provider: {selected}. "
            "WAO is configured for DeepSeek."
        )

    # DeepSeek API usage is chargeable.
    if not settings.allow_paid_api:
        raise RuntimeError(
            "DeepSeek API usage requires ALLOW_PAID_API=true. "
            "Check your API budget before enabling it."
        )

    if not settings.deepseek_api_key:
        raise RuntimeError(
            "DEEPSEEK_API_KEY is required when LLM_PROVIDER=deepseek"
        )

    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=settings.deepseek_model,
        api_key=SecretStr(settings.deepseek_api_key),
        base_url="https://api.deepseek.com",
        temperature=0,
    )
