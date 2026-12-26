"""Bar-level random-entry null benchmark for a PipLens MT5 run report.

This is a deliberately small, honest entry-timing test, not an EA replay.
For each of ``--paths`` seeded random strategies it:

* samples N = number of used actual closed trades M1 entry bars uniformly with
  replacement from all in-window bars that have a later loaded bar;
* permutes the actual long/short multiset and the actual ``duration_minutes``
  multiset independently;
* enters at the sampled bar's open and exits at the close of the first M1 bar
  opening at or after entry + duration (at least one bar later, bounded by the
  loaded data);
* charges ``spread_usd / entry_price`` plus the average actual commission/swap
  rate, and sums the per-trade simple returns.

The actual statistic is the same sum over actual trades, where each return is
``net_profit / (volume * contract_size * open_price)``. The run passes only if
the actual total is strictly above the 95th percentile of valid random path
totals. See ``proof/README.md`` for the assumptions and what this does not prove.

Usage (from the fxblue-app directory):
    python -m proof.bar_tests --run-json <report.json> --bars <xauusd_m1.npy> \
        --paths 1000 --seed 20261226 --out <bar_evidence.json> \
        [--spread 0.5] [--from-date YYYY-MM-DD] [--to-date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from .util import atomic_write_json, sha256_file, utc_now

SCHEMA = "piplens.proof.bar_benchmark/1"
CONTRACT_SIZE = 100.0  # XAUUSD: 1 lot = 100 troy ounces
DEFAULT_PATHS = 1000
DEFAULT_SEED = 20261226
DEFAULT_SPREAD_USD = 0.50


class BarTestError(ValueError):
    """The report/bars cannot support the bar benchmark."""


@dataclass(frozen=True)
class Bars:
    times: np.ndarray  # int64 epoch seconds (report/server clock, labelled UTC)
    open: np.ndarray
    close: np.ndarray
    time_unit: str  # unit the source "time" column was stored in


@dataclass(frozen=True)
class ActualTrade:
    ticket: str
    open_time: int
    side: int  # +1 long, -1 short
    duration_minutes: float
    open_price: float
    volume: float
    notional: float
    net_profit: float
    commission: float
    swap: float
    return_fraction: float


METHODOLOGY = {
    "hypothesis": "actual entry timing carries no information, holding the actual direction mix and holding-time distribution fixed",
    "sampling": "N = used actual closed trades; per path sample N entry bars uniformly with replacement from every in-window bar that has a later loaded bar; actual entry times are not the sample pool",
    "directions": "each path independently permutes the actual long/short (+1/-1) multiset (long = buy/long, short = sell/short)",
    "holding_time": "each path independently permutes the actual duration_minutes multiset",
    "entry": "open of the sampled M1 bar",
    "exit": "close of the first M1 bar whose open time is at or after entry bar open + duration_minutes*60, and at least the next bar; first available bar at/after the target across gaps; an index beyond the loaded bars invalidates the whole path (skipped, never truncated)",
    "aggregation": "sum of per-trade simple returns; equal weight per trade; no compounding, position sizing or drawdown replay",
    "actual_return": "net_profit / (volume * contract_size * open_price); report net_profit is already signed for buy/sell and already includes commission and swap",
    "random_return": "side * (exit_close / entry_open - 1) - spread_usd / entry_open - mean(-(commission + swap) / notional)",
    "commission_swap_rate": "mean over used actual trades of -(commission + swap) / (volume * contract_size * open_price)",
    "pass_rule": "actual total > p95 of valid random path totals (strict); numpy percentile with linear interpolation; verdict is fail otherwise",
    "percentile_rank": "100 * (count(random_total < actual) + 0.5 * count(random_total == actual)) / paths_valid",
    "determinism": "numpy.random.default_rng(seed) (PCG64); same seed, data and parameters reproduce the same path totals",
}

LIMITATIONS = [
    "Bar-level entry-timing null only. It is not an EA replay, tick simulation or execution-quality audit, and says nothing about live or forward performance.",
    "Random entries use an M1 bar open at the bar timestamp and exits use the close of the first bar opening at/after entry + duration; actual trades enter mid-bar and hold wall-clock time. Sub-minute fills, slippage, intra-bar path and latency are not modelled.",
    "Random trades pay a flat configurable round-trip spread (default USD 0.50 per ounce, spread/entry) plus the average actual commission/swap rate. Actual net_profit embeds the report broker's own spread, commission and swap. The spread is an assumption, not a measurement; vary --spread to test sensitivity.",
    "The M1 series and the MT5 report may come from different terminals/brokers, so price levels and coverage can differ. Actual trades are matched to the M1 bar containing their open_time, not to an equal price. Feed mismatch degrades the comparison.",
    "Directions and durations are permuted independently: the direction mix and holding-time distribution are preserved, but direction/duration pairing, volume, overlap, concurrency, order of tickets, session filters, risk limits and EA logic are not.",
    "Path totals sum equal-weighted per-trade simple returns without compounding; actual balance growth, lot sizing and drawdown are not reproduced. A directional drift in gold can make a long-biased engine look good versus uniformly timed entries; there is no drift or regime adjustment.",
    "Monte Carlo p95 has sampling error; 1000 paths is a budget choice, not an analytic quantile. Weekend/holiday gaps can push an exit to the next available bar later than the nominal duration. Paths lacking an exit bar inside the loaded data are skipped whole.",
    "One run, one seed, one bar feed and one window; no multiple-testing correction across engines, windows or seeds.",
]


# --------------------------------------------------------------------------- time / bars


def parse_timestamp(value: Any) -> int:
    """Report timestamps are naive broker-clock strings; treat them as UTC."""
    if not isinstance(value, str):
        raise BarTestError(f"timestamp must be a string, got {type(value).__name__}")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise BarTestError(f"cannot parse timestamp {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.astimezone(timezone.utc).timestamp())


def _date_epoch(value: Any, label: str) -> int:
    try:
        parsed = datetime.strptime(str(value).strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise BarTestError(f"{label} must be YYYY-MM-DD, got {value!r}") from exc
    return int(parsed.timestamp())


def _iso(seconds: Any) -> str:
    return datetime.fromtimestamp(int(seconds), tz=timezone.utc).isoformat()


def normalize_bar_times(raw: np.ndarray) -> tuple[np.ndarray, str]:
    """Return int64 epoch seconds and the detected source unit."""
    raw = np.asarray(raw)
    if raw.ndim != 1 or raw.size == 0:
        raise BarTestError("bar 'time' must be a non-empty 1-D array")
    if raw.dtype.kind == "M":
        return raw.astype("datetime64[s]").astype(np.int64), "datetime64"
    if raw.dtype.kind not in ("i", "u", "f"):
        raise BarTestError(f"bar 'time' must be integer epoch or datetime64, got {raw.dtype}")
    if raw.dtype.kind == "f":
        if not np.all(np.isfinite(raw)):
            raise BarTestError("bar 'time' contains non-finite values")
        if np.any(raw != np.floor(raw)):
            raise BarTestError("bar 'time' values must be whole numbers in their stored unit")
    if raw.dtype.kind == "u" and int(raw.max()) > np.iinfo(np.int64).max:
        raise BarTestError("bar 'time' is too large for int64 epoch")
    values = raw.astype(np.int64)
    magnitude = int(np.max(np.abs(values)))
    if magnitude >= 10**17:
        unit, divisor = "nanoseconds", 1_000_000_000
    elif magnitude >= 10**14:
        unit, divisor = "microseconds", 1_000_000
    elif magnitude >= 10**11:
        unit, divisor = "milliseconds", 1_000
    else:
        unit, divisor = "seconds", 1
    if divisor > 1 and np.any(values % divisor):
        raise BarTestError(f"bar 'time' values are not aligned to whole {unit}")
    return (values // divisor).astype(np.int64), unit


def bars_from_array(arr: np.ndarray) -> Bars:
    arr = np.asarray(arr)
    if arr.dtype.names is None:
        raise BarTestError("bars must be a structured array with time/open/high/low/close fields")
    missing = [name for name in ("time", "open", "high", "low", "close") if name not in arr.dtype.names]
    if missing:
        raise BarTestError("bars missing required field(s): " + ", ".join(missing))
    times, unit = normalize_bar_times(arr["time"])
    values: dict[str, np.ndarray] = {}
    for name in ("open", "high", "low", "close"):
        try:
            array = np.asarray(arr[name], dtype=np.float64)
        except (TypeError, ValueError) as exc:
            raise BarTestError(f"bar field {name!r} is not numeric") from exc
        if array.size != times.size:
            raise BarTestError(f"bar field {name!r} length does not match 'time'")
        if not np.all(np.isfinite(array)):
            raise BarTestError(f"bar field {name!r} contains non-finite values")
        if np.any(array <= 0):
            raise BarTestError(f"bar field {name!r} must be positive")
        values[name] = array
    if times.size < 2:
        raise BarTestError("at least two M1 bars are required")
    if np.any(np.diff(times) <= 0):
        raise BarTestError("bar times must be strictly increasing (no duplicates or out-of-order bars)")
    if (
        np.any(values["high"] < np.maximum(values["open"], values["close"]))
        or np.any(values["low"] > np.minimum(values["open"], values["close"]))
    ):
        raise BarTestError("bar OHLC is inconsistent (requires low <= open,close <= high)")
    return Bars(times=times, open=values["open"], close=values["close"], time_unit=unit)


def load_bars(path: Path | str) -> Bars:
    try:
        arr = np.load(path, allow_pickle=False)
    except (OSError, ValueError, EOFError) as exc:
        raise BarTestError(f"cannot load bars from {path}: {exc}") from exc
    if not isinstance(arr, np.ndarray):
        raise BarTestError(f"{path} is not a .npy array")
    return bars_from_array(arr)


# --------------------------------------------------------------------------- trades


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _parse_actual_trade(
    raw: Mapping[str, Any], open_time: int, contract_size: float
) -> tuple[ActualTrade | None, str | None]:
    for field in ("side", "volume", "open_price", "close_price", "net_profit", "duration_minutes"):
        if field not in raw or raw[field] is None:
            return None, "missing_field"
    side_text = str(raw["side"]).strip().lower()
    if side_text in ("buy", "long"):
        side = 1
    elif side_text in ("sell", "short"):
        side = -1
    else:
        return None, "bad_side"
    numbers: dict[str, float] = {}
    for field in ("volume", "open_price", "close_price", "net_profit", "duration_minutes"):
        number = _number(raw[field])
        if number is None:
            return None, "bad_number"
        numbers[field] = number
    for field in ("commission", "swap"):
        number = 0.0 if raw.get(field) is None else _number(raw[field])
        if number is None:
            return None, "bad_number"
        numbers[field] = number

    volume = numbers["volume"]
    open_price = numbers["open_price"]
    close_price = numbers["close_price"]
    net_profit = numbers["net_profit"]
    duration_minutes = numbers["duration_minutes"]
    commission = numbers["commission"]
    swap = numbers["swap"]
    if volume <= 0:
        return None, "non_positive_volume"
    if open_price <= 0 or close_price <= 0:
        return None, "non_positive_price"
    if duration_minutes <= 0:
        return None, "non_positive_duration"

    notional = volume * contract_size * open_price
    # net_profit must be the signed price result plus the report's signed costs.
    expected_net = side * (close_price - open_price) * volume * contract_size + commission + swap
    if abs(net_profit - expected_net) > 0.02:
        return None, "inconsistent_net_profit"
    return (
        ActualTrade(
            ticket=str(raw.get("ticket", "")),
            open_time=open_time,
            side=side,
            duration_minutes=duration_minutes,
            open_price=open_price,
            volume=volume,
            notional=notional,
            net_profit=net_profit,
            commission=commission,
            swap=swap,
            return_fraction=net_profit / notional,
        ),
        None,
    )


def _select_actual_trades(
    report: Mapping[str, Any],
    bars: Bars,
    start: int,
    end: int,
    contract_size: float,
) -> tuple[list[ActualTrade], dict[str, Any]]:
    raw_trades = report.get("trades")
    if not isinstance(raw_trades, list):
        raise BarTestError("report has no 'trades' list")
    reasons: dict[str, int] = {}
    stats: dict[str, Any] = {
        "total_in_report": len(raw_trades),
        "before_range": 0,
        "after_range": 0,
        "unknown_time": 0,
        "in_window": 0,
        "used": 0,
        "excluded": 0,
        "excluded_reasons": reasons,
    }
    used: list[ActualTrade] = []
    price_diffs: list[float] = []
    for raw in raw_trades:
        if not isinstance(raw, Mapping):
            stats["unknown_time"] += 1
            continue
        try:
            opened = parse_timestamp(raw.get("open_time"))
        except BarTestError:
            stats["unknown_time"] += 1
            continue
        if opened < start:
            stats["before_range"] += 1
            continue
        if opened >= end:
            stats["after_range"] += 1
            continue
        stats["in_window"] += 1
        trade, reason = _parse_actual_trade(raw, opened, contract_size)
        entry_index = -1
        if trade is not None:
            entry_index = int(np.searchsorted(bars.times, opened, side="right")) - 1
            # The trade must fall inside an existing one-minute bar, not in a data gap.
            if entry_index < 0 or opened - int(bars.times[entry_index]) >= 60:
                trade, reason = None, "missing_entry_bar"
        if trade is None:
            stats["excluded"] += 1
            key = reason or "invalid"
            reasons[key] = reasons.get(key, 0) + 1
            continue
        used.append(trade)
        price_diffs.append(abs(trade.open_price - float(bars.open[entry_index])))
    if not used:
        raise BarTestError(f"no usable closed trades in window (excluded: {dict(reasons) or 'none'})")
    stats["used"] = len(used)
    stats["long"] = sum(1 for t in used if t.side > 0)
    stats["short"] = sum(1 for t in used if t.side < 0)
    stats["first_open"] = _iso(min(t.open_time for t in used))
    stats["last_open"] = _iso(max(t.open_time for t in used))
    stats["entry_bar_matched"] = len(used)
    stats["entry_bar_missing"] = int(reasons.get("missing_entry_bar", 0))
    stats["entry_price_vs_bar_open_usd"] = {
        "median_abs": float(np.median(price_diffs)),
        "max_abs": float(np.max(price_diffs)),
        "note": "diagnostic only: actual open_price vs the open of its containing M1 bar; differs with feed and mid-bar entry time",
    }
    return used, stats


# --------------------------------------------------------------------------- random strategy machinery


def eligible_entry_indices(times: np.ndarray, window_start: int, window_end: int) -> np.ndarray:
    """Every in-window bar that has a later loaded bar (so a one-bar exit exists)."""
    in_window = np.flatnonzero((times >= window_start) & (times < window_end))
    return in_window[in_window + 1 < times.size]


def exit_bar_indices(
    times: np.ndarray, entry_indices: np.ndarray, durations_minutes: np.ndarray
) -> np.ndarray:
    """First bar opening at/after entry + duration, at least one bar later.

    The result is not clipped: an index >= len(times) means there is no exit bar
    inside the loaded data and the caller must mark it invalid.
    """
    entries = np.asarray(entry_indices, dtype=np.int64)
    durations = np.asarray(durations_minutes, dtype=np.float64)
    if entries.shape != durations.shape:
        raise ValueError("entry_indices and durations_minutes must have the same shape")
    target = times[entries].astype(np.float64) + durations * 60.0
    exits = np.searchsorted(times, target, side="left").astype(np.int64)
    return np.maximum(exits, entries + 1)


def random_trade_returns(
    bars: Bars,
    entry_indices: np.ndarray,
    sides: np.ndarray,
    durations_minutes: np.ndarray,
    *,
    spread_usd: float,
    cost_rate: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Per-trade net returns for random entries; NaN where no exit bar exists."""
    entries = np.asarray(entry_indices, dtype=np.int64)
    side = np.asarray(sides, dtype=np.float64)
    durations = np.asarray(durations_minutes, dtype=np.float64)
    exits = exit_bar_indices(bars.times, entries, durations)
    ok = exits < bars.times.size
    safe_exits = np.minimum(exits, bars.times.size - 1)
    entry_price = bars.open[entries].astype(np.float64)
    exit_price = bars.close[safe_exits].astype(np.float64)
    returns = (
        side * (exit_price / entry_price - 1.0) - spread_usd / entry_price - cost_rate
    )
    returns = np.where(ok, returns, np.nan)
    return returns, ok


def draw_random_trades(
    rng: np.random.Generator,
    pool_size: int,
    sides: np.ndarray,
    durations_minutes: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One random strategy: uniform-with-replacement entries + permuted multisets."""
    sides = np.asarray(sides)
    durations = np.asarray(durations_minutes, dtype=np.float64)
    if sides.ndim != 1 or sides.shape != durations.shape:
        raise ValueError("sides and durations_minutes must be same-length 1-D arrays")
    if pool_size < 1:
        raise ValueError("pool_size must be positive")
    entries = rng.integers(0, int(pool_size), size=sides.size)
    return entries, rng.permutation(sides), rng.permutation(durations)


def compare_to_distribution(actual_total: float, path_totals: Any) -> dict[str, Any]:
    totals = np.asarray(path_totals, dtype=np.float64)
    if totals.ndim != 1 or totals.size == 0:
        raise BarTestError("at least one valid random path total is required")
    if not np.all(np.isfinite(totals)) or not math.isfinite(float(actual_total)):
        raise BarTestError("random path totals and actual total must be finite")
    p05, p50, p95, p99 = (float(x) for x in np.percentile(totals, [5, 50, 95, 99]))
    below = int(np.count_nonzero(totals < actual_total))
    equal = int(np.count_nonzero(totals == actual_total))
    percentile_rank = 100.0 * (below + 0.5 * equal) / totals.size
    passed = bool(actual_total > p95)
    return {
        "distribution": {
            "mean": float(totals.mean()),
            "std": float(totals.std()),
            "min": float(totals.min()),
            "p05": p05,
            "p50": p50,
            "p95": p95,
            "p99": p99,
            "max": float(totals.max()),
        },
        "p95": p95,
        "percentile_rank": percentile_rank,
        "pass": passed,
        "verdict": "pass" if passed else "fail",
        "pass_rule": "actual_total > p95 of valid random path totals (strict); numpy linear percentile",
    }


# --------------------------------------------------------------------------- benchmark


def run_random_entry_benchmark(
    report: Mapping[str, Any],
    bars: Bars,
    *,
    paths: int = DEFAULT_PATHS,
    seed: int = DEFAULT_SEED,
    spread_usd: float = DEFAULT_SPREAD_USD,
    contract_size: float = CONTRACT_SIZE,
    from_date: str | None = None,
    to_date: str | None = None,
    sources: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the bar-level random-entry null and return JSON-serialisable evidence."""
    if not isinstance(report, Mapping):
        raise BarTestError("report must be a JSON object")
    if not isinstance(bars, Bars):
        raise BarTestError("bars must be loaded with load_bars/bars_from_array")
    if isinstance(paths, bool) or not isinstance(paths, (int, np.integer)) or int(paths) < 1:
        raise BarTestError("paths must be a positive integer")
    paths = int(paths)
    if isinstance(seed, bool) or not isinstance(seed, (int, np.integer)):
        raise BarTestError("seed must be an integer")
    seed = int(seed)
    spread = _number(spread_usd)
    contract = _number(contract_size)
    if spread is None or spread < 0:
        raise BarTestError("spread must be a finite non-negative number of USD per ounce")
    if contract is None or contract <= 0:
        raise BarTestError("contract_size must be a finite positive number")

    metadata = report.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    from_text = from_date if from_date is not None else metadata.get("from_date")
    to_text = to_date if to_date is not None else metadata.get("to_date")
    if not from_text or not to_text:
        raise BarTestError(
            "window missing: pass --from-date/--to-date or provide metadata.from_date/to_date"
        )
    start = _date_epoch(from_text, "from_date")
    end = _date_epoch(to_text, "to_date")
    if start >= end:
        raise BarTestError("invalid window: from_date must be earlier than to_date")
    if from_date is None and to_date is None:
        window_source = "report.metadata.from_date/to_date"
    elif from_date is not None and to_date is not None:
        window_source = "cli"
    else:
        window_source = "cli + report.metadata (partial override)"

    in_window = np.flatnonzero((bars.times >= start) & (bars.times < end))
    if in_window.size == 0:
        raise BarTestError("no bars in window")
    pool = eligible_entry_indices(bars.times, start, end)
    if pool.size == 0:
        raise BarTestError("no eligible entry bars (window has only the last loaded bar)")

    used, trade_stats = _select_actual_trades(report, bars, start, end, contract)
    actual_returns = np.array([t.return_fraction for t in used], dtype=np.float64)
    actual_total = float(actual_returns.sum())
    sides = np.array([t.side for t in used], dtype=np.int8)
    durations = np.array([t.duration_minutes for t in used], dtype=np.float64)
    cost_rates = np.array(
        [-(t.commission + t.swap) / t.notional for t in used], dtype=np.float64
    )
    commission_swap_rate = float(cost_rates.mean())
    total_notional = float(sum(t.notional for t in used))
    commission_swap_notional_weighted = float(
        -(sum(t.commission + t.swap for t in used)) / total_notional
    )
    entry_prices = np.array([t.open_price for t in used], dtype=np.float64)

    rng = np.random.default_rng(seed)
    valid_totals: list[float] = []
    invalid_paths = 0
    invalid_trade_count = 0
    for _ in range(paths):
        picks, drawn_sides, drawn_durations = draw_random_trades(
            rng, int(pool.size), sides, durations
        )
        returns, ok = random_trade_returns(
            bars,
            pool[picks],
            drawn_sides,
            drawn_durations,
            spread_usd=spread,
            cost_rate=commission_swap_rate,
        )
        if not bool(ok.all()):
            invalid_paths += 1
            invalid_trade_count += int(np.count_nonzero(~ok))
            continue
        valid_totals.append(float(returns.sum()))
    if not valid_totals:
        raise BarTestError(
            f"no valid random path: all {paths} paths contain entries without an exit bar in the loaded data"
        )
    comparison = compare_to_distribution(actual_total, valid_totals)
    distribution = comparison["distribution"]
    deltas = np.diff(bars.times[in_window])

    evidence: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": utc_now(),
        "sources": dict(sources or {}),
        "window": {
            "start": _iso(start),
            "end": _iso(end),
            "from_date": str(from_text),
            "to_date": str(to_text),
            "end_exclusive": True,
            "source": window_source,
            "applies_to": "trade open_time and the random-entry bar pool; an exit may use a later loaded bar",
        },
        "bars": {
            "count_loaded": int(bars.times.size),
            "first_loaded": _iso(bars.times[0]),
            "last_loaded": _iso(bars.times[-1]),
            "count_in_window": int(in_window.size),
            "first_in_window": _iso(bars.times[in_window[0]]),
            "last_in_window": _iso(bars.times[in_window[-1]]),
            "eligible_entry_bars": int(pool.size),
            "time_unit": bars.time_unit,
            "timestamp_basis": "epoch seconds interpreted as UTC (broker/server clock); no timezone conversion",
            "in_window_gaps_over_1m": int(np.count_nonzero(deltas > 60)),
            "in_window_max_gap_minutes": float(deltas.max() / 60.0) if deltas.size else 0.0,
        },
        "trades": trade_stats,
        "parameters": {
            "paths": paths,
            "seed": seed,
            "spread_usd": spread,
            "contract_size": contract,
            "prng": "numpy.random.default_rng(seed) (PCG64)",
        },
        "costs": {
            "contract_size": contract,
            "spread_usd_per_oz_round_trip": spread,
            "spread_fraction_formula": "spread_usd / entry_price",
            "commission_swap_rate_mean": commission_swap_rate,
            "commission_swap_rate_notional_weighted": commission_swap_notional_weighted,
            "commission_swap_rate_definition": "mean over used actual trades of -(commission + swap) / (volume * contract_size * open_price)",
            "actual_total_commission_usd": float(sum(t.commission for t in used)),
            "actual_total_swap_usd": float(sum(t.swap for t in used)),
            "mean_spread_fraction_over_actual_entry_prices": float(np.mean(spread / entry_prices)),
            "actual_return_costs": "net_profit already embeds the report broker's spread, commission and swap; nothing else is subtracted",
            "random_return_formula": "side * (exit_close / entry_open - 1) - spread_usd / entry_open - commission_swap_rate_mean",
        },
        "actual": {
            "n": len(used),
            "total_return": actual_total,
            "avg_return": actual_total / len(used),
            "wins": int(np.count_nonzero(actual_returns > 0)),
            "losses": int(np.count_nonzero(actual_returns < 0)),
            "min_trade_return": float(actual_returns.min()),
            "max_trade_return": float(actual_returns.max()),
            "total_notional_usd": total_notional,
            "total_net_profit_usd": float(sum(t.net_profit for t in used)),
            "normalization": "net_profit / (volume * contract_size * open_price)",
        },
        "random": {
            "paths_requested": paths,
            "paths_valid": len(valid_totals),
            "paths_invalid": invalid_paths,
            "invalid_trade_count": invalid_trade_count,
            "distribution": distribution,
            "path_totals": [float(x) for x in valid_totals],
        },
        "comparison": comparison,
        "methodology": dict(METHODOLOGY),
        "limitations": list(LIMITATIONS),
    }
    return evidence


# --------------------------------------------------------------------------- CLI


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bar-level random-entry null benchmark for a PipLens MT5 run report"
    )
    parser.add_argument("--run-json", required=True, help="PipLens run report JSON with trades + metadata")
    parser.add_argument("--bars", required=True, help="Structured .npy M1 bars (time/open/high/low/close)")
    parser.add_argument("--paths", type=int, default=DEFAULT_PATHS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", required=True, help="Output evidence JSON path")
    parser.add_argument(
        "--spread",
        type=float,
        default=DEFAULT_SPREAD_USD,
        help="Round-trip spread in USD per ounce of XAUUSD charged to random trades (default 0.50)",
    )
    parser.add_argument(
        "--from-date",
        default=None,
        help="Window start YYYY-MM-DD UTC inclusive (default: report metadata.from_date)",
    )
    parser.add_argument(
        "--to-date",
        default=None,
        help="Window end YYYY-MM-DD UTC exclusive (default: report metadata.to_date)",
    )
    return parser


def format_summary(evidence: Mapping[str, Any]) -> str:
    comparison = evidence["comparison"]
    random = evidence["random"]
    return (
        f"bar benchmark: trades={evidence['trades']['used']} bars={evidence['bars']['count_in_window']} "
        f"actual={evidence['actual']['total_return']:.6f} avg={evidence['actual']['avg_return']:.6f} "
        f"p50={comparison['distribution']['p50']:.6f} p95={comparison['p95']:.6f} "
        f"percentile={comparison['percentile_rank']:.1f} verdict={comparison['verdict'].upper()} "
        f"paths={random['paths_valid']}/{random['paths_requested']} "
        f"elapsed={evidence.get('elapsed_seconds', 0.0):.3f}s"
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    started = time.perf_counter()
    try:
        run_path = Path(args.run_json)
        bars_path = Path(args.bars)
        report = json.loads(run_path.read_text(encoding="utf-8"))
        if not isinstance(report, Mapping):
            raise BarTestError("run report JSON must be an object")
        bars = load_bars(bars_path)
        sources = {
            "run_report": {"path": str(run_path.resolve()), "sha256": sha256_file(run_path)},
            "bars": {"path": str(bars_path.resolve()), "sha256": sha256_file(bars_path)},
        }
        evidence = run_random_entry_benchmark(
            report,
            bars,
            paths=args.paths,
            seed=args.seed,
            spread_usd=args.spread,
            from_date=args.from_date,
            to_date=args.to_date,
            sources=sources,
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, BarTestError) as exc:
        print(f"bar benchmark error: {exc}", file=sys.stderr)
        return 2
    evidence["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    out_path = Path(args.out)
    try:
        atomic_write_json(out_path, evidence)
    except OSError as exc:
        print(f"bar benchmark error: cannot write {out_path}: {exc}", file=sys.stderr)
        return 2
    print(format_summary(evidence))
    print(f"evidence: {out_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
