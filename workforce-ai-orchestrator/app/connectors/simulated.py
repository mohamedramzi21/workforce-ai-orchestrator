from app.connectors.base import BaseConnector


class SimulatedConnector(BaseConnector):
    def __init__(self, provider: str):
        self.provider = provider

    async def discover_resources(self, employee_id: str, email: str) -> list[dict]:
        # Deterministic fixtures for local development. Replace with read-only API discovery.
        suffix = email.split("@")[0]
        return [{
            "provider": self.provider,
            "external_id": f"{self.provider}:{suffix}",
            "resource_type": "USER_ACCOUNT",
            "access_level": "STANDARD",
            "ownership_type": "PERSONAL",
            "status": "ACTIVE"
        }]

    async def simulate_action(self, action: dict) -> dict:
        return {
            "provider": self.provider,
            "action": action["action"],
            "resource_id": action["resource_id"],
            "mode": "simulation",
            "status": "SIMULATED"
        }

def get_simulated_connectors() -> list[SimulatedConnector]:
    return [SimulatedConnector(p) for p in ("github", "google_workspace", "slack")]
