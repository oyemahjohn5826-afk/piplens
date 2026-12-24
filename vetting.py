#!/usr/bin/env python3
"""Report-only strategy vetting pipeline for PipLens (standard library only).

Reads a completed MT5 report plus stored peer runs and returns seven gates.
Everything here is an approximation from closed-trade report data: no bars,
ticks or EA decision logic are replayed. The report is never a live approval.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from datetime import datetime, timezone
from typing import Any

VERSION = "0.3.0"
EVIDENCE_LEVEL = "report-only"

DEFAULT_CONFIG: dict[str, Any] = {
    "holdout_pct": 20,
    "min_profit_factor": 1.20,
    "min_trades": 30,
    "noise_paths": 100,
    "noise_bps": 2.0,
    "random_paths": 1000,
    "random_beat_pct": 95,
    "delay_bars": 3,
    "delay_bps_per_bar": 2.0,
    "monte_carlo_paths": 1000,
    "monte_carlo_drop_pct": 10,
    "required_grid_size": 49,
    "required_profitable_pct": 100,
    "seed": 20261223,
}

# field -> (minimum, maximum, is_count)
_SPECS: dict[str, tuple[float, float, bool]] = {
    "holdout_pct": (5.0, 50.0, False),
    "min_profit_factor": (0.0, 100.0, False),
    "min_trades": (1, 100000, True),
    "noise_paths": (50, 5000, True),
    "noise_bps": (0.0, 100.0, False),
    "random_paths": (100, 10000, True),
    "random_beat_pct": (50.0, 100.0, False),
    "delay_bars": (1, 50, True),
    "delay_bps_per_bar": (0.0, 100.0, False),
    "monte_carlo_paths": (100, 10000, True),
    "monte_carlo_drop_pct": (0.0, 50.0, False),
    "required_grid_size": (1, 1000, True),
    "required_profitable_pct": (0.0, 100.0, False),
    "seed": (0, 4294967295, True),
}
_MATCH_KEYS = ("strategy", "symbol", "timeframe", "from_date", "to_date")


def validate_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge overrides over defaults, round counts, and enforce finite ranges."""
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, dict):
        raise ValueError("config must be a JSON object")
    unknown = sorted(set(overrides) - set(DEFAULT_CONFIG))
    if unknown:
        raise ValueError(f"Unknown config field(s): {', '.join(unknown)}")
    config: dict[str, Any] = {}
    for key, default in DEFAULT_CONFIG.items():
        lo, hi, is_count = _SPECS[key]
        raw = overrides.get(key, default)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"{key} must be a finite number")
        if isinstance(raw, float) and not math.isfinite(raw):
            raise ValueError(f"{key} must be finite")
        value: int | float
        if is_count:
            value = int(round(raw))
        else:
            value = float(raw)
        if not (lo <= value <= hi):
            bound = f"{lo:g}–{hi:g}"
            raise ValueError(f"{key} must be between {bound} (got {raw!r})")
        config[key] = value
    return config


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _json_safe(value: Any) -> Any:
    """Final guard: JSON must never contain NaN or Infinity."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def _metric(label: str, value: Any, unit: str = "", fmt: str = "number") -> dict[str, Any]:
    return {"label": label, "value": value, "unit": unit, "format": fmt}


def _gate(number: int, gate_id: str, title: str, subtitle: str, status: str, summary: str,
          limitation: str, method: str, metrics: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {
        "id": gate_id, "number": number, "title": title, "subtitle": subtitle,
        "status": status, "summary": summary, "limitation": limitation, "method": method,
        "metrics": metrics, **extra,
    }


def _rng(config: dict[str, Any], salt: str) -> random.Random:
    # String seeds are stable for a given Python version and make each gate independent.
    return random.Random(f"{config['seed']}:{salt}")


def _percentile(values: list[float], pct: float) -> float | None:
    """Linear-interpolated percentile (same convention as numpy's default)."""
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    rank = (len(ordered) - 1) * pct / 100.0
    lo = math.floor(rank)
    hi = math.ceil(rank)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo)


def _profit_factor(nets: list[float]) -> float | None:
    gross_profit = sum(n for n in nets if n > 0)
    gross_loss = -sum(n for n in nets if n < 0)
    if gross_loss > 0:
        return gross_profit / gross_loss
    return None if gross_profit > 0 else 0.0


def _trade_net(trade: dict[str, Any]) -> float:
    value = _finite(trade.get("net_profit"))
    if value is None:
        value = _finite(trade.get("profit"))
    return value if value is not None else 0.0


def _metric_values(run: dict[str, Any], trades: list[dict[str, Any]]) -> tuple[float, float | None, int]:
    """Reported net/trades plus reported PF with a conservative trade-derived fallback."""
    metrics = (run.get("analytics") or {}).get("metrics") or {}
    nets = [_trade_net(t) for t in trades]
    net = _finite(metrics.get("net_profit"))
    if net is None:
        net = sum(nets)
    if "profit_factor" not in metrics:
        pf = _profit_factor(nets)
    else:
        raw_pf = metrics.get("profit_factor")
        if raw_pf is None:
            pf = None
        else:
            pf = _finite(raw_pf)
            if pf is None:
                pf = _profit_factor(nets)
    reported_trades = _finite(metrics.get("total_trades"))
    count = int(round(reported_trades)) if reported_trades is not None and reported_trades >= 0 else len(trades)
    return net, pf, count


def _money_text(value: float | None, currency: str | None = "USD") -> str:
    if value is None:
        return "n/a"
    code = str(currency or "USD")
    symbol = "$" if code.upper() == "USD" else f"{code} "
    sign = "-" if value < 0 else ""
    return f"{sign}{symbol}{abs(value):,.2f}"


def _pf_text(value: float | None) -> str:
    return "∞ (no losing trades)" if value is None else f"{value:.2f}"


def _date_only(trade: dict[str, Any]) -> str | None:
    stamp = trade.get("close_time")
    return str(stamp)[:10] if stamp not in (None, "") else None


def _seq_key(value: Any) -> tuple[int, Any]:
    number = _finite(value)
    if number is not None:
        return (0, number)
    if value is None:
        return (2, "")
    return (1, str(value))


def _ordered_trades(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pairs = list(enumerate(trades))
    pairs.sort(key=lambda pair: (str(pair[1].get("close_time") or ""), _seq_key(pair[1].get("seq")), pair[0]))
    return [trade for _, trade in pairs]


def _split_summary(trades: list[dict[str, Any]]) -> dict[str, Any]:
    nets = [_trade_net(t) for t in trades]
    return {
        "from_date": _date_only(trades[0]) if trades else None,
        "to_date": _date_only(trades[-1]) if trades else None,
        "net": sum(nets),
        "profit_factor": _profit_factor(nets) if trades else None,
        "trades": len(trades),
    }


def _sensitivity(trade: dict[str, Any]) -> tuple[float, bool]:
    """Return (cash value of a 1.0 price-unit move, usable). Fallback is zero."""
    side = str(trade.get("side") or trade.get("type") or "").strip().lower()
    direction = 1.0 if side == "buy" else -1.0 if side == "sell" else 0.0
    open_price = _finite(trade.get("open_price"))
    close_price = _finite(trade.get("close_price"))
    if direction == 0.0 or open_price is None or close_price is None or open_price <= 0 or close_price <= 0:
        return 0.0, False
    raw_move = (close_price - open_price) * direction
    if raw_move == 0 or not math.isfinite(raw_move):
        return 0.0, False
    pnl = _finite(trade.get("profit"))
    if pnl is None or pnl == 0:
        pnl = _finite(trade.get("net_profit"))
    if pnl is None:
        return 0.0, False
    unit_value = abs(pnl / raw_move)
    if not math.isfinite(unit_value) or unit_value <= 0:
        return 0.0, False
    return unit_value, True


def _baseline_gate(number: int, trades: list[dict[str, Any]], config: dict[str, Any],
                   metrics: tuple[float, float | None, int], currency: str) -> dict[str, Any]:
    net, pf, _ = metrics
    n = len(trades)
    min_trades = config["min_trades"]
    min_pf = config["min_profit_factor"]
    title = "Baseline profitability"
    subtitle = "Minimum sample, positive reported net, and reported profit factor"
    limitation = (
        "Checks reported closed-trade metrics only; it does not establish robustness. "
        "A positive net with PF None means no losing trades in the reported results. "
        "Passing the baseline is not a forward test or live approval."
    )
    method = (
        f"Require closed trades ≥ min_trades ({min_trades}), reported net profit > 0, and reported "
        f"profit factor ≥ min_profit_factor ({min_pf:g}); when net is positive and PF is None "
        "(no losing trades), the PF condition passes."
    )
    gate_metrics = [
        _metric("Net profit", net, currency, "money"),
        _metric("Profit factor", pf, "×", "ratio"),
        _metric("Closed trades", n, "trades", "integer"),
        _metric("Minimum trades", min_trades, "trades", "integer"),
        _metric("Minimum profit factor", min_pf, "×", "ratio"),
    ]
    if n == 0:
        status, summary = "insufficient", "No closed trades in this run; baseline cannot be evaluated."
    elif n < min_trades:
        status = "fail"
        summary = (
            f"Only {n} closed trades; at least {min_trades} required. "
            f"Reported net {_money_text(net, currency)} and PF {_pf_text(pf)}."
        )
    elif net <= 0:
        status = "fail"
        summary = f"Reported net profit is {_money_text(net, currency)}, not positive; PF is {_pf_text(pf)}."
    elif pf is not None and pf < min_pf:
        status = "fail"
        summary = f"Reported PF {_pf_text(pf)} is below the minimum {min_pf:g}; net is {_money_text(net, currency)}."
    else:
        status = "pass"
        summary = (
            f"Baseline met: {n} closed trades, reported net {_money_text(net, currency)}, "
            f"PF {_pf_text(pf)} (minimum {min_pf:g}, {min_trades} trades)."
        )
    return _gate(number, "baseline", title, subtitle, status, summary, limitation, method, gate_metrics,
                 trades=n, net=net, profit_factor=pf)


def _holdout_gate(number: int, trades: list[dict[str, Any]], config: dict[str, Any],
                  currency: str) -> dict[str, Any]:
    pct = config["holdout_pct"]
    min_pf = config["min_profit_factor"]
    title = "Chronological holdout"
    subtitle = (
        f"Retrospective split of the last {pct:g}% of closed trades — not an untouched out-of-sample period."
    )
    method = (
        "Sort closed trades by close_time and then seq. For n ≥ 2, holdout_count = max(1, round(n × "
        "holdout_pct / 100)), capped at n − 1 so train stays non-empty (minimum-one rule); the last "
        "holdout_count trades are the holdout and earlier trades are train. The report already includes the "
        "holdout, so this is a retrospective trade split, not a genuinely untouched out-of-sample period. "
        "Pass when the holdout net is positive and holdout PF ≥ min_profit_factor (PF None = no losing trades is allowed)."
    )
    limitation = (
        "The report already includes the holdout, so a strong holdout is not proof the period was untouched "
        "during optimisation. Retrospective splits cannot undo tuning leakage or selection bias."
    )
    ordered = _ordered_trades(trades)
    n = len(ordered)
    holdout_count = min(n - 1, max(1, int(round(n * pct / 100.0)))) if n >= 2 else 0
    train_trades = ordered[:-holdout_count] if holdout_count > 0 else []
    holdout_trades = ordered[-holdout_count:] if holdout_count > 0 else []
    metrics: list[dict[str, Any]] = [_metric("Holdout share", pct, "%", "percent")]
    train_summary = holdout_summary = None
    rows: list[dict[str, Any]] = []
    if n < 2 or not train_trades or not holdout_trades:
        status = "insufficient"
        summary = (
            f"Cannot form a non-empty chronological train/holdout split from {n} closed trades "
            f"at {pct:g}% holdout; at least two trades are required."
        )
    else:
        train_summary = _split_summary(train_trades)
        holdout_summary = _split_summary(holdout_trades)
        rows = [{"split": "Train", **train_summary}, {"split": "Holdout", **holdout_summary}]
        holdout_pf = holdout_summary["profit_factor"]
        holdout_net = holdout_summary["net"]
        passed = holdout_net > 0 and (holdout_pf is None or holdout_pf >= min_pf)
        status = "pass" if passed else "fail"
        holdout_period = f"{holdout_summary['from_date']} → {holdout_summary['to_date']}"
        train_period = f"{train_summary['from_date']} → {train_summary['to_date']}"
        summary = (
            f"Retrospective holdout ({holdout_period}): {holdout_summary['trades']} trades, "
            f"net {_money_text(holdout_net, currency)}, PF {_pf_text(holdout_pf)}. "
            f"Train ({train_period}): {train_summary['trades']} trades, "
            f"net {_money_text(train_summary['net'], currency)}. Requires holdout net > 0 and PF ≥ {min_pf:g}."
        )
        metrics += [
            _metric("Train net", train_summary["net"], currency, "money"),
            _metric("Train PF", train_summary["profit_factor"], "×", "ratio"),
            _metric("Train trades", train_summary["trades"], "trades", "integer"),
            _metric("Holdout net", holdout_net, currency, "money"),
            _metric("Holdout PF", holdout_pf, "×", "ratio"),
            _metric("Holdout trades", holdout_summary["trades"], "trades", "integer"),
        ]
    return _gate(number, "holdout", title, subtitle, status, summary, limitation, method, metrics,
                 train=train_summary, holdout=holdout_summary, rows=rows)


def _noise_gate(number: int, trades: list[dict[str, Any]], config: dict[str, Any],
                actual_net: float, currency: str) -> dict[str, Any]:
    paths = config["noise_paths"]
    bps = config["noise_bps"]
    required_pct = config["required_profitable_pct"]
    title = "Price-shock histories"
    subtitle = "Trade-level price-shock proxy — not replayed bar history"
    limitation = (
        "A report-only trade-level price-shock proxy: entry and exit cash cost is inferred from each "
        "realised trade's P&L sensitivity. It does not replay bars/ticks, stop or target paths, spread "
        "regimes, slippage dynamics or missed trades, and is not a bar-history simulation."
    )
    method = (
        f"For each of {paths} seeded paths, draw independent adverse entry and exit shocks per trade, "
        f"each uniform in [0, {bps:g} bps/10000] × the respective price. Convert price shift to cash with "
        "unit_value = abs(profit / raw_move), where raw_move = (close_price − open_price) × (+1 buy / −1 sell); "
        "fall back to abs(net_profit / raw_move), then 0. Path net = actual net − sum of entry and exit shock "
        "costs. Pass when profitable_pct ≥ required_profitable_pct. A missing/invalid price or side is treated "
        "as a zero-cost trade but disclosed as degraded data; a gate cannot pass while material sensitivity is missing."
    )
    n = len(trades)
    if n < 2:
        metrics = [
            _metric("Worst net", None, currency, "money"),
            _metric("Profitable paths", 0, "paths", "integer"),
            _metric("Profitable %", None, "%", "percent"),
            _metric("Required profitable %", required_pct, "%", "percent"),
            _metric("Shock size", bps, "bps per side", "number"),
            _metric("Paths simulated", paths, "paths", "integer"),
            _metric("Sensitivity coverage", 0.0, "%", "percent"),
        ]
        return _gate(number, "noise", title, subtitle, "insufficient",
                     f"At least two closed trades are required for price-shock histories; only {n} available.",
                     limitation, method, metrics, samples=[], min=None, median=None, worst=None, mean=None,
                     best=None, paths=0, profitable_count=0, profitable_pct=None, required_profitable_pct=required_pct,
                     degraded_trades=n, sensitivity_coverage_pct=0.0)
    sensitivity = [_sensitivity(t) for t in trades]
    ok_count = sum(1 for _, ok in sensitivity if ok)
    degraded = n - ok_count
    coverage = 100.0 * ok_count / n
    rate = bps / 10000.0
    rng = _rng(config, "noise")
    samples: list[float] = []
    for _ in range(paths):
        cost = 0.0
        for trade, (unit_value, usable) in zip(trades, sensitivity):
            if not usable:
                continue
            open_price = float(trade["open_price"])
            close_price = float(trade["close_price"])
            cost += rng.random() * rate * open_price * unit_value
            cost += rng.random() * rate * close_price * unit_value
        samples.append(actual_net - cost)
    profitable_count = sum(1 for s in samples if s > 0)
    profitable_pct = 100.0 * profitable_count / paths
    min_net, median_net, worst_net = min(samples), statistics.median(samples), min(samples)
    mean_net, best_net = sum(samples) / paths, max(samples)
    if profitable_pct < required_pct:
        status = "fail"
        summary = (
            f"{profitable_count} of {paths} price-shock paths stay profitable ({profitable_pct:.2f}%); "
            f"required {required_pct:g}%. Worst net {_money_text(worst_net, currency)}."
        )
    elif degraded:
        status = "insufficient"
        summary = (
            f"Degraded data: price/side sensitivity is unavailable for {degraded} of {n} trades "
            f"(sensitivity coverage {coverage:.2f}%); their shock cost is treated as zero, so this gate "
            f"cannot pass. Modelled paths: {profitable_count}/{paths} profitable, worst net {_money_text(worst_net, currency)}."
        )
    else:
        status = "pass"
        summary = (
            f"{profitable_count} of {paths} price-shock paths stay profitable ({profitable_pct:.2f}%); "
            f"worst net {_money_text(worst_net, currency)}, median {_money_text(median_net, currency)}. "
            "Trade-level proxy only."
        )
    gate_metrics = [
        _metric("Worst net", worst_net, currency, "money"),
        _metric("Median net", median_net, currency, "money"),
        _metric("Best net", best_net, currency, "money"),
        _metric("Profitable paths", profitable_count, "paths", "integer"),
        _metric("Profitable %", profitable_pct, "%", "percent"),
        _metric("Required profitable %", required_pct, "%", "percent"),
        _metric("Shock size", bps, "bps per side", "number"),
        _metric("Paths simulated", paths, "paths", "integer"),
        _metric("Sensitivity coverage", coverage, "%", "percent"),
    ]
    return _gate(number, "noise", title, subtitle, status, summary, limitation, method, gate_metrics,
                 samples=samples, paths=paths, min=min_net, median=median_net, worst=worst_net, mean=mean_net,
                 best=best_net, profitable_count=profitable_count, profitable_pct=profitable_pct,
                 required_profitable_pct=required_pct, degraded_trades=degraded, sensitivity_coverage_pct=coverage)


def _random_gate(number: int, trades: list[dict[str, Any]], config: dict[str, Any],
                 actual_net: float, currency: str) -> dict[str, Any]:
    paths = config["random_paths"]
    beat_pct = config["random_beat_pct"]
    title = "Direction-randomised null"
    subtitle = "Direction-randomised null (report-only proxy) — not a random-entry backtest"
    limitation = (
        "This direction-randomised null (report-only proxy) does NOT recreate random entries with same "
        "holding times because bar/tick data is missing. It only tests whether the realised direction signs "
        "carry the result; it is not a random-strategy or random-entry simulation."
    )
    method = (
        f"For each of {paths} seeded null paths, independently keep or negate every realised trade's net "
        f"P&L with probability 0.5, preserving trade count and realised magnitudes. The actual net must be "
        f"strictly greater than the {beat_pct:g}th percentile of null path nets (linear interpolation). "
        "Percentile rank is the share of null paths with net strictly below actual."
    )
    n = len(trades)
    if n < 2:
        metrics = [
            _metric("Actual net", actual_net, currency, "money"),
            _metric("Null p95 threshold", None, currency, "money"),
            _metric("Actual above threshold", "n/a", "", "text"),
            _metric("Null percentile rank", None, "%", "percent"),
            _metric("Null paths", paths, "paths", "integer"),
        ]
        return _gate(number, "random", title, subtitle, "insufficient",
                     f"At least two closed trades are required for the direction-randomised null; only {n} available.",
                     limitation, method, metrics, samples=[], paths=0, actual=actual_net, p95=None,
                     beat_pct=beat_pct, percentile_rank=None, above_threshold=False)
    nets = [_trade_net(t) for t in trades]
    rng = _rng(config, "random")
    samples: list[float] = []
    for _ in range(paths):
        total = 0.0
        for net in nets:
            total += -net if rng.random() < 0.5 else net
        samples.append(total)
    threshold = _percentile(samples, beat_pct)
    above = threshold is not None and actual_net > threshold
    percentile_rank = 100.0 * sum(1 for s in samples if s < actual_net) / paths
    status = "pass" if above else "fail"
    if above:
        summary = (
            f"Actual net {_money_text(actual_net, currency)} beats the null p{beat_pct:g} threshold "
            f"{_money_text(threshold, currency)}; percentile rank {percentile_rank:.2f}%. "
            "Direction-randomised report-only proxy."
        )
    else:
        summary = (
            f"Actual net {_money_text(actual_net, currency)} is not strictly above the null p{beat_pct:g} "
            f"threshold {_money_text(threshold, currency)} (percentile rank {percentile_rank:.2f}%)."
        )
    gate_metrics = [
        _metric("Actual net", actual_net, currency, "money"),
        _metric(f"Null p{beat_pct:g} threshold", threshold, currency, "money"),
        _metric("Actual above threshold", "yes" if above else "no", "", "text"),
        _metric("Null percentile rank", percentile_rank, "%", "percent"),
        _metric("Required beat percentile", beat_pct, "%", "percent"),
        _metric("Null paths", paths, "paths", "integer"),
    ]
    return _gate(number, "random", title, subtitle, status, summary, limitation, method, gate_metrics,
                 samples=samples, paths=paths, actual=actual_net, p95=threshold, beat_pct=beat_pct,
                 percentile_rank=percentile_rank, above_threshold=above)


def _delay_gate(number: int, trades: list[dict[str, Any]], config: dict[str, Any],
                actual_net: float, currency: str) -> dict[str, Any]:
    bars_tested = config["delay_bars"]
    bps_per_bar = config["delay_bps_per_bar"]
    title = "Late-fill cost stress"
    subtitle = "Adverse late-fill cost proxy — not a bar-by-bar fill simulation"
    limitation = (
        "Adverse late-fill cost proxy only. This is not actual bar-by-bar fill simulation: it applies a "
        "deterministic cost per delayed bar to realised trades and does not model future bars, missed fills, "
        "spread shocks or order rejection."
    )
    method = (
        "For each delay horizon b = 1..delay_bars, apply an adverse entry cost of "
        "b × delay_bps_per_bar/10000 × open_price × unit_value per trade, using the same realised-P&L "
        "sensitivity helper as the price-shock gate. Net(b) = actual net − total cost(b). Pass when every "
        "tested horizon stays strictly above zero. Missing/invalid sensitivity falls back to zero cost, is "
        "disclosed as degraded data, and prevents a pass."
    )
    n = len(trades)
    if n < 2:
        metrics = [
            _metric("Worst delayed net", None, currency, "money"),
            _metric("Delay bars tested", bars_tested, "bars", "integer"),
            _metric("Cost per bar", bps_per_bar, "bps/bar", "number"),
            _metric("Sensitivity coverage", 0.0, "%", "percent"),
        ]
        return _gate(number, "delay", title, subtitle, "insufficient",
                     f"At least two closed trades are required for late-fill cost stress; only {n} available.",
                     limitation, method, metrics, rows=[], worst_net=None, bars_tested=bars_tested,
                     degraded_trades=n, sensitivity_coverage_pct=0.0)
    sensitivity = [_sensitivity(t) for t in trades]
    ok_count = sum(1 for _, ok in sensitivity if ok)
    degraded = n - ok_count
    coverage = 100.0 * ok_count / n
    rows: list[dict[str, Any]] = []
    rate = bps_per_bar / 10000.0
    for bars in range(1, bars_tested + 1):
        cost = 0.0
        for trade, (unit_value, usable) in zip(trades, sensitivity):
            if usable:
                cost += bars * rate * float(trade["open_price"]) * unit_value
        net = actual_net - cost
        rows.append({"bars": bars, "net": net, "cost": cost, "profitable": net > 0})
    worst_net = min(row["net"] for row in rows)
    worst_row = next(row for row in rows if row["net"] == worst_net)
    all_profitable = all(row["net"] > 0 for row in rows)
    if not all_profitable:
        status = "fail"
        summary = (
            f"Adverse late-fill cost turns at least one horizon non-profitable; worst net "
            f"{_money_text(worst_net, currency)} at {worst_row['bars']} bar(s). Every tested delay must stay above zero."
        )
    elif degraded:
        status = "insufficient"
        summary = (
            f"Degraded data: late-fill cost could not be priced for {degraded} of {n} trades "
            f"(sensitivity coverage {coverage:.2f}%); their cost is treated as zero, so this gate cannot pass. "
            f"Worst modelled net {_money_text(worst_net, currency)} at {worst_row['bars']} bar(s)."
        )
    else:
        status = "pass"
        summary = (
            f"Every tested late-fill horizon stays profitable; worst net {_money_text(worst_net, currency)} "
            f"at {worst_row['bars']} of {bars_tested} bar(s). Adverse cost proxy only."
        )
    gate_metrics = [
        _metric("Worst delayed net", worst_net, currency, "money"),
        _metric("Delay bars tested", bars_tested, "bars", "integer"),
        _metric("Cost per bar", bps_per_bar, "bps/bar", "number"),
        _metric("Profitable horizons", sum(1 for row in rows if row["profitable"]), "horizons", "integer"),
        _metric("Sensitivity coverage", coverage, "%", "percent"),
    ]
    return _gate(number, "delay", title, subtitle, status, summary, limitation, method, gate_metrics,
                 rows=rows, worst_net=worst_net, bars_tested=bars_tested, degraded_trades=degraded,
                 sensitivity_coverage_pct=coverage)


def _mc_returns(trades: list[dict[str, Any]], initial_deposit: float | None) -> list[float] | None:
    """Per-trade percentage returns on the balance_after basis, or None when unusable."""
    if initial_deposit is None or not trades:
        return None
    returns: list[float] = []
    for trade in trades:
        balance_after = _finite(trade.get("balance_after"))
        net = _finite(trade.get("net_profit"))
        if balance_after is None or net is None or balance_after < 0:
            return None
        before = balance_after - net
        if not math.isfinite(before) or before <= 0:
            return None
        value = net / before
        if not math.isfinite(value) or value < -1.0:
            return None
        returns.append(value)
    return returns


def _mc_basis_label(risk_basis: str) -> str:
    if risk_basis == "return_compounded":
        return "Return-compounded from initial deposit"
    return "Fixed-dollar fallback (not return-compounded)"


def _mc_basis_phrase(risk_basis: str) -> str:
    if risk_basis == "return_compounded":
        return (
            "Monte Carlo resamples per-trade percentage returns (net_profit / (balance_after - net_profit)) "
            "and compounds each path from the initial deposit; it remains a bootstrap + skip approximation, not tick-level."
        )
    return (
        "Monte Carlo uses an explicit fixed-dollar fallback, not return-compounded sampling, because the "
        "balance_after return basis or a positive initial deposit is unavailable for at least one trade; "
        "it remains a bootstrap + skip approximation, not tick-level."
    )


def _monte_carlo_gate(number: int, trades: list[dict[str, Any]], config: dict[str, Any],
                      currency: str, initial_deposit: float | None) -> dict[str, Any]:
    paths = config["monte_carlo_paths"]
    drop_pct = config["monte_carlo_drop_pct"]
    required_pct = config["required_profitable_pct"]
    returns = _mc_returns(trades, initial_deposit)
    return_basis = returns is not None
    risk_basis = "return_compounded" if return_basis else "fixed_dollar_fallback"
    basis_label = _mc_basis_label(risk_basis)
    title = "Monte Carlo: skip + resample"
    if return_basis:
        subtitle = "Return-compounded bootstrap + skip approximation, not tick-level simulation"
        limitation = (
            "Bootstrap + skip approximation from realised closed-trade percentage returns "
            "(net_profit / (balance_after − net_profit)), compounded from the initial deposit. It is not tick-level, "
            "cannot reconstruct intratrade equity or floating drawdown, and ignores spread regimes and execution effects. "
            "Ruin means compounded closed-trade equity falls to ≤ 50% of the initial deposit at some sampled step; "
            "it is not a broker liquidation model."
        )
        method = (
            f"For each of {paths} seeded paths, randomly drop round(n × {drop_pct:g}%) trades without replacement, "
            "then bootstrap-sample back to n trades with replacement from the survivors. Each resampled payload is "
            "the realised per-trade percentage return net_profit / (balance_after - net_profit); the basis is valid "
            "only when balance_after and every pre-trade balance are positive and finite (net_profit must be finite). "
            "Compound each path from the initial deposit (equity *= 1 + return) to get terminal net profit = final "
            "equity − initial deposit. Derive samples, profit probability (net > 0), linear-interpolated p5/p50/p95, "
            "min/mean/max, worst closed-trade max drawdown % and ruin probability (compounded equity ≤ 50% of the "
            "initial deposit at any sampled step) from those compounded paths. Pass when profitable_pct ≥ required_profitable_pct."
        )
    else:
        subtitle = "Fixed-dollar fallback (not return-compounded); bootstrap + skip, not tick-level"
        limitation = (
            "Fixed-dollar bootstrap + skip fallback (NOT return-compounded): the balance_after return basis or a "
            "positive initial deposit was unavailable for at least one trade, so raw net_profit dollars are resampled "
            "additively. It is not tick-level, cannot reconstruct intratrade equity or floating drawdown, and ignores "
            "spread regimes and execution effects. Ruin, when initial deposit is known, means additive closed-trade "
            "equity falls to ≤ 50% of the initial deposit at some sampled step; it is not a broker liquidation model."
        )
        method = (
            f"For each of {paths} seeded paths, randomly drop round(n × {drop_pct:g}%) trades without replacement, "
            "then bootstrap-sample back to n trades with replacement from the survivors. Fixed-dollar fallback: because "
            "a valid balance_after return basis (and initial_deposit) was unavailable for at least one trade, resample "
            "raw net_profit dollars additively from initial_deposit. Report the net distribution, profit probability "
            "(net > 0), linear-interpolated p5/p50/p95, min/mean/max and worst closed-trade max drawdown % at the known "
            "initial deposit; pass when profitable_pct ≥ required_profitable_pct."
        )
    n = len(trades)
    basis_metric = _metric("Risk basis", basis_label, "", "text")
    if n < 2:
        metrics = [
            _metric("Profit probability", None, "%", "percent"),
            _metric("Required profit probability", required_pct, "%", "percent"),
            basis_metric,
            _metric("p5 net", None, currency, "money"),
            _metric("Median net", None, currency, "money"),
            _metric("p95 net", None, currency, "money"),
            _metric("Worst max drawdown", None, "%", "percent"),
            _metric("Ruin probability", None, "%", "percent"),
            _metric("Paths simulated", paths, "paths", "integer"),
        ]
        return _gate(number, "monte_carlo", title, subtitle, "insufficient",
                     f"At least two closed trades are required for Monte Carlo resampling; only {n} available.",
                     limitation, method, metrics, samples=[], paths=0, drop_count=0, p5=None, p50=None, p95=None,
                     min=None, mean=None, max=None, profitable_count=0, profitable_pct=None,
                     required_profitable_pct=required_pct, worst_max_drawdown_pct=None,
                     ruin_probability_pct=None, initial_deposit=initial_deposit, risk_basis=risk_basis)
    nets = [_trade_net(t) for t in trades]
    payloads: list[float] = returns if returns is not None else nets
    drop_count = int(round(n * drop_pct / 100.0))
    survivors_count = n - drop_count
    rng = _rng(config, "monte_carlo")
    samples: list[float] = []
    worst_dd: float | None = 0.0 if (return_basis or initial_deposit is not None) else None
    ruin_count = 0
    for _ in range(paths):
        survivors = rng.sample(payloads, survivors_count)
        draws = rng.choices(survivors, k=n)
        if returns is not None:
            assert initial_deposit is not None
            equity = peak = initial_deposit
            max_dd = 0.0
            ruined = False
            for ret in draws:
                equity *= 1.0 + ret
                if equity > peak:
                    peak = equity
                if peak > 0:
                    drawdown = (peak - equity) / peak * 100.0
                    if drawdown > max_dd:
                        max_dd = drawdown
                if equity <= initial_deposit * 0.5:
                    ruined = True
            net = equity - initial_deposit
            samples.append(net)
            if worst_dd is None or max_dd > worst_dd:
                worst_dd = max_dd
            if ruined:
                ruin_count += 1
        else:
            net = sum(draws)
            samples.append(net)
            if initial_deposit is not None:
                equity = peak = initial_deposit
                max_dd = 0.0
                ruined = False
                for pnl in draws:
                    equity += pnl
                    if equity > peak:
                        peak = equity
                    if peak > 0:
                        drawdown = (peak - equity) / peak * 100.0
                        if drawdown > max_dd:
                            max_dd = drawdown
                    if equity <= initial_deposit * 0.5:
                        ruined = True
                if worst_dd is None or max_dd > worst_dd:
                    worst_dd = max_dd
                if ruined:
                    ruin_count += 1
    profitable_count = sum(1 for s in samples if s > 0)
    profitable_pct = 100.0 * profitable_count / paths
    p5 = _percentile(samples, 5)
    p50 = _percentile(samples, 50)
    p95 = _percentile(samples, 95)
    min_net, mean_net, max_net = min(samples), sum(samples) / paths, max(samples)
    ruin_pct = 100.0 * ruin_count / paths if (return_basis or initial_deposit is not None) else None
    status = "pass" if profitable_pct >= required_pct else "fail"
    summary = (
        f"{profitable_count} of {paths} bootstrap+skip paths end profitable ({profitable_pct:.2f}%); "
        f"required {required_pct:g}%. Net p5 {_money_text(p5, currency)}, median {_money_text(p50, currency)}, "
        f"p95 {_money_text(p95, currency)}; worst net {_money_text(min_net, currency)}."
    )
    if initial_deposit is not None:
        summary += f" Ruin probability {ruin_pct:.2f}%; worst max drawdown {worst_dd:.2f}%."
    gate_metrics = [
        _metric("Profit probability", profitable_pct, "%", "percent"),
        _metric("Required profit probability", required_pct, "%", "percent"),
        basis_metric,
        _metric("p5 net", p5, currency, "money"),
        _metric("Median net", p50, currency, "money"),
        _metric("p95 net", p95, currency, "money"),
        _metric("Mean net", mean_net, currency, "money"),
        _metric("Worst path net", min_net, currency, "money"),
        _metric("Worst max drawdown", worst_dd, "%", "percent"),
        _metric("Ruin probability", ruin_pct, "%", "percent"),
        _metric("Trades skipped per path", drop_count, "trades", "integer"),
        _metric("Paths simulated", paths, "paths", "integer"),
    ]
    return _gate(number, "monte_carlo", title, subtitle, status, summary, limitation, method, gate_metrics,
                 samples=samples, paths=paths, drop_count=drop_count, p5=p5, p50=p50, p95=p95, min=min_net,
                 mean=mean_net, max=max_net, profitable_count=profitable_count, profitable_pct=profitable_pct,
                 required_profitable_pct=required_pct, worst_max_drawdown_pct=worst_dd,
                 ruin_probability_pct=ruin_pct, initial_deposit=initial_deposit, risk_basis=risk_basis)


def _inputs_key(metadata: dict[str, Any]) -> str:
    inputs = metadata.get("inputs")
    if inputs is None:
        inputs = {}
    try:
        return json.dumps(inputs, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(inputs)


def _grid_row(run: dict[str, Any]) -> dict[str, Any]:
    raw_trades = run.get("trades") if isinstance(run.get("trades"), list) else []
    trades = [t for t in raw_trades if isinstance(t, dict)]
    net, pf, count = _metric_values(run, trades)
    return {
        "id": str(run.get("id") or ""), "name": str(run.get("name") or run.get("id") or ""),
        "net": net, "profit_factor": pf, "trades": count,
    }


def _parameter_grid_gate(number: int, run: dict[str, Any], peer_runs: list[dict[str, Any]],
                         config: dict[str, Any], currency: str) -> dict[str, Any]:
    required_count = config["required_grid_size"]
    required_pct = config["required_profitable_pct"]
    title = "Parameter neighbourhood"
    subtitle = f"Same-version, full-period stored settings — {required_count} distinct required"
    limitation = (
        "This gate is the honest replacement for the video's 49-neighbour parameter sweep: only "
        "same strategy/version, symbol, timeframe and full-period stored runs count, and 49 distinct "
        "parameter sets are required by default. It never fabricates or fills missing neighbours. "
        "Duplicates and the target's own settings are dropped; same-period runs can still differ for "
        "reasons other than inputs, so this is not proof of a profitable parameter plateau."
    )
    method = (
        "Match metadata.strategy, symbol, timeframe, from_date and to_date exactly. Exclude the target run "
        "by id, drop duplicates by normalized metadata.inputs JSON (sorted keys, compact separators), and "
        "drop peers with the target's own settings. The base counts as setting #1. Count distinct settings "
        "and those with net > 0. Pass iff available_count ≥ required_grid_size and profitable_pct ≥ "
        "required_profitable_pct; a short count is insufficient even if every available setting is profitable."
    )
    meta = run.get("metadata") if isinstance(run.get("metadata"), dict) else {}
    base = _grid_row(run)
    base_id = run.get("id")
    seen = {_inputs_key(meta)}
    candidates: list[dict[str, Any]] = []
    for peer in peer_runs or []:
        if not isinstance(peer, dict) or peer is run:
            continue
        if base_id and peer.get("id") == base_id:
            continue
        pmeta = peer.get("metadata") if isinstance(peer.get("metadata"), dict) else {}
        if any(pmeta.get(key) != meta.get(key) for key in _MATCH_KEYS):
            continue
        candidates.append(peer)
    candidates.sort(key=lambda p: (str(p.get("id") or ""), str(p.get("name") or "")))
    rows: list[dict[str, Any]] = []
    for peer in candidates:
        pmeta = peer.get("metadata") if isinstance(peer.get("metadata"), dict) else {}
        key = _inputs_key(pmeta)
        if key in seen:
            continue
        seen.add(key)
        rows.append(_grid_row(peer))
    available_count = 1 + len(rows)
    profitable_count = (1 if base["net"] > 0 else 0) + sum(1 for row in rows if row["net"] > 0)
    profitable_pct = 100.0 * profitable_count / available_count
    if available_count < required_count:
        status = "insufficient"
        summary = (
            f"Only {available_count} distinct stored setting(s) match this strategy/version, symbol, "
            f"timeframe and full period; {required_count} are required, so this gate is NEED DATA. "
            f"{profitable_count}/{available_count} available settings are profitable ({profitable_pct:.2f}%). "
            "No peers were fabricated."
        )
    elif profitable_pct < required_pct:
        status = "fail"
        summary = (
            f"{available_count} distinct settings found, but only {profitable_count} are profitable "
            f"({profitable_pct:.2f}%), below the required {required_pct:g}%."
        )
    else:
        status = "pass"
        summary = (
            f"{available_count} distinct stored settings found (requirement {required_count}); "
            f"{profitable_count}/{available_count} are profitable ({profitable_pct:.2f}%). "
            "This is a stored-report parameter plateau check, not a fabricated sweep."
        )
    gate_metrics = [
        _metric("Available settings", available_count, "settings", "integer"),
        _metric("Required settings", required_count, "settings", "integer"),
        _metric("Profitable settings", profitable_count, "settings", "integer"),
        _metric("Profitable %", profitable_pct, "%", "percent"),
        _metric("Required profitable %", required_pct, "%", "percent"),
    ]
    return _gate(number, "parameter_grid", title, subtitle, status, summary, limitation, method, gate_metrics,
                 available_count=available_count, required_grid_size=required_count,
                 profitable_count=profitable_count, profitable_pct=profitable_pct,
                 required_profitable_pct=required_pct, rows=rows, base=base)


def evaluate(run: dict[str, Any], peer_runs: list[dict[str, Any]], config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Evaluate all seven gates. ``config`` may be a full config or partial overrides."""
    cfg = validate_config(config or {})
    run = run if isinstance(run, dict) else {}
    meta = run.get("metadata") if isinstance(run.get("metadata"), dict) else {}
    raw_trades = run.get("trades") if isinstance(run.get("trades"), list) else []
    trades = [t for t in raw_trades if isinstance(t, dict)]
    currency = str(meta.get("currency") or "USD")
    actual_net = sum(_trade_net(t) for t in trades)
    reported_metrics = _metric_values(run, trades)
    initial_deposit = _finite(meta.get("initial_deposit"))
    if initial_deposit is None:
        initial_deposit = _finite(((run.get("analytics") or {}).get("metrics") or {}).get("initial_deposit"))
    if initial_deposit is not None and initial_deposit <= 0:
        initial_deposit = None

    gates = [
        _baseline_gate(1, trades, cfg, reported_metrics, currency),
        _holdout_gate(2, trades, cfg, currency),
        _noise_gate(3, trades, cfg, actual_net, currency),
        _random_gate(4, trades, cfg, actual_net, currency),
        _delay_gate(5, trades, cfg, actual_net, currency),
        _monte_carlo_gate(6, trades, cfg, currency, initial_deposit),
        _parameter_grid_gate(7, run, peer_runs or [], cfg, currency),
    ]
    passed = sum(1 for g in gates if g["status"] == "pass")
    failed = sum(1 for g in gates if g["status"] == "fail")
    insufficient = sum(1 for g in gates if g["status"] == "insufficient")
    verdict = "REJECT" if failed else "HOLD" if insufficient else "ADVANCE"
    grid = gates[-1]
    mc_basis_phrase = _mc_basis_phrase(gates[5]["risk_basis"])
    disclaimer = (
        "Report-only research triage from an already-completed MT5 Strategy Tester report. The holdout is "
        "retrospective, not an untouched out-of-sample period; noise, random and delay gates are trade-level "
        "proxies, not bar/tick replays or a true random-entry benchmark. " + mc_basis_phrase + " ADVANCE means only a "
        "candidate for independent forward/demo testing — not live approval, investment advice, or a promise "
        "of future profit."
    )
    next_steps = [
        (
            f"Ingest at least {grid['required_grid_size']} distinct same-strategy, full-period neighbour reports "
            f"with genuinely different inputs into the local store (currently {grid['available_count']} counted, "
            "including the base). Never fabricate or copy peers to fill the gap."
        ),
        (
            "Run an independent forward/demo test on data the strategy was not tuned on, with realistic "
            "execution costs, before considering any capital."
        ),
        (
            "Treat ADVANCE only as a candidate for forward testing — not live approval. Reject or revise any "
            "failed gate and gather missing evidence for any insufficient gate."
        ),
    ]
    report = {
        "version": VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run": {
            "id": str(run.get("id") or ""), "name": str(run.get("name") or ""),
            "strategy": meta.get("strategy"), "symbol": meta.get("symbol"),
            "timeframe": meta.get("timeframe"), "from_date": meta.get("from_date"),
            "to_date": meta.get("to_date"),
        },
        "config": cfg,
        "verdict": verdict,
        "passed": passed, "failed": failed, "insufficient": insufficient, "total": len(gates),
        "gates": gates,
        "evidence_level": EVIDENCE_LEVEL,
        "disclaimer": disclaimer,
        "next_steps": next_steps,
    }
    return _json_safe(report)


def load_vetting_report(run_id: str, overrides: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Load one stored run and its same-version/full-period peers, then evaluate (read-only)."""
    from ingest_mt5 import get_run, list_runs

    run = get_run(run_id)
    if run is None:
        return None
    cfg = validate_config(overrides or {})
    meta = run.get("metadata") if isinstance(run.get("metadata"), dict) else {}
    peers: list[dict[str, Any]] = []
    for summary in list_runs():
        if not isinstance(summary, dict) or summary.get("id") == run_id:
            continue
        if any(summary.get(key) != meta.get(key) for key in _MATCH_KEYS):
            continue
        peer = get_run(summary["id"])
        if peer is not None:
            peers.append(peer)
    return evaluate(run, peers, cfg)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PipLens report-only strategy vetting pipeline")
    parser.add_argument("run_id", help="stored run id (from /api/runs or the run selector)")
    parser.add_argument("--json", action="store_true", help="emit the full JSON report")
    args = parser.parse_args(argv)
    report = load_vetting_report(args.run_id)
    if report is None:
        print(f"Run not found: {args.run_id}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))
        return 0
    print(f"PipLens v{report['version']} vetting — {report['run']['name']} ({report['run']['id']})")
    print(
        f"Verdict: {report['verdict']} — {report['passed']} pass / "
        f"{report['failed']} fail / {report['insufficient']} insufficient (total {report['total']})"
    )
    for g in report["gates"]:
        print(f" {g['number']}. [{g['status'].upper()}] {g['title']} — {g['summary']}")
    print("Report-only research triage; not live approval. ADVANCE is only a candidate for forward testing.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
