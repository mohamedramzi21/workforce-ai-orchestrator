import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from app.api.routes import router
from app.api.saas import router as saas_router
from app.api.shadow_it import router as shadow_it_router
from app.core.config import settings
from app.core.observability import configure_langsmith_tracing, configure_logging
from app.db.session import close_db, init_db
from app.workflows.graph import workflow_graph

configure_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_langsmith_tracing(settings)
    await init_db()
    yield
    await close_db()


app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    lifespan=lifespan,
)
app.include_router(router)
app.include_router(saas_router)
app.include_router(shadow_it_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "environment": settings.environment}


@app.get("/graph", response_class=HTMLResponse, include_in_schema=False)
async def graph_page() -> HTMLResponse:
    if settings.environment.lower() != "development":
        raise HTTPException(status_code=404, detail="Not found")

    mermaid_source = workflow_graph.get_graph().draw_mermaid()
    mermaid_source = mermaid_source.replace("<p>", "").replace("</p>", "")
    mermaid_js = json.dumps(mermaid_source, ensure_ascii=False)

    page = f"""<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>WAO - Graphe LangGraph</title>
  <style>
    body {{ margin: 0; background: #f8fafc; color: #172033; font-family: Segoe UI, Arial, sans-serif; }}
    main {{ max-width: 1200px; margin: 36px auto; padding: 0 24px; }}
    h1 {{ margin-bottom: 8px; font-size: 28px; }}
    p {{ color: #526174; }}
    .panel {{ overflow: auto; margin-top: 24px; padding: 28px; border: 1px solid #d8e0eb; border-radius: 16px; background: white; box-shadow: 0 8px 24px #0f172a12; }}
    pre.mermaid {{ display: flex; justify-content: center; min-width: 600px; }}
    .links {{ margin-top: 18px; }}
    a {{ color: #2459a6; }}
  </style>
</head>
<body>
  <main>
    <h1>Graphe LangGraph - Workforce AI Orchestrator</h1>
    <p>Diagramme construit depuis le graphe compile de l'application.</p>
    <section class="panel">
      <pre id="diagram" class="mermaid"></pre>
    </section>
    <p class="links"><a href="/docs">Retour a la documentation API</a></p>
  </main>
  <script type="module">
    import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@12/dist/mermaid.esm.min.mjs";
    mermaid.initialize({{ startOnLoad: false, theme: "default", securityLevel: "strict" }});
    const container = document.getElementById("diagram");
    container.textContent = {mermaid_js};
    await mermaid.run({{ nodes: [container] }});
  </script>
</body>
</html>"""
    return HTMLResponse(content=page)
