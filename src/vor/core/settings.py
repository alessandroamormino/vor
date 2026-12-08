from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class MissingDatabaseURL(RuntimeError):
    """Raised when a role needing the database runs without VOR_DATABASE_URL."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VOR_")

    database_url: SecretStr | None = None
    profile: Literal["lite", "standard", "pro", "enterprise"] = "lite"
    http_host: str = "127.0.0.1"
    http_port: int = 8000
    web_dir: Path | None = None

    def database_dsn(self) -> str:
        if self.database_url is None:
            raise MissingDatabaseURL("VOR_DATABASE_URL is not set")
        return self.database_url.get_secret_value()
