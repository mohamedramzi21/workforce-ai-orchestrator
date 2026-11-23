from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Workforce AI Orchestrator"
    environment: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    database_url: str = (
        "postgresql+asyncpg://wao:wao_local_dev_only@localhost:5432/wao_db"
    )
    execution_mode: str = "simulation"
    require_approval: bool = True
    enable_llm_advisor: bool = False
    enable_shadow_it_agent: bool = False

    llm_provider: str = "deepseek"
    deepseek_api_key: str | None = None
    deepseek_model: str = "deepseek-flash"
    allow_paid_api: bool = False

    langsmith_tracing: bool = False
    langsmith_api_key: str | None = None
    langsmith_project: str = "WAO-Development"
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_workspace_id: str | None = None
    langsmith_hide_inputs: bool = True
    langsmith_hide_outputs: bool = True

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
