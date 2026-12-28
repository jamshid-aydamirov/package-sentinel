FROM apache/airflow:3.1.0
USER root
RUN mkdir -p /opt/sentinel /data && chown airflow:0 /opt/sentinel /data
USER airflow
# The project gets its own environment, so its libraries never clash with Airflow's.
COPY --chown=airflow:0 pyproject.toml README.md /opt/sentinel/app/
COPY --chown=airflow:0 src /opt/sentinel/app/src
RUN python -m venv /opt/sentinel/venv \
    && /opt/sentinel/venv/bin/pip install --no-cache-dir "/opt/sentinel/app[analytics]"
COPY --chown=airflow:0 sql /opt/sentinel/app/sql
COPY --chown=airflow:0 dbt /opt/sentinel/app/dbt
COPY airflow/dags /opt/airflow/dags
ENV PATH="/opt/sentinel/venv/bin:${PATH}" \
    DBT_PROFILES_DIR=/opt/sentinel/app/dbt \
    SQL_DIR=/opt/sentinel/app/sql
