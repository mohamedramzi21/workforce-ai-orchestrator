from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import delete, select

from app.db.models import AssistantMemory
from app.db.session import SessionLocal

MAX_USER_MEMORIES = 20


async def list_user_memories(user_id: str) -> list[str]:
    async with SessionLocal() as session:
        rows = await session.scalars(
            select(AssistantMemory)
            .where(AssistantMemory.user_id == user_id)
            .order_by(AssistantMemory.created_at, AssistantMemory.id)
        )
        return [memory.content for memory in rows.all()]


async def remember_for_user(user_id: str, content: str) -> bool:
    """Store one explicit user memory and retain at most 20 notes per user."""
    now = datetime.now(UTC)
    async with SessionLocal() as session, session.begin():
        existing = await session.scalar(
            select(AssistantMemory).where(
                AssistantMemory.user_id == user_id,
                AssistantMemory.content == content,
            )
        )
        if existing is not None:
            existing.updated_at = now
            return False

        session.add(
            AssistantMemory(
                id=uuid4(), user_id=user_id, content=content, created_at=now, updated_at=now
            )
        )
        await session.flush()
        memories = list(
            (
                await session.scalars(
                    select(AssistantMemory)
                    .where(AssistantMemory.user_id == user_id)
                    .order_by(AssistantMemory.created_at.desc(), AssistantMemory.id.desc())
                )
            ).all()
        )
        for stale_memory in memories[MAX_USER_MEMORIES:]:
            await session.delete(stale_memory)
        return True


async def forget_user_memories(user_id: str) -> int:
    async with SessionLocal() as session, session.begin():
        result = await session.execute(
            delete(AssistantMemory).where(AssistantMemory.user_id == user_id)
        )
        return int(result.rowcount or 0)
