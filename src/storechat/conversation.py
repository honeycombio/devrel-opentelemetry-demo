import json
import os
import random

import redis
from openfeature import api

VALKEY_ADDR = os.environ.get("VALKEY_ADDR", "valkey-cart:6379")
SESSION_TTL = 3600  # 1 hour

_KEY_PREFIX = "storechat:session:"


def _get_client() -> redis.Redis:
    host, _, port = VALKEY_ADDR.partition(":")
    return redis.Redis(host=host, port=int(port or 6379), decode_responses=True)


def get_history(session_id: str) -> list[dict]:
    """Load conversation history from Valkey."""
    # Feature flag: simulate conversation store failure 1-in-5 times
    if api.get_client().get_boolean_value("storechatConversationFailure", False):
        if random.random() < 0.2:
            raise ConnectionError("Failed to connect to conversation store")

    client = _get_client()
    raw = client.get(f"{_KEY_PREFIX}{session_id}")
    if raw is None:
        return []
    return json.loads(raw)


def append(session_id: str, role: str, content: str) -> None:
    """Append a message to the conversation history and refresh TTL."""
    client = _get_client()
    key = f"{_KEY_PREFIX}{session_id}"
    history = get_history(session_id)
    history.append({"role": role, "content": content})
    client.setex(key, SESSION_TTL, json.dumps(history))
