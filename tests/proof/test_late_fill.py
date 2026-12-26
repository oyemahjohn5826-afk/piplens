"""Tests for the HYDRA entry-fill latency replay (proof.late_fill)."""
from __future__ import annotations

import copy
import json
import math
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof.hydra_engine import (  # noqa: E402
    HydraEngine, _ts, build_config_from_set, load_bars, run_backtest,
)
from proof.late_fill import (  # noqa: E402
    BASE_REFERENCE, DEFAULT_PRESET, SCHEMA, evaluate_gate, parse_delays,
    run_late_fill_suite, validate_evidence,
)

FIXTURE = ROOT / DEFAULT_PRESET
BARS_DIR = ROOT.parent.parent / "hydra-breakout-scalper" / "_data"
HAVE_BARS = (BARS_DIR / "xauusd_m1.npy").is_file()

_BARS_CACHE: dict = {}


def _real_bars():
    if "bars" not in _BARS_CACHE:
        _BARS_CACHE["bars"] = load_bars(BARS_DIR)
    return _BARS_CACHE["bars"]


def _empty_bars():
    tf = {
        "time": np.array([], dtype=np.int64),
        "open": np.array([], dtype=np.float64),
        "high": np.array([], dtype=np.float64),
        "low": np.array([], dtype=np.float64),
        "close": np.array([], dtype=np.float64),
    }
    return {k: {c: v.copy() for c, v in tf.items()} for k in ("M1", "M15", "H1", "H4", "D1")}


def _cfg(start="2025.05.01 03:00", end="2025.05.01 04:00"):
    return build_config_from_set(FIXTURE, _ts(*start.split(" ")), _ts(*end.split(" ")), 1)


def _short_cfg():
    return build_config_from_set(FIXTURE, _ts("2025.05.01", "03:00"), _ts("2025.05.01", "23:00"), 1)


class HandmadeLatencyTests(unittest.TestCase):
    """Direct engine calls on hand-made quotes; no pivot/EA setup needed."""

    def test_one_bar_latency_gap_fills_at_future_bar_ask_not_original(self):
        e = HydraEngine(_cfg(), _empty_bars(), fill_latency_bars=1)
        t0 = _ts("2025.05.01", "03:00")
        ok = e._place_pending(0, 0, 0, 101.0, 95.0, 126.0, 0.01, "AAA111",
                              "GR-SWB|AAA111", -1, 100.20, 100.70, t0)
        self.assertTrue(ok)
        ticket = e.slots[0][0][0].ticket
        self.assertEqual(ticket, 2)

        # 1 bar = 60 s eligibility.  Quote touches/blows through 101.00 while ineligible:
        # the order must NOT fill on the original bar or before eligibility.
        for sec, bid, ask in ((20, 101.49, 102.00), (40, 102.49, 103.00), (59, 102.49, 103.00)):
            e._pre_tick(t0 + sec, bid, ask)
            self.assertNotIn(ticket, e.positions)
        lat = e.latency_summary()
        self.assertEqual(lat["triggered_while_ineligible"], 1)
        self.assertEqual(lat["filled_orders"], 0)

        # First tick at/after t0+60: the market has gapped through the stop; the fill is
        # the future tick's actual ask (104.00), not the original ask (100.70) or trigger (101.00).
        e._pre_tick(t0 + 60, 103.49, 104.00)
        pos = e.positions[ticket]
        self.assertEqual((pos["entry"], pos["open_time"]), (104.00, t0 + 60))
        self.assertEqual((pos["sl"], pos["tp"], pos["vol"]), (95.0, 126.0, 0.01))
        self.assertEqual(e._live_trades[ticket]["open_price"], 104.00)
        self.assertEqual(e._live_trades[ticket]["open_time"], t0 + 60)
        self.assertEqual(e.trades, [])

        e._process_slots(t0 + 60)
        slot = e.slots[0][0][0]
        self.assertEqual((slot.state, slot.entry), (2, 104.00))
        lat = e.latency_summary()
        self.assertEqual(lat["pending_orders_placed"], 1)
        self.assertEqual(lat["filled_orders"], 1)
        self.assertEqual(lat["gap_through_fills"], 1)
        self.assertEqual(lat["trigger_price_fills"], 0)
        rec = lat["fill_records"][0]
        self.assertEqual(rec["order_price"], 101.00)
        self.assertEqual(rec["fill_price"], 104.00)
        self.assertEqual(rec["fill_kind"], "gap_at_first_eligible_check")
        self.assertEqual(rec["filled_at"], t0 + 60)
        self.assertEqual(rec["eligible_at"], t0 + 60)

        # Exits are NOT delayed: the broker SL at 95.00 fires on the tick that touches it.
        e._pre_tick(t0 + 120, 94.99, 95.49)
        self.assertNotIn(ticket, e.positions)
        self.assertEqual(len(e.trades), 1)
        tr = e.trades[0]
        self.assertEqual((tr["open_price"], tr["close_price"], tr["profit"]),
                         (104.00, 95.00, -9.00))
        self.assertEqual(tr["exit_reason"], "Stop Loss")
        self.assertEqual(tr["close_time"], t0 + 120)
        self.assertEqual(e.balance, 491.00)

    def test_cancel_while_ineligible_is_missed_and_excluded_from_pnl(self):
        e = HydraEngine(_cfg(), _empty_bars(), fill_latency_bars=2)
        t0 = _ts("2025.05.01", "03:00")
        ok = e._place_pending(4, 0, 0, 110.0, 100.0, 135.0, 0.01, "BBB222",
                              "GR-E|BBB222", -1, 100.20, 100.70, t0)
        self.assertTrue(ok)
        ticket = e.slots[4][0][0].ticket
        e._pre_tick(t0 + 20, 100.19, 100.70)          # no trigger, still ineligible
        self.assertNotIn(ticket, e.positions)
        self.assertTrue(e._cancel_pending(4, 0, 0, 0, False, 100.19, 100.70, t0 + 30))
        self.assertNotIn(ticket, e.positions)
        self.assertNotIn(ticket, e.live_pending)
        self.assertEqual(e.trades, [])
        self.assertEqual(e.balance, 500.0)
        lat = e.latency_summary()
        self.assertEqual(lat["pending_orders_placed"], 1)
        self.assertEqual(lat["filled_orders"], 0)
        self.assertEqual(lat["missed_before_eligible"], 1)
        self.assertEqual(lat["canceled_after_eligible_unfilled"], 0)
        self.assertEqual(lat["unfilled_at_end"], 0)
        res = e.result()
        self.assertEqual(res["metrics"]["trades"], 0)
        self.assertEqual(res["metrics"]["net_profit"], 0.0)
        self.assertEqual(res["metrics"]["final_balance"], 500.0)

    def test_stop_trigger_after_eligibility_fills_at_trigger_price(self):
        e = HydraEngine(_cfg(), _empty_bars(), fill_latency_bars=2)
        t0 = _ts("2025.05.01", "03:00")
        self.assertTrue(e._place_pending(0, 0, 0, 101.0, 95.0, 126.0, 0.01, "CCC333",
                                        "GR-SWB|CCC333", -1, 100.20, 100.70, t0))
        ticket = e.slots[0][0][0].ticket
        for sec in (20, 59, 119):
            e._pre_tick(t0 + sec, 100.39, 100.90)     # below 101.00, ineligible
            self.assertNotIn(ticket, e.positions)
        # First eligible check (t0+120): not triggered yet.
        e._pre_tick(t0 + 120, 100.39, 100.90)
        self.assertNotIn(ticket, e.positions)
        # Later trigger after eligibility: parity stop-order convention, fill at 101.00, not ask 101.20.
        e._pre_tick(t0 + 140, 100.69, 101.20)
        self.assertIn(ticket, e.positions)
        self.assertEqual(e.positions[ticket]["entry"], 101.00)
        self.assertEqual(e.positions[ticket]["open_time"], t0 + 140)
        lat = e.latency_summary()
        self.assertEqual((lat["gap_through_fills"], lat["trigger_price_fills"]), (0, 1))
        rec = lat["fill_records"][0]
        self.assertEqual((rec["fill_kind"], rec["fill_price"]), ("trigger_price", 101.00))
        self.assertEqual(rec["eligible_at"], t0 + 120)

    def test_sell_stop_gap_fills_at_future_bid(self):
        e = HydraEngine(_cfg(end="2025.05.01 05:00"), _empty_bars(), fill_latency_bars=1)
        t0 = _ts("2025.05.01", "03:00")
        self.assertTrue(e._place_pending(4, 1, 0, 99.0, 104.0, 74.0, 0.01, "DDD444",
                                        "GR-E|DDD444", -1, 100.00, 100.49, t0))
        ticket = e.slots[4][1][0].ticket
        e._pre_tick(t0 + 20, 98.99, 99.49)            # bid <= 99.00 while ineligible: no fill
        self.assertNotIn(ticket, e.positions)
        e._pre_tick(t0 + 60, 97.50, 98.00)            # first eligible tick: fill at actual bid
        self.assertIn(ticket, e.positions)
        self.assertEqual(e.positions[ticket]["entry"], 97.50)
        self.assertEqual(e.positions[ticket]["open_time"], t0 + 60)
        lat = e.latency_summary()
        self.assertEqual(lat["triggered_while_ineligible"], 1)
        self.assertEqual(lat["gap_through_fills"], 1)

    def test_latency_argument_validation(self):
        bars = _empty_bars()
        for bad in (-1, 1.5, True, "1"):
            with self.assertRaises(ValueError):
                HydraEngine(_cfg(), bars, fill_latency_bars=bad)
        self.assertEqual(HydraEngine(_cfg(), bars).fill_latency_bars, 0)


class RealShortWindowTests(unittest.TestCase):
    @unittest.skipUnless(HAVE_BARS, "HYDRA bars not present next to the app repo")
    def test_zero_latency_is_identical_to_default_run(self):
        bars = _real_bars()
        cfg = _short_cfg()
        base = run_backtest(cfg, bars)
        zero = run_backtest(cfg, bars, fill_latency_bars=0)
        self.assertGreater(len(base["trades"]), 0)
        self.assertEqual(zero, base)
        self.assertNotIn("fill_latency", zero)

    @unittest.skipUnless(HAVE_BARS, "HYDRA bars not present next to the app repo")
    def test_latency_one_is_deterministic_and_does_not_mutate_bars(self):
        bars = _real_bars()
        cfg = _short_cfg()
        snapshot = copy.deepcopy(bars)
        a = run_backtest(cfg, bars, fill_latency_bars=1)
        b = run_backtest(cfg, bars, fill_latency_bars=1)
        self.assertEqual(a["trades"], b["trades"])
        self.assertEqual(a["events"], b["events"])
        self.assertEqual(a["metrics"], b["metrics"])
        self.assertEqual(a["fill_latency"], b["fill_latency"])
        self.assertIn("fill_latency", a)
        self.assertGreater(a["fill_latency"]["filled_orders"], 0)
        records = a["fill_latency"]["fill_records"]
        self.assertEqual(len(records), a["fill_latency"]["filled_orders"])
        for rec in records:
            self.assertGreaterEqual(rec["filled_at"], rec["eligible_at"], rec)
            self.assertEqual(rec["eligible_at"] - rec["placed_at"], 60, rec)
        by_ticket = {rec["ticket"]: rec for rec in records}
        for tr in a["trades"]:
            self.assertEqual(tr["open_price"], round(by_ticket[tr["ticket"]]["fill_price"], 2))
        for tf, cols in bars.items():
            for c, arr in cols.items():
                self.assertTrue(np.array_equal(arr, snapshot[tf][c]), f"{tf}.{c} mutated")

    @unittest.skipUnless(HAVE_BARS, "HYDRA bars not present next to the app repo")
    def test_spawn_workers_match_in_process(self):
        bars = _real_bars()
        cfg = _short_cfg()
        serial = run_late_fill_suite(cfg, bars, delays=(1, 2), workers=1)
        parallel = run_late_fill_suite(cfg, bars, delays=(1, 2), workers=2)
        self.assertTrue(validate_evidence(serial))
        self.assertTrue(validate_evidence(parallel))
        strip = lambda rows: [{k: v for k, v in row.items() if k != "elapsed_seconds"} for row in rows]
        self.assertEqual(strip(serial["results"]), strip(parallel["results"]))
        self.assertEqual(serial["pass"], parallel["pass"])


class GateTests(unittest.TestCase):
    def _rows(self, *nets):
        return [{"delay_bars": i + 1, "net_profit": n} for i, n in enumerate(nets)]

    def test_gate_passes_when_base_matches_and_every_delay_positive(self):
        g = evaluate_gate(dict(BASE_REFERENCE), self._rows(1.0, 0.01, 5.5))
        self.assertTrue(g["pass"])
        self.assertTrue(g["base_reference"]["ok"])
        self.assertTrue(g["delays_all_net_positive"])

    def test_gate_fails_on_zero_or_negative_delay_net(self):
        for nets in ((1.0, 0.0), (1.0, -0.01), (-5.0, 2.0, 3.0)):
            g = evaluate_gate(dict(BASE_REFERENCE), self._rows(*nets))
            self.assertFalse(g["pass"], nets)
            self.assertFalse(g["delays_all_net_positive"])
        self.assertFalse(evaluate_gate(dict(BASE_REFERENCE), [])["pass"])

    def test_gate_fails_when_base_reference_differs(self):
        base = dict(BASE_REFERENCE)
        base["net_profit"] = 69.36
        g = evaluate_gate(base, self._rows(1.0, 2.0, 3.0))
        self.assertFalse(g["pass"])
        self.assertFalse(g["base_reference"]["ok"])
        self.assertIn("net_profit", g["base_reference"]["diffs"])

    def test_parse_delays(self):
        self.assertEqual(parse_delays("1,2,3"), [1, 2, 3])
        self.assertEqual(parse_delays(" 2 , 3 "), [2, 3])
        for bad in ("", "0", "-1", "a", "1,1", "1,,2"):
            with self.assertRaises(ValueError):
                parse_delays(bad)


@unittest.skipUnless(HAVE_BARS, "HYDRA bars not present next to the app repo")
class FullWeekSuiteEvidenceTests(unittest.TestCase):
    """Runs the real one-week suite once and checks the evidence it returns."""

    @classmethod
    def setUpClass(cls):
        cls.bars = _real_bars()
        cls.cfg = build_config_from_set(FIXTURE, _ts("2025.05.01"), _ts("2025.05.08"), 1)
        cls.snapshot = copy.deepcopy(cls.bars)
        cls.payload = run_late_fill_suite(
            cls.cfg, cls.bars, delays=(1, 2, 3), workers=1,
            preset_path=FIXTURE, bars_dir=BARS_DIR,
        )

    def test_evidence_schema_passes_and_is_strict_json(self):
        p = self.payload
        self.assertTrue(validate_evidence(p))
        self.assertEqual(p["schema"], SCHEMA)
        self.assertEqual(p["delays"], [1, 2, 3])
        self.assertEqual([r["delay_bars"] for r in p["results"]], [1, 2, 3])
        self.assertEqual(set(p["per_delay"]), {"1", "2", "3"})
        text = json.dumps(p, allow_nan=False)
        again = json.loads(text)
        self.assertTrue(validate_evidence(again))
        for row in [p["base"]] + list(p["results"]):
            for key, value in row.items():
                if isinstance(value, float):
                    self.assertTrue(math.isfinite(value), key)

    def test_real_base_reference_is_the_mt5_oracle_and_inputs_are_unchanged(self):
        p = self.payload
        br = p["base_reference"]
        self.assertTrue(br["ok"], br)
        self.assertEqual(br["diffs"], [])
        for key, expected in BASE_REFERENCE.items():
            self.assertEqual(p["base"][key], expected, key)
        self.assertGreater(p["base"]["rejected_at_placement"], 0)
        self.assertEqual(p["base"]["pending_orders_placed"], 212)
        for tf, cols in self.bars.items():
            for c, arr in cols.items():
                self.assertTrue(np.array_equal(arr, self.snapshot[tf][c]), f"{tf}.{c} mutated")

    def test_pass_equals_gate_over_returned_rows(self):
        p = self.payload
        expected = evaluate_gate(p["base"], p["results"])
        self.assertEqual(p["pass"], expected["pass"])
        self.assertEqual(p["criteria"], expected)
        self.assertEqual(p["pass"], all(r["net_profit"] > 0 for r in p["results"]))

    def test_every_delay_accounts_for_all_placed_pending_orders(self):
        for row in self.payload["results"]:
            accounted = (row["filled_orders"] + row["missed_before_eligible"]
                         + row["canceled_after_eligible_unfilled"] + row["unfilled_at_end"])
            self.assertEqual(accounted, row["pending_orders_placed"], row["delay_bars"])
            self.assertEqual(row["gap_through_fills"] + row["trigger_price_fills"],
                             row["filled_orders"])
            self.assertEqual(row["trades"] + row["open_positions"], row["filled_orders"])
            self.assertLessEqual(row["triggered_while_ineligible"], row["pending_orders_placed"])
            self.assertGreater(row["pending_orders_placed"], 0)

    def test_validator_rejects_tampering(self):
        p = self.payload
        bad = copy.deepcopy(p)
        bad["results"][0]["net_profit"] = float("nan")
        with self.assertRaises(ValueError):
            validate_evidence(bad)
        bad = copy.deepcopy(p)
        bad["pass"] = not p["pass"]
        with self.assertRaises(ValueError):
            validate_evidence(bad)
        bad = copy.deepcopy(p)
        bad["schema"] = "wrong"
        with self.assertRaises(ValueError):
            validate_evidence(bad)
        bad = copy.deepcopy(p)
        bad["results"][0]["net_profit"] = -999.0
        with self.assertRaises(ValueError):
            validate_evidence(bad)


if __name__ == "__main__":
    unittest.main()
