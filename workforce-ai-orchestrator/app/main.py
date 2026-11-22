from fastapi import FastAPI
from app.api.routes import router
from app.core.config import settings
from app.core.observability import configure_logging
from app.db.session import init_db

configure_logging()
app = FastAPI(title=settings.app_name, version="0.1.0")
app.include_router(router)

@app.on_event("startup")
async def startup() -> None:
    await init_db()

@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "environment": settings.environment}
