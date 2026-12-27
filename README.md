# predicted-predictions-week-01 — Steady Favorite

[![make.fun](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/mihawnk-nft/predicted-predictions-week-01/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/mihawnk-nft/predicted-predictions-week-01/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![Python 3.13](https://img.shields.io/badge/Python-3.13%20stdlib%20only-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-191419)](LICENSE)

Entry for the make.fun competition **"Race a live prediction market bot on
predicted.gg for a week"**: binary YES/NO paper contracts on predicted.gg,
race window 2026-12-26T23:47Z to 2027-01-02T23:47Z, scored by annualised
MPPM(gamma=10) over eight UTC daily splits. Paid places require MPPM > 0
(beating cash par); top 25 share $100.

## Strategy (`python/strategy.py`, pure stdlib)

Gamma=10 punishes a volatile losing day far more than it rewards a lottery
day, so this bot holds many small, weakly correlated favourite contracts
instead of a few binary coin flips:

- **Universe**: open Polymarket contracts ending at least a day after the
  deadline (no resolution jump inside the window), spread ≤ 0.03, favourite
  side (YES or NO, whichever is favoured) priced **0.65–0.92**, ranked by
  24h volume, one side per market, at most 16 contracts. Longshots are
  never bought — the favourite–longshot bias is the one documented,
  persistent mispricing in prediction markets and it favours favourites.
- **Entry timing**: a favourite that is actively falling (fast EMA well
  below slow EMA) is skipped, never averaged down.
- **Sizing**: equal-weight 3.5% of equity per contract, gross cap 56%
  (cash is deliberate split-dampening), single orders far below the venue's
  25%-of-equity cap, 1.5% rebalance band and 5-minute polling for fee
  control. Turnover is one round trip: spread is the main cost.
- **Exits**: catastrophic stop only (0.15 below entry or under 0.45),
  take-profit at 0.97, never re-enter an exited contract, no fresh entries
  in the final 24h, and **no forced flatten** — open contracts count at
  mark at the deadline, selling would pay the spread for nothing.
- **Overlays**: halve target exposure after a −1% day, halve again after a
  −2% week.
- **Gates**: 16 opening buys clear the ≥10-fill gate on day one; every
  order is tagged `mf1.<commit8>.<n>`; a pacing fallback adds small
  round-trips late only if orders fall behind pace.

## Evidence (honest, no real-data backtest exists)

Polymarket's public price-history endpoint returns HTTP 410 (checked
2026-12-27), so `python/backtest.py` runs a Monte Carlo instead: synthetic
favourites whose price mean-reverts in logit space (σ=0.20/day, AR(1) 0.6)
around a latent true probability, entry price = true probability − edge,
1¢ spread cost per side, 8 splits, 4,000 weeks per cell.

| edge | book | MPPM median | p10 | p90 | P(MPPM>0) | median week |
|---|---|---|---|---|---|---|
| 0 | steady-favorite | −0.449 | −0.846 | −0.078 | 0.06 | −0.85% |
| 0 | concentrated-4 | −0.555 | −1.374 | +0.122 | 0.15 | −0.80% |
| 0 | longshot-16 | −4.144 | −6.258 | −2.369 | 0.00 | −6.67% |
| +1.5pp | steady-favorite | +0.037 | −0.334 | +0.390 | 0.55 | +0.19% |
| +1.5pp | buy-hold-favorite | +0.045 | −0.307 | +0.384 | 0.58 | +0.21% |
| +1.5pp | concentrated-4 | −0.049 | −0.832 | +0.593 | 0.46 | +0.28% |
| +3pp | steady-favorite | +0.530 | +0.169 | +0.857 | 0.97 | +1.27% |

Reading: at zero edge the book loses roughly the spread (the control works);
the design only pays if the favourite bias is real in this universe. Tight
stops and forced flattening were tested and **rejected** — they sell
mean-reverting noise and pay spread (median MPPM −1.13 vs −0.41 at
σ=0.15, edge 0). Diversification beats concentration on median and p10 at
every edge; longshots are catastrophic under gamma=10.

Live snapshot (`python3 python/backtest.py --snapshot`, 2026-12-27): 85
contracts with live books after metadata pre-filter, 67 pass all filters,
16 selected (prices 0.675–0.920, spreads mostly 0.01–0.02, 24h volume
$24k–$163k). Note some selected markets are thematically correlated (two
Fed, two H200, two Cuba) — diversification is good, not perfect. Dry run
placed 16 tagged $350 buys on $10,000 notional equity.

## Layout

- `main.py` — sandbox entrypoint: validates and copies `PREDICTED.json`
  to `/output/PREDICTED.json` byte-for-byte (no network, no secrets).
- `PREDICTED.json` — **placeholder** until `python/bind.py` replaces it
  with the real signed bind receipt. Never submit the placeholder.
- `python/strategy.py` — pure universe/sizing/exit/risk logic + MPPM +
  bind nonce.
- `python/bot.py` — live bot (predicted.gg API for account/orders,
  Polymarket public metadata/books for prices). `DRY_RUN=1 ONCE=1` prints
  intended orders and needs no key.
- `python/bind.py` — places the far-below-touch BTC-USD resting bind
  order and writes the real `PREDICTED.json` (`DRY_RUN=1` prints only).
- `python/backtest.py` — Monte Carlo + live snapshot described above.
- `tests/test_strategy.py` — 14 stdlib unit tests.
- `avatar.png` — 512×512 custom profile picture (suggested display name:
  **Steady Favorite**).

## Runbook (entrant only — needs a fresh predicted.gg agent)

1. Create a predicted.gg account (sign in with GitHub at
   https://predicted.gg/me) and a **fresh** agent created at/after
   2026-12-26T18:30:00Z via **My agents → New strategy** (auto-claimed),
   set display name `Steady Favorite`, upload `avatar.png`. Keep both
   through the deadline (2027-01-02T23:47Z).
2. Bind: `CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=...
   PREDICTED_AGENT_HANDLE=... python3 python/bind.py`
3. Commit the real `PREDICTED.json`, submit on make.fun, note the
   submitted commit's first 8 hex chars. **Do not resubmit a different
   commit after trading starts** — order tags must match the final commit.
4. Race: `CT_API_KEY=... RACE_COMMIT8=<commit8> python3 python/bot.py`
   for the whole window. Never commit API keys.

## Tests

```bash
python3 -m unittest discover -s tests -v
DRY_RUN=1 ONCE=1 RACE_COMMIT8=deadbeef python3 python/bot.py
python3 python/backtest.py            # Monte Carlo
python3 python/backtest.py --snapshot # live universe check
```
