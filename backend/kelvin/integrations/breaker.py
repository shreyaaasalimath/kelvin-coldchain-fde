"""Circuit breaker with state in Redis so every worker (and the UI) sees the same state.

closed → (failures ≥ threshold within window) → open → (cooldown elapsed) → half-open (one probe)
→ success: closed / failure: open again. Falls back to in-process state if Redis is unavailable.
"""
from __future__ import annotations

import time

import redis

from kelvin.cache import redis_client
from kelvin.observability.metrics import BREAKER_OPEN

_local: dict[str, dict] = {}


class CircuitOpen(Exception):
    pass


class Breaker:
    def __init__(self, name: str, threshold: int = 5, cooldown_s: float = 30.0, window_s: float = 60.0):
        self.name, self.threshold, self.cooldown_s, self.window_s = name, threshold, cooldown_s, window_s
        self.key = f"breaker:{name}"

    def _get(self) -> dict:
        try:
            d = redis_client().hgetall(self.key)
            return {"failures": int(d.get("failures", 0)), "opened_at": float(d.get("opened_at", 0)),
                    "first_failure_at": float(d.get("first_failure_at", 0))}
        except redis.RedisError:
            return _local.setdefault(self.key, {"failures": 0, "opened_at": 0.0, "first_failure_at": 0.0})

    def _set(self, d: dict) -> None:
        try:
            redis_client().hset(self.key, mapping={k: str(v) for k, v in d.items()})
            redis_client().expire(self.key, 3600)
        except redis.RedisError:
            _local[self.key] = d

    def state(self) -> str:
        d = self._get()
        if d["opened_at"] == 0:
            return "closed"
        return "half_open" if time.time() - d["opened_at"] >= self.cooldown_s else "open"

    def before_call(self) -> None:
        if self.state() == "open":
            raise CircuitOpen(f"circuit {self.name} open")

    def success(self) -> None:
        self._set({"failures": 0, "opened_at": 0.0, "first_failure_at": 0.0})
        BREAKER_OPEN.labels(self.name).set(0)

    def failure(self) -> None:
        d = self._get()
        t = time.time()
        if t - d["first_failure_at"] > self.window_s:
            d = {"failures": 0, "opened_at": d["opened_at"], "first_failure_at": t}
        d["failures"] += 1
        if d["failures"] >= self.threshold or self.state() == "half_open":
            d["opened_at"] = t
            BREAKER_OPEN.labels(self.name).set(1)
        self._set(d)

    def reset(self) -> None:
        self.success()
