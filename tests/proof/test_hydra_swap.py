"""HYDRA MT5 swap accrual tests.

Spec captured from the real terminal-dev2 tester (DerivBVI-Server-02, build 6410):
swap_mode=1 (points), rollover3days=3 (Wednesday), swap_long=-45, swap_short=+20,
point=0.01, tick_size=0.01, tick_value=$1.00 per lot-point.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof.hydra_engine import (  # noqa: E402
    HydraEngine, _swap_cash, _ts, build_config_from_set, load_bars, load_swap_spec,
    run_backtest,
)

FIXTURE = Path(__file__).parent / "fixtures" / "HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
BARS_DIR = ROOT.parent.parent / "hydra-breakout-scalper" / "_data"
W2_REPORT = ROOT / "proof/results/parity-window-2025-05-08_2025-05-22/reports/base.htm"


def _ts_s(date, hms):
    h, m, sec = (int(x) for x in hms.split(":"))
    return _ts(date, f"{h:02d}:{m:02d}") + sec


def _shell(swap):
    e = HydraEngine.__new__(HydraEngine)
    e.swap = swap
    e._swap_day = None
    e.positions = {}
    e._live_trades = {}
    e.trades = []
    e.closed_tickets = set()
    e.balance = 500.0
    e.ghosts = [{"label": "GR-MOM"} for _ in range(12)]
    return e


def _open(e, ticket=1, sid=2, side=1, entry=3219.66, vol=0.04, at=None):
    at = at if at is not None else _ts_s("2025.05.19", "23:31:40")
    e.positions[ticket] = {"ticket": ticket, "sid": sid, "side": side, "entry": entry,
                           "sl": 0.0, "tp": 0.0, "vol": vol, "open_time": at, "comment": ""}
    e._open_trade_record(ticket, sid, side, entry, vol, at, "GR-MOM|TEST")
    return at


class SwapSpecTests(unittest.TestCase):
    def test_captured_symbol_spec(self):
        s = load_swap_spec()
        self.assertEqual(s["symbol"], "XAUUSD")
        self.assertEqual(s["server"], "DerivBVI-Server-02")
        self.assertEqual(int(s["swap_mode"]), 1)                 # SYMBOL_SWAP_MODE_POINTS
        self.assertEqual(int(s["swap_rollover3days"]), 3)        # Wednesday
        self.assertEqual(float(s["swap_long"]), -45.0)
        self.assertEqual(float(s["swap_short"]), 20.0)
        self.assertEqual(float(s["point"]), 0.01)
        self.assertEqual(float(s["tick_size"]), 0.01)
        self.assertEqual(float(s["tick_value"]), 1.0)


class SwapCashTests(unittest.TestCase):
    def setUp(self):
        self.spec = load_swap_spec()

    def test_oracle_short_004_lots_one_night_is_plus_080(self):
        # oracle window-2 deal 301: swap +0.80 on GR-MOM SELL 0.04
        self.assertAlmostEqual(_swap_cash(self.spec, 1, 0.04), 0.80)

    def test_long_is_negative_and_short_positive_in_points_mode(self):
        self.assertAlmostEqual(_swap_cash(self.spec, 0, 0.01), -0.45)
        self.assertAlmostEqual(_swap_cash(self.spec, 0, 0.03), -1.35)
        self.assertAlmostEqual(_swap_cash(self.spec, 1, 0.03), 0.60)

    def test_unsupported_swap_mode_is_rejected_not_silently_zero(self):
        bad = dict(self.spec, swap_mode=2)   # currency-symbol mode is not implemented
        with self.assertRaises(ValueError):
            _swap_cash(bad, 1, 0.04)

    def test_swap_mode_disabled_charges_zero(self):
        self.assertEqual(_swap_cash(dict(self.spec, swap_mode=0), 1, 0.04), 0.0)


class SwapAccrualTests(unittest.TestCase):
    def test_short_position_is_charged_at_midnight_and_paid_on_close(self):
        spec = load_swap_spec()
        e = _shell(spec)
        _open(e)                                                        # Mon 23:31:40
        e._accrue_swap(_ts_s("2025.05.19", "23:31:40"))
        self.assertEqual(e.positions[1].get("swap", 0.0), 0.0)
        e._accrue_swap(_ts_s("2025.05.19", "23:59:59"))
        self.assertEqual(e.positions[1].get("swap", 0.0), 0.0)
        e._accrue_swap(_ts_s("2025.05.20", "00:00:00"))                   # first tick of new day
        self.assertAlmostEqual(e.positions[1]["swap"], 0.80)
        self.assertAlmostEqual(e._live_trades[1]["swap"], 0.80)
        e._accrue_swap(_ts_s("2025.05.20", "00:20:20"))                   # same day: no extra
        self.assertAlmostEqual(e.positions[1]["swap"], 0.80)
        e._close_position(1, 3219.55, _ts_s("2025.05.20", "00:20:40"), "sl")
        tr = e.trades[-1]
        self.assertEqual(tr["profit"], 0.44)                            # price P/L only
        self.assertEqual(tr["swap"], 0.80)                              # oracle deal 301
        self.assertEqual(tr["net_profit"], 1.24)                        # 0.44 + 0.80
        self.assertEqual(e.balance, 501.24)
        self.assertEqual(tr["balance_after"], 501.24)

    def test_accrued_swap_is_in_equity_before_close(self):
        e = _shell(load_swap_spec())
        _open(e)
        e._accrue_swap(_ts_s("2025.05.19", "23:31:40"))
        before = e._equity(3219.56, 3220.06)
        e._accrue_swap(_ts_s("2025.05.20", "00:00:00"))
        after = e._equity(3219.56, 3220.06)
        self.assertAlmostEqual(after - before, 0.80)

    def test_position_opened_at_midnight_is_not_charged_that_night(self):
        e = _shell(load_swap_spec())
        t = _ts_s("2025.05.20", "00:00:00")
        _open(e, at=t)
        e._accrue_swap(t)
        self.assertNotIn("swap", e.positions[1])
        e._accrue_swap(_ts_s("2025.05.21", "00:00:00"))
        self.assertAlmostEqual(e.positions[1]["swap"], 0.80)

    def test_wednesday_to_thursday_rollover_is_three_times(self):
        # rollover3days=3 (Wednesday): the night rolled over from Wednesday to Thursday.
        # Short 0.01 lot = +0.20 per night -> Tue->Wed +0.20, Wed->Thu +0.60.
        e = _shell(load_swap_spec())
        _open(e, side=1, vol=0.01, entry=3219.66, at=_ts_s("2025.05.13", "23:00:00"))
        e._accrue_swap(_ts_s("2025.05.13", "23:00:00"))
        e._accrue_swap(_ts_s("2025.05.14", "00:00:00"))                   # Tue -> Wed: single
        self.assertAlmostEqual(e.positions[1]["swap"], 0.20)
        e._accrue_swap(_ts_s("2025.05.15", "00:00:00"))                   # Wed -> Thu: triple
        self.assertAlmostEqual(e.positions[1]["swap"], 0.20 + 0.60)

    def test_missing_ticks_across_days_charge_each_midnight(self):
        e = _shell(load_swap_spec())
        _open(e, side=1, vol=0.01, at=_ts_s("2025.05.16", "23:00:00"))    # Friday
        e._accrue_swap(_ts_s("2025.05.16", "23:00:00"))
        e._accrue_swap(_ts_s("2025.05.19", "01:00:00"))                   # next tick Monday
        self.assertAlmostEqual(e.positions[1]["swap"], 0.60)            # Sat, Sun, Mon midnights


@unittest.skipUnless((BARS_DIR / "xauusd_m1.npy").is_file(), "HYDRA bars not present")
class SwapEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.spec = load_swap_spec()
        self.bars = load_bars(BARS_DIR)

    def test_window2_price_only_default_unchanged_and_swap_adds_080(self):
        cfg = build_config_from_set(FIXTURE, _ts("2025.05.08"), _ts("2025.05.22"), 1)
        plain = run_backtest(cfg, self.bars)
        swapped = run_backtest(cfg, self.bars, swap=self.spec)
        self.assertEqual(plain["metrics"]["net_profit"], 421.60)
        self.assertEqual(swapped["metrics"]["net_profit"], 422.40)
        self.assertEqual(swapped["metrics"]["trades"], 181)
        # same entries, same volumes after accrual -> sizing boundary unchanged
        self.assertEqual([t["open_time"] for t in plain["trades"]], [t["open_time"] for t in swapped["trades"]])
        self.assertEqual([t["volume"] for t in plain["trades"]], [t["volume"] for t in swapped["trades"]])
        # exactly one trade carries a nonzero swap: GR-MOM SELL 0.04 opened 2025-05-19 23:31:40
        sw = [t for t in swapped["trades"] if t["swap"] != 0]
        self.assertEqual(len(sw), 1)
        t = sw[0]
        self.assertEqual((t["open_time"], t["close_time"], t["side"], t["volume"]),
                         ("2025-05-19 23:31:40", "2025-05-20 00:20:40", "sell", 0.04))
        self.assertEqual(t["swap"], 0.80)
        self.assertEqual(t["profit"], 0.44)
        self.assertEqual(t["net_profit"], 1.24)
        self.assertEqual(t["balance_after"], 806.22)
        self.assertEqual(swapped["metrics"]["gross_profit"], 797.58)
        self.assertEqual(swapped["metrics"]["final_balance"], 922.40)

    def test_window1_is_unaffected_by_swap(self):
        cfg = build_config_from_set(FIXTURE, _ts("2025.05.01"), _ts("2025.05.08"), 1)
        plain = run_backtest(cfg, self.bars)
        swapped = run_backtest(cfg, self.bars, swap=self.spec)
        self.assertEqual(plain["metrics"], swapped["metrics"])
        self.assertEqual(swapped["metrics"]["net_profit"], 69.37)
        self.assertTrue(all(t["swap"] == 0 for t in swapped["trades"]))

    def test_parity_harness_default_uses_captured_swap_spec(self):
        from proof import hydra_parity as hp
        with tempfile.TemporaryDirectory() as td:
            payload = hp.run_parity(W2_REPORT, ROOT / hp.DEFAULT_PRESET, BARS_DIR,
                                    "2025-05-08", "2025-05-22", Path(td) / "parity.json")
        c = payload["comparison"]
        self.assertEqual(c["metrics"]["simulated"]["net_profit"], 422.40)
        self.assertEqual(c["metrics"]["oracle"]["net_profit"], 422.40)
        self.assertEqual(c["metrics"]["simulated"]["gross_profit"], 797.58)
        self.assertEqual(c["metrics"]["simulated"]["profit_factor"], 2.13)
        self.assertEqual(c["entries_matched"], 181)
        self.assertEqual(c["metrics"]["oracle"]["trades"], 181)
        self.assertEqual(payload["swap_spec"]["swap_mode"], 1)


if __name__ == "__main__":
    unittest.main()
