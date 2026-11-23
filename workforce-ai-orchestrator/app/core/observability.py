from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from typing import Any


def configure_logging() -> None:
    """Configure application logs as one-line JSON records."""
    app_logger = logging.getLogger("app")
    app_logger.setLevel(logging.INFO)
    app_logger.propagate = False

    if any(getattr(handler, "_wao_json_handler", False) for handler in app_logger.handlers):
        return

    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.__dict__["_wao_json_handler"] = True
    app_logger.addHandler(handler)


def log_event(
    logger: logging.Logger,
    event: str,
    *,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Write a compact JSON event without logging prompts or employee data."""
    payload = {
        "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "event": event,
        **fields,
    }
    logger.log(
        level,
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str),
    )


def configure_langsmith_tracing(settings: Any) -> bool:
    """Enable LangSmith only when configured, while hiding trace payloads by default."""
    logger = logging.getLogger("app.observability")
    api_key = (settings.langsmith_api_key or "").strip()

    if not settings.langsmith_tracing:
        os.environ["LANGSMITH_TRACING"] = "false"
        log_event(logger, "langsmith.tracing.disabled", reason="disabled_by_configuration")
        return False

    if not api_key:
        os.environ["LANGSMITH_TRACING"] = "false"
        log_event(
            logger,
            "langsmith.tracing.disabled",
            level=logging.WARNING,
            reason="missing_api_key",
        )
        return False

    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = api_key
    os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
    os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    # Chat traces can contain employment records. Keep payload masking mandatory.
    os.environ["LANGSMITH_HIDE_INPUTS"] = "true"
    os.environ["LANGSMITH_HIDE_OUTPUTS"] = "true"
    if settings.langsmith_workspace_id:
        os.environ["LANGSMITH_WORKSPACE_ID"] = settings.langsmith_workspace_id

    log_event(
        logger,
        "langsmith.tracing.enabled",
        project=settings.langsmith_project,
        hide_inputs=True,
        hide_outputs=True,
    )
    return True
