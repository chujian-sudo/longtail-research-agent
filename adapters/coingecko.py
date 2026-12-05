"""CoinGecko adapter (public API, no key required for the free tier).

Used by the Superteam "Long Tail" build, where CoinGecko is the mandated
data source. Base host: https://api.coingecko.com/api/v3

Endpoints used:
  - GET /coins/markets   (ranked market list with price changes)
  - GET /global          (market-wide totals and dominance)

Status: working skeleton - runs against the public API today; the Long
Tail build session will harden rate-limit handling (the free tier allows
roughly 5-15 calls/minute, so the disk cache matters here).
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any, Optional

from core.models import Asset, GlobalMetrics
from .cache import DiskCache

BASE_URL = "https://api.coingecko.com/api/v3"
SOURCE = "coingecko"


def _http_get_json(url: str) -> Any:
    try:
        import requests  # type: ignore

        resp = requests.get(url, timeout=30,
                            headers={"Accept": "application/json"})
        resp.raise_for_status()
        return resp.json()
    except ImportError:
        req = urllib.request.Request(
            url, headers={"Accept": "application/json"}, method="GET")
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8"))


class CoinGeckoAdapter:
    def __init__(self, cache_dir: str = "cache", cache_ttl: int = 300):
        # An optional demo/pro key can be supplied via COINGECKO_API_KEY,
        # but the public endpoints below work without one.
        self.api_key = os.environ.get("COINGECKO_API_KEY")
        self.cache = DiskCache(os.path.join(cache_dir, "coingecko"),
                               ttl_seconds=cache_ttl)

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        query = urllib.parse.urlencode(params)
        url = f"{BASE_URL}{path}?{query}"
        cache_key = f"GET {path}?{query}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached
        payload = _http_get_json(url)
        self.cache.put(cache_key, payload)
        return payload

    def get_listings(self, start: int = 1, limit: int = 200) -> list[Asset]:
        """Fetch ranked markets in pages of at most 250."""
        assets: list[Asset] = []
        per_page = min(limit, 250)
        page = (start - 1) // per_page + 1
        remaining = limit
        while remaining > 0:
            batch = self._get(
                "/coins/markets",
                {
                    "vs_currency": "usd",
                    "order": "market_cap_desc",
                    "per_page": min(per_page, remaining),
                    "page": page,
                    "price_change_percentage": "1h,24h,7d",
                    "sparkline": "false",
                },
            )
            parsed = self.parse_markets(batch)
            if not parsed:
                break
            assets.extend(parsed)
            remaining -= len(parsed)
            page += 1
        return assets

    def get_quotes(self, symbols: list[str]) -> list[Asset]:
        wanted = {s.upper() for s in symbols}
        markets = self.get_listings(start=1, limit=250)
        return [a for a in markets if a.symbol.upper() in wanted]

    def get_global_metrics(self) -> GlobalMetrics:
        payload = self._get("/global", {})
        return self.parse_global_metrics(payload)

    # -- parsing ---------------------------------------------------------
    @staticmethod
    def parse_markets(payload: list[dict[str, Any]]) -> list[Asset]:
        assets: list[Asset] = []
        for item in payload or []:
            assets.append(Asset(
                symbol=(item.get("symbol") or "?").upper(),
                name=item.get("name", "Unknown"),
                rank=item.get("market_cap_rank"),
                price=item.get("current_price"),
                market_cap=item.get("market_cap"),
                volume_24h=item.get("total_volume"),
                percent_change_1h=item.get(
                    "price_change_percentage_1h_in_currency"),
                percent_change_24h=item.get(
                    "price_change_percentage_24h_in_currency"),
                percent_change_7d=item.get(
                    "price_change_percentage_7d_in_currency"),
                circulating_supply=item.get("circulating_supply"),
                total_supply=item.get("total_supply"),
                max_supply=item.get("max_supply"),
                last_updated=item.get("last_updated"),
                source=SOURCE,
            ))
        return assets

    @staticmethod
    def parse_global_metrics(payload: dict[str, Any]) -> GlobalMetrics:
        data = (payload.get("data") or {})
        total_mcap = (data.get("total_market_cap") or {}).get("usd")
        total_vol = (data.get("total_volume") or {}).get("usd")
        dominance = data.get("market_cap_percentage") or {}
        return GlobalMetrics(
            total_market_cap=total_mcap,
            total_volume_24h=total_vol,
            btc_dominance=dominance.get("btc"),
            eth_dominance=dominance.get("eth"),
            active_cryptocurrencies=data.get("active_cryptocurrencies"),
            last_updated=None,
            source=SOURCE,
        )
