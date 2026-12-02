import json
from datetime import UTC, datetime

from redis import Redis

STREAM_KEY = "rounds:events"


def publish(redis: Redis, event: str, payload: dict) -> str:
    return redis.xadd(
        STREAM_KEY,
        {
            "event": event,
            "payload": json.dumps(payload, default=str),
            "at": datetime.now(UTC).isoformat(),
        },
    )
