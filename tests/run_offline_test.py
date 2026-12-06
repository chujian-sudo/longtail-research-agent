#!/usr/bin/env python3
"""Offline self-test: full pipeline on recorded CMC-format fixtures.

No network, no API key. Exercises:
  1. CMC payload parsing (listings / quotes / global metrics)
  2. Long-tail scanner (inclusion + exclusion rules)
  3. Briefing generation (scan / single-asset / market overview)
  4. MCP server protocol over stdio (initialize, tools/list, tools/call)
  5. CLI end-to-end with --source mock
  6. Solana onchain (CoinGecko /onchain, network=solana): pool parsing,
     onchain scanner (FDV / liquidity filters), --onchain CLI and the
     scan_solana_longtail MCP tool

Writes the generated briefs to ../example_output.md as living proof of
what the agent produces, and prints PASS/FAIL lines. Exit code 0 = all
checks passed.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from adapters.cmc import CMCAdapter  # noqa: E402
from adapters.coingecko import CoinGeckoAdapter  # noqa: E402
from core import briefing, scanner  # noqa: E402
from sources import MockAdapter  # noqa: E402

FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f" - {detail}" if detail else ""))
    if not ok:
        FAILURES.append(label)


def load_fixture(name: str):
    with open(os.path.join(ROOT, "tests", "fixtures", name),
              encoding="utf-8") as fh:
        return json.load(fh)


def main() -> int:
    # 1. Parsing ------------------------------------------------------------
    listings = CMCAdapter.parse_listings(load_fixture("cmc_listings.json"))
    check("parse listings", len(listings) == 9, f"{len(listings)} assets")
    btc = next(a for a in listings if a.symbol == "BTC")
    check("parse fields (BTC)", btc.rank == 1 and btc.price is not None
          and btc.turnover is not None)

    quotes = CMCAdapter.parse_quotes(load_fixture("cmc_quotes.json"))
    check("parse quotes", len(quotes) == 1 and quotes[0].symbol == "AXM")

    metrics = CMCAdapter.parse_global_metrics(load_fixture("cmc_global.json"))
    check("parse global metrics",
          metrics.total_market_cap == 3408000000000
          and metrics.btc_dominance == 57.1)

    # 2. Scanner -------------------------------------------------------------
    candidates = scanner.scan_longtail(listings, top_n=10)
    flagged = {c.asset.symbol for c in candidates}
    check("scanner flags anomalous long-tail assets",
          {"AXM", "ZLT", "NOCX", "ORBL"} <= flagged, f"flagged={sorted(flagged)}")
    check("scanner excludes blue chips (rank < 100)",
          "BTC" not in flagged and "ETH" not in flagged)
    check("scanner excludes rank 95 (below rank_min)", "MRDP" not in flagged)
    check("scanner excludes rank 1200 (above rank_max)", "DUSTX" not in flagged)
    check("scanner excludes quiet asset (score too low)", "PALE" not in flagged)
    check("scanner results sorted by score",
          [c.score for c in candidates] ==
          sorted((c.score for c in candidates), reverse=True))
    check("every candidate carries reasons",
          all(c.reasons for c in candidates))

    # 3. Briefings -----------------------------------------------------------
    adapter = MockAdapter()
    scan_md = briefing.scan_briefing(
        scanner.scan_longtail(adapter.get_listings(limit=500)), "mock")
    asset_md = briefing.asset_briefing(adapter.get_quotes(["AXM"])[0],
                                       adapter.get_global_metrics())
    overview_md = briefing.market_overview_briefing(
        adapter.get_global_metrics())
    for label, md in [("scan", scan_md), ("asset", asset_md),
                      ("overview", overview_md)]:
        check(f"{label} briefing has disclaimer",
              "not financial advice" in md)
    check("scan briefing mentions top candidate", "Axiom Protocol" in scan_md)
    check("asset briefing has key-data table", "Market cap" in asset_md)

    # 4. MCP server over stdio ----------------------------------------------
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "scan_longtail",
                    "arguments": {"source": "mock", "limit": 3}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "market_overview",
                    "arguments": {"source": "mock"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "scan_solana_longtail",
                    "arguments": {"source": "mock", "limit": 3}}},
    ]
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "mcp_server.py")],
        input="\n".join(json.dumps(r) for r in requests) + "\n",
        capture_output=True, text=True, cwd=ROOT, timeout=60)
    responses = [json.loads(line) for line in proc.stdout.splitlines()
                 if line.strip()]
    by_id = {r.get("id"): r for r in responses}
    check("mcp initialize", by_id.get(1, {}).get("result", {})
          .get("serverInfo", {}).get("name") == "longtail-research-agent")
    tool_names = {t["name"] for t in
                  by_id.get(2, {}).get("result", {}).get("tools", [])}
    check("mcp tools/list",
          tool_names == {"scan_longtail", "scan_solana_longtail",
                         "get_briefing", "market_overview"},
          f"tools={sorted(tool_names)}")
    scan_text = (by_id.get(3, {}).get("result", {}).get("content", [{}])[0]
                 .get("text", ""))
    check("mcp tools/call scan_longtail (mock)",
          "Long-Tail Anomaly Scan" in scan_text
          and by_id[3]["result"].get("isError") is False)
    overview_text = (by_id.get(4, {}).get("result", {}).get("content", [{}])[0]
                     .get("text", ""))
    check("mcp tools/call market_overview (mock)",
          "Market Overview" in overview_text)
    solana_text = (by_id.get(5, {}).get("result", {}).get("content", [{}])[0]
                   .get("text", ""))
    check("mcp tools/call scan_solana_longtail (mock)",
          "Solana onchain details" in solana_text
          and by_id[5]["result"].get("isError") is False)

    # 5. CLI end-to-end -------------------------------------------------------
    cli = subprocess.run(
        [sys.executable, os.path.join(ROOT, "agent_cli.py"),
         "scan", "--source", "mock", "--top", "3"],
        capture_output=True, text=True, cwd=ROOT, timeout=60)
    check("cli scan --source mock", cli.returncode == 0
          and "Axiom Protocol" in cli.stdout)

    cli_no_key = subprocess.run(
        [sys.executable, os.path.join(ROOT, "agent_cli.py"),
         "scan", "--source", "cmc"],
        capture_output=True, text=True, cwd=ROOT, timeout=60,
        env={k: v for k, v in os.environ.items() if k != "CMC_API_KEY"})
    check("cli without CMC_API_KEY fails cleanly (no traceback)",
          cli_no_key.returncode == 2
          and "CMC_API_KEY is not set" in cli_no_key.stderr
          and "Traceback" not in cli_no_key.stderr)

    # 6. Solana onchain ------------------------------------------------------
    pools = CoinGeckoAdapter.parse_onchain_pools(
        load_fixture("coingecko_solana_pools.json"))
    check("parse solana pools", len(pools) == 5, f"{len(pools)} pools")
    nova = next(a for a in pools if a.symbol == "NOVA")
    check("parse pool fields (NOVA)",
          nova.network == "solana"
          and nova.pool_address.startswith("NovaPool")
          and nova.token_address.startswith("NovaMint")
          and nova.dex_id == "raydium"
          and nova.liquidity_usd == 120000.0
          and nova.fdv_usd == 812340.0
          and nova.market_cap == 812340.0  # FDV stands in for market cap
          and nova.percent_change_24h == 38.2)
    sol_candidates = scanner.scan_onchain_longtail(pools, top_n=10)
    sol_flagged = {c.asset.symbol for c in sol_candidates}
    check("solana scanner flags anomalous pools",
          {"NOVA", "DIP"} <= sol_flagged, f"flagged={sorted(sol_flagged)}")
    check("solana scanner excludes quiet pool", "QUIET" not in sol_flagged)
    check("solana scanner excludes thin-liquidity pool",
          "THIN" not in sol_flagged)
    check("solana scanner excludes oversized FDV pool",
          "WHALE" not in sol_flagged)
    check("solana scanner skips non-onchain assets",
          scanner.scan_onchain_longtail(listings) == [])
    sol_md = briefing.scan_briefing(sol_candidates, "mock")
    check("solana briefing has onchain details section",
          "Solana onchain details" in sol_md
          and "Data: CoinGecko" in sol_md)
    check("solana asset briefing shows pool data",
          "Solana onchain data" in briefing.asset_briefing(nova))

    cli_sol = subprocess.run(
        [sys.executable, os.path.join(ROOT, "agent_cli.py"),
         "scan", "--source", "mock", "--onchain", "--top", "3"],
        capture_output=True, text=True, cwd=ROOT, timeout=60)
    check("cli scan --source mock --onchain", cli_sol.returncode == 0
          and "NOVA" in cli_sol.stdout
          and "Solana onchain details" in cli_sol.stdout)

    cli_bad = subprocess.run(
        [sys.executable, os.path.join(ROOT, "agent_cli.py"),
         "scan", "--source", "cmc", "--onchain"],
        capture_output=True, text=True, cwd=ROOT, timeout=60,
        env={k: v for k, v in os.environ.items() if k != "CMC_API_KEY"})
    check("cli --onchain with cmc rejected cleanly",
          cli_bad.returncode == 2 and "needs --source coingecko" in
          cli_bad.stderr)

    # Example output artifact -------------------------------------------------
    out_path = os.path.join(ROOT, "example_output.md")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("# Example Output (offline, sample data)\n\n")
        fh.write("Generated by `tests/run_offline_test.py` from recorded "
                 "CMC-format fixtures in `tests/fixtures/`. All figures are "
                 "invented sample data, not live market data.\n\n---\n\n")
        fh.write(scan_md)
        fh.write("\n---\n\n")
        fh.write(asset_md)
        fh.write("\n---\n\n")
        fh.write(overview_md)
        fh.write("\n---\n\n")
        fh.write("# Example Output: Solana Onchain Scan (offline, sample data)\n\n")
        fh.write("Generated from the recorded CoinGecko onchain-format "
                 "fixture `tests/fixtures/coingecko_solana_pools.json`. "
                 "All figures are invented sample data, not live market "
                 "data.\n\n---\n\n")
        fh.write(sol_md)
    check("example_output.md written", os.path.getsize(out_path) > 1000,
          f"{os.path.getsize(out_path)} bytes")

    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) FAILED: {FAILURES}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
