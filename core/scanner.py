"""Long-tail scanner.

"Long tail" here = assets ranked well below the blue chips (default rank
100-1000) that suddenly show abnormal behaviour: a sharp price move, a
volume spike relative to their (small) market cap, or short-term momentum
that disagrees with their weekly trend. Those are exactly the assets a
human researcher would never notice in time, and exactly where an agent
earns its keep.

The scoring is deliberately simple, transparent and deterministic - every
point of score can be traced to a human-readable reason string.
"""
from __future__ import annotations

from .models import Asset, Candidate

# Score caps per signal, so no single signal can dominate the ranking.
_CAP_PRICE_SHOCK = 2.0    # |24h change| of 20% saturates this signal
_CAP_TURNOVER = 2.0       # turnover (vol/mcap) of 0.5 saturates
_CAP_MOMENTUM_1H = 1.5    # |1h change| of 5% saturates
_CAP_TREND_7D = 1.5       # |7d change| of 40% saturates


def _score(asset: Asset) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []

    chg24 = asset.percent_change_24h
    if chg24 is not None:
        pts = min(abs(chg24) / 20.0, 1.0) * _CAP_PRICE_SHOCK
        if pts >= 0.5:
            direction = "up" if chg24 > 0 else "down"
            if asset.rank is not None:
                rank_label = f"rank-{asset.rank}"
            elif asset.pool_address:
                pool = asset.pool_address
                rank_label = (f"Solana pool "
                              f"{pool[:4]}...{pool[-4:]}")
            else:
                rank_label = "Solana pool"
            reasons.append(
                f"Sharp 24h move: {chg24:+.1f}% ({direction}) for a "
                f"{rank_label} asset"
            )
        score += pts

    turnover = asset.turnover
    if turnover is not None:
        pts = min(turnover / 0.5, 1.0) * _CAP_TURNOVER
        if turnover >= 0.25:
            reasons.append(
                f"High turnover: 24h volume is {turnover:.0%} of market cap"
            )
        score += pts

    chg1h = asset.percent_change_1h
    if chg1h is not None:
        pts = min(abs(chg1h) / 5.0, 1.0) * _CAP_MOMENTUM_1H
        if abs(chg1h) >= 2.0:
            reasons.append(f"Short-term momentum: {chg1h:+.1f}% in the last hour")
        score += pts

    chg7d = asset.percent_change_7d
    if chg7d is not None:
        pts = min(abs(chg7d) / 40.0, 1.0) * _CAP_TREND_7D
        if chg24 is not None and chg7d != 0 and (chg24 > 0) != (chg7d > 0) \
                and abs(chg7d) >= 10.0:
            reasons.append(
                f"Trend reversal signal: 7d trend {chg7d:+.1f}% vs 24h "
                f"{chg24:+.1f}%"
            )
        score += pts

    return round(score, 3), reasons


def scan_longtail(
    assets: list[Asset],
    rank_min: int = 100,
    rank_max: int = 1000,
    top_n: int = 10,
    min_score: float = 1.0,
) -> list[Candidate]:
    """Return the most anomalous long-tail assets, highest score first."""
    candidates: list[Candidate] = []
    for asset in assets:
        if asset.rank is None or not (rank_min <= asset.rank <= rank_max):
            continue
        score, reasons = _score(asset)
        if score >= min_score and reasons:
            candidates.append(Candidate(asset=asset, score=score, reasons=reasons))
    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates[:top_n]


def scan_onchain_longtail(
    assets: list[Asset],
    max_fdv_usd: float = 50_000_000,
    min_liquidity_usd: float = 5_000,
    top_n: int = 10,
    min_score: float = 1.0,
) -> list[Candidate]:
    """Score Solana onchain pools with the same signals as the ranked
    scan, but filter by size instead of rank: onchain pools carry no
    market-cap rank, so "long tail" here means a small FDV
    (default <= $50M) with enough liquidity to be a real market
    (default >= $5k). Assets without a network tag are skipped."""
    candidates: list[Candidate] = []
    for asset in assets:
        if asset.network is None:
            continue
        fdv = asset.fdv_usd if asset.fdv_usd is not None \
            else asset.market_cap
        if fdv is not None and fdv > max_fdv_usd:
            continue
        if asset.liquidity_usd is not None \
                and asset.liquidity_usd < min_liquidity_usd:
            continue
        score, reasons = _score(asset)
        if score >= min_score and reasons:
            candidates.append(Candidate(asset=asset, score=score, reasons=reasons))
    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates[:top_n]
