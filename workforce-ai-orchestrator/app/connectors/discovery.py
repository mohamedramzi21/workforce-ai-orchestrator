from abc import ABC, abstractmethod
from typing import Any


class DiscoveryConnector(ABC):
    """Read-only discovery contract. Implementations return observations, never mutate providers."""

    @abstractmethod
    async def scan_sources(self) -> list[dict[str, Any]]:
        raise NotImplementedError


class SimulatedDiscoveryConnector(DiscoveryConnector):
    """Deterministic local fixtures for OAuth, expense CSV, and observed domains."""

    async def scan_sources(self) -> list[dict[str, Any]]:
        return [
            {
                "application_name": "GitHub",
                "provider_key": "github",
                "source": "oauth_grants",
                "affected_users": ["EMP-SIM-001", "EMP-SIM-002"],
                "data_scopes": ["identity.read", "repositories.read"],
                "is_ai_tool": False,
                "category": "DEVELOPMENT",
            },
            {
                "application_name": "Slack",
                "provider_key": "slack",
                "source": "oauth_grants",
                "affected_users": ["EMP-SIM-003", "EMP-SIM-004", "EMP-SIM-005"],
                "data_scopes": ["email.read", "messages.read"],
                "is_ai_tool": False,
                "category": "COLLABORATION",
            },
            {
                "application_name": "Google Workspace",
                "provider_key": "google_workspace",
                "source": "observed_domains",
                "affected_users": ["EMP-SIM-006", "EMP-SIM-007"],
                "data_scopes": ["drive.read", "calendar.read"],
                "is_ai_tool": False,
                "category": "PRODUCTIVITY",
            },
            {
                "application_name": "Notion",
                "provider_key": "notion",
                "source": "expense_csv",
                "affected_users": ["EMP-SIM-008", "EMP-SIM-009"],
                "data_scopes": ["workspace.read"],
                "is_ai_tool": False,
                "category": "COLLABORATION",
            },
            {
                "application_name": "Linear",
                "provider_key": "linear",
                "source": "observed_domains",
                "affected_users": ["EMP-SIM-010", "EMP-SIM-011", "EMP-SIM-012"],
                "data_scopes": ["issues.read", "issues.write"],
                "is_ai_tool": False,
                "category": "DEVELOPMENT",
            },
            {
                "application_name": "ChatGPT",
                "provider_key": "chatgpt",
                "source": "oauth_grants",
                "affected_users": ["EMP-SIM-013", "EMP-SIM-014", "EMP-SIM-015", "EMP-SIM-016"],
                "data_scopes": ["prompt.upload", "training.data"],
                "is_ai_tool": True,
                "category": "AI",
            },
            {
                "application_name": "Perplexity",
                "provider_key": "perplexity",
                "source": "expense_csv",
                "affected_users": ["EMP-SIM-017", "EMP-SIM-018"],
                "data_scopes": ["search.read"],
                "is_ai_tool": True,
                "category": "AI",
            },
        ]
