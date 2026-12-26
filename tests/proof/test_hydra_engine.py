from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof.hydra_engine import (  # noqa: E402
    GHOSTS, MAX_SLOTS, SIDES, HydraEngine, SPREAD, Slot, UnsupportedMode, _norm, _tick_quotes,
    _ts, build_config, build_config_from_set, load_bars, run_backtest,
)
from proof.setfile import read_set  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
BARS_DIR = ROOT.parent.parent / "hydra-breakout-scalper" / "_data"


class HelperTests(unittest.TestCase):
    def test_norm_rounds_to_cents(self):
        self.assertEqual(_norm(3226.081), 3226.08)
        self.assertEqual(_norm(3226.089), 3226.09)
        self.assertEqual(_norm(0.02), 0.02)

    def test_tick_path_bullish_is_open_low_high_close(self):
        q = _tick_quotes(100.0, 102.0, 99.0, 101.0)
        self.assertEqual([x[0] for x in q], [0, 20, 40, 59])
        self.assertEqual([x[1] for x in q], [99.99, 98.99, 101.99, 100.99])   # bid = base - 0.01
        self.assertEqual([x[2] for x in q], [100.5, 99.5, 102.5, 101.5])       # ask = base + 0.50

    def test_tick_path_bearish_is_open_high_low_close(self):
        q = _tick_quotes(101.0, 102.0, 99.0, 100.0)
        self.assertEqual([x[1] for x in q], [100.99, 101.99, 98.99, 99.99])

    def test_tick_path_doji_goes_high_first(self):
        # Oracle: 2025.05.06 11:00 bar O==C; TRAIL at 11:00:20 used the high (3384.21 = 3384.22 - 0.01).
        q = _tick_quotes(100.0, 102.0, 99.0, 100.0)
        self.assertEqual([x[1] for x in q], [99.99, 101.99, 98.99, 99.99])


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.start = _ts("2025.05.01")
        self.end = _ts("2025.05.08")
        self.cfg = build_config_from_set(FIXTURE, self.start, self.end, 1)

    def test_preset_yields_twelve_enabled_ghosts(self):
        ghosts = self.cfg["ghosts"]
        self.assertEqual(len(ghosts), 12)
        self.assertTrue(all(g["enabled"] for g in ghosts))
        self.assertEqual([g["label"] for g in ghosts][:4], ["GR-SWB", "GR-QBO", "GR-MOM", "GR-MAJ"])
        self.assertEqual(self.cfg["ghosts"][11]["label"], "GR-INB")

    def test_old_build_geometry(self):
        g = self.cfg["ghosts"]
        self.assertEqual((g[0]["kind"], g[0]["tf"], g[0]["L"], g[0]["R"]), ("pivot", "H1", 10, 7))
        self.assertEqual((g[0]["capBuy"], g[0]["capSell"], g[0]["rearmAfterFill"]), (6, 7, True))
        self.assertEqual((g[1]["R2"], g[1]["capBuy"]), (0, 1))  # L3 QBO R=3 is NOT in the oracle build
        self.assertEqual((g[4]["tf"], g[4]["L"], g[4]["R"]), ("M15", 40, 10))
        self.assertEqual((g[2]["rearmAfterFill"], g[3]["rearmAfterFill"]), (True, True))
        self.assertFalse(g[11]["rearmAfterFill"])
        self.assertTrue(all(x["lotMode"] == 2 for x in g))
        self.assertEqual(g[0]["label"], "GR-SWB")

    def test_only_high_frequency_mode_is_supported(self):
        inputs = dict(read_set(FIXTURE).inputs)
        inputs["InpTradingMode"] = "1"
        with self.assertRaises(UnsupportedMode):
            build_config(inputs, self.start, self.end)


class EngineUnitTests(unittest.TestCase):
    def setUp(self):
        self.cfg = build_config_from_set(FIXTURE, _ts("2025.05.01"), _ts("2025.05.08"), 1)

    def _engine_shell(self):
        e = HydraEngine.__new__(HydraEngine)
        e.ghosts = self.cfg["ghosts"]
        e.balance = 500.0
        e.positions = {}
        return e

    def test_volume_is_equity_over_balref_times_fixedlot_floored_to_step(self):
        e = self._engine_shell()
        self.assertEqual(e._calc_volume(0, 3.0, 100.0, 100.5), 0.02)   # 500/200*0.01 = 0.025 -> 0.02
        e.balance = 600.0
        self.assertEqual(e._calc_volume(0, 3.0, 100.0, 100.5), 0.03)   # 0.030 -> 0.03

    def test_volume_uses_floating_pnl_in_equity(self):
        e = self._engine_shell()
        e.positions[1] = {"side": 0, "entry": 100.0, "vol": 1.0}       # long 1 lot
        self.assertEqual(e._calc_volume(0, 3.0, 98.0, 98.5), 0.01)      # eq 500-200=300 -> 0.015 -> 0.01

    def test_market_session_rules(self):
        mc = HydraEngine._market_closed
        self.assertTrue(mc(None, _ts("2025.05.05", "22:01")))   # oracle INB cancel failed rc=10018 at 22:01
        self.assertTrue(mc(None, _ts("2025.05.05", "23:04")))
        self.assertFalse(mc(None, _ts("2025.05.05", "23:05")))  # 23:05 rollover cancels succeeded
        self.assertTrue(mc(None, _ts("2025.05.04", "23:00")))   # Sunday PDB 'market closed'
        self.assertFalse(mc(None, _ts("2025.05.04", "23:10")))
        self.assertFalse(mc(None, _ts("2025.05.01", "12:00")))

    def test_short_replay_is_deterministic(self):
        if not (BARS_DIR / "xauusd_m1.npy").is_file():
            self.skipTest("HYDRA bars not present next to the app repo")
        bars = load_bars(BARS_DIR)
        a = run_backtest(build_config_from_set(FIXTURE, _ts("2025.05.01", "01:15"), _ts("2025.05.01", "04:00"), 1), bars)
        b = run_backtest(build_config_from_set(FIXTURE, _ts("2025.05.01", "01:15"), _ts("2025.05.01", "04:00"), 1), bars)
        self.assertEqual(a["trades"], b["trades"])
        self.assertEqual(a["events"], b["events"])
        self.assertEqual(a["metrics"], b["metrics"])

    def _trailing_engine(self, ticket=7, sid=11, side=0):
        """Engine shell with one open GR-INB position (entry 100, SL 90, TP 120)."""
        e = HydraEngine.__new__(HydraEngine)
        e.ghosts = self.cfg["ghosts"]
        e.slots = [[[Slot() for _ in range(MAX_SLOTS)] for _ in range(SIDES)] for _ in range(GHOSTS)]
        s = e.slots[sid][side][0]
        s.active, s.state, s.ticket = True, 2, ticket
        s.entry, s.sl, s.tp, s.vol = 100.0, 90.0, 120.0, 0.01
        s.logicalSL, s.peak = 90.0, 100.0
        e.positions = {ticket: {"ticket": ticket, "sid": sid, "side": side, "entry": 100.0,
                                "sl": 90.0, "tp": 120.0, "vol": 0.01, "open_time": 0, "comment": ""}}
        e.trades, e.balance, e.closed_tickets, e.events, e.tick_stamp = [], 500.0, set(), [], 0
        e._live_trades = {ticket: {"ticket": ticket, "strategy": e.ghosts[sid]["label"], "sid": sid,
                                   "side": side, "volume": 0.01, "open_price": 100.0, "open_time": 0,
                                   "close_time": None, "close_price": None, "profit": 0.0,
                                   "balance_after": None, "comment": "", "exit_reason": "",
                                   "entry_comment": ""}}
        return e

    def test_trailing_modify_failure_while_market_closed_falls_back_to_virtual_stop(self):
        # 2025-05-08 22:05.. a GR-INB trail modify was rejected (closed session); the EA kept
        # logicalSL and closed at market on the 23:05 reopen bid (oracle 3318.57), not at the SL.
        e = self._trailing_engine()
        e._manage_trailing(_ts("2025.05.05", "22:10"), 106.0, 106.5)
        s = e.slots[11][0][0]
        self.assertAlmostEqual(s.logicalSL, 104.7)       # 106.00 - 1.30
        self.assertEqual(e.positions[7]["sl"], 90.0)      # broker SL NOT moved
        self.assertEqual(s.sl, 90.0)
        self.assertTrue(s.virt)
        # A virtual-close attempt in the closed session is rejected too: still open.
        e._manage_trailing(_ts("2025.05.05", "22:11"), 104.0, 104.5)
        self.assertEqual(e.trades, [])
        self.assertIn(7, e.positions)
        e._manage_trailing(_ts("2025.05.05", "23:05"), 102.0, 102.5)
        self.assertEqual(e.trades[-1]["close_price"], 102.0)  # market, not the 104.70 logical stop
        self.assertEqual(e.trades[-1]["comment"], "virtual")
        self.assertEqual(e.trades[-1]["profit"], 2.0)

    def test_trailing_modify_works_in_open_session(self):
        e = self._trailing_engine()
        e._manage_trailing(_ts("2025.05.05", "12:00"), 106.0, 106.5)
        s = e.slots[11][0][0]
        self.assertAlmostEqual(s.logicalSL, 104.7)
        self.assertEqual(e.positions[7]["sl"], 104.7)
        self.assertEqual(s.sl, 104.7)
        self.assertFalse(s.virt)
        self.assertEqual(e.trades, [])

    def test_trailing_modify_on_position_already_past_tp_is_rejected_as_frozen(self):
        # 2025-05-18 23:10:00 GR-LDN BUY: filled at 3211.34 on a gap tick (bid 3242.49) already
        # above TP 3236.34. The recorder shows the same-tick trail to 3241.19 rejected
        # (TRAIL_VIRT rc=10029); the broker SL stays 3205.34 and the TP closes on the next tick.
        e = self._trailing_engine(ticket=439, sid=8, side=0)
        s = e.slots[8][0][0]
        s.entry = e.positions[439]["entry"] = 3211.34
        s.sl = e.positions[439]["sl"] = 3205.34
        s.tp = e.positions[439]["tp"] = 3236.34
        s.logicalSL = 3205.34
        s.peak = 3211.34
        e._live_trades[439]["open_price"] = 3211.34
        e._manage_trailing(_ts("2025.05.18", "23:10"), 3242.49, 3243.00)
        self.assertEqual(s.logicalSL, 3241.19)
        self.assertEqual(e.positions[439]["sl"], 3205.34)
        self.assertEqual(s.sl, 3205.34)
        self.assertTrue(s.virt)
        self.assertEqual(e.trades, [])
        self.assertEqual(e.events[-1]["event"], "TRAIL_VIRT")
        self.assertEqual(e.events[-1]["detail"], "rc=10029")
        self.assertEqual(e.events[-1]["sl"], 3241.19)

    def _pending_engine(self, sid, side, entry, sl, tp, ticket=7):
        """Engine shell with one resting stop order, ready for ``_pre_tick``."""
        e = HydraEngine.__new__(HydraEngine)
        e.ghosts = self.cfg["ghosts"]
        e.slots = [[[Slot() for _ in range(MAX_SLOTS)] for _ in range(SIDES)] for _ in range(GHOSTS)]
        s = e.slots[sid][side][0]
        s.active, s.state, s.ticket = True, 1, ticket
        s.entry, s.sl, s.tp, s.vol = entry, sl, tp, 0.01
        s.logicalSL, s.peak = sl, entry
        s.code, s.comment = "TEST", e.ghosts[sid]["label"] + "|TEST"
        e.positions = {}
        e.live_pending = {ticket}
        e.closed_tickets = set()
        e.trades, e.balance, e.events = [], 500.0, []
        e.tick_stamp = 0
        e._live_trades = {}
        e.place_fail = 0
        e.fill_latency_bars = 0
        return e

    def test_sell_fill_through_sl_stays_open_until_next_tick(self):
        # 2025-05-14 04:01:20 SWB: the fill tick's ask is already above the re-armed SL
        # 3228.15; the oracle fills at 04:01:20 but closes at the next tick 04:01:40.
        e = self._pending_engine(0, 1, 3227.82, 3228.15, 3207.82, ticket=209)
        t0 = _ts("2025.05.14", "04:01") + 20
        e._pre_tick(t0, 3227.66, 3228.17)
        self.assertIn(209, e.positions)
        self.assertEqual(e.positions[209]["entry"], 3227.82)
        self.assertEqual(e.trades, [])
        e._pre_tick(t0 + 20, 3227.66, 3228.17)
        self.assertEqual(len(e.trades), 1)
        self.assertEqual(e.trades[0]["close_time"], t0 + 20)
        self.assertEqual(e.trades[0]["close_price"], 3228.15)
        self.assertEqual(e.trades[0]["comment"], "sl")

    def test_buy_fill_through_tp_stays_open_until_next_tick(self):
        # 2025-05-18 23:10:00 LDN: buy stop 3211.34 fills on a gap tick already through
        # TP 3236.34; the oracle closes at the next tick 23:10:20, not at the fill.
        e = self._pending_engine(8, 0, 3211.34, 3205.34, 3236.34, ticket=306)
        t0 = _ts("2025.05.18", "23:10")
        e._pre_tick(t0, 3236.40, 3236.91)
        self.assertIn(306, e.positions)
        self.assertEqual(e.positions[306]["entry"], 3211.34)
        self.assertEqual(e.trades, [])
        e._pre_tick(t0 + 20, 3236.40, 3236.91)
        self.assertEqual(len(e.trades), 1)
        self.assertEqual(e.trades[0]["close_time"], t0 + 20)
        self.assertEqual(e.trades[0]["close_price"], 3236.34)
        self.assertEqual(e.trades[0]["comment"], "tp")

    def test_position_filled_on_earlier_tick_still_closes_on_the_current_tick(self):
        e = self._pending_engine(0, 1, 3227.82, 3228.15, 3207.82, ticket=209)
        t0 = _ts("2025.05.14", "04:01") + 20
        e._pre_tick(t0, 3227.66, 3228.17)
        e.positions[209]["open_time"] = t0 - 20
        e._pre_tick(t0, 3227.66, 3228.18)
        self.assertEqual([t["close_price"] for t in e.trades], [3228.15])


if __name__ == "__main__":
    unittest.main()
