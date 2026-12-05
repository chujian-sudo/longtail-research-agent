"""Tiny file-based response cache.

Both CMC (credit-based billing) and CoinGecko (rate-limited free tier)
reward not asking the same question twice. Responses are stored as JSON
files keyed by a hash of the request, with a configurable TTL.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any, Optional


class DiskCache:
    def __init__(self, cache_dir: str, ttl_seconds: int = 300):
        self.cache_dir = cache_dir
        self.ttl = ttl_seconds
        os.makedirs(cache_dir, exist_ok=True)

    def _path(self, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return os.path.join(self.cache_dir, f"{digest}.json")

    def get(self, key: str) -> Optional[Any]:
        path = self._path(key)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                blob = json.load(fh)
        except (OSError, ValueError):
            return None
        if time.time() - blob.get("ts", 0) > self.ttl:
            return None
        return blob.get("data")

    def put(self, key: str, data: Any) -> None:
        path = self._path(key)
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"ts": time.time(), "data": data}, fh)
        except OSError:
            pass  # caching is best-effort; never fail a request over it
