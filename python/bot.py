"""Live bot for predicted-predictions-week-01 (Python 3.13, stdlib only).

Runs on the entrant's own machine during the race window
(2026-12-26T23:47Z .. 2027-01-02T23:47Z), tagging every order
mf1.<commit8>.<n>. Strategy logic lives in strategy.py ("Steady Favorite").

predicted.gg serves no market prices: contract metadata and books come from
Polymarket's public API (no key; its terms are the entrant's to read), while
account, positions, instruments and orders use https://api.predicted.gg.

Environment (never commit keys):
  CT_API_KEY        predicted.gg agent key (required unless DRY_RUN=1)
  RACE_COMMIT8      first 8 hex chars of the submitted commit SHA
  PREDICTED_API_URL default https://api.predicted.gg (CT_API_URL also read)
  POLL_INTERVAL_SEC default 300
  ONCE=1            one cycle and exit
  DRY_RUN=1         print intended orders; needs no key, uses public books
                    and a notional equity (DRY_EQUITY, default 10000)
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as st  # noqa: E402

USER_AGENT = "predicted-predictions-week-01-steady-favorite"
ASSET_CLASS = "prediction"
STATE_PATH = Path(os.environ.get("BOT_STATE_PATH", "bot_state.json"))


def fetch_json(url: str, payload: Any = None, api_key: str = "") -> Any:
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "Content-Type": "application/json",
               "User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        with urlopen(Request(url, data=data, headers=headers), timeout=30) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as exc:
        body = exc.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {url.split('?')[0]}: {body[:300]}") from exc


def contract_symbol(slug: str, side: str, token: str) -> str:
    """predicted.gg symbol for one side of a Polymarket market (starter scheme)."""
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = f"{name[: room - 9].rstrip('_')}_{digest}"
    return name + suffix


def gamma_markets(pages: int = 5) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for offset in range(0, pages * 100, 100):
        batch = fetch_json(
            "https://gamma-api.polymarket.com/markets?active=true&closed=false"
            f"&order=volume24hr&ascending=false&limit=100&offset={offset}")
        out += batch
        if len(batch) < 100:
            break
    return out


def fetch_books(tokens: list[str]) -> dict[str, tuple[float, float]]:
    books: dict[str, tuple[float, float]] = {}
    for i in range(0, len(tokens), 50):
        chunk = tokens[i:i + 50]
        for doc in fetch_json("https://clob.polymarket.com/books",
                              [{"token_id": t} for t in chunk]):
            bids = [float(x["price"]) for x in doc.get("bids") or []]
            asks = [float(x["price"]) for x in doc.get("asks") or []]
            if bids and asks:
                books[doc["asset_id"]] = (max(bids), min(asks))
    return books


def public_contracts() -> list[st.Contract]:
    """Favourite-side candidates from Polymarket metadata + live books."""
    # Pre-filter on gamma metadata (indicative prices) so books are fetched
    # only for plausible favourites ending after the race: a few dozen
    # tokens instead of a thousand.
    cands: list[tuple[dict[str, Any], str, str]] = []  # market, side, token
    for m in gamma_markets():
        tokens = m.get("clobTokenIds") or []
        if isinstance(tokens, str):
            tokens = json.loads(tokens)
        if not m.get("slug") or len(tokens) != 2 or not m.get("endDate"):
            continue
        try:
            ends = datetime.fromisoformat(m["endDate"].replace("Z", "+00:00")).timestamp()
            indicative = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
        except (ValueError, TypeError):
            continue
        if ends <= st.RACE_END + st.DAY_SEC or len(indicative) != 2:
            continue
        for side, token, px in zip(("YES", "NO"), tokens, indicative):
            if st.MIN_PRICE - 0.05 <= px <= st.MAX_PRICE + 0.03:
                cands.append((m, side, token))
    books = fetch_books([t for _, _, t in cands])
    contracts: list[st.Contract] = []
    for m, side, token in cands:
        if token not in books:
            continue
        bid, ask = books[token]
        contracts.append(st.Contract(
            symbol=contract_symbol(m["slug"], side, token),
            price=(bid + ask) / 2.0,
            spread=ask - bid,
            volume24hr=float(m.get("volume24hr") or 0.0),
            ends_at=datetime.fromisoformat(m["endDate"].replace("Z", "+00:00")).timestamp(),
            market_key=m["slug"],
        ))
    return contracts


def listed_symbols(base_url: str, api_key: str) -> set[str]:
    """Symbols predicted.gg actually lists as open/tradable (live mode only)."""
    out: set[str] = set()
    cursor = ""
    while True:
        path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=500"
        if cursor:
            path += f"&cursor={quote(cursor, safe='')}"
        page = fetch_json(base_url + path, api_key=api_key)
        out |= {i["symbol"] for i in page["items"]
                if i.get("tradable") and not i.get("close_only")}
        cursor = page.get("next_cursor") if page.get("has_more") else ""
        if not cursor:
            return out


class Bot:
    def __init__(self) -> None:
        self.dry = os.environ.get("DRY_RUN", "") == "1"
        self.base = (os.environ.get("PREDICTED_API_URL", "").strip()
                     or os.environ.get("CT_API_URL", "").strip()
                     or "https://api.predicted.gg").rstrip("/")
        self.key = os.environ.get("CT_API_KEY", "").strip()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
        if not self.dry and not self.key:
            raise RuntimeError("CT_API_KEY required (or DRY_RUN=1)")
        if not st.COMMIT8_RE.match(self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex chars of the submitted commit")
        self.poll = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "300")))
        self.seq = int(time.time())  # restarted bot never reuses a client_order_id
        self.orders_submitted = 0
        self.history: dict[str, deque[float]] = {}
        self.state: dict[str, Any] = {}
        if STATE_PATH.exists():
            try:
                self.state = json.loads(STATE_PATH.read_text())
            except (OSError, ValueError):
                self.state = {}
        self.entries: dict[str, float] = self.state.get("entries", {})
        self.exited: set[str] = set(self.state.get("exited", []))
        self.week_start_equity: float | None = self.state.get("week_start_equity")
        self.day_start_equity: float | None = self.state.get("day_start_equity")
        self.day_key: str = self.state.get("day_key", "")

    def save_state(self) -> None:
        STATE_PATH.write_text(json.dumps({
            "entries": self.entries, "exited": sorted(self.exited),
            "week_start_equity": self.week_start_equity,
            "day_start_equity": self.day_start_equity,
            "day_key": self.day_key,
        }, indent=2))

    def account_positions(self) -> tuple[float, dict[str, tuple[float, str]]]:
        if self.dry:
            return float(os.environ.get("DRY_EQUITY", "10000")), {}
        account = fetch_json(self.base + "/v1/account", api_key=self.key)
        equity = float(account.get("equity") or 0.0)
        if not math.isfinite(equity) or equity <= 0:
            raise RuntimeError("account equity unavailable")
        pos: dict[str, tuple[float, str]] = {}
        for item in fetch_json(self.base + "/v1/positions", api_key=self.key).get("items", []):
            pos[str(item["symbol"])] = (float(item.get("qty") or 0.0), str(item.get("qty") or "0"))
        return equity, pos

    def place(self, order: dict[str, Any], desc: str) -> None:
        ts = datetime.now(timezone.utc).isoformat()
        if self.dry:
            print(f"[{ts}] DRY {desc} id={order['client_order_id']}")
            self.orders_submitted += 1
            return
        accepted = fetch_json(self.base + "/v1/orders", payload=order, api_key=self.key)
        self.orders_submitted += 1
        status = (accepted.get("order") or {}).get("status", "accepted")
        print(f"[{ts}] {desc} id={order['client_order_id']} status={status}")

    def next_tag(self) -> str:
        self.seq += 1
        return st.order_tag(self.commit8, self.seq)

    def run_step(self) -> None:
        now = time.time()
        equity, positions = self.account_positions()
        held = {s for s, (q, _) in positions.items() if q > 0}
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self.week_start_equity is None:
            self.week_start_equity = equity
        if self.day_key != today:
            self.day_key, self.day_start_equity = today, equity
        day_ret = equity / self.day_start_equity - 1.0 if self.day_start_equity else 0.0
        week_ret = equity / self.week_start_equity - 1.0 if self.week_start_equity else 0.0

        contracts = public_contracts()
        if not self.dry:
            listed = listed_symbols(self.base, self.key)
            contracts = [c for c in contracts if c.symbol in listed or c.symbol in held]
        by_symbol = {c.symbol: c for c in contracts}
        universe = st.select_universe(contracts, now, held)
        for c in universe:
            self.history.setdefault(c.symbol, deque(maxlen=48)).append(c.price)

        # Exits first: stops, take-profit, deadline flatten, dropped names.
        targets = st.target_fracs([c.symbol for c in universe], day_ret, week_ret)
        for symbol in sorted(held):
            c = by_symbol.get(symbol)
            price = c.price if c else None
            reason = st.exit_reason(price, self.entries.get(symbol), now) if price else "unpriced"
            if symbol not in targets:
                reason = reason or "left-universe"
            if reason and reason != "unpriced":
                qty_text = positions[symbol][1]
                self.place(
                    {"client_order_id": self.next_tag(), "symbol": symbol,
                     "asset_class": ASSET_CLASS, "side": "sell", "type": "market",
                     "qty": qty_text, "time_in_force": "gtc"},
                    f"sell all {symbol} ({reason})")
                self.entries.pop(symbol, None)
                self.exited.add(symbol)  # never re-enter an exited contract
                targets.pop(symbol, None)

        # Entries / top-ups toward equal-weight targets.
        for c in universe:
            if c.symbol not in targets or c.symbol in self.exited:
                continue
            if now >= st.RACE_END - st.NO_ENTRY_BEFORE_END_SEC and \
                    positions.get(c.symbol, (0.0, "0"))[0] == 0:
                continue  # no fresh entries in the final 24h
            held_qty = positions.get(c.symbol, (0.0, "0"))[0]
            current_frac = held_qty * c.price / equity
            delta = targets[c.symbol] - current_frac
            if delta < st.REBALANCE_BAND or delta < st.MIN_ORDER_FRAC:
                continue
            if held_qty == 0 and not st.entry_ok(list(self.history[c.symbol])):
                print(f"skip {c.symbol}: favourite falling")
                continue
            notional = round(delta * equity, 2)
            if notional <= 0:
                continue
            self.place(
                {"client_order_id": self.next_tag(), "symbol": c.symbol,
                 "asset_class": ASSET_CLASS, "side": "buy", "type": "market",
                 "notional": f"{notional:.2f}", "time_in_force": "gtc"},
                f"buy ${notional:.2f} {c.symbol} @~{c.price:.3f}")
            if c.symbol not in self.entries:
                self.entries[c.symbol] = c.price

        # Fill-gate pacing fallback (only late, only if behind).
        if st.fills_behind_pace(self.orders_submitted, now) and universe:
            c = universe[0]
            notional = round(0.005 * equity, 2)
            self.place(
                {"client_order_id": self.next_tag(), "symbol": c.symbol,
                 "asset_class": ASSET_CLASS, "side": "buy", "type": "market",
                 "notional": f"{notional:.2f}", "time_in_force": "gtc"},
                f"pace buy ${notional:.2f} {c.symbol}")
        self.save_state()
        print(f"equity={equity:.2f} held={len(held)} universe={len(universe)} "
              f"orders={self.orders_submitted} day={day_ret:+.3%} week={week_ret:+.3%}")


def main() -> int:
    bot = Bot()
    print(f"Steady Favorite bot dry={bot.dry} commit8={bot.commit8} poll={bot.poll}s")
    while True:
        try:
            bot.run_step()
        except Exception as exc:  # keep racing through transient API failures
            print(f"cycle error: {exc}", file=sys.stderr)
        if os.environ.get("ONCE", "") == "1":
            return 0
        time.sleep(bot.poll)


if __name__ == "__main__":
    raise SystemExit(main())
