"""Unit tests for Steady Favorite strategy logic (stdlib unittest)."""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python"))
import strategy as st  # noqa: E402

NOW = st.RACE_START + 3600


def contract(symbol="X_YES.POLYMARKET", price=0.75, spread=0.02,
             volume=1000.0, ends=None, market="x"):
    return st.Contract(symbol, price, spread, volume,
                       ends if ends is not None else st.RACE_END + 30 * st.DAY_SEC,
                       market)


class TestNonceAndTags(unittest.TestCase):
    def test_nonce_format_and_determinism(self):
        n = st.compute_bind_nonce("predicted-predictions-week-01", "acc1", "agt_1")
        self.assertRegex(n, st.NONCE_RE)
        self.assertEqual(n, st.compute_bind_nonce(
            "predicted-predictions-week-01", "acc1", "agt_1"))
        self.assertNotEqual(n, st.compute_bind_nonce(
            "predicted-predictions-week-01", "acc1", "agt_2"))

    def test_order_tag(self):
        self.assertRegex(st.order_tag("deadbeef", 7), st.TAG_RE)
        with self.assertRaises(ValueError):
            st.order_tag("XYZ", 1)
        with self.assertRaises(ValueError):
            st.order_tag("deadbeef", 0)


class TestMppm(unittest.TestCase):
    def test_flat_is_par(self):
        self.assertAlmostEqual(st.mppm([0.0] * 8), 0.0)

    def test_steady_gain_beats_volatile_same_mean(self):
        steady = st.mppm([0.001] * 8)
        volatile = st.mppm([0.021, -0.019] * 4)
        self.assertGreater(steady, 0)
        self.assertGreater(steady, volatile)

    def test_ruin_floor(self):
        self.assertEqual(st.mppm([-1.0] + [0.0] * 7), -100.0)

    def test_max_drawdown(self):
        self.assertAlmostEqual(st.max_drawdown([1.0, 1.2, 0.9, 1.1]), 0.25)


class TestUniverse(unittest.TestCase):
    def test_eligible_bounds(self):
        self.assertTrue(st.eligible(contract(), NOW))
        self.assertFalse(st.eligible(contract(price=0.64), NOW))
        self.assertFalse(st.eligible(contract(price=0.93), NOW))
        self.assertFalse(st.eligible(contract(spread=0.04), NOW))
        self.assertFalse(st.eligible(
            contract(ends=st.RACE_END + 3600), NOW))  # resolves inside window

    def test_one_side_per_market_and_cap(self):
        cs = [contract(f"M{i}_YES.POLYMARKET", volume=1000 - i, market=f"m{i}")
              for i in range(30)]
        cs.append(contract("M0_NO.POLYMARKET", volume=99999, market="m0"))
        picked = st.select_universe(cs, NOW, set())
        self.assertEqual(len(picked), st.MAX_POSITIONS)
        self.assertEqual(len({c.market_key for c in picked}), len(picked))

    def test_held_contract_kept_even_if_now_ineligible(self):
        held = contract("HELD_YES.POLYMARKET", price=0.60, market="held")
        picked = st.select_universe([held], NOW, {"HELD_YES.POLYMARKET"})
        self.assertEqual([c.symbol for c in picked], ["HELD_YES.POLYMARKET"])


class TestSizingAndExits(unittest.TestCase):
    def test_target_fracs_caps(self):
        t = st.target_fracs([f"S{i}" for i in range(16)])
        self.assertTrue(all(v <= st.TARGET_FRAC for v in t.values()))
        self.assertLessEqual(sum(t.values()), st.GROSS_CAP + 1e-9)
        self.assertLess(max(t.values()), 0.25)  # venue per-order cap

    def test_overlays_halve(self):
        base = st.target_fracs(["A"])["A"]
        self.assertAlmostEqual(st.target_fracs(["A"], -0.02, 0.0)["A"], base / 2)
        self.assertAlmostEqual(st.target_fracs(["A"], -0.02, -0.03)["A"], base / 4)

    def test_exit_reasons(self):
        self.assertIsNone(st.exit_reason(0.80, 0.75, NOW))
        self.assertIsNone(st.exit_reason(0.67, 0.75, NOW))  # dip, not a break
        self.assertEqual(st.exit_reason(0.59, 0.75, NOW), "stop-drop")
        self.assertEqual(st.exit_reason(0.44, 0.75, NOW), "no-longer-favourite")
        self.assertEqual(st.exit_reason(0.98, 0.75, NOW), "take-profit")
        self.assertIsNone(st.exit_reason(0.80, 0.75, st.RACE_END - 3600))

    def test_entry_ok_blocks_falling_favourite(self):
        self.assertTrue(st.entry_ok([0.75] * 12))
        self.assertTrue(st.entry_ok([0.75, 0.74]))  # too few samples
        self.assertFalse(st.entry_ok([0.85] * 6 + [0.70] * 6))


class TestPacing(unittest.TestCase):
    def test_pacing_only_late_and_behind(self):
        early = st.RACE_START + 0.5 * (st.RACE_END - st.RACE_START)
        late = st.RACE_START + 0.9 * (st.RACE_END - st.RACE_START)
        self.assertFalse(st.fills_behind_pace(0, early))
        self.assertTrue(st.fills_behind_pace(3, late))
        self.assertFalse(st.fills_behind_pace(16, late))


if __name__ == "__main__":
    unittest.main()
