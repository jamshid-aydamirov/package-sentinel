"""Two schedules: score new packages every 10 minutes, and relearn once a day."""

from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

APP = "/opt/sentinel/app"
VENV = "/opt/sentinel/venv/bin"
DEFAULTS = {"retries": 2, "retry_delay": timedelta(minutes=1)}


def step(name: str, command: str) -> BashOperator:
    return BashOperator(task_id=name, bash_command=f"{VENV}/{command}", cwd=APP)


with DAG(
    "score_new_packages",
    description="Turn what just arrived into scores, and test the result",
    schedule="*/10 * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULTS,
    tags=["package-sentinel"],
):
    step("build_and_test", "dbt build --project-dir dbt --exclude fct_detection_quality")

with DAG(
    "daily_refresh",
    description="Refresh the reference lists, relearn the scorecard, grade it, check quality",
    schedule="0 3 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULTS,
    tags=["package-sentinel"],
):
    (
        step("refresh_reference_lists", "sentinel reference")
        >> step("prepare_signals", "dbt run --project-dir dbt --select +int_signals")
        >> step("learn_and_grade", "sentinel train")
        >> step("build_and_test", "dbt build --project-dir dbt")
        >> step("check_quality", "sentinel check")
    )
