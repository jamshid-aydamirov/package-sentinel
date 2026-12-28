"""Moves messages from Kafka into ClickHouse.

Kafka's bookmark (offset) moves only after ClickHouse has accepted the rows. If
this program dies in between, the same rows are written again and the table
engine merges the copies. Nothing is lost and nothing is counted twice.
"""

import json
import logging

from confluent_kafka import Consumer, KafkaException, Message
from pydantic import BaseModel, ValidationError

from .bus import Publisher, ensure_topics
from .config import settings
from .db import connect
from .models import ProjectStatus, ReleaseSnapshot

log = logging.getLogger(__name__)

ROUTES: dict[str, tuple[type[BaseModel], str]] = {
    settings.topic_releases: (ReleaseSnapshot, "raw.release_snapshots"),
    settings.topic_status: (ProjectStatus, "raw.project_status"),
}


def sort_messages(messages: list[Message]) -> tuple[dict[str, list[BaseModel]], list[bytes]]:
    """Split a batch into rows per table and rejected messages."""
    rows: dict[str, list[BaseModel]] = {}
    rejected: list[bytes] = []
    for message in messages:
        model, table = ROUTES[message.topic()]
        try:
            rows.setdefault(table, []).append(model.model_validate_json(message.value()))
        except ValidationError as error:
            rejected.append(
                json.dumps(
                    {
                        "topic": message.topic(),
                        "partition": message.partition(),
                        "offset": message.offset(),
                        "reason": str(error),
                        "original": message.value().decode("utf-8", "replace"),
                    }
                ).encode()
            )
    return {table: found for table, found in rows.items() if found}, rejected


def run() -> None:
    ensure_topics()
    db = connect()
    dead_letters = Publisher()
    consumer = Consumer(
        {
            "bootstrap.servers": settings.kafka_bootstrap,
            "group.id": "clickhouse-sink",
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    consumer.subscribe(list(ROUTES))
    try:
        while True:
            messages = consumer.consume(num_messages=500, timeout=5)
            if not messages:
                continue
            for message in messages:
                if message.error():
                    raise KafkaException(message.error())
            rows, rejected = sort_messages(messages)
            for table, models in rows.items():
                columns = list(type(models[0]).model_fields)
                data = [[getattr(m, c) for c in columns] for m in models]
                db.insert(table, data, column_names=columns)
                log.info("%s: %s rows", table, len(data))
            for body in rejected:
                dead_letters.send(settings.topic_dead_letter, "rejected", body)
            if rejected:
                dead_letters.flush()
                log.warning("%s messages rejected", len(rejected))
            consumer.commit(asynchronous=False)
    finally:
        consumer.close()
