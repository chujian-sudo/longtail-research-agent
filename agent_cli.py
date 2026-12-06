#!/usr/bin/env python3
"""Command-line entry point for the Long-Tail Asset Research Agent.

Examples:
  python agent_cli.py scan --source cmc --top 10
  python agent_cli.py scan --source mock --top 5 --out scan.md
  python agent_cli.py scan --source coingecko --onchain --top 10
  python agent_cli.py brief AXM --source cmc
  python agent_cli.py overview --source coingecko
"""
from __future__ import annotations

import argparse
import sys

from adapters.cmc import CMCConfigError
from core import briefing, scanner
from sources import find_asset, get_adapter


def _emit(text: str, out: str | None) -> None:
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"Wrote {out}")
    else:
        print(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Long-Tail Asset Research Agent")
    parser.add_argument("--cache-ttl", type=int, default=300,
                        help="API response cache TTL in seconds (default 300)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan for anomalous long-tail assets")
    p_scan.add_argument("--source", default="cmc",
                        choices=["cmc", "coingecko", "mock"])
    p_scan.add_argument("--top", type=int, default=10)
    p_scan.add_argument("--rank-min", type=int, default=100)
    p_scan.add_argument("--rank-max", type=int, default=1000)
    p_scan.add_argument("--limit", type=int, default=500,
                        help="How many ranked listings to pull (default 500)")
    p_scan.add_argument("--onchain", action="store_true",
                        help="Scan Solana DEX pools via CoinGecko onchain "
                             "endpoints (network=solana) instead of ranked "
                             "listings; only with --source coingecko/mock")
    p_scan.add_argument("--out", default=None)

    p_brief = sub.add_parser("brief", help="Deep-dive brief for one asset")
    p_brief.add_argument("symbol")
    p_brief.add_argument("--source", default="cmc",
                         choices=["cmc", "coingecko", "mock"])
    p_brief.add_argument("--out", default=None)

    p_over = sub.add_parser("overview", help="Market-wide overview")
    p_over.add_argument("--source", default="cmc",
                        choices=["cmc", "coingecko", "mock"])
    p_over.add_argument("--out", default=None)

    args = parser.parse_args(argv)

    try:
        adapter = get_adapter(args.source, cache_ttl=args.cache_ttl)
        if args.command == "scan":
            if args.onchain:
                if args.source not in ("coingecko", "mock"):
                    print("Error: --onchain needs --source coingecko "
                          "(or mock).", file=sys.stderr)
                    return 2
                assets = adapter.get_solana_longtail(limit=40)
                candidates = scanner.scan_onchain_longtail(
                    assets, top_n=args.top)
            else:
                assets = adapter.get_listings(start=1, limit=args.limit)
                candidates = scanner.scan_longtail(
                    assets, rank_min=args.rank_min, rank_max=args.rank_max,
                    top_n=args.top)
            _emit(briefing.scan_briefing(candidates, args.source), args.out)
        elif args.command == "brief":
            asset = find_asset(adapter, args.symbol)
            if asset is None:
                print(f"No data found for symbol '{args.symbol}'.",
                      file=sys.stderr)
                return 1
            try:
                metrics = adapter.get_global_metrics()
            except Exception:
                metrics = None
            _emit(briefing.asset_briefing(asset, metrics), args.out)
        elif args.command == "overview":
            metrics = adapter.get_global_metrics()
            _emit(briefing.market_overview_briefing(metrics), args.out)
    except CMCConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # keep CLI output clean; no tracebacks for users
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
