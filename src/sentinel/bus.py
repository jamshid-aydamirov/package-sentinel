"""Kafka helpers."""

import logging

from confluent_kafka import KafkaError, KafkaException, Producer
from confluent_kafka.admin import AdminClient, NewTopic
from pydantic import BaseModel

from .config import settings

log = logging.getLogger(__name__)


def ensure_topics() -> None:
    admin = AdminClient({"bootstrap.servers": settings.kafka_bootstrap})
    topics = [
        NewTopic(settings.topic_releases, num_partitions=3, replication_factor=1),
        NewTopic(settings.topic_status, num_partitions=1, replication_factor=1),
        NewTopic(settings.topic_dead_letter, num_partitions=1, replication_factor=1),
    ]
    for name, result in admin.create_topics(topics).items():
        try:
            result.result()
            log.info("Created topic %s", name)
        except KafkaException as error:
            if error.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise


class Publisher:
    """Producer that refuses to report success until Kafka has stored everything."""

    def __init__(self) -> None:
        self._producer = Producer(
            {
                "bootstrap.servers": settings.kafka_bootstrap,
                "enable.idempotence": True,
                "compression.type": "zstd",
            }
        )
        self._failures: list[str] = []

    def _delivered(self, error, _message) -> None:
        if error:
            self._failures.append(str(error))

    def send(self, topic: str, key: str, value: BaseModel | bytes) -> None:
        """Messages with the same key stay in order, so we key by project."""
        body = value if isinstance(value, bytes) else value.model_dump_json().encode()
        self._producer.produce(topic, body, key=key, on_delivery=self._delivered)
        self._producer.poll(0)

    def flush(self) -> None:
        waiting = self._producer.flush(60)
        if waiting or self._failures:
            raise RuntimeError(f"Kafka did not store {waiting} messages: {self._failures[:3]}")
