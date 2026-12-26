"""Tests for the deterministic forward-validation ledger (proof.forward_validation)."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof import forward_validation as fv  # noqa: E402

START = "2027-01-01"
AS_OF = "2027-01-31"
NOW = datetime(2026, 12, 26, 8, 0, 0, tzinfo=timezone.utc)
HAVE_HTML_DEPS = all(
    importlib.util.find_spec(mod) is not None for mod in ("pandas", "bs4", "lxml")
)


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _trade(close: str, net: float, open: str | None = None, **extra) -> dict:
    t = {"close_time": close, "net_profit": net}
    if open is not None:
        t["open_time"] = open
    t.update(extra)
    return t


def _payload(trades, to_date: str | None = None, **meta_extra) -> dict:
    meta = {"strategy": "TestEA", "symbol": "XAUUSD", "timeframe": "M15"}
    if to_date is not None:
        meta["to_date"] = to_date
    meta.update(meta_extra)
    return {"id": "run-1", "metadata": meta, "trades": copy.deepcopy(list(trades))}


def _write_json(path: Path, obj, **kw) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, **kw), encoding="utf-8")
    return path


def _baseline_payload(**kw) -> dict:
    # The 2027-01-05 trade is after forward_start and must never enter the frozen baseline.
    trades = [
        _trade("2026-12-20 10:00:00", 10.0),
        _trade("2026-12-21 10:00:00", -4.0),
        _trade("2027-01-05 10:00:00", 999.0),
    ]
    return _payload(trades, **kw)


def _passing_trades() -> list[dict]:
    # 24 wins +1, 6 losses -1 => net 18, PF 4.0, 80% win, max DD 6 (25% of peak 24).
    return (
        [_trade("2027-01-15 12:00:00", 1.0) for _ in range(24)]
        + [_trade("2027-01-15 12:00:00", -1.0) for _ in range(6)]
    )


def _register(tmp: Path, payload: dict | None = None, *, name: str = "plan",
              manifest: dict | None = None, **kw):
    run = _write_json(tmp / f"{name}_run.json", payload if payload is not None else _baseline_payload())
    out_dir = tmp / name
    options = {"forward_start": START, "now": NOW}
    options.update(kw)
    if manifest is not None:
        manifest_path = _write_json(tmp / f"{name}_manifest.json", manifest)
        plan = fv.register_plan(run_json=run, out_dir=out_dir, proof_manifest=manifest_path, **options)
    else:
        plan = fv.register_plan(run_json=run, out_dir=out_dir, **options)
    return plan, out_dir / "forward_plan.json"


def _evaluate(tmp: Path, plan_path: Path, payload: dict, *, as_of: str | None = AS_OF,
              now: datetime | None = NOW, name: str = "forward") -> dict:
    fwd = _write_json(tmp / f"{name}.json", payload)
    return fv.evaluate_plan(plan_path, fwd, as_of=as_of, now=now)


class ForwardValidationTestCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)


class RegisterTests(ForwardValidationTestCase):
    def test_register_writes_pending_plan_and_freezes_pre_start_baseline(self):
        run = _write_json(self.tmp / "plan_run.json", _baseline_payload())
        run_before = run.read_bytes()
        out_dir = self.tmp / "plan"
        plan = fv.register_plan(run_json=run, out_dir=out_dir, forward_start=START, now=NOW)
        path = out_dir / "forward_plan.json"

        self.assertTrue(path.is_file())
        self.assertEqual(run.read_bytes(), run_before, "registration must not mutate its source")
        self.assertEqual(plan["schema"], fv.PLAN_SCHEMA)
        self.assertEqual(plan["status"], "pending")
        self.assertEqual(plan["registered_at"], "2026-12-26T08:00:00+00:00")
        self.assertEqual(plan["window"], {"forward_start": START})
        self.assertEqual(plan["thresholds"], {"min_days": 30, "min_trades": 30, "min_profit_factor": 1.2})
        self.assertIsNone(plan["label"])

        cand = plan["candidate"]
        self.assertEqual(cand["run_id"], "run-1")
        self.assertEqual(cand["strategy"], "TestEA")
        self.assertEqual(cand["symbol"], "XAUUSD")
        self.assertEqual(cand["timeframe"], "M15")
        self.assertEqual(cand["source_format"], "run-json")
        self.assertEqual(cand["source_sha256"], _sha(run))
        # +10 -4 = 6, PF = 10 / 4 = 2.5; the +999 after forward_start is not looked at.
        self.assertEqual(cand["baseline"], {"trades": 2, "net_profit": 6.0, "profit_factor": 2.5})
        self.assertIsNone(plan["provenance"]["ea_sha256"])
        self.assertIsNone(plan["provenance"]["config_sha256"])
        self.assertIsNone(plan["provenance"]["manifest_sha256"])
        self.assertTrue(plan["provenance_limits"])
        limits = " ".join(plan["provenance_limits"]).lower()
        self.assertIn("not a guarantee", limits)
        self.assertIn("live-trading approval", limits)
        self.assertIn("cannot verify", limits)

        content = {k: v for k, v in plan.items() if k != "plan_id"}
        canonical = json.dumps(
            content, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")
        self.assertEqual(plan["plan_id"], hashlib.sha256(canonical).hexdigest())
        self.assertEqual(fv.load_plan(path), plan)

    def test_same_inputs_and_now_give_same_stable_plan_id(self):
        a, path_a = _register(self.tmp, name="a")
        b, path_b = _register(self.tmp, name="b")
        self.assertEqual(a["plan_id"], b["plan_id"])
        self.assertEqual(a, b)
        self.assertEqual(path_a.read_bytes(), path_b.read_bytes())

    def test_reformatted_plan_is_accepted_and_still_evaluates(self):
        plan, path = _register(self.tmp)
        content = {k: v for k, v in plan.items() if k != "plan_id"}
        reformatted = {"plan_id": plan["plan_id"], **dict(reversed(list(content.items())))}
        other = _write_json(self.tmp / "reformatted_plan.json", reformatted, indent=7, sort_keys=False)
        self.assertNotEqual(other.read_bytes(), path.read_bytes())
        self.assertEqual(fv.load_plan(other)["plan_id"], plan["plan_id"])
        result = _evaluate(self.tmp, other, _payload(_passing_trades(), to_date=AS_OF))
        self.assertEqual(result["status"], "passed")

    def test_register_refuses_to_overwrite_an_existing_plan(self):
        _plan, path = _register(self.tmp)
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            fv.register_plan(
                run_json=self.tmp / "plan_run.json", out_dir=path.parent,
                forward_start=START, min_days=1, now=NOW,
            )
        self.assertEqual(path.read_bytes(), before)

    def test_bad_thresholds_and_missing_baseline_are_rejected(self):
        for field, value in (("min_days", -1), ("min_trades", -1), ("min_trades", True),
                             ("min_profit_factor", float("nan")),
                             ("min_profit_factor", float("inf")),
                             ("min_profit_factor", -0.1)):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    _register(self.tmp, name="bad_" + field, **{field: value})
        no_baseline = _payload([_trade("2027-01-05 10:00:00", 1.0)])
        with self.assertRaises(ValueError):
            _register(self.tmp, no_baseline, name="empty_baseline")

    def test_tampered_threshold_window_time_status_or_id_is_rejected(self):
        plan, _path = _register(self.tmp)
        passing = _write_json(self.tmp / "forward.json", _payload(_passing_trades(), to_date=AS_OF))
        mutations = {
            "min_profit_factor": lambda p: p["thresholds"].__setitem__("min_profit_factor", 1.0),
            "min_days": lambda p: p["thresholds"].__setitem__("min_days", 1),
            "min_trades": lambda p: p["thresholds"].__setitem__("min_trades", 1),
            "forward_start": lambda p: p["window"].__setitem__("forward_start", "2027-01-02"),
            "registered_at": lambda p: p.__setitem__("registered_at", "2026-12-26T08:00:01+00:00"),
            "status": lambda p: p.__setitem__("status", "passed"),
            "plan_id": lambda p: p.__setitem__("plan_id", "0" * 64),
            "extra_field": lambda p: p.__setitem__("note", "not in the registered content"),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                bad = copy.deepcopy(plan)
                mutate(bad)
                path = _write_json(self.tmp / f"tampered_{name}.json", bad)
                with self.assertRaises(ValueError) as ctx:
                    fv.load_plan(path)
                self.assertIn("plan_id", str(ctx.exception))
                with self.assertRaises(ValueError):
                    fv.evaluate_plan(path, passing, as_of=AS_OF, now=NOW)


class StrictJsonTests(ForwardValidationTestCase):
    def test_non_finite_numbers_and_duplicate_keys_are_rejected(self):
        bad = {
            "nan": '{"x": NaN}',
            "infinity": '{"x": Infinity}',
            "negative_infinity": '{"x": -Infinity}',
            "overflow": '{"x": 1e400}',
            "duplicate": '{"x": 1, "x": 2}',
        }
        for name, text in bad.items():
            with self.subTest(name=name):
                path = self.tmp / f"{name}.json"
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    fv.load_json_strict(path)
        good = _write_json(self.tmp / "good.json", {"x": 1.5, "n": [1, 2]})
        self.assertEqual(fv.load_json_strict(good), {"x": 1.5, "n": [1, 2]})

    def test_register_and_evaluate_reject_non_finite_payloads(self):
        nan_run = self.tmp / "nan_run.json"
        nan_run.write_text(
            '{"id":"x","metadata":{},"trades":[{"close_time":"2026-12-20","net_profit":NaN}]}',
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            fv.register_plan(run_json=nan_run, out_dir=self.tmp / "nanplan", forward_start=START, now=NOW)

        with self.assertRaises(ValueError):
            _register(self.tmp, name="nan_threshold", min_profit_factor=float("nan"))

        plan, plan_path = _register(self.tmp)
        nan_forward = self.tmp / "nan_forward.json"
        nan_forward.write_text(
            '{"id":"f","metadata":{"to_date":"2027-01-31"},"trades":'
            '[{"close_time":"2027-01-15","net_profit":Infinity}]}',
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            fv.evaluate_plan(plan_path, nan_forward, as_of=AS_OF, now=NOW)


class EvaluateTests(ForwardValidationTestCase):
    def test_pending_before_min_days_even_with_profitable_trades(self):
        plan, plan_path = _register(self.tmp)
        trades = [_trade("2027-01-05 10:00:00", 1.0) for _ in range(35)]
        trades += [_trade("2027-01-05 10:00:00", -0.1) for _ in range(5)]
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date="2027-01-10"), as_of="2027-01-10")

        self.assertEqual(result["status"], "pending")
        self.assertEqual(result["plan_id"], plan["plan_id"])
        self.assertEqual(result["as_of"], "2027-01-10")
        self.assertEqual(result["elapsed_days"], 9)
        self.assertEqual(result["evaluated_at"], "2026-12-26T08:00:00+00:00")
        self.assertIsNone(result["stats"])
        stats = result["provisional_stats"]
        self.assertEqual(stats["trades"], 40)
        self.assertAlmostEqual(stats["net_profit"], 34.5)
        self.assertAlmostEqual(stats["profit_factor"], 70.0)
        self.assertTrue(result["criteria"]["min_trades"]["met"])
        self.assertTrue(result["criteria"]["net_profit_positive"]["met"])
        self.assertTrue(result["criteria"]["profit_factor_at_least"]["met"])
        self.assertFalse(result["criteria"]["min_days"]["met"])
        self.assertTrue(result["pending_reasons"])
        self.assertEqual(result["failure_reasons"], [])

    def test_pending_after_min_days_but_fewer_trades_than_required(self):
        _plan, plan_path = _register(self.tmp)
        trades = [_trade("2027-01-15 12:00:00", 1.0) for _ in range(24)]
        trades += [_trade("2027-01-15 12:00:00", -1.0) for _ in range(5)]
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date=AS_OF))

        self.assertEqual(result["elapsed_days"], 30)
        self.assertTrue(result["criteria"]["min_days"]["met"])
        self.assertFalse(result["criteria"]["min_trades"]["met"])
        self.assertEqual(result["status"], "pending")
        self.assertIsNone(result["stats"])
        self.assertEqual(result["provisional_stats"]["trades"], 29)
        self.assertTrue(any("trades" in reason for reason in result["pending_reasons"]))

    def test_passes_with_enough_days_and_trades_positive_net_and_pf(self):
        plan, plan_path = _register(self.tmp)
        fwd = _write_json(self.tmp / "forward.json", _payload(_passing_trades(), to_date=AS_OF))
        before = (plan_path.read_bytes(), fwd.read_bytes())
        result = fv.evaluate_plan(plan_path, fwd, as_of=AS_OF, now=NOW)

        self.assertEqual(result["schema"], fv.RESULT_SCHEMA)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["plan_id"], plan["plan_id"])
        self.assertEqual((plan_path.read_bytes(), fwd.read_bytes()), before)
        self.assertEqual(result["elapsed_days"], 30)
        self.assertEqual(result["pending_reasons"], [])
        self.assertEqual(result["failure_reasons"], [])
        self.assertIsNone(result["provisional_stats"])
        stats = result["stats"]
        self.assertEqual(stats["trades"], 30)
        self.assertAlmostEqual(stats["net_profit"], 18.0)
        self.assertAlmostEqual(stats["gross_profit"], 24.0)
        self.assertAlmostEqual(stats["gross_loss"], -6.0)
        self.assertAlmostEqual(stats["profit_factor"], 4.0)
        self.assertAlmostEqual(stats["win_rate_pct"], 80.0)
        self.assertAlmostEqual(stats["max_drawdown"], 6.0)
        self.assertAlmostEqual(stats["max_drawdown_pct"], 25.0)
        self.assertTrue(all(c["met"] for c in result["criteria"].values()))
        self.assertEqual(result["provenance"]["source_sha256"], _sha(fwd))
        self.assertEqual(result["accounting"]["included_trades"], 30)
        self.assertEqual(result["accounting"]["pre_window_leakage"], 0)
        self.assertEqual(result["provenance"]["source_format"], "run-json")

    def test_passes_at_exact_profit_factor_threshold(self):
        _plan, plan_path = _register(self.tmp)
        trades = [_trade("2027-01-15 12:00:00", 1.0) for _ in range(12)]
        trades += [_trade("2027-01-15 12:00:00", -1.0) for _ in range(10)]
        trades += [_trade("2027-01-15 12:00:00", 0.0) for _ in range(8)]
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date=AS_OF))
        self.assertEqual(result["status"], "passed")
        self.assertAlmostEqual(result["stats"]["profit_factor"], 1.2)
        self.assertAlmostEqual(result["stats"]["net_profit"], 2.0)
        self.assertEqual(result["stats"]["trades"], 30)
        self.assertTrue(result["criteria"]["profit_factor_at_least"]["met"])

    def test_fails_when_net_is_not_positive(self):
        _plan, plan_path = _register(self.tmp)
        trades = [_trade("2027-01-15 12:00:00", 0.5) for _ in range(10)]
        trades += [_trade("2027-01-15 12:00:00", -0.5) for _ in range(20)]
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date=AS_OF))
        self.assertEqual(result["status"], "failed")
        self.assertAlmostEqual(result["stats"]["net_profit"], -5.0)
        self.assertFalse(result["criteria"]["net_profit_positive"]["met"])
        self.assertIsNone(result["provisional_stats"])
        self.assertTrue(result["failure_reasons"])
        self.assertEqual(result["pending_reasons"], [])

    def test_fails_when_profit_factor_is_below_threshold_despite_positive_net(self):
        _plan, plan_path = _register(self.tmp)
        trades = [_trade("2027-01-15 12:00:00", 1.0) for _ in range(15)]
        trades += [_trade("2027-01-15 12:00:00", -1.0) for _ in range(14)]
        trades += [_trade("2027-01-15 12:00:00", 0.0)]
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date=AS_OF))
        self.assertEqual(result["status"], "failed")
        self.assertAlmostEqual(result["stats"]["net_profit"], 1.0)
        self.assertAlmostEqual(result["stats"]["profit_factor"], round(15 / 14, 4))
        self.assertTrue(result["criteria"]["net_profit_positive"]["met"])
        self.assertFalse(result["criteria"]["profit_factor_at_least"]["met"])
        self.assertTrue(result["failure_reasons"])
        self.assertTrue(any("profit factor" in reason.lower() for reason in result["failure_reasons"]))

    def test_zero_gross_loss_does_not_pass_because_profit_factor_is_undefined(self):
        _plan, plan_path = _register(self.tmp)
        trades = [_trade("2027-01-15 12:00:00", 1.0) for _ in range(30)]
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date=AS_OF))
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["stats"]["profit_factor"])
        self.assertGreater(result["stats"]["net_profit"], 0)
        self.assertFalse(result["criteria"]["profit_factor_at_least"]["met"])
        self.assertTrue(any("undefined" in reason.lower() for reason in result["failure_reasons"]))

    def test_pre_and_post_window_trades_are_excluded_and_reported(self):
        _plan, plan_path = _register(self.tmp)
        trades = _passing_trades()
        trades += [
            _trade("2026-12-31 23:00:00", 100.0),  # closes before forward_start
            _trade("2027-01-05 10:00:00", 100.0, open="2026-12-31 23:00:00"),  # opened pre-window
            _trade("2027-02-05 10:00:00", 1000.0),  # closes after as_of
        ]
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date="2027-02-05"))
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["stats"]["trades"], 30)
        self.assertAlmostEqual(result["stats"]["net_profit"], 18.0)
        acc = result["accounting"]
        self.assertEqual(acc["input_trades"], 33)
        self.assertEqual(acc["included_trades"], 30)
        self.assertEqual(acc["pre_window_leakage"], 2)
        self.assertEqual(acc["pre_window_leakage_by_close_time"], 1)
        self.assertEqual(acc["pre_window_leakage_by_open_time"], 1)
        self.assertEqual(acc["post_window_excluded"], 1)

    def test_coverage_must_reach_evaluation_end(self):
        _plan, plan_path = _register(self.tmp)
        trades = _passing_trades()
        # Declared window ends before as_of, even though net/trades/PF already look good.
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date="2027-01-20"))
        self.assertEqual(result["status"], "pending")
        self.assertEqual(result["elapsed_days"], 30)
        self.assertTrue(result["criteria"]["min_days"]["met"])
        self.assertTrue(result["criteria"]["min_trades"]["met"])
        self.assertTrue(result["criteria"]["net_profit_positive"]["met"])
        self.assertTrue(result["criteria"]["profit_factor_at_least"]["met"])
        self.assertFalse(result["criteria"]["data_coverage"]["met"])
        self.assertEqual(result["criteria"]["data_coverage"]["data_through"], "2027-01-20")
        self.assertIsNone(result["stats"])
        self.assertEqual(result["provisional_stats"]["trades"], 30)
        self.assertTrue(any("cover" in reason.lower() for reason in result["pending_reasons"]))

        # No declared to_date and the last trade is still before as_of => cannot pass.
        no_declared = _evaluate(self.tmp, plan_path, _payload(trades), name="forward_undeclared")
        self.assertFalse(no_declared["criteria"]["data_coverage"]["met"])
        self.assertEqual(no_declared["criteria"]["data_coverage"]["last_trade_close_date"], "2027-01-15")
        self.assertEqual(no_declared["status"], "pending")

    def test_coverage_is_met_when_last_trade_closes_on_as_of_without_declared_to_date(self):
        _plan, plan_path = _register(self.tmp)
        trades = _passing_trades()
        for t in trades:
            t["close_time"] = "2027-01-31 15:00:00"
        result = _evaluate(self.tmp, plan_path, _payload(trades))
        self.assertIsNone(result["criteria"]["data_coverage"]["declared_to_date"])
        self.assertEqual(result["criteria"]["data_coverage"]["last_trade_close_date"], AS_OF)
        self.assertTrue(result["criteria"]["data_coverage"]["met"])
        self.assertEqual(result["status"], "passed")


class TimezoneTests(ForwardValidationTestCase):
    def test_default_forward_start_and_evaluated_at_use_utc_dates(self):
        # 2026-12-26 01:00 at UTC+14 is still 2026-12-25 in UTC.
        tz_now = datetime(2026, 12, 26, 1, 0, 0, tzinfo=timezone(timedelta(hours=14)))
        payload = _payload([
            _trade("2026-12-24 10:00:00", 1.0),
            _trade("2026-12-24 11:00:00", -0.5),
        ])
        run = _write_json(self.tmp / "tz_run.json", payload)
        plan = fv.register_plan(run_json=run, out_dir=self.tmp / "tzplan", now=tz_now)
        self.assertEqual(plan["window"]["forward_start"], "2026-12-25")
        self.assertEqual(plan["registered_at"], "2026-12-25T11:00:00+00:00")

        # With no --as-of, the evaluation end is the UTC date, not the +14 local date.
        as_of_now = datetime(2027, 1, 31, 1, 0, 0, tzinfo=timezone(timedelta(hours=14)))
        plan2, plan_path = _register(
            self.tmp, name="tzplan2", min_days=0, min_trades=2, min_profit_factor=1.0,
        )
        trades = [
            _trade("2027-01-15 12:00:00", 2.0),
            _trade("2027-01-15 12:00:00", -1.0),
        ]
        fwd = _write_json(self.tmp / "tz_forward.json", _payload(trades, to_date="2027-01-30"))
        result = fv.evaluate_plan(plan_path, fwd, now=as_of_now)
        self.assertEqual(result["as_of"], "2027-01-30")
        self.assertEqual(result["evaluated_at"], "2027-01-30T11:00:00+00:00")
        self.assertEqual(result["status"], "passed")

    def test_aware_timestamps_are_converted_to_utc_and_boundaries_are_inclusive(self):
        _plan, plan_path = _register(
            self.tmp, min_days=0, min_trades=2, min_profit_factor=1.0, label="tz",
        )
        trades = [
            _trade("2026-12-31T23:30:00-02:00", 2.0),   # 2027-01-01 01:30 UTC -> included win
            _trade("2027-01-01T00:30:00+02:00", -1.0),  # 2026-12-31 22:30 UTC -> leakage
            _trade("2027-01-31T23:30:00-02:00", 5.0),   # 2027-02-01 01:30 UTC -> post-window
            _trade("2027-01-31T23:00:00+02:00", -1.0),  # 2027-01-31 21:00 UTC -> included loss
            _trade("2027-01-01 00:00:00", 0.0),          # naive at forward_start -> included
        ]
        result = _evaluate(self.tmp, plan_path, _payload(trades, to_date=AS_OF))
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["accounting"]["input_trades"], 5)
        self.assertEqual(result["accounting"]["included_trades"], 3)
        self.assertEqual(result["accounting"]["pre_window_leakage_by_close_time"], 1)
        self.assertEqual(result["accounting"]["pre_window_leakage"], 1)
        self.assertEqual(result["accounting"]["post_window_excluded"], 1)
        stats = result["stats"]
        self.assertAlmostEqual(stats["net_profit"], 1.0)
        self.assertAlmostEqual(stats["gross_profit"], 2.0)
        self.assertAlmostEqual(stats["gross_loss"], -1.0)
        self.assertAlmostEqual(stats["profit_factor"], 2.0)
        self.assertAlmostEqual(stats["win_rate_pct"], 33.33)

    def test_as_of_before_forward_start_is_rejected(self):
        _plan, plan_path = _register(self.tmp)
        with self.assertRaises(ValueError):
            _evaluate(self.tmp, plan_path, _payload([], to_date="2026-12-31"), as_of="2026-12-31")


class ProvenanceTests(ForwardValidationTestCase):
    def test_manifest_ea_and_config_hashes_are_frozen_and_reported(self):
        manifest = {
            "provenance": {"expert_sha256": "a" * 64},
            "base_set": {"sha256": "b" * 64},
        }
        plan, plan_path = _register(self.tmp, manifest=manifest)
        manifest_path = self.tmp / "plan_manifest.json"
        prov = plan["provenance"]
        self.assertEqual(prov["ea_sha256"], "a" * 64)
        self.assertEqual(prov["config_sha256"], "b" * 64)
        self.assertEqual(prov["manifest_sha256"], _sha(manifest_path))
        self.assertEqual(prov["ea_sha256_source"], "provenance.expert_sha256")
        self.assertEqual(prov["config_sha256_source"], "base_set.sha256")

        result = _evaluate(self.tmp, plan_path, _payload(_passing_trades(), to_date=AS_OF))
        self.assertEqual(result["status"], "passed")
        rp = result["provenance"]
        self.assertEqual(rp["ea_sha256"], "a" * 64)
        self.assertEqual(rp["config_sha256"], "b" * 64)
        self.assertEqual(rp["manifest_sha256"], _sha(manifest_path))
        self.assertEqual(rp["source_sha256"], _sha(self.tmp / "forward.json"))
        limits = " ".join(result["provenance_limits"]).lower()
        self.assertIn("cannot verify", limits)
        self.assertIn("not a guarantee", limits)

    def test_no_manifest_leaves_hashes_null_and_says_so(self):
        plan, plan_path = _register(self.tmp)
        self.assertIsNone(plan["provenance"]["ea_sha256"])
        self.assertIsNone(plan["provenance"]["config_sha256"])
        result = _evaluate(self.tmp, plan_path, _payload(_passing_trades(), to_date=AS_OF))
        self.assertIsNone(result["provenance"]["ea_sha256"])
        self.assertIsNone(result["provenance"]["config_sha256"])
        self.assertTrue(any("cannot verify" in limit.lower() for limit in result["provenance_limits"]))

    def test_forward_candidate_metadata_mismatch_is_rejected(self):
        _plan, plan_path = _register(self.tmp)
        wrong = _payload(_passing_trades(), to_date=AS_OF, symbol="EURUSD")
        with self.assertRaises(ValueError):
            _evaluate(self.tmp, plan_path, wrong)


class CliTests(ForwardValidationTestCase):
    def test_cli_register_then_pending_evaluate_and_tamper_exit_code(self):
        run = _write_json(self.tmp / "cli_run.json", _baseline_payload())
        out_dir = self.tmp / "cliplan"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = fv.main([
                "register", "--run-json", str(run), "--out-dir", str(out_dir),
                "--forward-start", START, "--label", "cli candidate",
            ])
        self.assertEqual(rc, 0)
        self.assertIn("pending", out.getvalue())
        self.assertIn("plan_id", out.getvalue())
        self.assertIn(START, out.getvalue())
        plan_path = out_dir / "forward_plan.json"
        plan = fv.load_plan(plan_path)
        self.assertEqual(plan["label"], "cli candidate")

        fwd = _write_json(
            self.tmp / "cli_forward.json",
            _payload(_passing_trades()[:3], to_date="2027-01-10"),
        )
        result_path = self.tmp / "cli_result.json"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = fv.main([
                "evaluate", "--plan", str(plan_path), "--forward-file", str(fwd),
                "--out", str(result_path), "--as-of", "2027-01-10",
            ])
        self.assertEqual(rc, 0)
        result = fv.load_json_strict(result_path)
        self.assertEqual(result["status"], "pending")
        self.assertIn("pending", out.getvalue())

        tampered = copy.deepcopy(plan)
        tampered["thresholds"]["min_days"] = 1
        tampered_path = _write_json(self.tmp / "cli_tampered.json", tampered)
        nope = self.tmp / "should_not_exist.json"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = fv.main([
                "evaluate", "--plan", str(tampered_path), "--forward-file", str(fwd),
                "--out", str(nope), "--as-of", "2027-01-10",
            ])
        self.assertEqual(rc, 2)
        self.assertIn("plan_id", err.getvalue())
        self.assertFalse(nope.exists())

    def test_cli_evaluate_without_out_prints_strict_json_result(self):
        plan, plan_path = _register(self.tmp)
        fwd = _write_json(self.tmp / "fwd.json", _payload(_passing_trades(), to_date=AS_OF))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = fv.main([
                "evaluate", "--plan", str(plan_path), "--forward-file", str(fwd),
                "--as-of", AS_OF,
            ])
        self.assertEqual(rc, 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["plan_id"], plan["plan_id"])


def _mt5_html_report() -> str:
    """Small but real MT5-report-shaped HTML: one baseline trade, two forward trades."""
    deals = [
        # (time, deal, type, direction, price, profit, balance)
        ("2026.12.29 10:00:00", 1, "buy", "in", 100.00, 0.0, 500.0),
        ("2026.12.30 11:00:00", 2, "sell", "out", 101.00, 1.0, 501.0),
        ("2027.01.05 10:00:00", 3, "buy", "in", 100.00, 0.0, 501.0),
        ("2027.01.05 11:00:00", 4, "sell", "out", 102.00, 2.0, 503.0),
        ("2027.01.06 10:00:00", 5, "buy", "in", 102.00, 0.0, 503.0),
        ("2027.01.06 11:00:00", 6, "sell", "out", 101.00, -1.0, 502.0),
    ]
    order_header = ("<tr><td>Open Time</td><td>Ticket</td><td>Symbol</td><td>Type</td>"
                    "<td>Volume</td><td>Price</td><td>S/L</td><td>T/P</td><td>Close Time</td>"
                    "<td>State</td><td>Comment</td></tr>")
    deal_header = ("<tr><td>Time</td><td>Deal</td><td>Symbol</td><td>Type</td><td>Direction</td>"
                   "<td>Volume</td><td>Price</td><td>Order</td><td>Commission</td><td>Swap</td>"
                   "<td>Profit</td><td>Balance</td><td>Comment</td></tr>")
    rows = []
    for time, deal, typ, direction, price, profit, balance in deals:
        rows.append(
            "<tr>"
            f"<td>{time}</td><td>{deal}</td><td>XAUUSD</td><td>{typ}</td><td>{direction}</td>"
            f"<td>0.01</td><td>{price:.2f}</td><td>{deal}</td><td>0.00</td><td>0.00</td>"
            f"<td>{profit:.2f}</td><td>{balance:.2f}</td><td></td>"
            "</tr>"
        )
    order_rows = [
        "<tr><td>2026.12.29 10:00:00</td><td>1</td><td>XAUUSD</td><td>buy</td>"
        "<td>0.01</td><td>100.00</td><td></td><td></td><td>2026.12.30 11:00:00</td>"
        "<td>filled</td><td></td></tr>",
        "<tr><td>2027.01.05 10:00:00</td><td>3</td><td>XAUUSD</td><td>buy</td>"
        "<td>0.01</td><td>100.00</td><td></td><td></td><td>2027.01.05 11:00:00</td>"
        "<td>filled</td><td></td></tr>",
        "<tr><td>2027.01.06 10:00:00</td><td>5</td><td>XAUUSD</td><td>buy</td>"
        "<td>0.01</td><td>102.00</td><td></td><td></td><td>2027.01.06 11:00:00</td>"
        "<td>filled</td><td></td></tr>",
    ]
    return (
        "<html><body>"
        "<p>Expert: TinyEA Symbol: XAUUSD Period: M30 (2027.01.01 - 2027.02.15)</p>"
        "<table>"
        "<tr><td>Orders</td></tr>" + order_header + "".join(order_rows) +
        "<tr><td>Deals</td></tr>" + deal_header + "".join(rows) +
        "</table></body></html>"
    )


@unittest.skipUnless(HAVE_HTML_DEPS, "HTML report parsing needs pandas, bs4 and lxml")
class HtmlReportTests(ForwardValidationTestCase):
    def test_register_and_evaluate_from_mt5_html_report(self):
        report = self.tmp / "report.html"
        report.write_text(_mt5_html_report(), encoding="utf-8")
        out_dir = self.tmp / "htmlplan"
        plan = fv.register_plan(
            report=report, out_dir=out_dir, forward_start=START, now=NOW,
            min_days=0, min_trades=2, min_profit_factor=1.2,
        )
        plan_path = out_dir / "forward_plan.json"
        self.assertEqual(plan["status"], "pending")
        cand = plan["candidate"]
        self.assertEqual(cand["strategy"], "TinyEA")
        self.assertEqual(cand["symbol"], "XAUUSD")
        self.assertEqual(cand["timeframe"], "M30")
        self.assertEqual(cand["source_format"], "mt5-html")
        self.assertEqual(cand["source_sha256"], _sha(report))
        # Baseline is only the 2026-12-30 trade; the two January trades are not in it.
        self.assertEqual(cand["baseline"], {"trades": 1, "net_profit": 1.0, "profit_factor": None})

        result = fv.evaluate_plan(plan_path, report, as_of="2027-02-15", now=NOW)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["stats"]["trades"], 2)
        self.assertAlmostEqual(result["stats"]["net_profit"], 1.0)
        self.assertAlmostEqual(result["stats"]["profit_factor"], 2.0)
        self.assertAlmostEqual(result["stats"]["win_rate_pct"], 50.0)
        self.assertEqual(result["accounting"]["pre_window_leakage"], 1)
        self.assertEqual(result["provenance"]["source_format"], "mt5-html")
        self.assertEqual(result["provenance"]["source_sha256"], _sha(report))
        # The evaluator must not modify the report.
        self.assertEqual(result["criteria"]["data_coverage"]["data_through"], "2027-02-15")


if __name__ == "__main__":
    unittest.main()
