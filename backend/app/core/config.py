"""Read validated configuration without exposing database passwords."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        hide_input_in_errors=True,
    )

    app_name: str = "KnowOps Agent API"
    database_host: str = Field(default="127.0.0.1", validation_alias="API_DB_HOST")
    database_port: int = Field(default=15432, validation_alias="POSTGRES_PORT", ge=1, le=65535)
    database_name: str = Field(default="knowops", validation_alias="POSTGRES_DB", min_length=1)
    database_user: str = Field(default="knowops_app", validation_alias="API_DB_USER", min_length=1)
    database_password: SecretStr = Field(
        validation_alias="API_DB_PASSWORD", min_length=1, repr=False
    )
    database_connect_timeout: float = Field(default=1.0, gt=0, le=30)
    readiness_timeout: float = Field(default=2.0, gt=0, le=30)
    session_hours: int = Field(default=8, ge=1, le=24)
    upload_root: Path = PROJECT_ROOT / ".local-data" / "uploads"
    document_root: Path = PROJECT_ROOT / ".local-data" / "documents"
    embedding_cache: Path = PROJECT_ROOT / ".local-data" / "models"
    answer_provider: Literal["disabled", "ollama", "openai_compatible"] = "disabled"
    answer_base_url: str = "http://127.0.0.1:11434"
    answer_model: str = Field(default="", max_length=120)
    answer_api_key: SecretStr = Field(default=SecretStr(""), repr=False)
    answer_timeout: float = Field(default=60, ge=5, le=90)

    @property
    def database_url(self) -> URL:
        # URL.create handles passwords containing @, :, / and other URL characters.
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.database_user,
            password=self.database_password.get_secret_value(),
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        )
