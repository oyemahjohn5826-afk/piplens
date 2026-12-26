from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof.hydra_engine import (  # noqa: E402
    HydraEngine, SPREAD, UnsupportedMode, _norm, _tick_quotes, _ts,
    build_config, build_config_from_set, load_bars, run_backtest,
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


if __name__ == "__main__":
    unittest.main()
