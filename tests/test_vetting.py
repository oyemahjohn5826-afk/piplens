"""Vetting engine + read-only API contract tests (stdlib unittest; no new deps)."""
from __future__ import annotations

import json
import math
import random
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import ingest_mt5
import vetting


_AUTO = object()
GATE_IDS = ["baseline", "holdout", "noise", "random", "delay", "monte_carlo", "parameter_grid"]
FAST = {"noise_paths": 50, "random_paths": 100, "monte_carlo_paths": 100}
ALL_PASS = {**FAST, "required_grid_size": 49, "required_profitable_pct": 100, "seed": 1234}


def _num(value) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else 0.0


def trade(net, *, close_time="2024-01-01 00:00:00", seq=1, open_price=100.0, close_price=101.0,
          side="buy", profit=_AUTO):
    return {
        "net_profit": net,
        "profit": net if profit is _AUTO else profit,
        "open_price": open_price, "close_price": close_price, "side": side,
        "close_time": close_time, "seq": seq, "open_time": close_time,
    }


def winning_trades(n=40, pnl=10.0):
    start = datetime(2024, 1, 1)
    return [trade(pnl, close_time=(start + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S"), seq=i + 1) for i in range(n)]


def make_run(trades=None, *, id="base-run", name=None, strategy="TN_Test_v1", symbol="XAUUSD",
             timeframe="M1", from_date="2023-01-01", to_date="2026-12-01", inputs=_AUTO,
             initial_deposit=10000.0, net=_AUTO, pf=_AUTO, metrics_overrides=None):
    trades = winning_trades() if trades is None else trades
    nets = [_num(t.get("net_profit")) for t in trades]
    actual = sum(nets)
    gross_profit = sum(n for n in nets if n > 0)
    gross_loss = -sum(n for n in nets if n < 0)
    auto_pf = gross_profit / gross_loss if gross_loss > 0 else None
    meta = {
        "strategy": strategy, "symbol": symbol, "timeframe": timeframe,
        "from_date": from_date, "to_date": to_date, "initial_deposit": initial_deposit,
        "currency": "USD", "inputs": {"A": "1", "B": "2"},
    }
    if inputs is not _AUTO:
        meta["inputs"] = inputs
    metrics = {
        "net_profit": actual if net is _AUTO else net,
        "profit_factor": auto_pf if pf is _AUTO else pf,
        "total_trades": len(trades), "initial_deposit": initial_deposit,
        "final_balance": initial_deposit + actual,
    }
    if metrics_overrides:
        metrics.update(metrics_overrides)
    return {
        "id": id, "name": name or id, "metadata": meta, "trades": trades,
        "analytics": {"metrics": metrics},
    }


def gate(report, gate_id):
    return next(g for g in report["gates"] if g["id"] == gate_id)


def percentile(values, pct):
    ordered = sorted(values)
    rank = (len(ordered) - 1) * pct / 100.0
    lo = math.floor(rank)
    hi = math.ceil(rank)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo)


def distinct_peers(n, *, profitable=True, base_id_prefix="grid-peer"):
    out = []
    for i in range(n):
        net = (i + 1) * 100.0 if profitable or i else -100.0
        out.append(make_run(
            [], id=f"{base_id_prefix}-{i:02d}", name=f"Grid peer {i}",
            inputs={"A": str(i + 10), "B": "2"}, net=net, pf=2.0,
            metrics_overrides={"total_trades": 50},
        ))
    return out


class ConfigAndShapeTests(unittest.TestCase):
    def test_default_config_and_validation(self):
        self.assertEqual(vetting.validate_config({}), vetting.DEFAULT_CONFIG)
        self.assertEqual(vetting.DEFAULT_CONFIG["holdout_pct"], 20)
        self.assertEqual(vetting.DEFAULT_CONFIG["min_profit_factor"], 1.20)
        self.assertEqual(vetting.DEFAULT_CONFIG["seed"], 20261223)
        rounded = vetting.validate_config({
            "noise_paths": 50.4, "random_paths": 100.6, "min_trades": 30.7,
            "monte_carlo_paths": 200.6, "delay_bars": 3.2, "required_grid_size": 49.4,
            "seed": 42.4, "holdout_pct": 25,
        })
        self.assertEqual(rounded["noise_paths"], 50)
        self.assertEqual(rounded["random_paths"], 101)
        self.assertEqual(rounded["min_trades"], 31)
        self.assertEqual(rounded["monte_carlo_paths"], 201)
        self.assertEqual(rounded["delay_bars"], 3)
        self.assertEqual(rounded["required_grid_size"], 49)
        self.assertEqual(rounded["seed"], 42)
        self.assertEqual(rounded["holdout_pct"], 25)
        bad = [
            {"unknown_key": 1}, {"holdout_pct": 4.99}, {"holdout_pct": 50.01},
            {"min_profit_factor": -0.01}, {"min_profit_factor": 100.01}, {"min_trades": 0},
            {"noise_paths": 49}, {"noise_paths": 5001}, {"noise_bps": -0.01}, {"noise_bps": 100.01},
            {"random_paths": 99}, {"random_paths": 10001}, {"random_beat_pct": 49.9},
            {"random_beat_pct": 100.1}, {"delay_bars": 0}, {"delay_bars": 51},
            {"delay_bps_per_bar": -0.1}, {"delay_bps_per_bar": 100.1},
            {"monte_carlo_paths": 99}, {"monte_carlo_paths": 10001},
            {"monte_carlo_drop_pct": -0.1}, {"monte_carlo_drop_pct": 50.1},
            {"required_grid_size": 0}, {"required_grid_size": 1001},
            {"required_profitable_pct": -0.1}, {"required_profitable_pct": 100.1},
            {"seed": -1}, {"seed": 4294967296}, {"holdout_pct": "20"},
            {"holdout_pct": True}, {"holdout_pct": float("nan")}, {"holdout_pct": float("inf")},
        ]
        for overrides in bad:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                vetting.validate_config(overrides)

    def test_report_shape_defaults_and_required_prose(self):
        run = make_run(winning_trades(6))
        before = json.dumps(vetting.DEFAULT_CONFIG, sort_keys=True)
        report = vetting.evaluate(run, [], {})
        self.assertEqual(json.dumps(vetting.DEFAULT_CONFIG, sort_keys=True), before)
        for key in ("version", "generated_at", "run", "config", "verdict", "passed", "failed",
                    "insufficient", "total", "gates", "evidence_level", "disclaimer", "next_steps"):
            self.assertIn(key, report)
        for key in ("id", "name", "strategy", "symbol", "timeframe", "from_date", "to_date"):
            self.assertIn(key, report["run"])
        self.assertEqual(report["evidence_level"], "report-only")
        self.assertEqual(report["total"], 7)
        self.assertEqual([g["id"] for g in report["gates"]], GATE_IDS)
        self.assertEqual(sorted(g["number"] for g in report["gates"]), list(range(1, 8)))
        self.assertEqual(report["config"]["noise_paths"], 100)
        self.assertEqual(report["config"]["random_paths"], 1000)
        self.assertEqual(report["config"]["monte_carlo_paths"], 1000)
        self.assertEqual(len(gate(report, "noise")["samples"]), 100)
        self.assertEqual(len(gate(report, "random")["samples"]), 1000)
        self.assertEqual(len(gate(report, "monte_carlo")["samples"]), 1000)
        for g in report["gates"]:
            self.assertIn(g["status"], {"pass", "fail", "insufficient"})
            for key in ("title", "subtitle", "summary", "limitation", "method", "metrics"):
                self.assertTrue(g.get(key), (g["id"], key))
            for metric in g["metrics"]:
                self.assertEqual(set(metric), {"label", "value", "unit", "format"})
        text = " ".join(report["next_steps"]).lower()
        self.assertIn("forward", text)
        self.assertIn("49", text)
        self.assertIn("not live approval", report["disclaimer"].lower())
        json.dumps(report, allow_nan=False)

    def test_nan_and_bad_inputs_never_serialise_as_non_finite_json(self):
        trades = [
            trade(float("nan"), seq=1, close_time="2024-01-01", open_price=float("nan")),
            trade("not-a-number", seq=2, close_time="2024-01-02", side=None, profit=float("inf")),
            trade(10, seq=3, close_time="2024-01-03", close_price=None),
            trade(-5, seq=4, close_time="2024-01-04", open_price=None, side="sell"),
        ]
        run = make_run(trades, net=float("nan"), pf=float("inf"),
                       metrics_overrides={"initial_deposit": float("nan")})
        report = vetting.evaluate(run, [make_run([], id="bad-peer", net=float("nan"), pf=None)], FAST)
        payload = json.dumps(report, allow_nan=False)
        self.assertNotIn("NaN", payload)
        self.assertNotIn("Infinity", payload)
        self.assertEqual(len(report["gates"]), 7)


class BaselineAndHoldoutTests(unittest.TestCase):
    def test_baseline_requires_minimum_trades_positive_net_and_pf(self):
        report = vetting.evaluate(make_run(winning_trades(40), net=100, pf=None), [], FAST)
        b = gate(report, "baseline")
        self.assertEqual(b["status"], "pass")
        self.assertIsNone(b["profit_factor"])
        self.assertEqual(b["trades"], 40)
        tiny = vetting.evaluate(make_run(winning_trades(10)), [], FAST)
        self.assertEqual(gate(tiny, "baseline")["status"], "fail")
        low_pf = vetting.evaluate(make_run(winning_trades(40), net=100, pf=1.0), [], FAST)
        self.assertEqual(gate(low_pf, "baseline")["status"], "fail")
        lower_net = vetting.evaluate(make_run(winning_trades(40), net=0, pf=2.0), [], FAST)
        self.assertEqual(gate(lower_net, "baseline")["status"], "fail")
        below = vetting.evaluate(make_run(winning_trades(40), net=100, pf=1.2), [], FAST)
        self.assertEqual(gate(below, "baseline")["status"], "pass")

    def test_holdout_is_sorted_by_close_time_then_seq_and_losing_holdout_fails(self):
        trades = []
        for seq in range(10, 0, -1):
            if seq <= 2:
                stamp = "2024-01-01 00:00:00"
            else:
                stamp = (datetime(2024, 1, 1) + timedelta(days=seq - 2)).strftime("%Y-%m-%d %H:%M:%S")
            trades.append(trade(seq * 10.0, close_time=stamp, seq=seq))
        report = vetting.evaluate(make_run(trades), [], FAST)
        h = gate(report, "holdout")
        self.assertEqual(h["status"], "pass")
        self.assertEqual(h["train"]["trades"], 8)
        self.assertEqual(h["train"]["net"], 360.0)
        self.assertEqual(h["train"]["from_date"], "2024-01-01")
        self.assertEqual(h["train"]["to_date"], "2024-01-07")
        self.assertEqual(h["holdout"]["trades"], 2)
        self.assertEqual(h["holdout"]["net"], 190.0)
        self.assertEqual(h["holdout"]["from_date"], "2024-01-08")
        self.assertEqual(h["holdout"]["to_date"], "2024-01-09")
        self.assertIsNone(h["holdout"]["profit_factor"])
        self.assertIn("retrospective", h["subtitle"].lower())
        self.assertIn("not an untouched out-of-sample", h["subtitle"].lower())
        self.assertIn("already includes", h["method"].lower())

        losing_trades = [trade(100.0, close_time=(datetime(2024, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S"), seq=i + 1) for i in range(8)]
        losing_trades += [trade(-200.0, close_time="2024-01-09 00:00:00", seq=9),
                          trade(-200.0, close_time="2024-01-10 00:00:00", seq=10)]
        losing = vetting.evaluate(make_run(losing_trades), [], {**FAST, "min_trades": 5})
        self.assertEqual(gate(losing, "baseline")["status"], "pass")
        self.assertEqual(gate(losing, "holdout")["status"], "fail")
        self.assertEqual(gate(losing, "holdout")["holdout"]["net"], -400.0)

    def test_holdout_two_trades_uses_minimum_one_rule(self):
        trades = [
            trade(10.0, seq=1, close_time="2024-01-01 00:00:00"),
            trade(20.0, seq=2, close_time="2024-01-02 00:00:00"),
        ]
        h = gate(vetting.evaluate(make_run(trades), [], FAST), "holdout")
        self.assertEqual(h["status"], "pass")
        self.assertEqual(h["train"]["trades"], 1)
        self.assertEqual(h["train"]["net"], 10.0)
        self.assertEqual(h["holdout"]["trades"], 1)
        self.assertEqual(h["holdout"]["net"], 20.0)
        self.assertIn("minimum-one rule", h["method"].lower())
        self.assertIn("capped at n − 1", h["method"])


class ProxyGateTests(unittest.TestCase):
    def test_noise_formula_and_seed_determinism(self):
        cfg = {**FAST, "noise_bps": 100.0, "seed": 4242}
        trades = [
            trade(10.0, seq=1, close_time="2024-01-01", profit=10.0, open_price=100.0, close_price=110.0),
            trade(20.0, seq=2, close_time="2024-01-02", profit=None, open_price=100.0, close_price=110.0),
        ]
        run = make_run(trades)
        report = vetting.evaluate(run, [], cfg)
        noise = gate(report, "noise")
        self.assertEqual(len(noise["samples"]), 50)
        self.assertEqual(noise["status"], "pass")
        self.assertTrue(report["config"]["noise_bps"] == 100.0)
        rng = random.Random(f"{cfg['seed']}:noise")
        expected = []
        for _ in range(50):
            entry1, exit1 = rng.random(), rng.random()
            entry2, exit2 = rng.random(), rng.random()
            cost = (entry1 * 0.01 * 100.0 * 1.0 + exit1 * 0.01 * 110.0 * 1.0
                    + entry2 * 0.01 * 100.0 * 2.0 + exit2 * 0.01 * 110.0 * 2.0)
            expected.append(30.0 - cost)
        for got, want in zip(noise["samples"], expected):
            self.assertAlmostEqual(got, want, places=9)
        self.assertAlmostEqual(noise["min"], min(expected), places=9)
        self.assertAlmostEqual(noise["median"], sorted(expected)[24] if len(expected) % 2 else (sorted(expected)[24] + sorted(expected)[25]) / 2, places=9)
        self.assertAlmostEqual(noise["worst"], min(expected), places=9)
        self.assertEqual(noise["profitable_count"], 50)
        self.assertEqual(noise["profitable_pct"], 100.0)
        again = gate(vetting.evaluate(run, [], cfg), "noise")
        self.assertEqual(noise["samples"], again["samples"])
        different_seed = gate(vetting.evaluate(run, [], {**cfg, "seed": 4243}), "noise")
        self.assertNotEqual(noise["samples"], different_seed["samples"])
        self.assertIn("proxy", noise["subtitle"].lower())
        self.assertIn("bar", noise["limitation"].lower())

    def test_noise_pass_summary_does_not_say_all_when_some_paths_lose(self):
        trades = [
            trade(10.0, seq=1, close_time="2024-01-01", open_price=100.0, close_price=101.0),
            trade(10.0, seq=2, close_time="2024-01-02", open_price=100.0, close_price=101.0),
        ]
        run = make_run(trades)
        base_cfg = {**FAST, "noise_paths": 100, "noise_bps": 100.0, "required_profitable_pct": 1}
        noise = None
        for seed in range(1, 100):
            candidate = gate(vetting.evaluate(run, [], {**base_cfg, "seed": seed}), "noise")
            if 0 < candidate["profitable_count"] < 100:
                noise = candidate
                break
        self.assertIsNotNone(noise, "no seed produced a mixed profitable/losing noise sample")
        assert noise is not None
        self.assertEqual(noise["status"], "pass")
        self.assertIn(
            f"{noise['profitable_count']} of 100 price-shock paths stay profitable", noise["summary"]
        )
        self.assertNotIn("All ", noise["summary"])

    def test_missing_sensitivity_is_degraded_and_cannot_pass_shock_gates(self):
        trades = winning_trades(40)
        trades[5]["side"] = None
        report = vetting.evaluate(make_run(trades), [], FAST)
        noise = gate(report, "noise")
        delay = gate(report, "delay")
        self.assertEqual(noise["status"], "insufficient")
        self.assertEqual(delay["status"], "insufficient")
        self.assertGreaterEqual(noise["degraded_trades"], 1)
        self.assertLess(noise["sensitivity_coverage_pct"], 100.0)
        self.assertIn("degraded", noise["summary"].lower())
        self.assertEqual(len(noise["samples"]), 50)
        all_bad = winning_trades(40)
        for t in all_bad:
            t["open_price"] = None
        report_bad = vetting.evaluate(make_run(all_bad), [], FAST)
        self.assertEqual(gate(report_bad, "noise")["status"], "insufficient")
        self.assertEqual(gate(report_bad, "delay")["status"], "insufficient")
        self.assertEqual(gate(report_bad, "noise")["sensitivity_coverage_pct"], 0.0)

    def test_random_p95_rank_seed_and_configured_beat_percentile(self):
        run = make_run(winning_trades(40))
        cfg = {**FAST, "random_paths": 200, "seed": 777}
        report = vetting.evaluate(run, [], cfg)
        r = gate(report, "random")
        self.assertEqual(len(r["samples"]), 200)
        self.assertEqual(r["actual"], 400.0)
        self.assertAlmostEqual(r["p95"], percentile(r["samples"], 95), places=9)
        self.assertEqual(r["above_threshold"], r["actual"] > r["p95"])
        self.assertEqual(r["status"], "pass" if r["above_threshold"] else "fail")
        self.assertAlmostEqual(r["percentile_rank"], 100.0 * sum(s < r["actual"] for s in r["samples"]) / len(r["samples"]), places=9)
        self.assertTrue(all(abs(s / 10 - round(s / 10)) < 1e-9 for s in r["samples"]))
        again = gate(vetting.evaluate(run, [], cfg), "random")
        self.assertEqual(r["samples"], again["samples"])
        seeded_differently = gate(vetting.evaluate(run, [], {**cfg, "seed": 778}), "random")
        self.assertNotEqual(r["samples"], seeded_differently["samples"])
        cfg90 = {**cfg, "random_beat_pct": 90}
        r90 = gate(vetting.evaluate(run, [], cfg90), "random")
        self.assertEqual(r90["beat_pct"], 90)
        self.assertAlmostEqual(r90["p95"], percentile(r90["samples"], 90), places=9)
        self.assertLessEqual(r90["p95"], r["p95"])
        self.assertIn("direction-randomised null", r["subtitle"].lower())
        self.assertIn("does not recreate random entries", r["limitation"].lower())
        self.assertIn("holding times", r["limitation"].lower())

    def test_random_gate_requires_strictly_greater_than_threshold(self):
        run = make_run([trade(0.0, seq=1), trade(0.0, seq=2, close_time="2024-01-02")], net=0, pf=0)
        r = gate(vetting.evaluate(run, [], FAST), "random")
        self.assertEqual(r["actual"], 0.0)
        self.assertEqual(r["p95"], 0.0)
        self.assertFalse(r["above_threshold"])
        self.assertEqual(r["status"], "fail")
        self.assertEqual(r["percentile_rank"], 0.0)

    def test_delay_formula_and_profitability_fail(self):
        cfg = {**FAST, "delay_bars": 3, "delay_bps_per_bar": 2.0}
        trades = [
            trade(10.0, seq=1, close_time="2024-01-01", profit=10.0, open_price=100.0, close_price=101.0),
            trade(30.0, seq=2, close_time="2024-01-02", profit=20.0, open_price=200.0, close_price=202.0),
        ]
        report = vetting.evaluate(make_run(trades), [], cfg)
        d = gate(report, "delay")
        self.assertEqual(d["status"], "pass")
        self.assertEqual([row["bars"] for row in d["rows"]], [1, 2, 3])
        expected_nets = [39.4, 38.8, 38.2]
        for row, want in zip(d["rows"], expected_nets):
            self.assertAlmostEqual(row["net"], want, places=9)
        self.assertEqual(d["worst_net"], 38.2)
        failing_cfg = {**FAST, "delay_bars": 3, "delay_bps_per_bar": 100.0}
        tiny = [trade(0.1, seq=1, close_time="2024-01-01"), trade(0.1, seq=2, close_time="2024-01-02")]
        failing = gate(vetting.evaluate(make_run(tiny), [], failing_cfg), "delay")
        self.assertEqual(failing["status"], "fail")
        self.assertTrue(all(row["net"] <= 0 for row in failing["rows"]))
        self.assertIn("proxy", failing["subtitle"].lower())
        self.assertIn("not actual bar-by-bar fill simulation", failing["limitation"].lower())

    def test_monte_carlo_determinism_drop_stats_and_profit_probability(self):
        trades = [trade(v, seq=i + 1, close_time=f"2024-01-{i + 1:02d}") for i, v in enumerate([10, -5, 20, -15, 30, -10])]
        cfg = {**FAST, "monte_carlo_paths": 200, "monte_carlo_drop_pct": 20, "seed": 99}
        run = make_run(trades)
        report = vetting.evaluate(run, [], cfg)
        mc = gate(report, "monte_carlo")
        self.assertEqual(len(mc["samples"]), 200)
        self.assertEqual(mc["paths"], 200)
        self.assertEqual(mc["drop_count"], 1)
        self.assertEqual(mc["status"], "pass" if mc["profitable_pct"] >= 100.0 else "fail")
        self.assertAlmostEqual(mc["profitable_pct"], 100.0 * sum(s > 0 for s in mc["samples"]) / 200, places=9)
        self.assertEqual(mc["profitable_count"], sum(s > 0 for s in mc["samples"]))
        self.assertAlmostEqual(mc["p5"], percentile(mc["samples"], 5), places=9)
        self.assertAlmostEqual(mc["p50"], percentile(mc["samples"], 50), places=9)
        self.assertAlmostEqual(mc["p95"], percentile(mc["samples"], 95), places=9)
        self.assertEqual(mc["min"], min(mc["samples"]))
        self.assertAlmostEqual(mc["mean"], sum(mc["samples"]) / 200, places=9)
        self.assertLessEqual(mc["p5"], mc["p50"])
        self.assertLessEqual(mc["p50"], mc["p95"])
        self.assertGreaterEqual(mc["worst_max_drawdown_pct"], 0.0)
        self.assertGreaterEqual(mc["ruin_probability_pct"], 0.0)
        self.assertLessEqual(mc["ruin_probability_pct"], 100.0)
        self.assertGreater(len(set(mc["samples"])), 1)
        self.assertEqual(mc["risk_basis"], "fixed_dollar_fallback")
        self.assertIn("fixed-dollar", mc["limitation"].lower())
        self.assertIn("not return-compounded", mc["limitation"].lower())
        self.assertIn("fixed-dollar fallback", report["disclaimer"].lower())
        again = gate(vetting.evaluate(run, [], cfg), "monte_carlo")
        self.assertEqual(mc["samples"], again["samples"])
        no_drop = gate(vetting.evaluate(run, [], {**cfg, "monte_carlo_drop_pct": 0}), "monte_carlo")
        self.assertEqual(no_drop["drop_count"], 0)
        self.assertNotEqual(no_drop["samples"], mc["samples"])
        self.assertIn("bootstrap", mc["subtitle"].lower())
        self.assertIn("skip", mc["subtitle"].lower())
        self.assertIn("not tick-level", mc["limitation"].lower())

    def test_monte_carlo_zero_drop_requirement_fails_and_ruin_is_detected(self):
        run = make_run([trade(-50.0, seq=1), trade(-50.0, seq=2, close_time="2024-01-02")],
                       net=-100.0, pf=0.0, initial_deposit=100.0)
        cfg = {**FAST, "monte_carlo_paths": 100, "monte_carlo_drop_pct": 0}
        mc = gate(vetting.evaluate(run, [], cfg), "monte_carlo")
        self.assertEqual(mc["status"], "fail")
        self.assertEqual(mc["profitable_pct"], 0.0)
        self.assertEqual(mc["ruin_probability_pct"], 100.0)
        self.assertAlmostEqual(mc["worst_max_drawdown_pct"], 100.0, places=9)
        self.assertEqual(mc["min"], -100.0)
        self.assertEqual(mc["p50"], -100.0)
        self.assertEqual(mc["risk_basis"], "fixed_dollar_fallback")

    def test_monte_carlo_return_basis_compounds_from_initial_deposit(self):
        trades = [
            trade(100.0, seq=1, close_time="2024-01-01"),
            trade(-110.0, seq=2, close_time="2024-01-02"),
        ]
        trades[0]["balance_after"] = 1100.0   # +10.0% from 1000
        trades[1]["balance_after"] = 990.0    # -10.0% from 1100
        run = make_run(trades, net=0.0, pf=0.0, initial_deposit=1000.0)
        cfg = {**FAST, "monte_carlo_paths": 200, "monte_carlo_drop_pct": 0, "seed": 99}
        report = vetting.evaluate(run, [], cfg)
        mc = gate(report, "monte_carlo")
        self.assertEqual(mc["risk_basis"], "return_compounded")
        self.assertEqual(len(mc["samples"]), 200)
        self.assertEqual({round(s, 6) for s in mc["samples"]}, {210.0, -10.0, -190.0})
        for sample in mc["samples"]:
            self.assertTrue(
                any(abs(sample - expected) < 1e-6 for expected in (210.0, -10.0, -190.0)),
                sample,
            )
        self.assertEqual(mc["profitable_count"], sum(1 for s in mc["samples"] if s > 0))
        self.assertAlmostEqual(mc["p5"], percentile(mc["samples"], 5), places=9)
        self.assertAlmostEqual(mc["p50"], percentile(mc["samples"], 50), places=9)
        self.assertAlmostEqual(mc["p95"], percentile(mc["samples"], 95), places=9)
        self.assertEqual(mc["min"], min(mc["samples"]))
        self.assertAlmostEqual(mc["mean"], sum(mc["samples"]) / 200, places=9)
        self.assertAlmostEqual(mc["worst_max_drawdown_pct"], 19.0, places=9)
        self.assertEqual(mc["ruin_probability_pct"], 0.0)
        self.assertIn("return-compounded", mc["subtitle"].lower())
        self.assertIn("balance_after", mc["method"])
        self.assertIn("compounded", mc["limitation"].lower())
        self.assertIn("percentage returns", report["disclaimer"].lower())
        basis_metrics = [m for m in mc["metrics"] if m["label"] == "Risk basis"]
        self.assertEqual(len(basis_metrics), 1)
        self.assertEqual(basis_metrics[0]["format"], "text")
        self.assertIn("return-compounded", basis_metrics[0]["value"].lower())
        again = gate(vetting.evaluate(run, [], cfg), "monte_carlo")
        self.assertEqual(mc["samples"], again["samples"])
        different_seed = gate(vetting.evaluate(run, [], {**cfg, "seed": 100}), "monte_carlo")
        self.assertNotEqual(mc["samples"], different_seed["samples"])

    def test_monte_carlo_falls_back_when_balance_after_is_missing_or_invalid(self):
        def base_trades():
            return [
                trade(1000.0, seq=1, close_time="2024-01-01"),
                trade(-500.0, seq=2, close_time="2024-01-02"),
            ]

        cases = []
        missing = base_trades()  # no balance_after keys at all
        cases.append(("missing", missing))
        partial = base_trades()
        partial[0]["balance_after"] = 11000.0
        cases.append(("partial", partial))
        invalid = base_trades()
        invalid[0]["balance_after"] = 100.0     # net 1000 => pre-trade balance -900
        invalid[1]["balance_after"] = 9500.0
        cases.append(("nonpositive-pretrade", invalid))
        nonfinite = base_trades()
        nonfinite[0]["balance_after"] = float("nan")
        nonfinite[1]["balance_after"] = 9500.0
        cases.append(("nonfinite", nonfinite))

        cfg = {**FAST, "monte_carlo_paths": 200, "monte_carlo_drop_pct": 0, "seed": 99}
        for label, trades in cases:
            with self.subTest(case=label):
                run = make_run(trades, net=500.0, pf=2.0, initial_deposit=10000.0)
                report = vetting.evaluate(run, [], cfg)
                mc = gate(report, "monte_carlo")
                self.assertEqual(mc["risk_basis"], "fixed_dollar_fallback")
                self.assertEqual(len(set(mc["samples"])), 3)
                for sample in mc["samples"]:
                    self.assertTrue(
                        any(abs(sample - expected) < 1e-6 for expected in (2000.0, 500.0, -1000.0)),
                        sample,
                    )
                self.assertIn("fixed-dollar", mc["subtitle"].lower())
                self.assertIn("not return-compounded", mc["limitation"].lower())
                self.assertIn("fixed-dollar fallback", report["disclaimer"].lower())
                basis_metrics = [m for m in mc["metrics"] if m["label"] == "Risk basis"]
                self.assertEqual(len(basis_metrics), 1)
                self.assertIn("fixed-dollar", basis_metrics[0]["value"].lower())


class ParameterGridTests(unittest.TestCase):
    def test_parameter_grid_matches_dedupes_and_reports_insufficient_fail_pass(self):
        base = make_run(winning_trades(2), id="base-run", name="Base", inputs={"A": "1", "B": "2"})
        peers = [
            make_run([], id="p1-base-settings", inputs={"B": "2", "A": "1"}, net=999, pf=9.0),
            make_run([], id="p2", inputs={"A": "3", "B": "2"}, net=500, pf=2.0,
                     metrics_overrides={"total_trades": 80}),
            make_run([], id="p3-dup-of-p2", inputs={"B": "2", "A": "3"}, net=-100, pf=0.5,
                     metrics_overrides={"total_trades": 12}),
            make_run([], id="p6", inputs={"A": "4", "B": "2"}, net=-100, pf=0.5),
            make_run([], id="p7-no-inputs", inputs=None, net=50, pf=1.5),
            make_run([], id="p4-other-period", inputs={"A": "8", "B": "2"}, from_date="2022-01-01", net=500, pf=2.0),
            make_run([], id="p5-other-strategy", inputs={"A": "9", "B": "2"}, strategy="Other", net=500, pf=2.0),
            make_run([], id="base-run", inputs={"A": "999", "B": "2"}, net=500, pf=2.0),
            base,
        ]
        cfg = {**FAST, "required_grid_size": 4, "required_profitable_pct": 75}
        report = vetting.evaluate(base, peers, cfg)
        grid = gate(report, "parameter_grid")
        self.assertEqual(grid["available_count"], 4)
        self.assertEqual(grid["required_grid_size"], 4)
        self.assertEqual(grid["profitable_count"], 3)
        self.assertEqual(grid["profitable_pct"], 75.0)
        self.assertEqual([row["id"] for row in grid["rows"]], ["p2", "p6", "p7-no-inputs"])
        p2 = grid["rows"][0]
        self.assertEqual(p2["net"], 500.0)
        self.assertEqual(p2["profit_factor"], 2.0)
        self.assertEqual(p2["trades"], 80)
        self.assertEqual(grid["status"], "pass")
        self.assertEqual(gate(vetting.evaluate(base, peers, {**cfg, "required_profitable_pct": 100}), "parameter_grid")["status"], "fail")
        self.assertEqual(gate(vetting.evaluate(base, peers, {**cfg, "required_grid_size": 5}), "parameter_grid")["status"], "insufficient")
        self.assertIn("distinct", grid["method"].lower())
        self.assertIn("same strategy", grid["limitation"].lower())
        self.assertIn("duplicates", grid["limitation"].lower())
        self.assertIn("49", grid["limitation"])

    def test_parameter_grid_requires_49_and_passes_with_synthetic_49_peers(self):
        base = make_run(winning_trades(2), id="base-run")
        cfg = {**FAST, "required_grid_size": 49, "required_profitable_pct": 100}
        below = gate(vetting.evaluate(base, distinct_peers(47), cfg), "parameter_grid")
        self.assertEqual(below["available_count"], 48)
        self.assertEqual(below["status"], "insufficient")

        exactly = gate(vetting.evaluate(base, distinct_peers(48), cfg), "parameter_grid")
        self.assertEqual(exactly["available_count"], 49)
        self.assertEqual(exactly["profitable_count"], 49)
        self.assertEqual(exactly["profitable_pct"], 100.0)
        self.assertEqual(exactly["status"], "pass")

        with_extra = gate(vetting.evaluate(base, distinct_peers(49), cfg), "parameter_grid")
        self.assertEqual(with_extra["available_count"], 50)
        self.assertEqual(with_extra["status"], "pass")

        one_loser = distinct_peers(48)
        one_loser[-1] = make_run([], id=one_loser[-1]["id"], inputs={"A": "loser", "B": "2"},
                                 net=-100, pf=0.5, metrics_overrides={"total_trades": 50})
        counted_but_failing = gate(vetting.evaluate(base, one_loser, cfg), "parameter_grid")
        self.assertEqual(counted_but_failing["available_count"], 49)
        self.assertEqual(counted_but_failing["profitable_count"], 48)
        self.assertEqual(counted_but_failing["status"], "fail")


class EdgeAndVerdictTests(unittest.TestCase):
    def test_zero_trades_are_insufficient_not_crash(self):
        run = make_run([], net=0, pf=None)
        report = vetting.evaluate(run, [], FAST)
        self.assertEqual(report["verdict"], "HOLD")
        self.assertEqual(report["total"], 7)
        self.assertEqual(report["passed"], 0)
        self.assertEqual(report["failed"], 0)
        self.assertEqual(report["insufficient"], 7)
        self.assertTrue(all(g["status"] == "insufficient" for g in report["gates"]))
        for gate_id in ("holdout", "noise", "random", "delay", "monte_carlo"):
            self.assertFalse(gate(report, gate_id).get("samples", []))
        json.dumps(report, allow_nan=False)

    def test_one_trade_tiny_run_guards(self):
        run = make_run([trade(100.0)], net=100.0, pf=None)
        report = vetting.evaluate(run, [], FAST)
        self.assertEqual(gate(report, "baseline")["status"], "fail")
        for gate_id in ("holdout", "noise", "random", "delay", "monte_carlo"):
            self.assertEqual(gate(report, gate_id)["status"], "insufficient", gate_id)
        self.assertEqual(gate(report, "parameter_grid")["status"], "insufficient")
        self.assertEqual(report["verdict"], "REJECT")
        self.assertEqual(report["failed"], 1)
        self.assertEqual(report["passed"], 0)

    def test_verdict_precedence_advance_hold_reject(self):
        winning = make_run(winning_trades(40))
        advance = vetting.evaluate(winning, distinct_peers(48), ALL_PASS)
        self.assertEqual(advance["verdict"], "ADVANCE")
        self.assertEqual((advance["passed"], advance["failed"], advance["insufficient"]), (7, 0, 0))
        self.assertEqual([g["status"] for g in advance["gates"]], ["pass"] * 7)
        self.assertIn("forward test", advance["gates"][0]["limitation"].lower() + " " + advance["disclaimer"].lower())

        hold = vetting.evaluate(winning, distinct_peers(47), ALL_PASS)
        self.assertEqual(hold["verdict"], "HOLD")
        self.assertEqual((hold["passed"], hold["failed"], hold["insufficient"]), (6, 0, 1))
        self.assertEqual(gate(hold, "parameter_grid")["status"], "insufficient")

        losing_trades = [trade(20.0, close_time=(datetime(2024, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S"), seq=i + 1) for i in range(32)]
        losing_trades += [trade(-30.0, close_time=(datetime(2024, 2, 2) + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S"), seq=33 + i) for i in range(8)]
        losing = vetting.evaluate(make_run(losing_trades), [], FAST)
        self.assertEqual(gate(losing, "baseline")["status"], "pass")
        self.assertEqual(gate(losing, "holdout")["status"], "fail")
        self.assertEqual(losing["verdict"], "REJECT")
        self.assertGreaterEqual(losing["failed"], 1)
        self.assertGreaterEqual(losing["insufficient"], 1)
        self.assertEqual(losing["passed"] + losing["failed"] + losing["insufficient"], 7)


class ApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        import server
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = ingest_mt5.DB_PATH
        ingest_mt5.DB_PATH = Path(self._tmp.name) / "backtests.sqlite"
        con = ingest_mt5.init_db()
        base = make_run(winning_trades(8), id="api-base", name="API base")
        self.base = base
        peer = make_run([], id="api-peer", name="API peer", inputs={"A": "other"}, net=500, pf=2.0,
                        metrics_overrides={"total_trades": 50})
        for run in (base, peer, make_run(winning_trades(8), id="api-other-period", from_date="2022-01-01")):
            con.execute("INSERT OR REPLACE INTO runs(id,name,source_path,source_format,sha256,ingested_at,payload) VALUES(?,?,?,?,?,?,?)",
                        (run["id"], run["name"], "synthetic", "test", "sha", "2026-01-01T00:00:00Z",
                         json.dumps(run)))
        con.commit()
        con.close()
        self.client = TestClient(server.app)
        self.app = server

    def tearDown(self):
        self.client.close()
        ingest_mt5.DB_PATH = self._orig_db
        self._tmp.cleanup()

    def _snapshot(self):
        con = ingest_mt5.init_db()
        rows = con.execute("SELECT id, sha256, ingested_at, payload FROM runs ORDER BY id").fetchall()
        con.close()
        return rows

    def test_get_default_and_post_override_are_report_only(self):
        before = self._snapshot()
        response = self.client.get("/api/runs/api-base/vet")
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["evidence_level"], "report-only")
        self.assertEqual(report["total"], 7)
        self.assertEqual([g["id"] for g in report["gates"]], GATE_IDS)
        self.assertEqual(report["config"], vetting.DEFAULT_CONFIG)
        posted = self.client.post("/api/runs/api-base/vet", json={
            "holdout_pct": 25, "noise_paths": 50, "random_paths": 100, "monte_carlo_paths": 100,
        })
        self.assertEqual(posted.status_code, 200, posted.text)
        custom = posted.json()
        self.assertEqual(custom["config"]["holdout_pct"], 25)
        self.assertEqual(custom["config"]["noise_paths"], 50)
        self.assertEqual(gate(custom, "holdout")["holdout"]["trades"], 2)
        self.assertEqual(gate(custom, "parameter_grid")["available_count"], 2)
        self.assertEqual(self._snapshot(), before)
        no_body = self.client.post("/api/runs/api-base/vet")
        self.assertEqual(no_body.status_code, 200, no_body.text)
        self.assertEqual(no_body.json()["config"], vetting.DEFAULT_CONFIG)

    def test_bad_config_is_4xx_and_unknown_run_is_404(self):
        before = self._snapshot()
        for body in ({"holdout_pct": 51}, {"noise_paths": 49}, {"random_paths": "many"},
                     {"monte_carlo_drop_pct": 51}, {"unknown": 1}, {"noise_bps": -1},
                     {"delay_bars": 0}, {"required_grid_size": 0}):
            with self.subTest(body=body):
                response = self.client.post("/api/runs/api-base/vet", json=body)
                self.assertIn(response.status_code, (400, 422), response.text)
        self.assertEqual(self.client.get("/api/runs/no-such-run/vet").status_code, 404)
        self.assertEqual(self.client.post("/api/runs/no-such-run/vet", json={}).status_code, 404)
        self.assertEqual(self._snapshot(), before)

    def test_health_and_info_report_030(self):
        health = self.client.get("/api/health").json()
        info = self.client.get("/api/info").json()
        self.assertEqual(health["version"], "0.3.0")
        self.assertEqual(info["version"], "0.3.0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
