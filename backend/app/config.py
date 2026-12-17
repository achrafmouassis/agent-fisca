from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://fiscalai:local_development_only@localhost:5432/fiscalai"
    gemini_api_key: str | None = None
    gemini_model: str | None = "gemini-3.1-flash-lite"
    chat_provider: str = "extractive"
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embedding_cache_dir: str = ".cache/fastembed"
    frontend_origin: str = "http://localhost:3000"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
