# AGENT.md — predicted-predictions-week-01

Entry for the make.fun competition "Race a live prediction market bot on
predicted.gg for a week" (slug `predicted-predictions-week-01`, opens
2026-12-26T23:47:00Z, deadline 2027-01-02T23:47:00Z).

- Sandbox entrypoint: `main.py` (Python 3.13, stdlib only, no network, no
  secrets) — validates and copies `PREDICTED.json` to `/output/`.
- Live bot: `python/bot.py` runs on the entrant's own machine against
  https://api.predicted.gg with `CT_API_KEY` + `RACE_COMMIT8` from the
  local environment; prices from Polymarket's public API. Never commit keys.
- Strategy: `python/strategy.py` — "Steady Favorite": up to 16 liquid
  favourite contracts (0.65–0.92, either side, ending after the deadline),
  3.5% of equity each, gross cap 56%, catastrophic stop / take-profit only,
  no forced flatten, day/week exposure overlays. Scored by annualised
  MPPM(gamma=10) over eight UTC daily splits; paid places need > 0.
- Hard gates: fresh agent (created >= 2026-12-26T18:30:00Z,
  pre_window_fills == 0), custom avatar + logical display name
  ("Steady Favorite", `avatar.png`), prediction fills only,
  >= 10 window fills, >= 80% orders tagged `mf1.<commit8>.<n>`, signed
  bind receipt in `PREDICTED.json` (written by `python/bind.py`; the
  committed file is a placeholder).
- Tests: `python3 -m unittest discover -s tests -v`;
  dry run: `DRY_RUN=1 ONCE=1 RACE_COMMIT8=deadbeef python3 python/bot.py`.
