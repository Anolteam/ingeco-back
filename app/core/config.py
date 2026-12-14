import contextlib
import json

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Ingeco API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"
    CORS_ORIGINS: list[str] | str = ["http://localhost:5173", "http://127.0.0.1:5173"]
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Authentication & JWT
    JWT_SECRET_KEY: str = "ingeco-dev-secret-key-change-in-production-32chars"  # noqa: S105
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    BOOTSTRAP_ADMIN_EMAILS: list[str] | str = ["usager@gmail.com"]

    # MySQL Database (used when MySQL repository is active)
    DATABASE_HOST: str | None = None
    DATABASE_PORT: int = 3306
    DATABASE_NAME: str = "ingeco_db"
    DATABASE_USER: str = "ingeco_user"
    DATABASE_PASSWORD: str = ""
    DATABASE_CONNECT_TIMEOUT: int = 5

    @field_validator("CORS_ORIGINS", "BOOTSTRAP_ADMIN_EMAILS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str):
            if v.startswith("[") and v.endswith("]"):
                with contextlib.suppress(json.JSONDecodeError):
                    return json.loads(v)
            return [i.strip() for i in v.split(",") if i.strip()]
        return v

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
