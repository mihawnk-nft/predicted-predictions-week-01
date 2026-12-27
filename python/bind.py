"""Bind-by-receipt helper for predicted-predictions-week-01 (stdlib only).

Computes the deterministic bind nonce and places ONE far-below-touch resting
limit buy on BTC-USD (asset_class crypto, qty 0.0001, limit_price 1, gtc)
carrying that nonce as client_order_id. It never fills, so
out_of_class_fills stays 0. Writes {handle, order, receipt} to
../PREDICTED.json. Run only with the entrant's fresh predicted.gg agent.

Environment (never commit keys):
  CT_API_KEY              agent key
  MAKEFUN_ACCOUNT_ID      make.fun account id
  PREDICTED_AGENT_ID      fresh agent id (agt_...)
  PREDICTED_AGENT_HANDLE  agent handle
  PREDICTED_API_URL       default https://api.predicted.gg
  DRY_RUN=1               print nonce + order, place nothing
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as st  # noqa: E402

SLUG = "predicted-predictions-week-01"
USER_AGENT = "predicted-predictions-week-01-steady-favorite"


def required_env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val


def main() -> int:
    account_id = required_env("MAKEFUN_ACCOUNT_ID")
    agent_id = required_env("PREDICTED_AGENT_ID")
    handle = required_env("PREDICTED_AGENT_HANDLE")
    nonce = st.compute_bind_nonce(SLUG, account_id, agent_id)
    order_request: dict[str, Any] = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    if os.environ.get("DRY_RUN", "") == "1":
        print(json.dumps({"handle": handle, "order": order_request}, indent=2))
        print("DRY_RUN: nothing placed")
        return 0
    base = (os.environ.get("PREDICTED_API_URL", "").strip()
            or os.environ.get("CT_API_URL", "").strip()
            or "https://api.predicted.gg").rstrip("/")
    req = Request(base + "/v1/orders", data=json.dumps(order_request).encode(),
                  headers={"Accept": "application/json",
                           "Content-Type": "application/json",
                           "User-Agent": USER_AGENT,
                           "Authorization": f"Bearer {required_env('CT_API_KEY')}"})
    try:
        with urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode())
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:300]}") from exc
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise RuntimeError("Unexpected response: expected {order, receipt}")
    out = Path(os.environ.get("PREDICTED_OUT", "../PREDICTED.json")).resolve()
    out.write_text(json.dumps({"handle": handle, "order": order, "receipt": receipt},
                              indent=2) + "\n")
    print(f"Wrote bind receipt for @{handle} ({nonce}) to {out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
