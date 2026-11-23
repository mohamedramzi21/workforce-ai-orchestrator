from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from app.core.config import settings


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset[str]


async def current_principal(
    request: Request,
    x_wao_user: str | None = Header(default=None),
    x_wao_roles: str | None = Header(default=None),
) -> Principal:
    """Temporary dev adapter; replace with a verified identity provider before deployment."""
    principal = getattr(request.state, "principal", None)
    if isinstance(principal, Principal):
        return principal
    if settings.environment.lower() != "development":
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    if not x_wao_user or not x_wao_roles:
        raise HTTPException(status_code=401, detail="Developer role headers are required")
    roles = frozenset(role.strip().upper() for role in x_wao_roles.split(",") if role.strip())
    return Principal(user_id=x_wao_user[:128], roles=roles)


def require_role(*allowed_roles: str) -> Callable:
    expected = frozenset(role.upper() for role in allowed_roles)

    async def dependency(
        principal: Annotated[Principal, Depends(current_principal)],
    ) -> Principal:
        if not principal.roles.intersection(expected):
            raise HTTPException(status_code=403, detail="Insufficient role")
        return principal

    return dependency
