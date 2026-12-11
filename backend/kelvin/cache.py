"""Redis helpers: client, JSON cache, fixed-window rate limiter. All degrade gracefully."""
from __future__ import annotations

import json
import time
from functools import lru_cache

import redis

from kelvin.config import get_settings


@lru_cache
def redis_client() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=2,
                                socket_connect_timeout=2)


def cache_get(key: str) -> dict | None:
    try:
        v = redis_client().get(key)
        return json.loads(v) if v else None
    except redis.RedisError:
        return None


def cache_set(key: str, value: dict, ttl_s: int = 3600) -> None:
    try:
        redis_client().setex(key, ttl_s, json.dumps(value, default=str))
    except redis.RedisError:
        pass


def rate_limited(key: str, limit: int, window_s: int = 60) -> bool:
    """True if the caller exceeded `limit` requests in the current window. Fails open on Redis errors
    (availability over strictness for an internal tool; documented in threat model)."""
    try:
        bucket = f"rl:{key}:{int(time.time() // window_s)}"
        pipe = redis_client().pipeline()
        pipe.incr(bucket)
        pipe.expire(bucket, window_s + 1)
        count, _ = pipe.execute()
        return int(count) > limit
    except redis.RedisError:
        return False
