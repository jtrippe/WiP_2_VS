from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # DB
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "verkehrssicherheit"
    db_user: str = "postgres"
    db_password: str = "postgres"

    # CSV import
    csv_separator: str = ";"
    csv_encoding: str = "utf-8"
    chunk_size: int = 50_000

    # paths
    log_dir: Path = Path("./data/logs")
    raw_dir: Path = Path("./data/raw")

    def sqlalchemy_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    s = Settings()
    s.log_dir.mkdir(parents=True, exist_ok=True)
    s.raw_dir.mkdir(parents=True, exist_ok=True)
    return s
