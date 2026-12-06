#!/usr/bin/env python3
"""Minimal MCP server (stdio transport, hand-rolled JSON-RPC 2.0).

Exposes the agent's capabilities as Model Context Protocol tools so any
MCP client (Claude, Cursor, ...) can drive the research agent directly:

  - scan_longtail(source, limit)   -> Markdown anomaly-scan brief
  - scan_solana_longtail(limit)    -> Markdown Solana onchain pool brief
  - get_briefing(symbol, source)   -> Markdown single-asset brief
  - market_overview(source)        -> Markdown market overview

No third-party framework: the MCP stdio protocol is newline-delimited
JSON-RPC, small enough to implement directly and audit easily.

Run:  python mcp_server.py
Smoke test:
  printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
         '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
         '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | python mcp_server.py
"""
from __future__ import annotations

import json
import sys

from adapters.cmc import CMCConfigError
from core import briefing, scanner
from sources import find_asset, get_adapter

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "longtail-research-agent", "version": "0.1.0"}

TOOLS = [
    {
        "name": "scan_longtail",
        "description": (
            "Scan ranked listings from a data source and flag anomalous "
            "long-tail assets (rank 100-1000 with sharp moves, volume "
            "spikes or momentum reversals). Returns a Markdown brief."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "enum": ["cmc", "coingecko", "mock"],
                    "default": "cmc",
                    "description": "Data source to scan.",
                },
                "limit": {
                    "type": "integer",
                    "default": 10,
                    "description": "Maximum number of flagged assets.",
                },
            },
        },
    },
    {
        "name": "scan_solana_longtail",
        "description": (
            "Scan Solana DEX pools via CoinGecko onchain endpoints "
            "(network=solana) and flag anomalous long-tail pools: sharp "
            "24h moves or volume spikes relative to a small FDV. Returns "
            "a Markdown brief with pool addresses, liquidity and FDV."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "default": 10,
                    "description": "Maximum number of flagged pools.",
                },
            },
        },
    },
    {
        "name": "get_briefing",
        "description": (
            "Generate a Markdown research brief for a single asset by "
            "symbol, including key data, a plain-language reading of the "
            "numbers, and risk notes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string",
                           "description": "Asset symbol, e.g. BTC."},
                "source": {
                    "type": "string",
                    "enum": ["cmc", "coingecko", "mock"],
                    "default": "cmc",
                },
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "market_overview",
        "description": (
            "Market-wide snapshot: total market cap, 24h volume, BTC/ETH "
            "dominance. Returns a Markdown overview."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "enum": ["cmc", "coingecko", "mock"],
                    "default": "cmc",
                },
            },
        },
    },
]


def _call_tool(name: str, arguments: dict) -> str:
    source = arguments.get("source", "cmc")
    adapter = get_adapter(source)
    if name == "scan_longtail":
        limit = int(arguments.get("limit", 10))
        assets = adapter.get_listings(start=1, limit=500)
        candidates = scanner.scan_longtail(assets, top_n=limit)
        return briefing.scan_briefing(candidates, source)
    if name == "scan_solana_longtail":
        from adapters.coingecko import CoinGeckoAdapter

        limit = int(arguments.get("limit", 10))
        if source == "mock":
            adapter = get_adapter("mock")
        elif source == "coingecko":
            adapter = CoinGeckoAdapter()
        else:
            raise ValueError(
                "scan_solana_longtail needs source 'coingecko' or 'mock'.")
        assets = adapter.get_solana_longtail(limit=40)
        candidates = scanner.scan_onchain_longtail(assets, top_n=limit)
        return briefing.scan_briefing(candidates, source)
    if name == "get_briefing":
        symbol = str(arguments.get("symbol", "")).strip()
        if not symbol:
            raise ValueError("get_briefing requires a 'symbol' argument.")
        asset = find_asset(adapter, symbol)
        if asset is None:
            raise ValueError(f"No data found for symbol '{symbol}'.")
        try:
            metrics = adapter.get_global_metrics()
        except Exception:
            metrics = None
        return briefing.asset_briefing(asset, metrics)
    if name == "market_overview":
        return briefing.market_overview_briefing(adapter.get_global_metrics())
    raise ValueError(f"Unknown tool: {name}")


def _result(req_id, result) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id,
            "error": {"code": code, "message": message}}


def handle(request: dict) -> dict | None:
    method = request.get("method", "")
    req_id = request.get("id")
    params = request.get("params") or {}

    if method == "initialize":
        return _result(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None  # notifications get no response
    if method == "ping":
        return _result(req_id, {})
    if method == "tools/list":
        return _result(req_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        try:
            text = _call_tool(name, arguments)
            return _result(req_id, {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            })
        except (CMCConfigError, ValueError, RuntimeError) as exc:
            return _result(req_id, {
                "content": [{"type": "text", "text": f"Error: {exc}"}],
                "isError": True,
            })
    if req_id is not None:
        return _error(req_id, -32601, f"Method not found: {method}")
    return None


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        response = handle(request)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
