"""Tests for the altered-history replay stress (proof.altered_history).

Synthetic bars exercise the generator in isolation; two small real-data runs
(one window via run_altered_history, one full day via the CLI) exercise the
real HYDRA engine and the evidence writer end to end.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof import altered_history as ah  # noqa: E402
from proof.hydra_engine import (  # noqa: E402
    _ts,
    build_config_from_set,
    load_bars,
    run_backtest,
)
from proof.util import sha256_file  # noqa: E402

FIXTURE = ROOT / "tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
BARS_DIR = ROOT.parent.parent / "hydra-breakout-scalper" / "_data"
SYN_START, SYN_END = _ts("2025.05.01"), _ts("2025.05.03")
COLS = ("time", "open", "high", "low", "close")


def _synthetic_m1(days: int = 2, bars_per_day: int = 120, seed: int = 11) -> dict[str, np.ndarray]:
    """A valid random-walk M1 series with ``bars_per_day`` bars from 00:00 each day."""
    rng = np.random.default_rng(seed)
    n = days * bars_per_day
    out = {k: np.empty(n, dtype=np.float64) for k in ("open", "high", "low", "close")}
    out["time"] = np.empty(n, dtype=np.int64)
    prev = 3300.0
    k = 0
    for d in range(days):
        for j in range(bars_per_day):
            out["time"][k] = SYN_START + d * 86400 + j * 60
            o = round(prev, 2)
            c = round(max(1.0, o * math.exp(float(rng.normal(0.0, 0.0006)))), 2)
            h = round(max(o, c) + float(rng.exponential(0.25)), 2)
            lo = round(min(o, c) - float(rng.exponential(0.25)), 2)
            out["open"][k] = o
            out["close"][k] = c
            out["high"][k] = max(h, o, c)
            out["low"][k] = max(0.01, min(lo, o, c))
            prev = c
            k += 1
    return out


def _window(m1: dict[str, np.ndarray], start: int, end: int) -> dict[str, np.ndarray]:
    i0 = int(np.searchsorted(m1["time"], start, side="left"))
    i1 = int(np.searchsorted(m1["time"], end, side="left"))
    return {k: np.asarray(m1[k][i0:i1]) for k in COLS}


def _flat_m1(bars: int = 20) -> dict[str, np.ndarray]:
    n = bars
    return {
        "time": SYN_START + np.arange(n, dtype=np.int64) * 60,
        "open": np.full(n, 100.0),
        "high": np.full(n, 100.0),
        "low": np.full(n, 100.0),
        "close": np.full(n, 100.0),
    }


def _bars_digest(bars: dict[str, dict[str, np.ndarray]]) -> str:
    h = hashlib.sha256()
    for tf in sorted(bars):
        for col in sorted(bars[tf]):
            a = np.ascontiguousarray(bars[tf][col])
            h.update(tf.encode())
            h.update(col.encode())
            h.update(str(a.dtype).encode())
            h.update(a.tobytes())
    return h.hexdigest()


class _ValidityMixin(unittest.TestCase):
    def assertValidOhlc(self, m1: dict[str, np.ndarray]) -> None:
        n = len(m1["time"])
        for col in COLS:
            self.assertEqual(len(m1[col]), n, col)
        o = np.asarray(m1["open"], dtype=float)
        h = np.asarray(m1["high"], dtype=float)
        lo = np.asarray(m1["low"], dtype=float)
        c = np.asarray(m1["close"], dtype=float)
        for arr in (o, h, lo, c):
            self.assertTrue(bool(np.all(np.isfinite(arr))), "non-finite price")
        self.assertTrue(bool(np.all(lo > 0.0)), "non-positive low")
        self.assertTrue(bool(np.all(h >= np.maximum(o, c))), "high below open/close")
        self.assertTrue(bool(np.all(lo <= np.minimum(o, c))), "low above open/close")


class GeneratorTests(_ValidityMixin):
    def setUp(self) -> None:
        self.m1 = _synthetic_m1()
        self.start, self.end = SYN_START, SYN_END

    def test_generated_path_preserves_timestamps_and_is_valid(self) -> None:
        out = ah.generate_altered_path(self.m1, self.start, self.end, seed=1, path=0)
        self.assertEqual(set(out), set(COLS))
        np.testing.assert_array_equal(out["time"], self.m1["time"])
        self.assertEqual(out["time"].dtype, self.m1["time"].dtype)
        self.assertValidOhlc(out)
        self.assertFalse(np.array_equal(out["close"], self.m1["close"]))
        # Prices stay at the quote precision (cents).
        for col in ("open", "high", "low", "close"):
            np.testing.assert_allclose(out[col], np.round(out[col], 2), rtol=0, atol=1e-9)

    def test_first_open_of_each_day_is_anchored_and_bars_chain(self) -> None:
        out = ah.generate_altered_path(self.m1, self.start, self.end, seed=3, path=1)
        times = self.m1["time"]
        day = times // 86400
        starts = [0] + [int(i) for i in np.flatnonzero(np.diff(day) != 0) + 1]
        for s in starts:
            self.assertEqual(float(out["open"][s]), round(float(self.m1["open"][s]), 2))
        # Opens after the first bar of each day equal the previous altered close.
        for i in range(len(times)):
            if i not in starts:
                self.assertEqual(float(out["open"][i]), float(out["close"][i - 1]))

    def test_altered_prices_differ_from_base(self) -> None:
        base_fp = ah.m1_fingerprint(_window(self.m1, self.start, self.end))
        out = ah.generate_altered_path(self.m1, self.start, self.end, seed=1, path=0)
        self.assertNotEqual(ah.m1_fingerprint(out), base_fp)

    def test_same_seed_and_path_are_deterministic(self) -> None:
        a = ah.generate_altered_path(self.m1, self.start, self.end, seed=7, path=2)
        b = ah.generate_altered_path(self.m1, self.start, self.end, seed=7, path=2)
        for col in COLS:
            np.testing.assert_array_equal(a[col], b[col])

    def test_different_seed_path_or_attempt_changes_prices(self) -> None:
        base = ah.generate_altered_path(self.m1, self.start, self.end, seed=7, path=2)
        other_seed = ah.generate_altered_path(self.m1, self.start, self.end, seed=8, path=2)
        other_path = ah.generate_altered_path(self.m1, self.start, self.end, seed=7, path=3)
        other_attempt = ah.generate_altered_path(
            self.m1, self.start, self.end, seed=7, path=2, attempt=1)
        fp = ah.m1_fingerprint(base)
        for other in (other_seed, other_path, other_attempt):
            self.assertNotEqual(ah.m1_fingerprint(other), fp)

    def test_iter_paths_are_unique_and_exclude_base(self) -> None:
        got = list(ah.iter_altered_paths(self.m1, self.start, self.end, paths=8, seed=42))
        self.assertEqual([p for p, _, _ in got], list(range(8)))
        fps = [ah.m1_fingerprint(w) for _, _, w in got]
        self.assertEqual(len(set(fps)), 8)
        base_fp = ah.m1_fingerprint(_window(self.m1, self.start, self.end))
        self.assertNotIn(base_fp, fps)
        for path, attempt, w in got:
            self.assertGreaterEqual(attempt, 0)
            np.testing.assert_array_equal(w["time"], self.m1["time"])
            self.assertValidOhlc(w)

    def test_generation_does_not_mutate_inputs(self) -> None:
        before = {k: v.copy() for k, v in self.m1.items()}
        ah.generate_altered_path(self.m1, self.start, self.end, seed=1)
        list(ah.iter_altered_paths(self.m1, self.start, self.end, paths=3, seed=1))
        for col in COLS:
            np.testing.assert_array_equal(self.m1[col], before[col])

    def test_invalid_parameters_and_windows_raise(self) -> None:
        with self.assertRaises(ValueError):
            ah.generate_altered_path(self.m1, self.start, self.end, seed=1, block_mean_bars=0.5)
        with self.assertRaises(ValueError):
            ah.generate_altered_path(self.m1, self.start, self.end, seed=-1)
        with self.assertRaises(ValueError):
            ah.generate_altered_path(self.m1, self.start, self.start, seed=1)
        with self.assertRaises(ValueError):
            ah.generate_altered_path(self.m1, self.end + 86400, self.end + 2 * 86400, seed=1)
        with self.assertRaises(ValueError):
            list(ah.iter_altered_paths(self.m1, self.start, self.end, paths=0, seed=1))
        with self.assertRaises(ValueError):
            ah.m1_fingerprint({"time": np.arange(3), "open": np.ones(3)})

    def test_invalid_ohlc_and_unsorted_times_raise(self) -> None:
        bad = {k: v.copy() for k, v in self.m1.items()}
        bad["high"][5] = bad["open"][5] - 1.0
        with self.assertRaises(ValueError):
            ah.generate_altered_path(bad, self.start, self.end, seed=1)
        bad = {k: v.copy() for k, v in self.m1.items()}
        bad["low"][7] = 0.0
        with self.assertRaises(ValueError):
            ah.generate_altered_path(bad, self.start, self.end, seed=1)
        bad = {k: v.copy() for k, v in self.m1.items()}
        bad["time"][2] = bad["time"][1]
        with self.assertRaises(ValueError):
            ah.generate_altered_path(bad, self.start, self.end, seed=1)
        bad = {k: v.copy() for k, v in self.m1.items()}
        bad["close"][3] = float("nan")
        with self.assertRaises(ValueError):
            ah.generate_altered_path(bad, self.start, self.end, seed=1)

    def test_flat_history_cannot_yield_distinct_altered_path(self) -> None:
        flat = _flat_m1()
        end = SYN_START + 86400
        with self.assertRaises(ValueError):
            list(ah.iter_altered_paths(flat, SYN_START, end, paths=1, seed=1))


class ScoreTests(unittest.TestCase):
    def test_all_profitable_passes_at_hundred_percent(self) -> None:
        s = ah.score_path_results([{"net_profit": x} for x in (1.0, 2.0, 3.0, 4.0)])
        self.assertEqual(s["paths"], 4)
        self.assertEqual(s["profitable_count"], 4)
        self.assertEqual(s["profitable_pct"], 100.0)
        self.assertEqual(s["worst_net"], 1.0)
        self.assertEqual(s["median_net"], 2.5)
        self.assertEqual(s["best_net"], 4.0)
        self.assertEqual(s["required_profitable_pct"], 100.0)
        self.assertIs(s["pass"], True)

    def test_zero_and_negative_nets_fail_at_default(self) -> None:
        s = ah.score_path_results([{"net_profit": x} for x in (5.0, -1.0, 0.0, 2.0)])
        self.assertEqual(s["profitable_count"], 2)
        self.assertEqual(s["profitable_pct"], 50.0)
        self.assertEqual(s["worst_net"], -1.0)
        self.assertEqual(s["median_net"], 1.0)
        self.assertEqual(s["best_net"], 5.0)
        self.assertIs(s["pass"], False)

    def test_threshold_is_configurable(self) -> None:
        rows = [{"net_profit": x} for x in (2.0, -1.0, 3.0, -2.0)]
        self.assertEqual(ah.score_path_results(rows)["profitable_pct"], 50.0)
        self.assertIs(ah.score_path_results(rows, 50.0)["pass"], True)
        self.assertIs(ah.score_path_results(rows, 50.01)["pass"], False)
        self.assertIs(ah.score_path_results(rows, 75.0)["pass"], False)
        self.assertEqual(ah.score_path_results(rows, 75.0)["required_profitable_pct"], 75.0)

    def test_score_rejects_bad_inputs(self) -> None:
        with self.assertRaises(ValueError):
            ah.score_path_results([])
        with self.assertRaises(ValueError):
            ah.score_path_results([{"net_profit": float("nan")}])
        with self.assertRaises(ValueError):
            ah.score_path_results([{"net_profit": float("inf")}])
        rows = [{"net_profit": 1.0}]
        for bad in (0.0, -1.0, 100.01, float("nan")):
            with self.assertRaises(ValueError):
                ah.score_path_results(rows, required_profitable_pct=bad)

    def test_max_drawdown_from_closed_balance_curve(self) -> None:
        trades = [{"balance_after": b} for b in (510.0, 500.0, 520.0, 505.0)]
        dd, dd_pct = ah.max_drawdown(trades, 500.0)
        self.assertEqual(dd, 15.0)
        self.assertEqual(dd_pct, 2.88)
        self.assertEqual(ah.max_drawdown([], 500.0), (0.0, 0.0))
        dd, dd_pct = ah.max_drawdown(
            [{"balance_after": b} for b in (490.0, 510.0, 500.0)], 500.0)
        self.assertEqual((dd, dd_pct), (10.0, 2.0))


class RunValidationTests(unittest.TestCase):
    def test_run_altered_history_rejects_bad_parameters_before_engine(self) -> None:
        m1 = _synthetic_m1()
        bars = {"M1": m1}
        cfg = {"start": SYN_START, "end": SYN_END}
        for kwargs in ({"paths": 0}, {"workers": 0}, {"workers": -1},
                       {"required_profitable_pct": 0.0}, {"required_profitable_pct": 100.01},
                       {"block_mean_bars": 0.5}, {"seed": -1}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                ah.run_altered_history(cfg, bars, **kwargs)


@unittest.skipUnless(FIXTURE.is_file() and (BARS_DIR / "xauusd_m1.npy").is_file(),
                     "HYDRA fixture or bars not present")
class RealEngineTests(_ValidityMixin):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bars = load_bars(BARS_DIR)
        cls.start = _ts("2025.05.06", "09:00")
        cls.end = _ts("2025.05.06", "13:00")
        cls.config = build_config_from_set(FIXTURE, cls.start, cls.end, 1)
        cls.direct = run_backtest(cls.config, cls.bars)

    def test_real_run_evidence_schema_strict_json_and_base_unchanged(self) -> None:
        before = _bars_digest(self.bars)
        payload = ah.run_altered_history(
            self.config, self.bars, paths=2, seed=4242, workers=1,
            preset_path=FIXTURE, bars_dir=BARS_DIR)
        self.assertEqual(_bars_digest(self.bars), before, "input bars were mutated")

        self.assertEqual(payload["schema"], "piplens.proof.altered_history/1")
        self.assertEqual(payload["schema"], ah.SCHEMA)
        self.assertEqual(payload["seed"], 4242)
        self.assertEqual(payload["paths"], 2)
        self.assertEqual(payload["window"]["start_epoch"], self.start)
        self.assertEqual(payload["window"]["end_epoch"], self.end)

        # Engine / preset / bar source hashes.
        self.assertEqual(payload["engine"]["sha256"], sha256_file(ROOT / "proof/hydra_engine.py"))
        self.assertEqual(payload["preset"]["sha256"], sha256_file(FIXTURE))
        files = payload["bars"]["files"]
        for name in ("xauusd_m1.npy", "xauusd_m15.npy", "xauusd_h1.npy",
                     "xauusd_h4.npy", "xauusd_d1.npy"):
            self.assertIn(name, files)
            self.assertEqual(files[name]["sha256"], sha256_file(BARS_DIR / name))

        # Base is the unaltered parity engine run on the original bars.
        dm = self.direct["metrics"]
        bm = payload["base_metrics"]
        self.assertEqual(bm["trades"], dm["trades"])
        self.assertEqual(bm["net_profit"], round(dm["net_profit"], 2))
        self.assertEqual(bm["gross_profit"], round(dm["gross_profit"], 2))
        self.assertEqual(bm["gross_loss"], round(dm["gross_loss"], 2))
        self.assertEqual(bm["profit_factor"], dm["profit_factor"])
        self.assertEqual(bm["win_rate_pct"], dm["win_rate"])
        self.assertEqual(bm["final_balance"], round(dm["final_balance"], 2))
        self.assertEqual(bm["open_positions"], dm["open_positions"])
        self.assertGreaterEqual(bm["max_drawdown"], 0.0)
        self.assertGreaterEqual(bm["max_drawdown_pct"], 0.0)

        rows = payload["path_results"]
        self.assertEqual([r["path"] for r in rows], [0, 1])
        base_fp = ah.m1_fingerprint(_window(self.bars["M1"], self.start, self.end))
        hashes = [r["price_sha256"] for r in rows]
        self.assertEqual(len(set(hashes)), 2)
        self.assertNotIn(base_fp, hashes)
        for r in rows:
            for key in ("trades", "net_profit", "gross_profit", "gross_loss",
                        "profit_factor", "win_rate_pct", "max_drawdown",
                        "max_drawdown_pct", "final_balance", "open_positions",
                        "elapsed_seconds", "price_sha256", "attempt"):
                self.assertIn(key, r)
            self.assertGreaterEqual(r["max_drawdown"], 0.0)
            self.assertGreaterEqual(r["max_drawdown_pct"], 0.0)
            self.assertGreaterEqual(r["open_positions"], 0)
            self.assertGreater(r["elapsed_seconds"], 0.0)

        nets = [r["net_profit"] for r in rows]
        self.assertEqual(payload["profitable_count"], sum(n > 0 for n in nets))
        self.assertAlmostEqual(payload["profitable_pct"],
                               round(100.0 * sum(n > 0 for n in nets) / len(nets), 2))
        self.assertEqual(payload["worst_net"], min(nets))
        self.assertEqual(payload["median_net"], ordered_median(nets))
        self.assertEqual(payload["best_net"], max(nets))
        self.assertEqual(payload["required_profitable_pct"], 100.0)
        self.assertIs(payload["pass"], payload["profitable_pct"] >= 100.0)

        alt = payload["alteration"]
        self.assertEqual(alt["block_mean_bars"], 30.0)
        self.assertFalse(alt["base_path_included"])
        self.assertIn("block bootstrap", alt["method"].lower())
        self.assertTrue(payload["scope"])
        scope = " ".join(payload["scope"]).lower()
        self.assertIn("not out-of-sample", scope)
        self.assertIn("synthetic", scope)
        self.assertGreater(payload["runtime_seconds"], 0.0)
        self.assertIsInstance(payload["generated_utc"], str)

        # Strict JSON: no NaN/Infinity tokens and a clean round trip.
        text = json.dumps(payload, allow_nan=False)
        again = json.loads(text)
        self.assertEqual(again["schema"], ah.SCHEMA)
        self.assertEqual(again["path_results"], payload["path_results"])

        def check_finite(obj):
            if isinstance(obj, float):
                self.assertTrue(math.isfinite(obj), obj)
            elif isinstance(obj, dict):
                for value in obj.values():
                    check_finite(value)
            elif isinstance(obj, list):
                for value in obj:
                    check_finite(value)

        check_finite(again)

    def test_real_run_repeat_is_deterministic(self) -> None:
        a = ah.run_altered_history(self.config, self.bars, paths=2, seed=4242, workers=1)
        b = ah.run_altered_history(self.config, self.bars, paths=2, seed=4242, workers=1)
        self.assertEqual(a["base_metrics"], b["base_metrics"])
        keys = ("path", "attempt", "price_sha256", "trades", "net_profit",
                "profit_factor", "win_rate_pct", "max_drawdown", "max_drawdown_pct",
                "final_balance", "open_positions")
        for ra, rb in zip(a["path_results"], b["path_results"]):
            self.assertEqual({k: ra[k] for k in keys}, {k: rb[k] for k in keys})
        self.assertEqual(a["pass"], b["pass"])
        self.assertEqual(a["profitable_count"], b["profitable_count"])
        c = ah.run_altered_history(self.config, self.bars, paths=2, seed=4243, workers=1)
        self.assertNotEqual([r["price_sha256"] for r in a["path_results"]],
                            [r["price_sha256"] for r in c["path_results"]])

    def test_cli_writes_evidence_and_progress(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "altered_evidence.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ah.main([
                    "--config", str(FIXTURE), "--bars-dir", str(BARS_DIR),
                    "--from", "2025-05-06", "--to", "2025-05-07",
                    "--paths", "1", "--seed", "99", "--workers", "1", "--out", str(out),
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(out.is_file())
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema"], ah.SCHEMA)
            self.assertEqual(payload["seed"], 99)
            self.assertEqual(payload["paths"], 1)
            self.assertEqual(len(payload["path_results"]), 1)
            self.assertEqual(payload["preset"]["sha256"], sha256_file(FIXTURE))
            self.assertEqual(payload["window"]["from_date"], "2025-05-06")
            self.assertEqual(payload["window"]["to_date"], "2025-05-07")
            text = buf.getvalue()
            self.assertIn("path 0", text)
            self.assertIn("wrote", text.lower())


def ordered_median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2:
        return s[mid]
    return round((s[mid - 1] + s[mid]) / 2.0, 2)


if __name__ == "__main__":
    unittest.main()
