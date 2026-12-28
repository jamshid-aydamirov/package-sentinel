from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    clickhouse_host: str = "localhost"
    clickhouse_port: int = 8123
    clickhouse_user: str = "sentinel"
    clickhouse_password: str = ""

    kafka_bootstrap: str = "localhost:9092"
    topic_releases: str = "pypi.releases"
    topic_status: str = "pypi.project-status"
    topic_dead_letter: str = "pypi.dead-letter"

    data_dir: Path = Path("data")
    sql_dir: Path = Path("sql")

    user_agent: str = "package-sentinel/0.1"
    feed_interval_s: int = 60
    reconcile_interval_s: int = 3600
    requests_per_second: float = 4.0


settings = Settings()
