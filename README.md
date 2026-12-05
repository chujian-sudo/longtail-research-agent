# Long-Tail Asset Research Agent

An AI research agent that watches the **long tail** of the crypto market —
assets ranked roughly #100–#1000 by market cap — and flags the ones that
suddenly behave abnormally: sharp price moves, volume spikes relative to
their small market caps, or short-term momentum that reverses the weekly
trend. For every flag it produces a structured Markdown research brief
explaining *what* moved and *why it was flagged*, with explicit risk notes.

Built for the **CoinMarketCap API Hackathon** (AI Agents & Automation
track) on DoraHacks, on top of the CoinMarketCap API. The data layer is
source-agnostic: the same agent core also runs on CoinGecko data (used by
the Superteam "Long Tail" build), so the research logic is written once
and reused across data providers.

> **Disclaimer:** This tool generates automated research summaries for
> information only. It is **not financial advice** and never recommends
> buying or selling any asset.

## What it does

1. **Scan** — pulls ranked listings, scores long-tail assets on four
   transparent signals (24h price shock, volume/market-cap turnover,
   1h momentum, 7d trend reversal) and ranks the most anomalous ones,
   each with human-readable reasons.
2. **Brief** — generates a Markdown brief per asset: key data, a
   plain-language reading of the numbers, and risk notes.
3. **Overview** — market-wide snapshot (total market cap, volume,
   BTC/ETH dominance) for context.
4. **MCP server** — exposes all of the above as Model Context Protocol
   tools, so any MCP-compatible LLM client can drive the agent directly.

## Architecture

```
            +-------------------+        +--------------------+
            |   CoinMarketCap   |        |      CoinGecko     |
            |  pro-api.cmc.com  |        | api.coingecko.com  |
            +---------+---------+        +---------+----------+
                      |                            |
              adapters/cmc.py              adapters/coingecko.py
                      |        (disk cache, TTL)   |
                      +-------------+--------------+
                                    |
                          core/models.py  (unified Asset /
                                           GlobalMetrics dataclasses)
                                    |
                +-------------------+-------------------+
                |                                       |
        core/scanner.py                         core/briefing.py
        (anomaly scoring,                       (Markdown research
         long-tail filter)                       brief generator)
                |                                       |
                +-------------------+-------------------+
                                    |
                    +---------------+---------------+
                    |                               |
             agent_cli.py                    mcp_server.py
             (human CLI)                     (MCP tools over stdio)
```

## Quick start

Requirements: Python 3.10+. Uses only the standard library plus
`requests` if available (falls back to `urllib` automatically).

```bash
# 1. Get a free CoinMarketCap API key: https://coinmarketcap.com/api/
# 2. Export it (never commit it - see .env.example):
export CMC_API_KEY=<your key>

# 3. Run the agent
python agent_cli.py scan --source cmc --top 10
python agent_cli.py brief AXM --source cmc
python agent_cli.py overview --source cmc

# CoinGecko source needs no key:
python agent_cli.py scan --source coingecko --top 10

# Offline demo on recorded sample data (no key, no network):
python agent_cli.py scan --source mock --top 5
python tests/run_offline_test.py   # full self-test, writes example_output.md
```

API responses are cached on disk under `cache/` (default TTL 300s,
`--cache-ttl` to change) to conserve CMC credits and respect rate limits.

## MCP server

```bash
python mcp_server.py   # speaks JSON-RPC 2.0 over stdio
```

| Tool | Arguments | Returns |
|---|---|---|
| `scan_longtail` | `source` (`cmc`/`coingecko`/`mock`), `limit` | Markdown anomaly-scan brief |
| `get_briefing` | `symbol`, `source` | Markdown single-asset brief |
| `market_overview` | `source` | Markdown market overview |

Example MCP client config (Claude Desktop / Cursor style):

```json
{
  "mcpServers": {
    "longtail-research-agent": {
      "command": "python",
      "args": ["mcp_server.py"],
      "env": { "CMC_API_KEY": "<your key>" }
    }
  }
}
```

## CoinMarketCap API endpoints used

| Endpoint | Used for |
|---|---|
| `GET /v1/cryptocurrency/listings/latest` | Ranked listings feed for the long-tail scan |
| `GET /v2/cryptocurrency/quotes/latest` | Single/multi-asset quotes for deep-dive briefs |
| `GET /v1/global-metrics/quotes/latest` | Market-wide context (total cap, dominance) |

Authentication: `X-CMC_PRO_API_KEY` header, key read from the
`CMC_API_KEY` environment variable. See `API_FEEDBACK.md` for notes on
working with the API.

## Project layout

```
core/          Source-agnostic agent core (models, scanner, briefing)
adapters/      cmc.py / coingecko.py + shared disk cache
sources.py     Source assembly ("cmc" | "coingecko" | "mock")
agent_cli.py   Command-line interface
mcp_server.py  Minimal MCP server (stdio, hand-rolled JSON-RPC)
tests/         CMC-format fixtures + offline self-test
example_output.md  Real output generated from sample fixtures
```

## Sample output

`example_output.md` in this repo is generated by the offline self-test
from recorded CMC-format sample fixtures — it shows exactly what the
scan, asset and overview briefs look like.

## License

MIT (hackathon project).
