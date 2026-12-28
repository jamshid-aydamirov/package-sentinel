FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY sql ./sql
RUN pip install --no-cache-dir .
ENV PYTHONUNBUFFERED=1 SQL_DIR=/app/sql
ENTRYPOINT ["sentinel"]
