"""CoinGecko adapter (public API, no key required for the free tier).

Used by the Superteam "Long Tail" build, where CoinGecko is the mandated
data source. Base host: https://api.coingecko.com/api/v3

Endpoints used:
  - GET /coins/markets   (ranked market list with price changes)
  - GET /global          (market-wide totals and dominance)
  - GET /onchain/networks/solana/trending_pools  (hot Solana DEX pools)
  - GET /onchain/networks/solana/new_pools       (newest Solana DEX pools)
  - GET /onchain/networks/solana/tokens/{address}/pools
                         (all pools for one Solana token mint)

The onchain endpoints are what satisfy the hackathon's Solana
requirement: they return live Solana DEX data (pool price, volume,
liquidity, FDV, transactions) without a wallet or any real funds.
The trending/new-pools endpoints work without a key on the free tier;
a demo key (COINGECKO_API_KEY, sent as x-cg-demo-api-key) raises the
rate limit and unlocks the remaining onchain endpoints. The free tier
allows roughly 5-15 calls/minute, so the disk cache matters here.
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
SOLANA_NETWORK = "solana"


def _http_get_json(url: str, api_key: Optional[str] = None) -> Any:
    # CoinGecko keys come in two tiers and each tier wants its own
    # header: demo keys use x-cg-demo-api-key, pro/Analyst keys use
    # x-cg-pro-api-key. With a key, try the demo header first and fall
    # back to the pro header on a 401, so either tier works.
    header_names: list[Optional[str]] = [None]
    if api_key:
        header_names = ["x-cg-demo-api-key", "x-cg-pro-api-key"]
    last_error: Optional[Exception] = None
    for header_name in header_names:
        headers = {"Accept": "application/json"}
        if header_name is not None and api_key:
            headers[header_name] = api_key
        try:
            import requests  # type: ignore

            resp = requests.get(url, timeout=30, headers=headers)
            if resp.status_code == 401 and header_name is not None \
                    and header_name != header_names[-1]:
                last_error = RuntimeError("401 with demo key header")
                continue
            resp.raise_for_status()
            return resp.json()
        except ImportError:
            req = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 401 and header_name is not None \
                        and header_name != header_names[-1]:
                    last_error = exc
                    continue
                raise
    raise RuntimeError(f"GET {url} failed") from last_error


def _to_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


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
        payload = _http_get_json(url, api_key=self.api_key)
        self.cache.put(cache_key, payload)
        return payload

    # -- Solana onchain (network=solana) --------------------------------
    def get_solana_trending_pools(self, limit: int = 20) -> list[Asset]:
        """Hottest Solana DEX pools right now (24h volume / price action)."""
        payload = self._get(
            f"/onchain/networks/{SOLANA_NETWORK}/trending_pools",
            {"page": 1},
        )
        return self.parse_onchain_pools(payload)[:limit]

    def get_solana_new_pools(self, limit: int = 20) -> list[Asset]:
        """Newest Solana DEX pools (fresh launches, thinnest data)."""
        payload = self._get(
            f"/onchain/networks/{SOLANA_NETWORK}/new_pools",
            {"page": 1},
        )
        return self.parse_onchain_pools(payload)[:limit]

    def get_solana_token_pools(self, token_address: str,
                               limit: int = 20) -> list[Asset]:
        """All DEX pools for one Solana token mint address."""
        payload = self._get(
            f"/onchain/networks/{SOLANA_NETWORK}/tokens/"
            f"{token_address}/pools",
            {"page": 1},
        )
        return self.parse_onchain_pools(payload)[:limit]

    def get_solana_longtail(self, limit: int = 40) -> list[Asset]:
        """Solana long-tail universe: trending + new pools, deduped by
        pool address. This is the feed the Solana scanner scores."""
        seen: set[str] = set()
        assets: list[Asset] = []
        errors: list[Exception] = []
        # The keyless onchain endpoints are inconsistent by caller IP:
        # one of the two may answer 401 while the other works. Tolerate
        # a failing feed and scan with whatever answered; only give up
        # when both feeds fail.
        for fetch in (self.get_solana_trending_pools,
                      self.get_solana_new_pools):
            try:
                batch = fetch(limit=limit)
            except Exception as exc:  # noqa: BLE001 - feed-level fallback
                errors.append(exc)
                continue
            for asset in batch:
                key = asset.pool_address or asset.token_address or asset.name
                if key in seen:
                    continue
                seen.add(key)
                assets.append(asset)
        if not assets and errors:
            raise errors[-1]
        return assets[:limit]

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
    def parse_onchain_pools(payload: dict[str, Any]) -> list[Asset]:
        """Translate a CoinGecko /onchain pools response into Assets.

        Pool ``name`` looks like ``"TOKEN / SOL"``; the base-token symbol
        is the part before ``" / "`` and the mint address comes from the
        ``base_token`` relationship id (``"solana_<mint>"``). Market cap
        is usually null for fresh pools, so FDV stands in for it - the
        scanner's turnover signal then reads as 24h volume / FDV.
        """
        assets: list[Asset] = []
        for item in (payload or {}).get("data") or []:
            attrs = item.get("attributes") or {}
            rels = item.get("relationships") or {}
            name = attrs.get("name") or "Unknown pool"
            symbol = name.split(" / ")[0].strip().upper() or "?"
            base_token = (rels.get("base_token") or {}).get("data") or {}
            token_id = base_token.get("id") or ""
            token_address = (token_id.split("_", 1)[1]
                             if "_" in token_id else None)
            dex = (rels.get("dex") or {}).get("data") or {}
            changes = attrs.get("price_change_percentage") or {}
            volumes = attrs.get("volume_usd") or {}
            market_cap = _to_float(attrs.get("market_cap_usd"))
            fdv = _to_float(attrs.get("fdv_usd"))
            assets.append(Asset(
                symbol=symbol,
                name=name,
                rank=None,  # onchain pools carry no market-cap rank
                price=_to_float(attrs.get("base_token_price_usd")),
                market_cap=market_cap if market_cap is not None else fdv,
                volume_24h=_to_float(volumes.get("h24")),
                percent_change_1h=_to_float(changes.get("h1")),
                percent_change_24h=_to_float(changes.get("h24")),
                percent_change_7d=None,  # onchain pools report no 7d change
                last_updated=attrs.get("pool_created_at"),
                source=SOURCE,
                network=SOLANA_NETWORK,
                token_address=token_address,
                pool_address=attrs.get("address"),
                dex_id=dex.get("id"),
                liquidity_usd=_to_float(attrs.get("reserve_in_usd")),
                fdv_usd=fdv,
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
