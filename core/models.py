"""Unified data models shared by every data-source adapter.

Adapters (CoinMarketCap, CoinGecko, ...) translate their native payloads
into these dataclasses so the scanner and briefing layers never need to
know which API the numbers came from.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Asset:
    """One crypto asset, normalised across data sources."""

    symbol: str
    name: str
    rank: Optional[int] = None               # market-cap rank (1 = largest)
    price: Optional[float] = None             # USD
    market_cap: Optional[float] = None        # USD
    volume_24h: Optional[float] = None       # USD
    percent_change_1h: Optional[float] = None
    percent_change_24h: Optional[float] = None
    percent_change_7d: Optional[float] = None
    circulating_supply: Optional[float] = None
    total_supply: Optional[float] = None
    max_supply: Optional[float] = None
    last_updated: Optional[str] = None        # ISO-8601 string from the source
    source: str = "unknown"                   # e.g. "cmc", "coingecko", "mock"
    # Onchain fields (CoinGecko /onchain endpoints, network=solana).
    # Empty for ranked-listing sources; populated for Solana pool data.
    network: Optional[str] = None             # e.g. "solana"
    token_address: Optional[str] = None       # base token mint address
    pool_address: Optional[str] = None        # DEX pool address
    dex_id: Optional[str] = None              # e.g. "raydium", "pump_fun"
    liquidity_usd: Optional[float] = None     # reserve_in_usd of the pool
    fdv_usd: Optional[float] = None           # fully diluted valuation

    @property
    def turnover(self) -> Optional[float]:
        """24h volume / market cap. A rough 'how hot is it trading' ratio."""
        if self.volume_24h is None or not self.market_cap:
            return None
        return self.volume_24h / self.market_cap


@dataclass
class GlobalMetrics:
    """Market-wide snapshot."""

    total_market_cap: Optional[float] = None
    total_volume_24h: Optional[float] = None
    btc_dominance: Optional[float] = None
    eth_dominance: Optional[float] = None
    active_cryptocurrencies: Optional[int] = None
    last_updated: Optional[str] = None
    source: str = "unknown"


@dataclass
class Candidate:
    """An asset the scanner flagged as an interesting long-tail mover."""

    asset: Asset
    score: float
    reasons: list[str] = field(default_factory=list)
