"""Altered-history replay stress for the parity-tested HYDRA HF engine.

Each seeded path is a *synthetic* M1 price history rebuilt from the real
parity-window bars by a day-anchored stationary block bootstrap of log returns.
Every path is replayed through the unmodified ``proof.hydra_engine.run_backtest``
with the same HF preset/config.  The result is a robustness stress, not
out-of-sample data, a real future, or a forecast.

Run:  python -X utf8 -m proof.altered_history --paths 100 --seed 20261226

Method (also recorded in the evidence JSON):
  * For each server/UTC calendar day in ``[config.start, config.end)``, take
    that day's M1 bars only.  Each bar contributes its log open->close return
    and log high/low excursions relative to its open.
  * Draw stationary-bootstrap blocks: geometric length with mean
    ``block_mean_bars`` (default 30 = half an hour), uniform circular start
    inside the same day.  Blocks are concatenated until the day's bar count is
    covered.
  * The day's first open is anchored to that day's original first open; every
    later open is the previous reconstructed close; high/low come from the
    open times the source bar's excursion factor.  All OHLC are rounded to
    cents (XAUUSD quote precision).  Rounding a monotone rescale keeps
    low <= min(open, close) <= max(open, close) <= high.
  * Timestamps (including the week's gaps) and the higher-timeframe arrays
    used for pivots are untouched; HYDRA's time/session/news rules therefore
    see exactly the same clock.
  * Paths are independent PCG64 streams seeded from
    ``SeedSequence(seed, spawn_key=(path, attempt))``.  A candidate is retried
    only if its M1 fingerprint equals the base window or an earlier path; the
    base is never included among the altered paths.

Limits: only M1 is altered (M15/H1/H4/D1 pivot bars are the original inputs),
one week, one preset, one engine slice.  A passing run is not live evidence.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import multiprocessing
import os
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping

import numpy as np

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from proof.hydra_engine import _ts, build_config_from_set, load_bars, load_swap_spec, run_backtest  # noqa: E402
from proof.util import atomic_write_json, sha256_file, utc_now  # noqa: E402

SCHEMA = "piplens.proof.altered_history/1"
DEFAULT_PRESET = "tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
DEFAULT_BARS_DIR = APP_ROOT.parent.parent / "hydra-breakout-scalper" / "_data"
DEFAULT_OUT = "proof/results/hydra-altered-history/altered_evidence.json"
DEFAULT_WINDOW = ("2025-05-01", "2025-05-08")
DEFAULT_SEED = 20261226
DEFAULT_PATHS = 100
DEFAULT_BLOCK_MEAN_BARS = 30.0
DEFAULT_WORKERS = max(1, min(os.cpu_count() or 1, 4))
MAX_PATH_ATTEMPTS = 64

_M1_COLS = ("time", "open", "high", "low", "close")
_BAR_FILES = {"M1": "xauusd_m1.npy", "M15": "xauusd_m15.npy", "H1": "xauusd_h1.npy",
              "H4": "xauusd_h4.npy", "D1": "xauusd_d1.npy"}


# ---------------------------------------------------------------------------
# Argument checks
# ---------------------------------------------------------------------------
def _as_int(name: str, value: Any, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or int(value) < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}, got {value!r}")
    return int(value)


def _as_real(name: str, value: Any, minimum: float, maximum: float | None = None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, got {value!r}")
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {value!r}") from None
    if not math.isfinite(out) or out < minimum or (maximum is not None and out > maximum):
        bounds = f">= {minimum}" + (f" and <= {maximum}" if maximum is not None else "")
        raise ValueError(f"{name} must be finite {bounds}, got {value!r}")
    return out


# ---------------------------------------------------------------------------
# M1 input validation / fingerprints
# ---------------------------------------------------------------------------
def _m1_columns(m1: Mapping[str, np.ndarray]) -> dict[str, np.ndarray]:
    missing = [c for c in _M1_COLS if c not in m1]
    if missing:
        raise ValueError(f"M1 bars missing columns: {missing}")
    cols = {c: np.asarray(m1[c]) for c in _M1_COLS}
    lengths = {len(cols[c]) for c in _M1_COLS}
    if len(lengths) != 1:
        raise ValueError("M1 columns have different lengths")
    for c in _M1_COLS:
        if cols[c].ndim != 1:
            raise ValueError(f"M1 column {c} must be one-dimensional")
    if cols["time"].dtype.kind not in "iu":
        raise ValueError("M1 time must be integer epoch seconds")
    return cols


def _validate_ohlc(w: Mapping[str, np.ndarray]) -> None:
    o = np.asarray(w["open"], dtype=np.float64)
    h = np.asarray(w["high"], dtype=np.float64)
    low = np.asarray(w["low"], dtype=np.float64)
    c = np.asarray(w["close"], dtype=np.float64)
    if not all(bool(np.all(np.isfinite(x))) for x in (o, h, low, c)):
        raise ValueError("OHLC contains non-finite values")
    if not bool(np.all(low > 0.0)):
        raise ValueError("OHLC low must be positive")
    if not bool(np.all(h >= np.maximum(o, c)) and np.all(low <= np.minimum(o, c))):
        raise ValueError("invalid OHLC bar: need low <= min(open, close) and high >= max(open, close)")


def _window_arrays(m1: Mapping[str, np.ndarray], start: int, end: int) -> dict[str, np.ndarray]:
    """Copy of the M1 bars with ``start <= time < end`` (validated)."""
    cols = _m1_columns(m1)
    times = cols["time"]
    if len(times) > 1 and not bool(np.all(np.diff(times) > 0)):
        raise ValueError("M1 time must be strictly increasing")
    i0 = int(np.searchsorted(times, int(start), side="left"))
    i1 = int(np.searchsorted(times, int(end), side="left"))
    if i1 <= i0:
        raise ValueError("no M1 bars in the requested window")
    w = {"time": np.asarray(times[i0:i1]).copy()}
    for c in ("open", "high", "low", "close"):
        w[c] = np.asarray(cols[c][i0:i1], dtype=np.float64).copy()
    _validate_ohlc(w)
    return w


def m1_fingerprint(m1_window: Mapping[str, np.ndarray]) -> str:
    """SHA-256 of a canonical (little-endian) time + OHLC window fingerprint."""
    cols = _m1_columns(m1_window)
    digest = hashlib.sha256()
    for c in _M1_COLS:
        if c == "time":
            a = np.ascontiguousarray(cols[c], dtype="<i8")
        else:
            a = np.ascontiguousarray(cols[c], dtype="<f8")
        digest.update(c.encode("ascii") + b"\0" + a.tobytes())
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Altered M1 path generation
# ---------------------------------------------------------------------------
def generate_altered_path(m1: Mapping[str, np.ndarray], start: int, end: int, seed: int,
                          path: int = 0, block_mean_bars: float = DEFAULT_BLOCK_MEAN_BARS,
                          attempt: int = 0) -> dict[str, np.ndarray]:
    """Return one seeded, synthetic M1 window (only the rows inside [start, end))."""
    seed = _as_int("seed", seed, 0)
    path = _as_int("path", path, 0)
    attempt = _as_int("attempt", attempt, 0)
    block_mean = _as_real("block_mean_bars", block_mean_bars, 1.0)
    win = _window_arrays(m1, start, end)
    times = win["time"]
    n = len(times)
    out: dict[str, np.ndarray] = {
        "time": times.copy(),
        "open": np.empty(n, dtype=np.float64),
        "high": np.empty(n, dtype=np.float64),
        "low": np.empty(n, dtype=np.float64),
        "close": np.empty(n, dtype=np.float64),
    }
    days = times // 86400
    cuts = [0] + [int(x) for x in np.flatnonzero(np.diff(days) != 0) + 1] + [n]
    rng = np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(path, attempt)))
    p_block = 1.0 / block_mean
    for s, e in zip(cuts[:-1], cuts[1:]):
        m = e - s
        o = win["open"][s:e]
        h = win["high"][s:e]
        low = win["low"][s:e]
        c = win["close"][s:e]
        # Log open->close returns and log high/low excursions from the open.
        ret = [math.exp(float(x)) for x in np.log(c / o)]
        up = [math.exp(float(x)) for x in np.log(h / o)]
        down = [math.exp(float(x)) for x in np.log(low / o)]
        anchor = round(float(o[0]), 2)
        pos = 0
        while pos < m:
            length = int(rng.geometric(p_block))
            if length > m - pos:
                length = m - pos
            first = int(rng.integers(0, m))
            for k in range(length):
                src = (first + k) % m
                op = anchor
                cl = round(op * ret[src], 2)
                out["open"][s + pos + k] = op
                out["close"][s + pos + k] = cl
                out["high"][s + pos + k] = round(op * up[src], 2)
                out["low"][s + pos + k] = round(op * down[src], 2)
                anchor = cl
            pos += length
    _validate_ohlc(out)
    return out


def iter_altered_paths(m1: Mapping[str, np.ndarray], start: int, end: int,
                       paths: int = DEFAULT_PATHS, seed: int = DEFAULT_SEED,
                       block_mean_bars: float = DEFAULT_BLOCK_MEAN_BARS,
                       ) -> Iterator[tuple[int, int, dict[str, np.ndarray]]]:
    """Yield ``(path, attempt, altered_m1_window)`` for distinct non-base paths."""
    paths = _as_int("paths", paths, 1)
    seed = _as_int("seed", seed, 0)
    block_mean = _as_real("block_mean_bars", block_mean_bars, 1.0)
    base_fp = m1_fingerprint(_window_arrays(m1, start, end))
    seen = {base_fp}
    for path in range(paths):
        for attempt in range(MAX_PATH_ATTEMPTS):
            w = generate_altered_path(m1, start, end, seed, path=path,
                                      block_mean_bars=block_mean, attempt=attempt)
            fp = m1_fingerprint(w)
            if fp not in seen:
                seen.add(fp)
                yield path, attempt, w
                break
        else:
            raise ValueError(
                f"could not generate path {path} distinct from the base and earlier paths "
                f"after {MAX_PATH_ATTEMPTS} attempts (constant input history?)")


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def max_drawdown(trades: Iterable[Mapping[str, Any]], initial_balance: float) -> tuple[float, float]:
    """Max peak-to-trough of the closed-trade balance curve: (USD, percent)."""
    peak = float(initial_balance)
    if not math.isfinite(peak) or peak <= 0.0:
        raise ValueError("initial_balance must be a positive finite number")
    worst = 0.0
    worst_pct = 0.0
    for trade in trades:
        balance = float(trade["balance_after"])
        if not math.isfinite(balance):
            raise ValueError("non-finite balance_after")
        peak = max(peak, balance)
        drop = peak - balance
        if drop > worst:
            worst = drop
            worst_pct = 100.0 * drop / peak
    return round(worst, 2), round(worst_pct, 2)


def score_path_results(path_results: Iterable[Mapping[str, Any]],
                       required_profitable_pct: float = 100.0) -> dict[str, Any]:
    """Count net_profit > 0 paths and gate on the required percentage."""
    required = _as_real("required_profitable_pct", required_profitable_pct, 0.0, 100.0)
    if required <= 0.0:
        raise ValueError("required_profitable_pct must be > 0")
    rows = list(path_results)
    if not rows:
        raise ValueError("path_results must not be empty")
    nets: list[float] = []
    for i, row in enumerate(rows):
        try:
            net = float(row["net_profit"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"path_results[{i}] has no numeric net_profit") from None
        if not math.isfinite(net):
            raise ValueError(f"path_results[{i}].net_profit is not finite")
        nets.append(net)
    profitable = sum(1 for n in nets if n > 0.0)
    raw_pct = 100.0 * profitable / len(nets)
    return {
        "paths": len(nets),
        "profitable_count": profitable,
        "profitable_pct": round(raw_pct, 2),
        "worst_net": round(min(nets), 2),
        "median_net": round(float(statistics.median(nets)), 2),
        "best_net": round(max(nets), 2),
        "required_profitable_pct": required,
        "pass": bool(raw_pct >= required),
    }


# ---------------------------------------------------------------------------
# Engine runs (serial, or a spawn-safe worker pool)
# ---------------------------------------------------------------------------
_WORKER: dict[str, Any] = {}


def _init_worker(config: dict[str, Any], bars: dict[str, dict[str, np.ndarray]],
                 seed: int, block_mean_bars: float) -> None:
    _WORKER.clear()
    _WORKER.update({"config": config, "bars": bars, "seed": seed,
                    "block_mean_bars": block_mean_bars})


def _summarize(result: Mapping[str, Any], initial_balance: float) -> dict[str, Any]:
    m = result["metrics"]
    dd, dd_pct = max_drawdown(result.get("trades", []), initial_balance)
    pf = m.get("profit_factor")
    row: dict[str, Any] = {
        "trades": int(m["trades"]),
        "net_profit": round(float(m["net_profit"]), 2),
        "gross_profit": round(float(m["gross_profit"]), 2),
        "gross_loss": round(float(m["gross_loss"]), 2),
        "profit_factor": None if pf is None else round(float(pf), 2),
        "win_rate_pct": round(float(m["win_rate"]), 2),
        "max_drawdown": dd,
        "max_drawdown_pct": dd_pct,
        "final_balance": round(float(m["final_balance"]), 2),
        "open_positions": int(m.get("open_positions", 0)),
    }
    for key, value in row.items():
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"non-finite engine metric {key}={value!r}")
    return row


def _worker_task(task: tuple[int, int]) -> dict[str, Any]:
    path, attempt = task
    t0 = time.perf_counter()
    cfg = _WORKER["config"]
    base = _WORKER["bars"]
    start, end = int(cfg["start"]), int(cfg["end"])
    altered = generate_altered_path(base["M1"], start, end, _WORKER["seed"], path=path,
                                    block_mean_bars=_WORKER["block_mean_bars"], attempt=attempt)
    path_bars = dict(base)
    path_bars["M1"] = altered
    result = run_backtest(cfg, path_bars)
    row: dict[str, Any] = {"path": int(path), "attempt": int(attempt)}
    row.update(_summarize(result, float(cfg.get("deposit", 500.0))))
    row["elapsed_seconds"] = round(time.perf_counter() - t0, 3)
    return row


def _worker_bars(bars: Mapping[str, Mapping[str, np.ndarray]], start: int, end: int,
                 ) -> dict[str, dict[str, np.ndarray]]:
    """Bars for a worker: M15/H1/H4/D1 as supplied, M1 only the replay window.

    ``HydraEngine.run`` reads only M1 rows in [start, end); higher timeframes
    keep their full history for pivots.  Sending just that M1 slice keeps each
    spawned worker's pickled payload small.
    """
    out: dict[str, dict[str, np.ndarray]] = {"M1": _window_arrays(bars["M1"], start, end)}
    for tf, cols in bars.items():
        if tf == "M1":
            continue
        out[tf] = {k: np.asarray(cols[k]) for k in _M1_COLS if k in cols}
    return out


def _date(ts: int) -> str:
    return _dt.datetime.fromtimestamp(int(ts), tz=_dt.timezone.utc).strftime("%Y-%m-%d")


def _iso(ts: int) -> str:
    return _dt.datetime.fromtimestamp(int(ts), tz=_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def run_altered_history(config: dict[str, Any], bars: dict[str, dict[str, np.ndarray]],
                        paths: int = DEFAULT_PATHS, seed: int = DEFAULT_SEED, *,
                        workers: int = 1, required_profitable_pct: float = 100.0,
                        block_mean_bars: float = DEFAULT_BLOCK_MEAN_BARS,
                        progress: Callable[[dict[str, Any]], None] | None = None,
                        preset_path: Path | str | None = None,
                        bars_dir: Path | str | None = None) -> dict[str, Any]:
    """Replay ``paths`` altered M1 histories through the unmodified HYDRA engine.

    Returns the strict-JSON evidence payload (schema ``piplens.proof.altered_history/1``).
    ``workers=1`` runs in-process; ``workers > 1`` uses a spawn-based process pool
    (safe on Windows).  ``progress`` receives one summary dict per finished path.
    The input ``bars`` are never modified.
    """
    t0 = time.perf_counter()
    started = utc_now()
    paths = _as_int("paths", paths, 1)
    seed = _as_int("seed", seed, 0)
    workers = _as_int("workers", workers, 1)
    required = _as_real("required_profitable_pct", required_profitable_pct, 0.0, 100.0)
    if required <= 0.0:
        raise ValueError("required_profitable_pct must be > 0")
    block_mean = _as_real("block_mean_bars", block_mean_bars, 1.0)
    if "start" not in config or "end" not in config:
        raise ValueError("config must contain start and end")
    start, end = int(config["start"]), int(config["end"])
    if end <= start:
        raise ValueError("config end must be after start")
    if "M1" not in bars:
        raise ValueError("bars must contain an M1 entry")

    base_window = _window_arrays(bars["M1"], start, end)
    base_fp = m1_fingerprint(base_window)
    plan: list[dict[str, Any]] = []
    for path, attempt, changed in iter_altered_paths(
            bars["M1"], start, end, paths=paths, seed=seed, block_mean_bars=block_mean):
        plan.append({
            "path": path, "attempt": attempt,
            "price_sha256": m1_fingerprint(changed),
            "price_min": round(float(np.min(changed["low"])), 2),
            "price_max": round(float(np.max(changed["high"])), 2),
        })

    deposit = float(config.get("deposit", 500.0))
    base_result = run_backtest(config, bars)
    base_metrics = _summarize(base_result, deposit)

    worker_bars = _worker_bars(bars, start, end)
    rows_by_path: dict[int, dict[str, Any]] = {}

    def record(row: dict[str, Any], spec: dict[str, Any]) -> None:
        row.update({"price_sha256": spec["price_sha256"],
                    "price_min": spec["price_min"], "price_max": spec["price_max"]})
        rows_by_path[row["path"]] = row
        if progress is not None:
            update = dict(row)
            update.update({"done": len(rows_by_path), "total": paths,
                           "wall_seconds": round(time.perf_counter() - t0, 3)})
            progress(update)

    if workers == 1:
        _init_worker(config, worker_bars, seed, block_mean)
        try:
            for spec in plan:
                record(_worker_task((spec["path"], spec["attempt"])), spec)
        finally:
            _WORKER.clear()
    else:
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=min(workers, paths), mp_context=ctx,
                                 initializer=_init_worker,
                                 initargs=(config, worker_bars, seed, block_mean)) as pool:
            futures = {pool.submit(_worker_task, (spec["path"], spec["attempt"])): spec
                       for spec in plan}
            for future in as_completed(futures):
                spec = futures[future]
                try:
                    row = future.result()
                except Exception as exc:  # surface the failing path index, keep the cause
                    raise RuntimeError(f"altered path {spec['path']} failed: {exc}") from exc
                record(row, spec)

    path_results = [rows_by_path[spec["path"]] for spec in plan]
    score = score_path_results(path_results, required)

    per_day: dict[str, int] = {}
    for day in sorted({int(d) for d in (base_window["time"] // 86400)}):
        per_day[_date(day * 86400)] = int(np.sum(base_window["time"] // 86400 == day))

    bars_files: dict[str, dict[str, Any]] | None = None
    if bars_dir is not None:
        bars_files = {name: {"sha256": sha256_file(Path(bars_dir) / name)} for name in _BAR_FILES.values()}

    alteration = {
        "method": "day-anchored stationary block bootstrap of M1 log returns",
        "description": (
            "Within each server/UTC calendar day in the window, each M1 bar is reduced to "
            "its log open->close return and log high/low excursions relative to its open. "
            "Bars are rebuilt from stationary-bootstrap blocks (geometric length, mean "
            f"{block_mean:g} bars; uniform circular start) drawn only from that same day. "
            "The day's first open is anchored to the original first open; each later open "
            "is the previous altered close; high/low are the open times the source "
            "excursion factors, rounded to cents. Timestamps and bar count are unchanged."
        ),
        "block_mean_bars": block_mean,
        "block_length_distribution": "geometric(p = 1/block_mean_bars), truncated to the remaining bars of the day",
        "sampling": "uniform random start index, circular within the same server/UTC day",
        "anchoring": (
            "day anchor: round(original first open, 2); later opens = previous altered close; "
            "high = open * exp(source log(high/open)); low = open * exp(source log(low/open)); "
            "OHLC rounded to 2 decimals"
        ),
        "price_precision_decimals": 2,
        "base_path_included": False,
        "rng": "numpy.random.default_rng(SeedSequence(seed, spawn_key=(path, attempt))) (PCG64)",
        "retry_rule": (
            "a candidate is rejected when its M1 fingerprint equals the base window or an "
            f"earlier accepted path; at most {MAX_PATH_ATTEMPTS} deterministic attempts per path"
        ),
        "per_day_bars": per_day,
    }

    scope = [
        "Modified histories are synthetic replay tests, not out-of-sample (OOS) data, "
        "real future prices, or a forecast.",
        "Only the M1 OHLC path is altered inside the window; all timestamps, the "
        "session/news calendar rules and the supplied M15/H1/H4/D1 pivot bars are unchanged.",
        "Each path is the same parity-tested proof.hydra_engine.run_backtest on the same "
        "HF preset and config; results are conditional on this one week, this preset, "
        "this engine slice and this alteration model.",
        "pass means profitable_pct >= required_profitable_pct with net_profit > 0 per path; "
        "at the default 100.0 every altered path must be profitable.",
    ]

    payload: dict[str, Any] = {
        "schema": SCHEMA,
        "started_utc": started,
        "generated_utc": utc_now(),
        "engine": {
            "module": base_result.get("engine", "proof.hydra_engine"),
            "version": base_result.get("engine_version"),
            "source_commit": base_result.get("source_commit"),
            "oracle_expert_sha256": base_result.get("oracle_expert_sha256"),
            "sha256": sha256_file(Path(__file__).with_name("hydra_engine.py")),
        },
        "preset": (None if preset_path is None else
                   {"path": str(preset_path), "sha256": sha256_file(preset_path)}),
        "bars": {
            "dir": None if bars_dir is None else str(bars_dir),
            "files": bars_files,
            "window_rows": int(len(base_window["time"])),
            "window_fingerprint_sha256": base_fp,
            "altered_timeframes": ["M1"],
            "unaltered_timeframes": ["M15", "H1", "H4", "D1"],
        },
        "window": {
            "from_date": _date(start), "to_date": _date(end),
            "from_utc": _iso(start), "to_utc": _iso(end),
            "start_epoch": start, "end_epoch": end, "end_exclusive": True,
        },
        "seed": seed,
        "paths": paths,
        "swap_spec": config.get("swap"),
        "alteration": alteration,
        "base_metrics": base_metrics,
        "max_drawdown_basis": (
            "closed-trade balance curve: initial deposit then each trade's balance_after in "
            "engine close order; excludes floating/intrabar drawdown"
        ),
        "path_results": path_results,
        "runtime_seconds": round(time.perf_counter() - t0, 3),
        "scope": scope,
    }
    payload.update(score)
    # Strict-JSON guard: raises before a caller can write NaN/Infinity.
    json.dumps(payload, allow_nan=False)
    return payload


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HYDRA HF altered-history replay stress")
    ap.add_argument("--config", default=str(APP_ROOT / DEFAULT_PRESET),
                    help="HYDRA .set preset (default: the parity fixture)")
    ap.add_argument("--bars-dir", default=str(DEFAULT_BARS_DIR),
                    help="directory with xauusd_m1/m15/h1/h4/d1 .npy files")
    ap.add_argument("--from", dest="start", default=DEFAULT_WINDOW[0], help="YYYY-MM-DD (server time)")
    ap.add_argument("--to", dest="end", default=DEFAULT_WINDOW[1], help="YYYY-MM-DD (exclusive)")
    ap.add_argument("--paths", type=int, default=DEFAULT_PATHS, help="number of altered paths")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--out", default=str(APP_ROOT / DEFAULT_OUT), help="evidence JSON path")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                    help="worker processes (1 = in-process)")
    ap.add_argument("--no-swap", action="store_true",
                    help="price-only replay without the captured XAUUSD swap spec")
    ap.add_argument("--required-profitable-pct", type=float, default=100.0)
    ap.add_argument("--block-mean-bars", type=float, default=DEFAULT_BLOCK_MEAN_BARS)
    a = ap.parse_args(argv)

    try:
        start = _ts(a.start.replace("-", "."))
        end = _ts(a.end.replace("-", "."))
        cfg = build_config_from_set(a.config, start, end, a.seed)
        if not a.no_swap:
            cfg["swap"] = load_swap_spec()
        bars = load_bars(a.bars_dir)
        print(f"HYDRA altered-history: {a.paths} paths, seed {a.seed}, window "
              f"{a.start}..{a.end} (end exclusive), workers {a.workers}, "
              f"swap={'off' if a.no_swap else 'xauusd-points'}", flush=True)

        def progress(row: dict[str, Any]) -> None:
            pf = "n/a" if row["profit_factor"] is None else f"{row['profit_factor']:.2f}"
            print(f"[{row['done']}/{row['total']}] path {row['path']} (attempt {row['attempt']}): "
                  f"trades={row['trades']} net={row['net_profit']:.2f} PF={pf} "
                  f"win={row['win_rate_pct']:.2f}% maxDD={row['max_drawdown']:.2f} "
                  f"elapsed={row['elapsed_seconds']:.2f}s wall={row['wall_seconds']:.1f}s",
                  flush=True)

        payload = run_altered_history(
            cfg, bars, paths=a.paths, seed=a.seed, workers=a.workers,
            required_profitable_pct=a.required_profitable_pct,
            block_mean_bars=a.block_mean_bars, progress=progress,
            preset_path=a.config, bars_dir=a.bars_dir)
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(out, payload)
    bm = payload["base_metrics"]
    base_pf = "n/a" if bm["profit_factor"] is None else f"{bm['profit_factor']:.2f}"
    print(f"base: trades={bm['trades']} net={bm['net_profit']:.2f} PF={base_pf} "
          f"win={bm['win_rate_pct']:.2f}% maxDD={bm['max_drawdown']:.2f} "
          f"final_balance={bm['final_balance']:.2f}", flush=True)
    print(f"result: {'PASS' if payload['pass'] else 'FAIL'} "
          f"({payload['profitable_count']}/{payload['paths']} profitable, "
          f"{payload['profitable_pct']:.2f}%, required {payload['required_profitable_pct']:g}%) "
          f"worst={payload['worst_net']:.2f} median={payload['median_net']:.2f} "
          f"best={payload['best_net']:.2f} runtime={payload['runtime_seconds']:.1f}s", flush=True)
    print(f"wrote {out}", flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
