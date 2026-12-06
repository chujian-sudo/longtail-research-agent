"""Source assembly: one place that turns a source name into an adapter.

Sources:
  - "cmc"       CoinMarketCap (needs CMC_API_KEY in the environment)
  - "coingecko" CoinGecko public API (no key needed)
  - "mock"      Recorded CMC-format fixtures under tests/fixtures -
                the full pipeline with no network and no key. Used by
                the offline self-test and by MCP protocol smoke tests.
"""
from __future__ import annotations

import json
import os
from typing import Optional

from adapters.cmc import CMCAdapter
from adapters.coingecko import CoinGeckoAdapter
from core.models import Asset, GlobalMetrics

_FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "tests", "fixtures")


class MockAdapter:
    """Serves the recorded CMC-format fixtures as if they were live."""

    source = "mock"

    def _load(self, name: str):
        with open(os.path.join(_FIXTURE_DIR, name), "r",
                  encoding="utf-8") as fh:
            return json.load(fh)

    def get_listings(self, start: int = 1, limit: int = 200) -> list[Asset]:
        assets = CMCAdapter.parse_listings(self._load("cmc_listings.json"))
        for asset in assets:
            asset.source = self.source
        return assets[start - 1:start - 1 + limit]

    def get_quotes(self, symbols: list[str]) -> list[Asset]:
        assets = CMCAdapter.parse_quotes(self._load("cmc_quotes.json"))
        for asset in assets:
            asset.source = self.source
        return assets

    def get_global_metrics(self) -> GlobalMetrics:
        metrics = CMCAdapter.parse_global_metrics(
            self._load("cmc_global.json"))
        metrics.source = self.source
        return metrics

    def get_solana_longtail(self, limit: int = 40) -> list[Asset]:
        """Recorded CoinGecko onchain-format fixture as Solana pool data."""
        from adapters.coingecko import CoinGeckoAdapter

        assets = CoinGeckoAdapter.parse_onchain_pools(
            self._load("coingecko_solana_pools.json"))
        for asset in assets:
            asset.source = self.source
        return assets[:limit]


def get_adapter(source: str, cache_dir: str = "cache",
                cache_ttl: int = 300):
    source = source.lower()
    if source == "cmc":
        return CMCAdapter(cache_dir=cache_dir, cache_ttl=cache_ttl)
    if source == "coingecko":
        return CoinGeckoAdapter(cache_dir=cache_dir, cache_ttl=cache_ttl)
    if source == "mock":
        return MockAdapter()
    raise ValueError(
        f"Unknown source '{source}'. Expected one of: cmc, coingecko, mock."
    )


def find_asset(adapter, symbol: str) -> Optional[Asset]:
    """Look up one asset by symbol, listings first, quotes as fallback."""
    quotes = adapter.get_quotes([symbol])
    for asset in quotes:
        if asset.symbol.upper() == symbol.upper():
            return asset
    return quotes[0] if quotes else None
