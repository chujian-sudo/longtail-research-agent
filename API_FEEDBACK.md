# CoinMarketCap API — Developer Feedback

Notes from building the Long-Tail Asset Research Agent on the CMC API.
**Status: draft** — written from the official documentation and the
recorded response shapes while the live key integration is being
finalised. Sections marked _(to verify live)_ will be revised after the
first production calls.

## What worked well

- **One listings call is a whole research feed.** `/v1/cryptocurrency/
  listings/latest` returns rank, price, market cap, volume and
  1h/24h/7d percent changes in a single response. For an anomaly scanner
  that is exactly the right shape: no N+1 quote calls just to triage.
- **Consistent quote envelope.** `quote.<CURRENCY>` is structured the
  same way in listings, quotes and global-metrics responses, so one
  parser handles all three endpoints.
- **Sensible error envelope.** `status.error_code` / `error_message`
  made it trivial to surface clean, user-facing errors instead of stack
  traces.
- **Credit model is predictable.** Listings cost scales with `limit`,
  which makes it easy to budget a scan: we pull 500 listings per scan
  and cache aggressively.

## Where it got in the way

- **Percent-change windows are fixed.** Listings give 1h/24h/7d/30d
  changes but no way to ask for a custom window (e.g. 4h), and no
  volume-change baseline per asset beyond `volume_change_24h` in some
  plans — anomaly detection would love a "volume vs 30d average" field.
  _(to verify live which fields the hackathon tier actually returns)_
- **Pagination is start/limit, not cursor-based.** Fine at 500 rows,
  but a `start=4501` style deep page feels fragile; a cursor or at
  least a documented max `limit` per plan tier would help.
- **Credit accounting is only visible after the fact.** The response
  carries `status.credit_count`, but there is no cheap "estimate this
  call" or remaining-credits header, so clients must track spend
  themselves. A `X-CMC-Credits-Remaining` style header would be great
  for agents that decide autonomously how deep to scan.
- **Quotes-by-symbol ambiguity.** `/v2/cryptocurrency/quotes/latest`
  with `symbol=` can return multiple assets sharing a ticker; the array
  shape differs from the single-asset shape, which is easy to get wrong
  on the first integration. (We handle both, but it cost a test case.)
- **Docs examples vs. live fields.** A few fields shown in docs
  examples (e.g. `fully_diluted_market_cap` in quotes) are not listed
  in every endpoint's field table, so it is not obvious which plan
  tiers include them. _(to verify live)_

## What we built around it

- A **disk cache with a 300s TTL** in front of every endpoint: repeated
  scans within a briefing session cost zero extra credits.
- A **source-agnostic core**: CMC payloads are normalised into one
  internal model, so the same scanner also runs on CoinGecko data —
  which made field-shape differences between providers very visible,
  and CMC's single-call listings feed compared favourably.

## Wishlist

1. Volume-vs-average and custom percent-change windows in listings.
2. A credits-remaining response header.
3. Cursor pagination for listings.
4. A first-class "recently anomalous" sort order — CMC already computes
   the inputs; surfacing gainers/losers by *rank band* (e.g. only
   rank 100–1000) server-side would save clients a full-market pull.
