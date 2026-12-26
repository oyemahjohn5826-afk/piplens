from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof.bar_tests import (
    SCHEMA,
    BarTestError,
    bars_from_array,
    compare_to_distribution,
    draw_random_trades,
    eligible_entry_indices,
    exit_bar_indices,
    load_bars,
    main,
    normalize_bar_times,
    parse_timestamp,
    random_trade_returns,
    run_random_entry_benchmark,
)
from proof.util import sha256_file

BASE = 1698796800  # 2023-11-01T00:00:00Z
DAY = 86400
CONTRACT = 100.0


def bars_array(times, opens, closes=None, time_dtype=None):
    times = np.asarray(times)
    opens = np.asarray(opens, dtype=np.float64)
    closes = opens.copy() if closes is None else np.asarray(closes, dtype=np.float64)
    assert len(times) == len(opens) == len(closes)
    arr = np.empty(
        len(times),
        dtype=np.dtype(
            [
                ("time", np.int64 if time_dtype is None else time_dtype),
                ("open", "<f8"),
                ("high", "<f8"),
                ("low", "<f8"),
                ("close", "<f8"),
            ]
        ),
    )
    arr["time"] = times
    arr["open"] = opens
    arr["close"] = closes
    arr["high"] = np.maximum(opens, closes)
    arr["low"] = np.minimum(opens, closes)
    return arr


def flat_case(n=10, start=BASE):
    times = start + 60 * np.arange(n)
    opens = 100.0 + np.arange(n, dtype=np.float64)
    return bars_array(times, opens, opens + 1.0)


def make_trade(
    ticket="t1",
    open_time="2023-11-01 00:00:20",
    side="buy",
    volume=0.01,
    open_price=100.0,
    close_price=110.0,
    commission=0.0,
    swap=0.0,
    duration_minutes=1.0,
    net_profit=None,
):
    sign = 1.0 if str(side).lower() in ("buy", "long") else -1.0
    profit = sign * (close_price - open_price) * volume * CONTRACT
    if net_profit is None:
        net_profit = round(profit + commission + swap, 2)
    return {
        "ticket": ticket,
        "open_time": open_time,
        "close_time": open_time,
        "symbol": "XAUUSD",
        "side": side,
        "type": str(side).upper(),
        "volume": volume,
        "open_price": open_price,
        "close_price": close_price,
        "commission": commission,
        "swap": swap,
        "profit": profit,
        "net_profit": net_profit,
        "duration_minutes": duration_minutes,
    }


def make_report(trades, start="2023-11-01", end="2023-11-02"):
    return {
        "metadata": {
            "symbol": "XAUUSD",
            "timeframe": "M30",
            "from_date": start,
            "to_date": end,
        },
        "trades": trades,
    }


def rich_case():
    """Mixed-direction, mixed-duration synthetic case with costs, all exits in range."""
    n = 20
    # Six extra bars sit after the window: they exist only as exits for entries near
    # the window end, so long durations cannot run out of loaded data.
    times = np.concatenate([BASE + 60 * np.arange(n), BASE + DAY + 60 * np.arange(6)])
    opens = 100.0 + np.arange(n + 6, dtype=np.float64)
    deltas = np.array(
        [0.4, -0.2, 0.3, -0.5, 0.6, -0.1, 0.2, 0.5, -0.3, 0.1,
         -0.4, 0.7, -0.2, 0.3, -0.6, 0.5, 0.2, -0.1, 0.4, -0.3,
         0.3, -0.4, 0.2, 0.5, -0.2, 0.1]
    )
    arr = bars_array(times, opens, opens + deltas)
    sides = ["buy", "buy", "sell", "sell", "buy", "sell"]
    moves = [0.4, -0.3, 0.7, -0.2, 0.1, -0.5]
    durations = [0.5, 1.0, 2.0, 3.0, 5.0, 1.5]
    trades = []
    for i in range(6):
        open_time = datetime.fromtimestamp(BASE + 20 + 60 * i, timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        price = 100.0 + i
        trades.append(
            make_trade(
                ticket=f"T{i + 1}",
                open_time=open_time,
                side=sides[i],
                volume=0.01,
                open_price=price,
                close_price=price + moves[i],
                commission=-0.05 if i in (2, 4) else 0.0,
                swap=-0.02 if i == 3 else 0.0,
                duration_minutes=durations[i],
            )
        )
    return make_report(trades), arr


def single_entry_case(close_price=144.0, trades=None, **trade_kwargs):
    """Only one bar is in the report window, so every random entry is forced to it.

    Bar 3 (23:59:00) opens at 128. Exits at +1/+2 minutes are bars 4/5 closing at 144/160.
    These are binary-exact so the spread=8 tie (0.25) is an exact float equality.
    The other bars sit before or after the window and are used only for exit lookup.
    """
    times = BASE + np.array([-180, -120, -60, DAY - 60, DAY, DAY + 60])
    arr = bars_array(times, [90, 91, 92, 128, 138, 148], [91, 92, 93, 140, 144, 160])
    if trades is None:
        trades = [
            make_trade(
                ticket="A",
                open_time="2023-11-01 23:59:20",
                open_price=128.0,
                close_price=close_price,
                duration_minutes=1.0,
                **trade_kwargs,
            ),
            make_trade(
                ticket="B",
                open_time="2023-11-01 23:59:30",
                open_price=128.0,
                close_price=close_price,
                duration_minutes=2.0,
                **trade_kwargs,
            ),
        ]
    return make_report(trades), arr


class TimeNormalizationTests(unittest.TestCase):
    def test_normalize_bar_times_detects_units(self):
        for unit, multiplier in (
            ("seconds", 1),
            ("milliseconds", 1_000),
            ("microseconds", 1_000_000),
            ("nanoseconds", 1_000_000_000),
        ):
            with self.subTest(unit=unit):
                raw = np.array([BASE * multiplier, (BASE + 60) * multiplier], dtype=np.int64)
                seconds, detected = normalize_bar_times(raw)
                self.assertEqual(detected, unit)
                np.testing.assert_array_equal(seconds, [BASE, BASE + 60])
                self.assertEqual(seconds.dtype, np.int64)

        raw = np.array(["2023-11-01T00:00:00", "2023-11-01T00:01:00"], dtype="datetime64[s]")
        seconds, detected = normalize_bar_times(raw)
        self.assertEqual(detected, "datetime64")
        np.testing.assert_array_equal(seconds, [BASE, BASE + 60])

    def test_report_timestamps_are_naive_utc_and_offsets_are_converted(self):
        expected = BASE + 3600 + 55 * 60 + 20
        self.assertEqual(parse_timestamp("2023-11-01 01:55:20"), expected)
        self.assertEqual(parse_timestamp("2023-11-01T01:55:20Z"), expected)
        self.assertEqual(parse_timestamp("2023-11-01T03:55:20+02:00"), expected)
        self.assertEqual(parse_timestamp("2023-11-01"), BASE)
        with self.assertRaises(BarTestError):
            parse_timestamp("not-a-timestamp")

    def test_load_bars_accepts_millisecond_npy(self):
        arr = flat_case(5)
        arr["time"] = arr["time"] * 1000
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bars.npy"
            np.save(path, arr)
            bars = load_bars(path)
        self.assertEqual(bars.time_unit, "milliseconds")
        np.testing.assert_array_equal(bars.times, BASE + 60 * np.arange(5))
        np.testing.assert_array_equal(bars.open, [100, 101, 102, 103, 104])
        np.testing.assert_array_equal(bars.close, [101, 102, 103, 104, 105])

    def test_bars_from_array_rejects_missing_or_broken_fields(self):
        good = flat_case(3)
        with self.assertRaises(BarTestError):
            bars_from_array(good[["time", "open", "high", "low"]])

        reversed_times = good.copy()
        reversed_times["time"] = reversed_times["time"][::-1]
        with self.assertRaises(BarTestError):
            bars_from_array(reversed_times)

        duplicate = good.copy()
        duplicate["time"][1] = duplicate["time"][0]
        with self.assertRaises(BarTestError):
            bars_from_array(duplicate)

        nan_close = good.copy()
        nan_close["close"][1] = np.nan
        with self.assertRaises(BarTestError):
            bars_from_array(nan_close)

        negative_open = good.copy()
        negative_open["open"][0] = -1.0
        with self.assertRaises(BarTestError):
            bars_from_array(negative_open)

        impossible_high = good.copy()
        impossible_high["high"][0] = 1.0
        with self.assertRaises(BarTestError):
            bars_from_array(impossible_high)


class WindowAndActualTests(unittest.TestCase):
    def test_window_match_stats_and_bars_in_range(self):
        times = BASE + 60 * np.arange(5)
        arr = bars_array(times, [100, 101, 102, 103, 104], [101, 102, 103, 104, 105])
        trades = [
            make_trade(ticket="before", open_time="2023-10-31 23:59:00", open_price=100.0, close_price=101.0),
            make_trade(ticket="in1", open_time="2023-11-01 00:00:20", open_price=100.0, close_price=101.0),
            make_trade(ticket="in2", open_time="2023-11-01 00:01:20", side="sell", open_price=101.0, close_price=100.0),
            make_trade(ticket="after", open_time="2023-11-02 00:00:00", open_price=100.0, close_price=101.0),
            make_trade(ticket="bad", open_time="not-a-date", open_price=100.0, close_price=101.0),
        ]
        evidence = run_random_entry_benchmark(
            make_report(trades), bars_from_array(arr), paths=8, seed=5, spread_usd=0.0
        )
        tr = evidence["trades"]
        self.assertEqual(tr["total_in_report"], 5)
        self.assertEqual(tr["before_range"], 1)
        self.assertEqual(tr["after_range"], 1)
        self.assertEqual(tr["unknown_time"], 1)
        self.assertEqual(tr["in_window"], 2)
        self.assertEqual(tr["used"], 2)
        self.assertEqual(tr["excluded"], 0)
        self.assertEqual(tr["long"], 1)
        self.assertEqual(tr["short"], 1)
        self.assertEqual(tr["entry_bar_matched"], 2)
        self.assertEqual(evidence["bars"]["count_loaded"], 5)
        self.assertEqual(evidence["bars"]["count_in_window"], 5)
        self.assertEqual(evidence["bars"]["eligible_entry_bars"], 4)
        self.assertEqual(evidence["bars"]["first_in_window"], "2023-11-01T00:00:00+00:00")
        self.assertEqual(evidence["bars"]["last_in_window"], "2023-11-01T00:04:00+00:00")
        self.assertEqual(evidence["window"]["start"], "2023-11-01T00:00:00+00:00")
        self.assertEqual(evidence["window"]["end"], "2023-11-02T00:00:00+00:00")
        self.assertTrue(evidence["window"]["end_exclusive"])

    def test_actual_return_is_signed_net_profit_over_notional(self):
        arr = flat_case(10)
        trades = [
            # buy: profit 10, commission -0.5, swap -0.1 -> net 9.4; notional 0.01*100*2000 = 2000
            make_trade(
                ticket="L", open_time="2023-11-01 00:00:20", side="buy", volume=0.01,
                open_price=2000.0, close_price=2010.0, commission=-0.5, swap=-0.1,
                duration_minutes=1.0,
            ),
            # sell: price fell 20; profit 40 on notional 0.02*100*2500 = 5000 -> return +0.008
            make_trade(
                ticket="S", open_time="2023-11-01 00:01:20", side="sell", volume=0.02,
                open_price=2500.0, close_price=2480.0, duration_minutes=2.0,
            ),
        ]
        report = make_report(trades)
        evidence = run_random_entry_benchmark(report, bars_from_array(arr), paths=8, seed=3, spread_usd=0.0)
        self.assertEqual(evidence["actual"]["n"], 2)
        self.assertAlmostEqual(evidence["actual"]["total_return"], 0.0047 + 0.008, places=15)
        self.assertAlmostEqual(evidence["actual"]["avg_return"], (0.0047 + 0.008) / 2, places=15)
        self.assertEqual(evidence["trades"]["long"], 1)
        self.assertEqual(evidence["trades"]["short"], 1)

    def test_unreliable_trades_are_excluded_with_reasons(self):
        times = BASE + np.array([0, 60, 360])  # gap between 00:01 and 00:06
        arr = bars_array(times, [100, 101, 106], [101, 102, 107])
        trades = [
            make_trade(ticket="ok", open_time="2023-11-01 00:00:20", open_price=100.0, close_price=101.0, duration_minutes=1.0),
            # falls in the data gap: no M1 bar contains 00:02
            make_trade(ticket="gap", open_time="2023-11-01 00:02:20", open_price=101.0, close_price=102.0, duration_minutes=1.0),
            # sell that gained 1.0 on price, but net_profit claims -1.0: side/gross inconsistent
            make_trade(
                ticket="wrong", open_time="2023-11-01 00:01:20", side="sell", open_price=101.0,
                close_price=100.0, net_profit=-1.0, duration_minutes=1.0,
            ),
        ]
        evidence = run_random_entry_benchmark(
            make_report(trades), bars_from_array(arr), paths=5, seed=1, spread_usd=0.0
        )
        tr = evidence["trades"]
        self.assertEqual(tr["in_window"], 3)
        self.assertEqual(tr["used"], 1)
        self.assertEqual(tr["excluded"], 2)
        self.assertEqual(tr["excluded_reasons"], {"missing_entry_bar": 1, "inconsistent_net_profit": 1})


class StrategyDrawTests(unittest.TestCase):
    def test_draw_preserves_direction_and_duration_multisets(self):
        rng = np.random.default_rng(11)
        sides = np.array([1, 1, 1, -1, -1, -1, -1], dtype=np.int8)
        durations = np.array([0.33, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0])
        for _ in range(25):
            positions, drawn_sides, drawn_durations = draw_random_trades(rng, 97, sides, durations)
            self.assertEqual(positions.shape, (7,))
            self.assertTrue(np.all((positions >= 0) & (positions < 97)))
            np.testing.assert_array_equal(np.sort(drawn_sides), np.sort(sides))
            np.testing.assert_array_equal(np.sort(drawn_durations), np.sort(durations))

    def test_draw_is_uniform_over_the_pool(self):
        rng = np.random.default_rng(17)
        sides = np.ones(5000, dtype=np.int8)
        durations = np.full(5000, 1.0)
        positions, _, _ = draw_random_trades(rng, 97, sides, durations)
        counts = np.bincount(positions, minlength=97)
        self.assertEqual(len(counts), 97)
        self.assertTrue(np.all(counts > 0))
        self.assertGreaterEqual(int(counts.min()), 20)
        self.assertLessEqual(int(counts.max()), 90)

    def test_eligible_entries_are_all_window_bars_with_a_later_bar(self):
        times = BASE + 60 * np.arange(5)
        np.testing.assert_array_equal(eligible_entry_indices(times, BASE, BASE + 300), [0, 1, 2, 3])
        np.testing.assert_array_equal(eligible_entry_indices(times, BASE, BASE + 240), [0, 1, 2, 3])
        np.testing.assert_array_equal(eligible_entry_indices(times, BASE, BASE + 180), [0, 1, 2])
        np.testing.assert_array_equal(eligible_entry_indices(times, BASE + 600, BASE + 900), [])


class ExitAndReturnTests(unittest.TestCase):
    def test_exit_is_first_bar_at_or_after_duration_min_one_bar_and_bounded(self):
        times = BASE + np.array([0, 60, 120, 180, 600])
        exits = exit_bar_indices(times, [0, 0, 0, 3, 4], [0.1, 1.0, 2.5, 1.0, 1.0])
        np.testing.assert_array_equal(exits, [1, 1, 3, 4, 5])

    def test_random_returns_use_exit_close_only_and_apply_costs(self):
        times = BASE + np.array([0, 60, 120, 180])
        base = bars_from_array(bars_array(times, [100, 110, 120, 130], [101, 115, 125, 135]))
        entries = np.array([0, 0])
        sides = np.array([1, -1])
        durations = np.array([1.0, 2.0])
        returns, ok = random_trade_returns(
            base, entries, sides, durations, spread_usd=0.0, cost_rate=0.0
        )
        self.assertTrue(ok.all())
        np.testing.assert_allclose(returns, [0.15, -0.25], atol=1e-15)

        # A wild move after the exit bar must not change either trade.
        later = bars_from_array(bars_array(times, [100, 110, 120, 130], [101, 115, 125, 9999.0]))
        returns_later, _ = random_trade_returns(
            later, entries, sides, durations, spread_usd=0.0, cost_rate=0.0
        )
        np.testing.assert_allclose(returns_later, returns, atol=0.0)

        # spread is USD per ounce round trip divided by the entry price; rate is additive.
        returns_costed, _ = random_trade_returns(
            base, entries, sides, durations, spread_usd=10.0, cost_rate=0.001
        )
        np.testing.assert_allclose(returns_costed, [0.15 - 0.1 - 0.001, -0.25 - 0.1 - 0.001], atol=1e-15)

        # Insufficient history is marked, never silently truncated to a later close.
        returns_bad, ok_bad = random_trade_returns(
            base, np.array([0, 2]), np.array([1, 1]), np.array([10.0, 1.0]),
            spread_usd=0.0, cost_rate=0.0,
        )
        self.assertEqual(ok_bad.tolist(), [False, True])
        self.assertTrue(np.isnan(returns_bad[0]))
        self.assertAlmostEqual(float(returns_bad[1]), 135.0 / 120.0 - 1.0, places=15)


class DistributionTests(unittest.TestCase):
    def test_pass_requires_actual_strictly_above_p95(self):
        totals = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
        above = compare_to_distribution(4.5, totals)
        self.assertTrue(above["pass"])
        self.assertEqual(above["verdict"], "pass")
        self.assertAlmostEqual(above["p95"], 3.8)
        self.assertEqual(above["percentile_rank"], 100.0)
        self.assertEqual(set(above["distribution"]), {"mean", "std", "min", "p05", "p50", "p95", "p99", "max"})

        exact = compare_to_distribution(3.8, totals)
        self.assertFalse(exact["pass"])  # equality with p95 is not a pass
        self.assertEqual(exact["verdict"], "fail")
        self.assertEqual(exact["percentile_rank"], 80.0)

        median = compare_to_distribution(2.0, totals)
        self.assertEqual(median["percentile_rank"], 50.0)
        self.assertFalse(median["pass"])

        lowest = compare_to_distribution(-1.0, totals)
        self.assertEqual(lowest["percentile_rank"], 0.0)
        self.assertFalse(lowest["pass"])

        top = compare_to_distribution(4.0, totals)
        self.assertEqual(top["percentile_rank"], 90.0)
        self.assertTrue(top["pass"])


class BenchmarkTests(unittest.TestCase):
    def test_evidence_schema_formulas_and_cost_assumptions(self):
        report, arr = rich_case()
        bars = bars_from_array(arr)
        evidence = run_random_entry_benchmark(report, bars, paths=40, seed=42, spread_usd=0.5)
        self.assertEqual(evidence["schema"], SCHEMA)
        self.assertIn("generated_at", evidence)
        self.assertEqual(evidence["parameters"]["paths"], 40)
        self.assertEqual(evidence["parameters"]["seed"], 42)
        self.assertEqual(evidence["parameters"]["spread_usd"], 0.5)
        self.assertEqual(evidence["trades"]["used"], 6)
        self.assertEqual(evidence["bars"]["count_loaded"], 26)
        self.assertEqual(evidence["bars"]["count_in_window"], 20)
        self.assertEqual(evidence["bars"]["eligible_entry_bars"], 20)
        self.assertEqual(evidence["random"]["paths_requested"], 40)
        self.assertEqual(evidence["random"]["paths_valid"], 40)
        self.assertEqual(evidence["random"]["paths_invalid"], 0)
        self.assertEqual(len(evidence["random"]["path_totals"]), 40)

        manual = [
            t["net_profit"] / (t["volume"] * CONTRACT * t["open_price"])
            for t in report["trades"]
        ]
        self.assertAlmostEqual(evidence["actual"]["total_return"], sum(manual), places=14)
        self.assertAlmostEqual(evidence["actual"]["avg_return"], sum(manual) / len(manual), places=14)
        self.assertEqual(evidence["actual"]["n"], 6)

        costs = evidence["costs"]
        expected_rate = float(
            np.mean(
                [
                    -(t["commission"] + t["swap"])
                    / (t["volume"] * CONTRACT * t["open_price"])
                    for t in report["trades"]
                ]
            )
        )
        self.assertAlmostEqual(costs["commission_swap_rate_mean"], expected_rate, places=15)
        self.assertEqual(costs["spread_usd_per_oz_round_trip"], 0.5)
        self.assertEqual(costs["contract_size"], CONTRACT)

        comparison = evidence["comparison"]
        totals = np.array(evidence["random"]["path_totals"])
        self.assertAlmostEqual(comparison["p95"], float(np.percentile(totals, 95)), places=15)
        self.assertEqual(comparison["distribution"]["p50"], float(np.percentile(totals, 50)))
        self.assertEqual(
            comparison["pass"], evidence["actual"]["total_return"] > comparison["p95"]
        )
        self.assertEqual(
            comparison["verdict"], "pass" if comparison["pass"] else "fail"
        )
        self.assertTrue(evidence["methodology"])
        self.assertTrue(evidence["limitations"])

    def test_same_seed_is_deterministic_and_another_seed_differs(self):
        report, arr = rich_case()
        bars = bars_from_array(arr)
        first = run_random_entry_benchmark(report, bars, paths=60, seed=42)
        second = run_random_entry_benchmark(report, bars, paths=60, seed=42)
        other = run_random_entry_benchmark(report, bars, paths=60, seed=43)
        for key in ("random", "actual", "comparison", "trades", "costs", "bars", "parameters"):
            self.assertEqual(first[key], second[key], key)
        self.assertEqual(first["random"]["path_totals"], second["random"]["path_totals"])
        self.assertNotEqual(first["random"]["path_totals"], other["random"]["path_totals"])

    def test_exact_random_returns_and_pass_fail(self):
        report, arr = single_entry_case(close_price=144.0)
        bars = bars_from_array(arr)

        low_no_spread = run_random_entry_benchmark(report, bars, paths=1, seed=0, spread_usd=0.0)
        # actual: two trades, each 16 USD profit on 128 USD notional = 0.125 -> 0.25
        self.assertEqual(low_no_spread["actual"]["total_return"], 0.25)
        # random: (144/128 - 1) + (160/128 - 1) = 0.125 + 0.25 = 0.375
        self.assertEqual(low_no_spread["random"]["path_totals"][0], 0.375)
        self.assertFalse(low_no_spread["comparison"]["pass"])
        self.assertEqual(low_no_spread["comparison"]["percentile_rank"], 0.0)

        # 8 USD spread on a 128 USD entry = 0.0625 per trade; random total becomes 0.125+0.25-0.125 = 0.25.
        low_spread = run_random_entry_benchmark(report, bars, paths=1, seed=0, spread_usd=8.0)
        self.assertEqual(low_spread["random"]["path_totals"][0], 0.25)
        self.assertEqual(low_spread["actual"]["total_return"], low_spread["random"]["path_totals"][0])
        self.assertFalse(low_spread["comparison"]["pass"])  # tie with p95 is a fail
        self.assertEqual(low_spread["comparison"]["percentile_rank"], 50.0)

        high_report, _ = single_entry_case(close_price=160.0)
        high = run_random_entry_benchmark(high_report, bars, paths=1, seed=0, spread_usd=8.0)
        self.assertEqual(high["actual"]["total_return"], 0.5)
        self.assertTrue(high["comparison"]["pass"])
        self.assertEqual(high["comparison"]["verdict"], "pass")
        self.assertEqual(high["comparison"]["percentile_rank"], 100.0)

        high_no_spread = run_random_entry_benchmark(high_report, bars, paths=1, seed=0, spread_usd=0.0)
        self.assertEqual(high_no_spread["random"]["path_totals"][0], 0.375)
        self.assertTrue(high_no_spread["comparison"]["pass"])

    def test_commission_and_swap_rate_is_charged_to_random_returns(self):
        report, arr = single_entry_case(close_price=144.0, commission=-0.01, swap=-0.02)
        evidence = run_random_entry_benchmark(
            report, bars_from_array(arr), paths=1, seed=0, spread_usd=0.0
        )
        # per-trade cost rate = -(-0.01 - 0.02) / (0.01 * 100 * 128) = 0.000234375
        self.assertAlmostEqual(evidence["costs"]["commission_swap_rate_mean"], 0.000234375, places=15)
        self.assertAlmostEqual(evidence["actual"]["total_return"], 2 * 15.97 / 128.0, places=12)
        self.assertAlmostEqual(
            evidence["random"]["path_totals"][0], 0.375 - 2 * 0.000234375, places=12
        )

    def test_paths_without_an_exit_bar_are_skipped_not_truncated(self):
        arr = flat_case(5)
        report = make_report(
            [
                make_trade(ticket="A", open_price=100.0, close_price=101.0, duration_minutes=2.0),
                make_trade(ticket="B", open_price=100.0, close_price=101.0, duration_minutes=2.0),
            ]
        )
        evidence = run_random_entry_benchmark(
            report, bars_from_array(arr), paths=40, seed=3, spread_usd=0.0
        )
        random = evidence["random"]
        self.assertEqual(random["paths_requested"], 40)
        self.assertEqual(random["paths_valid"] + random["paths_invalid"], 40)
        self.assertGreater(random["paths_invalid"], 0)
        self.assertGreater(random["paths_valid"], 0)
        self.assertGreater(random["invalid_trade_count"], 0)
        self.assertEqual(len(random["path_totals"]), random["paths_valid"])
        self.assertAlmostEqual(
            evidence["comparison"]["p95"],
            float(np.percentile(random["path_totals"], 95)),
            places=15,
        )

        always_too_long = make_report(
            [make_trade(ticket="A", open_price=100.0, close_price=101.0, duration_minutes=10.0)]
        )
        with self.assertRaisesRegex(BarTestError, "no valid random"):
            run_random_entry_benchmark(
                always_too_long, bars_from_array(arr), paths=5, seed=3, spread_usd=0.0
            )

    def test_missing_or_insufficient_data_raises(self):
        flat = bars_from_array(flat_case(10))
        good = make_trade()

        with self.assertRaisesRegex(BarTestError, "window"):
            run_random_entry_benchmark({"trades": [good]}, flat, paths=2, seed=1)
        with self.assertRaisesRegex(BarTestError, "window"):
            run_random_entry_benchmark(
                make_report([good]), flat, paths=2, seed=1, from_date="2023-11-02", to_date="2023-11-01"
            )
        with self.assertRaisesRegex(BarTestError, "no usable closed trades"):
            run_random_entry_benchmark(make_report([]), flat, paths=2, seed=1)
        with self.assertRaisesRegex(BarTestError, "no usable closed trades"):
            run_random_entry_benchmark(
                make_report([make_trade(open_time="2024-01-01 00:00:20")]), flat, paths=2, seed=1
            )
        with self.assertRaisesRegex(BarTestError, "no bars in window"):
            run_random_entry_benchmark(
                make_report([good], start="2024-01-01", end="2024-01-02"), flat, paths=2, seed=1
            )

        only_last = bars_from_array(
            bars_array(BASE + np.array([-180, -120, -60, 0]), [100, 101, 102, 103], [101, 102, 103, 104])
        )
        with self.assertRaisesRegex(BarTestError, "no eligible entry bars"):
            run_random_entry_benchmark(make_report([good]), only_last, paths=2, seed=1)

        report, _arr = rich_case()
        rich = bars_from_array(_arr)
        with self.assertRaisesRegex(BarTestError, "paths"):
            run_random_entry_benchmark(report, rich, paths=0, seed=1)
        with self.assertRaisesRegex(BarTestError, "spread"):
            run_random_entry_benchmark(report, rich, paths=2, seed=1, spread_usd=-0.1)

        all_bad = make_report(
            [make_trade(ticket="bad", open_time="not-a-date")], start="2023-11-01", end="2023-11-02"
        )
        with self.assertRaisesRegex(BarTestError, "no usable closed trades"):
            run_random_entry_benchmark(all_bad, flat, paths=2, seed=1)


class CliTests(unittest.TestCase):
    def test_cli_writes_hashed_evidence_and_prints_summary(self):
        report, arr = rich_case()
        with tempfile.TemporaryDirectory() as td:
            run_path = Path(td) / "run.json"
            bars_path = Path(td) / "bars.npy"
            out_path = Path(td) / "nested" / "bar_evidence.json"
            run_path.write_text(json.dumps(report), encoding="utf-8")
            np.save(bars_path, arr)
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                rc = main(
                    [
                        "--run-json", str(run_path),
                        "--bars", str(bars_path),
                        "--paths", "24",
                        "--seed", "9",
                        "--spread", "0.5",
                        "--out", str(out_path),
                    ]
                )
            self.assertEqual(rc, 0)
            evidence = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(evidence["schema"], SCHEMA)
            self.assertEqual(evidence["parameters"]["paths"], 24)
            self.assertEqual(evidence["parameters"]["seed"], 9)
            self.assertEqual(evidence["sources"]["run_report"]["sha256"], sha256_file(run_path))
            self.assertEqual(evidence["sources"]["bars"]["sha256"], sha256_file(bars_path))
            self.assertGreaterEqual(evidence["elapsed_seconds"], 0.0)
            summary = stdout.getvalue()
            for token in ("trades=", "bars=", "actual=", "p50=", "p95=", "percentile=", "verdict=", "elapsed="):
                self.assertIn(token, summary)
            self.assertIn("verdict=" + evidence["comparison"]["verdict"].upper(), summary)

    def test_cli_returns_2_on_bad_input(self):
        with tempfile.TemporaryDirectory() as td:
            out_path = Path(td) / "out.json"
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                rc = main(
                    [
                        "--run-json", str(Path(td) / "missing.json"),
                        "--bars", str(Path(td) / "missing.npy"),
                        "--out", str(out_path),
                    ]
                )
            self.assertEqual(rc, 2)
            self.assertIn("bar benchmark error", stderr.getvalue())
            self.assertFalse(out_path.exists())


if __name__ == "__main__":
    unittest.main()
