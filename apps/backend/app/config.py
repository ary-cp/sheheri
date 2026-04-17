from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Sheheri API"
    active_db_target: str = "local"
    database_url: str | None = None
    local_database_url: str = "sqlite:///./sheheri.db"
    supabase_db_url: str | None = None
    cors_origins: str = "http://localhost:3000"
    auto_seed_demo: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def resolved_database_url(self) -> str:
        if self.active_db_target.lower() == "supabase" and self.supabase_db_url:
            return self.supabase_db_url
        if self.database_url:
            return self.database_url
        return self.local_database_url

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
