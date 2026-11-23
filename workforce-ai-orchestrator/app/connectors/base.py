from abc import ABC, abstractmethod


class BaseConnector(ABC):
    provider: str

    @abstractmethod
    async def discover_resources(self, employee_id: str, email: str) -> list[dict]:
        raise NotImplementedError

    @abstractmethod
    async def simulate_action(self, action: dict) -> dict:
        raise NotImplementedError

    async def execute_action(self, action: dict) -> dict:
        raise NotImplementedError("Real execution is not implemented in this starter.")
