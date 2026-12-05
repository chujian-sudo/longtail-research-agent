"""CoinMarketCap API adapter.

Reads the API key from the CMC_API_KEY environment variable and sends it
in the X-CMC_PRO_API_KEY header, per the official CMC API docs.
Base host: https://pro-api.coinmarketcap.com

Endpoints used:
  - GET /v1/cryptocurrency/listings/latest
  - GET /v2/cryptocurrency/quotes/latest
  - GET /v1/global-metrics/quotes/latest

The parse_* static methods are pure functions of the raw payload, so the
offline test-suite can exercise the full pipeline with recorded fixtures
and no key at all.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any, Optional

from core.models import Asset, GlobalMetrics
from .cache import DiskCache

BASE_URL = "https://pro-api.coinmarketcap.com"
SOURCE = "cmc"


class CMCConfigError(RuntimeError):
    """Raised for configuration problems (e.g. missing API key)."""


class CMCAPIError(RuntimeError):
    """Raised when the CMC API returns an error envelope."""


def _http_get_json(url: str, headers: dict[str, str]) -> Any:
    """GET JSON using requests when available, urllib otherwise."""
    try:
        import requests  # type: ignore

        resp = requests.get(url, headers=headers, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except ImportError:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8"))


class CMCAdapter:
    def __init__(
        self,
        api_key: Optional[str] = None,
        cache_dir: str = "cache",
        cache_ttl: int = 300,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get("CMC_API_KEY")
        self.cache = DiskCache(os.path.join(cache_dir, "cmc"), ttl_seconds=cache_ttl)

    # -- transport ------------------------------------------------------
    def _get(self, path: str, params: dict[str, Any]) -> Any:
        if not self.api_key:
            raise CMCConfigError(
                "CMC_API_KEY is not set. Create a free API key at "
                "https://coinmarketcap.com/api/ and export it, e.g. "
                "`export CMC_API_KEY=<your key>` (never commit the key)."
            )
        query = urllib.parse.urlencode(params)
        url = f"{BASE_URL}{path}?{query}"
        cache_key = f"GET {path}?{query}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached
        payload = _http_get_json(
            url,
            headers={
                "X-CMC_PRO_API_KEY": self.api_key,
                "Accept": "application/json",
            },
        )
        status = payload.get("status") or {}
        if status.get("error_code") not in (0, None):
            raise CMCAPIError(
                f"CMC API error {status.get('error_code')}: "
                f"{status.get('error_message')}"
            )
        self.cache.put(cache_key, payload)
        return payload

    # -- public API -----------------------------------------------------
    def get_listings(self, start: int = 1, limit: int = 200,
                     convert: str = "USD") -> list[Asset]:
        payload = self._get(
            "/v1/cryptocurrency/listings/latest",
            {"start": start, "limit": limit, "convert": convert,
             "sort": "market_cap"},
        )
        return self.parse_listings(payload)

    def get_quotes(self, symbols: list[str],
                   convert: str = "USD") -> list[Asset]:
        payload = self._get(
            "/v2/cryptocurrency/quotes/latest",
            {"symbol": ",".join(symbols), "convert": convert},
        )
        return self.parse_quotes(payload)

    def get_global_metrics(self, convert: str = "USD") -> GlobalMetrics:
        payload = self._get(
            "/v1/global-metrics/quotes/latest", {"convert": convert}
        )
        return self.parse_global_metrics(payload)

    # -- parsing (pure; also used by the offline tests) ------------------
    @staticmethod
    def _asset_from_cmc(item: dict[str, Any], convert: str = "USD") -> Asset:
        quote = (item.get("quote") or {}).get(convert) or {}
        return Asset(
            symbol=item.get("symbol", "?"),
            name=item.get("name", "Unknown"),
            rank=item.get("cmc_rank"),
            price=quote.get("price"),
            market_cap=quote.get("market_cap"),
            volume_24h=quote.get("volume_24h"),
            percent_change_1h=quote.get("percent_change_1h"),
            percent_change_24h=quote.get("percent_change_24h"),
            percent_change_7d=quote.get("percent_change_7d"),
            circulating_supply=item.get("circulating_supply"),
            total_supply=item.get("total_supply"),
            max_supply=item.get("max_supply"),
            last_updated=quote.get("last_updated") or item.get("last_updated"),
            source=SOURCE,
        )

    @staticmethod
    def parse_listings(payload: dict[str, Any]) -> list[Asset]:
        return [CMCAdapter._asset_from_cmc(item)
                for item in payload.get("data") or []]

    @staticmethod
    def parse_quotes(payload: dict[str, Any]) -> list[Asset]:
        assets: list[Asset] = []
        data = payload.get("data") or {}
        for entries in data.values():
            if isinstance(entries, list):
                for item in entries:
                    assets.append(CMCAdapter._asset_from_cmc(item))
            elif isinstance(entries, dict):
                assets.append(CMCAdapter._asset_from_cmc(entries))
        return assets

    @staticmethod
    def parse_global_metrics(payload: dict[str, Any],
                             convert: str = "USD") -> GlobalMetrics:
        data = payload.get("data") or {}
        quote = (data.get("quote") or {}).get(convert) or {}
        return GlobalMetrics(
            total_market_cap=quote.get("total_market_cap"),
            total_volume_24h=quote.get("total_volume_24h"),
            btc_dominance=data.get("btc_dominance"),
            eth_dominance=data.get("eth_dominance"),
            active_cryptocurrencies=data.get("active_cryptocurrencies"),
            last_updated=data.get("last_updated"),
            source=SOURCE,
        )
