"""Honest offline evaluation for Steady Favorite (stdlib only).

Polymarket's public price-history endpoint no longer serves history
(HTTP 410 when checked 2026-12-27), so there is no real-data backtest to
run. Instead:

1. Monte Carlo (default): synthetic favourite contracts whose market price
   mean-reverts in logit space around a latent true probability. The only
   edge modelled is the favourite-longshot bias: entry price = true
   probability - edge, for edge in {0, +1.5pp, +3pp}. At edge 0 the
   strategy should score ~cash minus spread costs; that is the control.
   Compares Steady Favorite (stops/take-profit/flatten) against buy-and-
   hold favourites, a concentrated 4-contract book, and a longshot book.
2. Snapshot (--snapshot): live Polymarket metadata + books, counting how
   many contracts pass the strategy filters right now. Read-only, no key.

Assumptions are stated, not hidden: 16 contracts, entry 0.60-0.92, daily
logit noise sigma 0.20 with AR(1) 0.6, spread cost 1c on entry/exit
(open contracts count at mark on the last split, as at the deadline), 8 splits.
"""

from __future__ import annotations

import argparse
import math
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as st  # noqa: E402

SPLITS = 8
SPREAD_COST = 0.01  # per side, absolute price


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def logit(p: float) -> float:
    return math.log(p / (1.0 - p))


def simulate_book(rng: random.Random, n: int, frac_each: float, edge: float,
                  price_lo: float, price_hi: float, use_exits: bool) -> list[float]:
    """Daily portfolio returns over SPLITS splits for one synthetic week."""
    equity = 1.0
    daily: list[float] = []
    # Each position: [entry_price, qty_fraction_of_start_equity, logit_noise, true_q, open]
    positions = []
    for _ in range(n):
        p = rng.uniform(price_lo, price_hi)
        q = min(0.98, max(0.02, p + edge))
        qty = frac_each / (p + SPREAD_COST)  # contracts per unit equity
        positions.append([p, qty, logit(p) - logit(q), q, True])
    cash = 1.0 - sum(frac_each for _ in positions)
    for day in range(SPLITS):
        prev = equity
        value = cash
        for pos in positions:
            entry, qty, noise, q, is_open = pos
            if not is_open:
                continue
            noise = 0.6 * noise + rng.gauss(0.0, 0.20 * math.sqrt(1 - 0.36))
            pos[2] = noise
            price = sigmoid(logit(q) + noise)
            last_day = day == SPLITS - 1
            reason = None
            if use_exits:
                reason = st.exit_reason(price, entry, st.RACE_END if last_day else st.RACE_START)
            if reason and not last_day:
                cash += qty * max(0.0, price - SPREAD_COST)
                pos[4] = False
            else:
                value += qty * price
        equity = value if any(p[4] for p in positions) else cash
        daily.append(equity / prev - 1.0)
    return daily


def run_mc(trials: int, seed: int) -> None:
    books = {
        "steady-favorite": dict(n=16, frac_each=st.TARGET_FRAC, price_lo=0.65,
                                price_hi=0.92, use_exits=True),
        "buy-hold-favorite": dict(n=16, frac_each=st.TARGET_FRAC, price_lo=0.65,
                                  price_hi=0.92, use_exits=False),
        "concentrated-4": dict(n=4, frac_each=0.14, price_lo=0.65,
                               price_hi=0.92, use_exits=True),
        "longshot-16": dict(n=16, frac_each=st.TARGET_FRAC, price_lo=0.08,
                            price_hi=0.25, use_exits=True),
    }
    for edge in (0.0, 0.015, 0.03):
        print(f"\nedge = {edge:+.3f} (entry price vs true probability), {trials} weeks")
        for name, kw in books.items():
            rng = random.Random(seed)
            eff_edge = -edge if name == "longshot-16" else edge
            scores, totals = [], []
            for _ in range(trials):
                rets = simulate_book(rng, edge=eff_edge, **kw)
                scores.append(st.mppm(rets))
                totals.append(math.prod(1.0 + r for r in rets) - 1.0)
            scores.sort()
            print(f"  {name:18s} MPPM median {statistics.median(scores):+.3f} "
                  f"p10 {scores[trials // 10]:+.3f} p90 {scores[9 * trials // 10]:+.3f} "
                  f"P(MPPM>0) {sum(s > 0 for s in scores) / trials:.2f} "
                  f"median week {statistics.median(totals):+.3%}")


def run_snapshot() -> None:
    import time
    import bot  # local module; public endpoints only, no key needed

    now = time.time()
    contracts = bot.public_contracts()
    eligible = [c for c in contracts if st.eligible(c, now)]
    universe = st.select_universe(contracts, now, set())
    print(f"contracts with live books: {len(contracts)}")
    print(f"pass strategy filters:     {len(eligible)}")
    print(f"selected universe:         {len(universe)}")
    for c in universe:
        print(f"  {c.symbol[:58]:58s} price {c.price:.3f} spread {c.spread:.3f} "
              f"vol24 ${c.volume24hr:,.0f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=4000)
    ap.add_argument("--seed", type=int, default=20261227)
    ap.add_argument("--snapshot", action="store_true")
    args = ap.parse_args()
    if args.snapshot:
        run_snapshot()
    else:
        run_mc(args.trials, args.seed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
