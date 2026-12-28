import clickhouse_connect
from clickhouse_connect.driver.client import Client

from .config import settings


def connect() -> Client:
    return clickhouse_connect.get_client(
        host=settings.clickhouse_host,
        port=settings.clickhouse_port,
        username=settings.clickhouse_user,
        password=settings.clickhouse_password,
        tz_mode="aware",  # otherwise UTC times come back without a time zone
    )


def create_schema(db: Client) -> None:
    for path in sorted(settings.sql_dir.glob("*.sql")):
        lines = [ln for ln in path.read_text("utf-8").splitlines() if not ln.startswith("--")]
        for statement in "\n".join(lines).split(";"):
            if statement.strip():
                db.command(statement)
