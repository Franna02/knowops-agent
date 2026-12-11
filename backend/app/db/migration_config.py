"""Administrative configuration used only by migration and local data tools."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

from app.core.config import PROJECT_ROOT


class MigrationSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
        populate_by_name=True,
    )
    database_host: str = Field(default="127.0.0.1", validation_alias="API_DB_HOST")
    database_port: int = Field(default=15432, validation_alias="POSTGRES_PORT", ge=1, le=65535)
    database_name: str = Field(default="knowops", validation_alias="POSTGRES_DB")
    database_user: str = Field(validation_alias="POSTGRES_USER")
    database_password: SecretStr = Field(validation_alias="POSTGRES_PASSWORD", repr=False)
    application_user: str = Field(default="knowops_app", validation_alias="API_DB_USER")

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.database_user,
            password=self.database_password.get_secret_value(),
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        )
