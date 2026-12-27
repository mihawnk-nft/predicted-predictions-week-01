"""Pure strategy logic for predicted-predictions-week-01 (stdlib only, no I/O).

"Steady Favorite": diversified small stakes in liquid favourite contracts
(price 0.65-0.92 on either the YES or the NO side), held for mark-to-market
drift, with hard exits that truncate the left tail. Annualised
MPPM(gamma=10) punishes a volatile losing day far more than it rewards a
lottery day, so the design targets many small, weakly correlated positions
instead of a few binary coin flips:

- Universe: open Polymarket contracts ending at least a day after the race
  deadline (no resolution jump inside the window), tight book
  (spread <= 0.03), favourite side priced 0.65-0.92. Longshots are never
  bought: the favourite-longshot bias is the one documented, persistent
  mispricing in prediction markets, and it favours the favourite side.
- Entry timing: skip a favourite that is actively falling (fast EMA well
  below slow EMA); a broken thesis is not averaged down.
- Sizing: equal-weight target ~3.5% of equity per contract, at most 16
  contracts, gross cap 56% of equity, single order far below the venue's
  25%-of-equity cap. Remaining cash is deliberate: it dampens every daily
  split, which is exactly what gamma=10 rewards.
- Exits: catastrophic stop only (0.15 below entry or under 0.45 — Monte
  Carlo shows tight stops sell mean-reverting noise and pay spread for it);
  take profit at 0.97. No forced flatten: open contracts count at mark at
  the deadline, selling would pay the spread for nothing. No new entries
  in the final 24 hours (spread with no time to converge).
- Overlays: halve target exposure after a -1% day, halve again after a
  -2% week. A second bad split is what gamma=10 punishes most.
- Fill gate: >= 10 window fills and >= 80% tagged orders are hard gates.
  Sixteen opening buys clear the fill gate on day one; a pacing fallback
  adds small round-trips late in the week only if fills are behind pace.
"""

from __future__ import annotations

import base64
import hashlib
import math
import re
from dataclasses import dataclass

# Race window (UTC epoch seconds): 2026-12-26T23:47Z .. 2027-01-02T23:47Z.
RACE_START = 1798328820.0
RACE_END = 1798933620.0
DAY_SEC = 86_400.0

# Universe filters.
MIN_PRICE = 0.65
MAX_PRICE = 0.92
MAX_SPREAD = 0.03
MIN_DAYS_TO_END = 8.0  # picked on any race day, the contract ends after it

# Sizing.
TARGET_FRAC = 0.035  # per contract, fraction of equity
MAX_POSITIONS = 16
GROSS_CAP = 0.56
REBALANCE_BAND = 0.015  # ignore deltas below 1.5% of equity (fee control)
MIN_ORDER_FRAC = 0.004

# Exits.
STOP_DROP = 0.15  # catastrophic only: tight stops sell mean-reverting noise
STOP_FLOOR = 0.45  # thesis broken, not a dip
TAKE_PROFIT = 0.97
NO_ENTRY_BEFORE_END_SEC = 24 * 3600.0  # late entry pays spread, no time to converge

# Entry timing: fast EMA may lag slow EMA by at most this (absolute price).
MAX_EMA_LAG = 0.02

# Overlays.
DAY_STOP = -0.01
WEEK_STOP = -0.02

# Fill pacing fallback.
FILL_TARGET = 14  # tagged orders aimed for; gate is 10 fills
PACE_FRACTION = 0.7  # start pacing round-trips after 70% of the window

COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")
TAG_RE = re.compile(r"^mf1\.[0-9a-f]{8}\.[0-9]+$")
NONCE_RE = re.compile(r"^mf1:[a-z2-7]{40}$")


def compute_bind_nonce(slug: str, makefun_account_id: str, agent_id: str) -> str:
    """44-char bind nonce: mf1: + first 40 of lowercase unpadded base32(sha256(...))."""
    preimage = f"makefun predicted bind v1\n{slug}\n{makefun_account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest()).decode().rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def order_tag(commit8: str, n: int) -> str:
    if not COMMIT8_RE.match(commit8):
        raise ValueError("commit8 must be 8 lowercase hex chars")
    if n < 1:
        raise ValueError("order counter starts at 1")
    return f"mf1.{commit8}.{n}"


def mppm(daily_returns: list[float], gamma: float = 10.0, periods_per_year: int = 365) -> float:
    """Annualised Manipulation-Proof Performance Measure (rf = 0)."""
    if not daily_returns:
        return 0.0
    if any(1.0 + r <= 0.0 for r in daily_returns):
        return -100.0
    t = len(daily_returns)
    mean_g = sum((1.0 + r) ** (1.0 - gamma) for r in daily_returns) / t
    return max(-100.0, (periods_per_year / (1.0 - gamma)) * math.log(mean_g))


def max_drawdown(equities: list[float]) -> float:
    peak = 0.0
    worst = 0.0
    for e in equities:
        peak = max(peak, e)
        if peak > 0:
            worst = max(worst, 1.0 - e / peak)
    return worst


@dataclass
class Contract:
    symbol: str
    price: float  # mid of best bid/ask, in (0, 1)
    spread: float
    volume24hr: float
    ends_at: float  # epoch seconds
    market_key: str = ""  # groups YES/NO of one market; only one side is held


def eligible(c: Contract, now: float) -> bool:
    return (
        MIN_PRICE <= c.price <= MAX_PRICE
        and c.spread <= MAX_SPREAD
        and c.ends_at >= now + MIN_DAYS_TO_END * DAY_SEC
        and c.ends_at > RACE_END + DAY_SEC
    )


def select_universe(contracts: list[Contract], now: float, held: set[str]) -> list[Contract]:
    """Rank eligible favourites by volume; one side per market; held ones stay."""
    ranked = sorted(
        (c for c in contracts if eligible(c, now) or c.symbol in held),
        key=lambda c: c.volume24hr,
        reverse=True,
    )
    picked: list[Contract] = []
    seen_markets: set[str] = set()
    for c in ranked:
        key = c.market_key or c.symbol
        if key in seen_markets and c.symbol not in held:
            continue
        seen_markets.add(key)
        picked.append(c)
        if len(picked) >= MAX_POSITIONS:
            break
    return picked


def ema(values: list[float], span: int) -> float:
    if not values:
        return 0.0
    alpha = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = alpha * v + (1.0 - alpha) * out
    return out


def entry_ok(price_history: list[float]) -> bool:
    """True unless the favourite is actively falling (needs a few samples)."""
    if len(price_history) < 6:
        return True
    return ema(price_history, 4) >= ema(price_history, 12) - MAX_EMA_LAG


def exposure_scale(day_return: float, week_return: float) -> float:
    scale = 1.0
    if day_return <= DAY_STOP:
        scale *= 0.5
    if week_return <= WEEK_STOP:
        scale *= 0.5
    return scale


def target_fracs(
    symbols: list[str], day_return: float = 0.0, week_return: float = 0.0
) -> dict[str, float]:
    """Equal-weight target fraction of equity per symbol, gross-capped."""
    if not symbols:
        return {}
    scale = exposure_scale(day_return, week_return)
    each = min(TARGET_FRAC, GROSS_CAP / len(symbols)) * scale
    return {s: each for s in symbols}


def exit_reason(price: float, entry_price: float | None, now: float) -> str | None:
    # No forced flatten: open contracts count at mark at the deadline, and
    # selling into the book would pay the spread for nothing.
    if price >= TAKE_PROFIT:
        return "take-profit"
    if price < STOP_FLOOR:
        return "no-longer-favourite"
    if entry_price is not None and price <= entry_price - STOP_DROP:
        return "stop-drop"
    return None


def fills_behind_pace(orders_submitted: int, now: float) -> bool:
    """Fallback pacing: only late in the window and only if behind target."""
    if now < RACE_START or now > RACE_END:
        return False
    elapsed = (now - RACE_START) / (RACE_END - RACE_START)
    if elapsed < PACE_FRACTION:
        return False
    expected = FILL_TARGET * elapsed
    return orders_submitted < expected
