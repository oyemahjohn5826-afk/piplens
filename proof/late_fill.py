"""Entry-fill latency replay for the parity-tested HYDRA HF engine.

For each requested delay N (M1 bars) the same parity preset / bars / engine is
replayed with ``run_backtest(..., fill_latency_bars=N)``.  A pending stop order
is accepted by the EA as usual but becomes fill-eligible only ``N * 60`` seconds
after its placement tick:

* before eligibility it never fills (a trigger touch is counted);
* at the first eligible tick a trigger that already holds fills at that tick's
  actual quote (ask for a buy, bid for a sell) -- a gap/through fill;
* a trigger that first holds later fills at the order's pending trigger price,
  the parity engine's stop-order convention;
* SL/TP exits and trailing are NOT delayed.

This is a bar-level model, not a live-broker / order-queue simulation.  Method,
counters and limits are recorded in the evidence (schema
``piplens.proof.late_fill/1``).  Default ``fill_latency_bars=0`` in
``proof.hydra_engine`` is untouched, so parity is unchanged.

Run:  python -X utf8 -m proof.late_fill --config <preset> --bars-dir <dir> --delays 1,2,3 --out <json>
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import multiprocessing
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from proof.altered_history import _window_arrays, max_drawdown, m1_fingerprint  # noqa: E402
from proof.hydra_engine import (  # noqa: E402
    HydraEngine, _ts, build_config_from_set, load_bars, load_swap_spec, run_backtest,
)
from proof.util import atomic_write_json, sha256_file, utc_now  # noqa: E402

SCHEMA = "piplens.proof.late_fill/1"
DEFAULT_PRESET = "tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
DEFAULT_BARS_DIR = APP_ROOT.parent.parent / "hydra-breakout-scalper" / "_data"
DEFAULT_OUT = "proof/results/hydra-late-fill/late_fill_evidence.json"
DEFAULT_WINDOW = ("2025-05-01", "2025-05-08")
DEFAULT_DELAYS = (1, 2, 3)
DEFAULT_WORKERS = max(1, min(os.cpu_count() or 1, 4))
_BAR_FILES = ("xauusd_m1.npy", "xauusd_m15.npy", "xauusd_h1.npy",
              "xauusd_h4.npy", "xauusd_d1.npy")

# The MT5 oracle reference for the fixture/window (proof/hydra_parity.py,
# proof/HYDRA_ENGINE.md).  The gate requires the zero-latency base to equal it.
BASE_REFERENCE: dict[str, Any] = {
    "trades": 95,
    "net_profit": 69.37,
    "gross_profit": 286.77,
    "gross_loss": -217.4,
    "profit_factor": 1.32,
    "win_rate_pct": 49.47,
    "final_balance": 569.37,
    "open_positions": 0,
}

_ROW_METRIC_KEYS = ("delay_bars", "trades", "net_profit", "gross_profit", "gross_loss",
                    "profit_factor", "win_rate_pct", "max_drawdown", "max_drawdown_pct",
                    "final_balance", "open_positions")
_ROW_LATENCY_KEYS = ("pending_orders_placed", "filled_orders", "missed_before_eligible",
                     "canceled_after_eligible_unfilled", "unfilled_at_end",
                     "rejected_at_placement", "triggered_while_ineligible",
                     "gap_through_fills", "trigger_price_fills")


# ---------------------------------------------------------------------------
# Input helpers
# ---------------------------------------------------------------------------
def parse_delays(value: str | Iterable[int]) -> list[int]:
    """Parse/validate comma-separated (or iterable) positive, unique M1-bar delays."""
    if isinstance(value, str):
        parts = [p.strip() for p in value.split(",")]
        if not parts or any(p == "" for p in parts):
            raise ValueError(f"delays must be comma-separated positive integers, got {value!r}")
        try:
            out = [int(p) for p in parts]
        except ValueError:
            raise ValueError(f"delays must be comma-separated positive integers, got {value!r}") from None
    else:
        out = []
        for item in value:
            if isinstance(item, bool) or not isinstance(item, (int, np.integer)):
                raise ValueError(f"delay must be an integer number of M1 bars, got {item!r}")
            out.append(int(item))
    if not out:
        raise ValueError("delays must not be empty")
    if any(d <= 0 for d in out):
        raise ValueError("delays must be positive integers (M1 bars)")
    if len(set(out)) != len(out):
        raise ValueError("delays must be unique")
    return out


def _date(ts: int) -> str:
    return _dt.datetime.fromtimestamp(int(ts), tz=_dt.timezone.utc).strftime("%Y-%m-%d")


def _iso(ts: int) -> str:
    return _dt.datetime.fromtimestamp(int(ts), tz=_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _worker_bars(bars: dict[str, dict[str, np.ndarray]], start: int, end: int,
                 ) -> dict[str, dict[str, np.ndarray]]:
    """M1 only for the replay window; higher timeframes as supplied (keeps IPC small)."""
    out: dict[str, dict[str, np.ndarray]] = {"M1": _window_arrays(bars["M1"], start, end)}
    for tf, cols in bars.items():
        if tf == "M1":
            continue
        out[tf] = {k: np.asarray(cols[k]) for k in ("time", "open", "high", "low", "close") if k in cols}
    return out


# ---------------------------------------------------------------------------
# Rows and gate
# ---------------------------------------------------------------------------
def _summarize(delay: int, result: dict[str, Any], deposit: float) -> dict[str, Any]:
    m = result["metrics"]
    dd, dd_pct = max_drawdown(result.get("trades", []), deposit)
    pf = m.get("profit_factor")
    row: dict[str, Any] = {
        "delay_bars": int(delay),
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
    if delay > 0:
        lat = result["fill_latency"]
        row.update({k: lat[k] for k in (
            "pending_orders_placed", "filled_orders", "missed_before_eligible",
            "canceled_after_eligible_unfilled", "unfilled_at_end",
            "rejected_at_placement", "triggered_while_ineligible",
            "gap_through_fills", "trigger_price_fills")})
    for k, v in row.items():
        if isinstance(v, float) and not math.isfinite(v):
            raise ValueError(f"non-finite metric {k}={v!r} at delay {delay}")
    return row


def evaluate_gate(base_row: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pass iff the base matches the MT5 oracle reference and every delay nets > 0."""
    diffs = [k for k, v in BASE_REFERENCE.items() if base_row.get(k) != v]
    base_ok = not diffs
    positive: dict[str, bool] = {}
    all_positive = bool(rows)
    for row in rows:
        try:
            net = float(row["net_profit"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"row for delay {row.get('delay_bars')!r} has no numeric net_profit") from None
        if not math.isfinite(net):
            raise ValueError(f"non-finite net_profit for delay {row.get('delay_bars')!r}")
        ok = net > 0.0
        positive[str(row["delay_bars"])] = ok
        all_positive = all_positive and ok
    return {
        "base_reference": {
            "ok": base_ok,
            "expected": dict(BASE_REFERENCE),
            "actual": {k: base_row.get(k) for k in BASE_REFERENCE},
            "diffs": diffs,
        },
        "delays_all_net_positive": bool(all_positive),
        "per_delay_net_positive": positive,
        "pass": bool(base_ok and all_positive),
    }


# ---------------------------------------------------------------------------
# Worker (spawn-safe on Windows, same pattern as proof.altered_history)
# ---------------------------------------------------------------------------
_WORKER: dict[str, Any] = {}


def _init_worker(config: dict[str, Any], bars: dict[str, dict[str, np.ndarray]]) -> None:
    _WORKER.clear()
    _WORKER.update({"config": config, "bars": bars})


def _delay_task(delay: int) -> dict[str, Any]:
    t0 = time.perf_counter()
    cfg = _WORKER["config"]
    res = run_backtest(cfg, _WORKER["bars"], fill_latency_bars=int(delay))
    row = _summarize(int(delay), res, float(cfg.get("deposit", 500.0)))
    row["elapsed_seconds"] = round(time.perf_counter() - t0, 3)
    return row


# ---------------------------------------------------------------------------
# Suite
# ---------------------------------------------------------------------------
def run_late_fill_suite(config: dict[str, Any], bars: dict[str, dict[str, np.ndarray]],
                        delays: Iterable[int] = DEFAULT_DELAYS, *,
                        workers: int = 1, preset_path: Path | str | None = None,
                        bars_dir: Path | str | None = None,
                        progress: Callable[[dict[str, Any]], None] | None = None,
                        ) -> dict[str, Any]:
    """Replay the parity window with entry-fill latency for each delay in ``delays``.

    Returns the strict-JSON evidence dict (schema ``piplens.proof.late_fill/1``).
    ``workers > 1`` uses a spawn-based process pool; ``workers == 1`` runs
    in-process.  The input ``config``/``bars`` are never modified.
    """
    t0 = time.perf_counter()
    started = utc_now()
    delays_list = parse_delays(delays)
    if isinstance(workers, bool) or not isinstance(workers, (int, np.integer)) or int(workers) < 1:
        raise ValueError(f"workers must be an integer >= 1, got {workers!r}")
    workers = int(workers)
    if "start" not in config or "end" not in config:
        raise ValueError("config must contain start and end")
    start, end = int(config["start"]), int(config["end"])
    if end <= start:
        raise ValueError("config end must be after start")
    if "M1" not in bars:
        raise ValueError("bars must contain an M1 entry")

    base_window = _window_arrays(bars["M1"], start, end)
    window_fp = m1_fingerprint(base_window)
    deposit = float(config.get("deposit", 500.0))

    tb = time.perf_counter()
    base_engine = HydraEngine(config, bars)
    base_res = base_engine.run()
    base_row = _summarize(0, base_res, deposit)
    base_row["pending_orders_placed"] = sum(1 for ev in base_res["events"] if ev["event"] == "PLACE")
    base_row["rejected_at_placement"] = base_engine.place_fail
    base_row["elapsed_seconds"] = round(time.perf_counter() - tb, 3)

    def report(row: dict[str, Any], done: int) -> None:
        if progress is not None:
            update = dict(row)
            update.update({"done": done, "total": len(delays_list),
                           "wall_seconds": round(time.perf_counter() - t0, 3)})
            progress(update)

    rows_by_delay: dict[int, dict[str, Any]] = {}
    if workers == 1:
        for delay in delays_list:
            td = time.perf_counter()
            res = run_backtest(config, bars, fill_latency_bars=delay)
            row = _summarize(delay, res, deposit)
            row["elapsed_seconds"] = round(time.perf_counter() - td, 3)
            rows_by_delay[delay] = row
            report(row, len(rows_by_delay))
    else:
        worker_bars = _worker_bars(bars, start, end)
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=min(workers, len(delays_list)), mp_context=ctx,
                                 initializer=_init_worker,
                                 initargs=(config, worker_bars)) as pool:
            futures = {pool.submit(_delay_task, delay): delay for delay in delays_list}
            for future in as_completed(futures):
                delay = futures[future]
                try:
                    row = future.result()
                except Exception as exc:  # surface the failing delay, keep the cause
                    raise RuntimeError(f"late-fill delay {delay} failed: {exc}") from exc
                rows_by_delay[delay] = row
                report(row, len(rows_by_delay))

    rows = [rows_by_delay[d] for d in delays_list]
    criteria = evaluate_gate(base_row, rows)
    per_delay = {str(row["delay_bars"]): row for row in rows}

    bars_files: dict[str, dict[str, Any]] | None = None
    if bars_dir is not None:
        bars_files = {name: {"sha256": sha256_file(Path(bars_dir) / name)} for name in _BAR_FILES}

    engine_block = {
        "module": base_res.get("engine", "proof.hydra_engine"),
        "version": base_res.get("engine_version"),
        "source_commit": base_res.get("source_commit"),
        "oracle_expert_sha256": base_res.get("oracle_expert_sha256"),
        "sha256": sha256_file(Path(__file__).with_name("hydra_engine.py")),
        "config_sha256": hashlib.sha256(
            json.dumps(config, sort_keys=True, default=str).encode("utf-8")).hexdigest(),
    }

    latency_model = {
        "name": "entry-fill latency: pending orders become fill-eligible N M1 bars after placement",
        "delay_unit": "M1 bars (N * 60 seconds on the server clock)",
        "eligibility": (
            "eligible_at = placement tick time + N*60 s. Ticks are the engine's four per M1 bar "
            "(:00/:20/:40/:59); the first tick at or after eligible_at is the first eligible check. "
            "While now < eligible_at a pending order never fills; trigger touches are counted in "
            "triggered_while_ineligible."),
        "entry_fill_rule": (
            "At the first eligible check, if the trigger condition already holds (buy: ask >= "
            "pending price; sell: bid <= pending price) the fill is that tick's actual quote "
            "(ask for a buy, bid for a sell): a gap/through fill including the effective spread. "
            "If the trigger condition first holds on a later tick, the order fills at its pending "
            "trigger price (the parity engine's stop-order convention)."),
        "exits": (
            "NOT delayed. After the actual entry fill, SL/TP exits, trailing-stop updates, "
            "news/session market closes and EA cancellations/re-arms run under the unchanged "
            "parity engine rules on the same tick path."),
        "pending_lifecycle": (
            "Orders are accepted, pulled, cancelled, re-armed and expired by the unchanged EA "
            "logic; accepted pending orders are counted once per ticket. Canceled-before-eligible "
            "orders are missed fills and contribute no P&L."),
        "spread": (
            "same as the parity engine: bid = bar value - 0.01, ask = bar value + 0.50 (51-point "
            "effective spread); no extra slippage/commission is added. Symbol swap accrual is "
            "off by default in the library and enabled by the CLI from the captured XAUUSD spec "
            "(swap_spec in the evidence); commission was zero in both oracle windows."),
        "counters": {
            "pending_orders_placed": "accepted pending stop orders (including re-arms)",
            "filled_orders": "pending orders that became positions",
            "missed_before_eligible": "accepted pending orders cancelled/pulled while still ineligible",
            "canceled_after_eligible_unfilled": "eligible pending orders cancelled before any fill",
            "unfilled_at_end": "pending orders still resting at the end of the window",
            "rejected_at_placement": "placement attempts rejected by the engine's own price/session checks (base geometry); latency adds no new rejection",
            "triggered_while_ineligible": "orders whose trigger condition held on at least one tick before eligibility",
            "gap_through_fills": "fills at the first eligible check's actual ask/bid quote",
            "trigger_price_fills": "fills at the pending trigger price on a later tick",
            "accounting": "pending_orders_placed = filled_orders + missed_before_eligible + canceled_after_eligible_unfilled + unfilled_at_end; filled_orders = trades (closed) + open_positions",
        },
    }

    methods = [
        "Replay the same M1 OHLC tick path as the parity engine (four ticks per M1 bar at "
        ":00/:20/:40/:59; up bar open-low-high-close, down/doji bar open-high-low-close) through "
        "HydraEngine with fill_latency_bars=N; bid = bar value - 0.01, ask = bar value + 0.50.",
        "EA pending-order lifecycle is unchanged (placement, pulls, cancels, re-arms, session/news "
        "rules, pivot/candidate logic). EA state can differ from the base run once a latency-affected "
        "fill changes it.",
        "An accepted pending order becomes fill-eligible N*60 s after its placement tick. Before "
        "eligibility it never fills; a trigger touch is only counted.",
        "Gap/through fill at the first eligible check: fill at that tick's actual ask (buy) or bid "
        "(sell). Any trigger that first holds later fills at the pending trigger price, exactly as "
        "the parity engine fills resting stop orders.",
        "Exits are NOT delayed: SL/TP, trailing, news/session closes and EA market closes use the "
        "unchanged parity rules after the actual entry fill.",
        "P&L is the engine's normal per-position profit on actual fills (USD, contract 100, lot "
        "step 0.01, equity-based sizing at placement). No synthetic P&L shift or cost subtraction.",
        "Every accepted pending order is accounted for as filled, canceled-while-ineligible "
        "(missed), canceled-after-eligible-unfilled, or unfilled at end. Only fills that close "
        "contribute closed-trade P&L; open positions are reported separately.",
        "pass = zero-latency base equals the MT5 oracle reference (95 trades, net 69.37, PF 1.32, "
        "win rate 49.47%, final balance 569.37, 0 open) AND every requested delay has net_profit > 0.",
    ]
    limitations = [
        "Bar-level MT5 '1 minute OHLC' tick/spread model, not live-broker execution: no order queue, "
        "real ticks, requotes, partial fills, variable latency, broker-side slippage beyond the "
        "modelled gap fill, commission or swap.",
        "Only entry fills are delayed. Exits (SL/TP/trailing/news close) and order modifications / "
        "cancellations are NOT delayed. This is not a full broker or full order-to-exit latency simulation.",
        "Every pending order becomes eligible at exactly placement + N minutes (deterministic). "
        "Latency tails/distributions and the network time of cancels/modifications are not tested.",
        "Only a trigger already true at the first eligible check fills at the future actual quote; "
        "a trigger first true later fills at the pending trigger price (parity convention). Real "
        "delayed stop fills can be worse than either.",
        "Counts of missed/cancelled orders are not causal attribution: an order cancelled while "
        "ineligible might also have gone unfilled with zero latency. Once a fill differs, the EA "
        "state diverges from the base run and later orders are not the same orders as in the base run.",
        "rejected_at_placement counts placement attempts rejected by the engine's existing "
        "price/session checks in that run; this latency model adds no rejection at eligibility for "
        "accepted pending orders.",
        "One preset, one parity window (2025-05-01..2025-05-08), one engine slice (oracle build "
        "commit 13f9f68). In-sample replay, not out-of-sample or live evidence; no generalisation claim.",
    ]

    payload: dict[str, Any] = {
        "schema": SCHEMA,
        "started_utc": started,
        "generated_utc": utc_now(),
        "engine": engine_block,
        "preset": (None if preset_path is None else
                   {"path": str(preset_path), "sha256": sha256_file(preset_path)}),
        "bars": {
            "dir": None if bars_dir is None else str(bars_dir),
            "files": bars_files,
            "window_rows": int(len(base_window["time"])),
            "window_fingerprint_sha256": window_fp,
            "timeframes": ["M1", "M15", "H1", "H4", "D1"],
        },
        "window": {
            "from_date": _date(start), "to_date": _date(end),
            "from_utc": _iso(start), "to_utc": _iso(end),
            "start_epoch": start, "end_epoch": end, "end_exclusive": True,
        },
        "delays": delays_list,
        "swap_spec": config.get("swap"),
        "latency_model": latency_model,
        "max_drawdown_basis": (
            "closed-trade balance curve: initial deposit then each trade's balance_after in "
            "engine close order; excludes floating/intrabar drawdown"),
        "base": base_row,
        "base_reference": criteria["base_reference"],
        "results": rows,
        "per_delay": per_delay,
        "criteria": criteria,
        "pass": criteria["pass"],
        "methods": methods,
        "limitations": limitations,
        "workers": workers,
        "runtime_seconds": round(time.perf_counter() - t0, 3),
    }
    # Strict-JSON guard: raises before a caller can write NaN/Infinity.
    json.dumps(payload, allow_nan=False)
    return payload


# ---------------------------------------------------------------------------
# Evidence validator
# ---------------------------------------------------------------------------
def _check_finite(obj: Any, path: str = "evidence") -> None:
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"{path} is non-finite")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_finite(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _check_finite(v, f"{path}[{i}]")


def validate_evidence(payload: Any) -> bool:
    """Raise ValueError if the evidence is malformed, non-finite or gate-inconsistent."""
    if not isinstance(payload, dict):
        raise ValueError("evidence must be a dict")
    if payload.get("schema") != SCHEMA:
        raise ValueError(f"schema must be {SCHEMA!r}")
    for key in ("started_utc", "generated_utc", "engine", "preset", "bars", "window", "delays",
                "latency_model", "base", "base_reference", "results", "per_delay", "criteria",
                "pass", "methods", "limitations", "runtime_seconds"):
        if key not in payload:
            raise ValueError(f"evidence missing key {key!r}")
    eng = payload["engine"]
    if not isinstance(eng, dict) or not eng.get("sha256"):
        raise ValueError("engine.sha256 missing")
    delays = payload["delays"]
    if not isinstance(delays, list) or not delays or any(isinstance(d, bool) or not isinstance(d, int) or d <= 0 for d in delays):
        raise ValueError("delays must be a non-empty list of positive integers")
    if len(set(delays)) != len(delays):
        raise ValueError("delays must be unique")
    results = payload["results"]
    if not isinstance(results, list) or len(results) != len(delays):
        raise ValueError("results must have one row per delay")
    for delay, row in zip(delays, results):
        if not isinstance(row, dict) or row.get("delay_bars") != delay:
            raise ValueError(f"result row does not match delay {delay}")
        for key in _ROW_METRIC_KEYS + _ROW_LATENCY_KEYS:
            if key not in row:
                raise ValueError(f"result row {delay} missing {key!r}")
    for key in _ROW_METRIC_KEYS:
        if key not in payload["base"]:
            raise ValueError(f"base row missing {key!r}")
    per_delay = payload["per_delay"]
    if not isinstance(per_delay, dict) or list(per_delay) != [str(d) for d in delays]:
        raise ValueError("per_delay keys must match delays")
    if any(per_delay[str(d)] != row for d, row in zip(delays, results)):
        raise ValueError("per_delay rows differ from results")
    crit = payload["criteria"]
    base_ok = all(payload["base"].get(k) == v for k, v in BASE_REFERENCE.items())
    br = crit.get("base_reference", {})
    if bool(br.get("ok")) != bool(base_ok) or br.get("diffs") != [k for k, v in BASE_REFERENCE.items() if payload["base"].get(k) != v]:
        raise ValueError("criteria.base_reference is inconsistent with the base row")
    all_pos = all(isinstance(row.get("net_profit"), (int, float)) and not isinstance(row.get("net_profit"), bool) and row["net_profit"] > 0 for row in results)
    if bool(crit.get("delays_all_net_positive")) != bool(all_pos):
        raise ValueError("criteria.delays_all_net_positive is inconsistent with results")
    expected_pass = bool(base_ok and all_pos)
    if payload.get("pass") is not expected_pass or crit.get("pass") is not expected_pass:
        raise ValueError("pass flag is inconsistent with the gate")
    if crit.get("per_delay_net_positive") != {str(row["delay_bars"]): bool(row["net_profit"] > 0) for row in results}:
        raise ValueError("criteria.per_delay_net_positive is inconsistent with results")
    _check_finite(payload)
    try:
        json.dumps(payload, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"evidence is not strict JSON: {exc}") from None
    return True


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HYDRA HF entry-fill latency replay")
    ap.add_argument("--config", default=str(APP_ROOT / DEFAULT_PRESET),
                    help="HYDRA .set preset (default: the parity fixture)")
    ap.add_argument("--bars-dir", default=str(DEFAULT_BARS_DIR),
                    help="directory with xauusd_m1/m15/h1/h4/d1 .npy files")
    ap.add_argument("--from", dest="start", default=DEFAULT_WINDOW[0], help="YYYY-MM-DD (server time)")
    ap.add_argument("--to", dest="end", default=DEFAULT_WINDOW[1], help="YYYY-MM-DD (exclusive)")
    ap.add_argument("--delays", default="1,2,3", help="comma-separated entry-fill latency in M1 bars")
    ap.add_argument("--out", default=str(APP_ROOT / DEFAULT_OUT), help="evidence JSON path")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                    help="worker processes (1 = in-process)")
    ap.add_argument("--no-swap", action="store_true",
                    help="price-only replay without the captured XAUUSD swap spec")
    a = ap.parse_args(argv)

    try:
        delays = parse_delays(a.delays)
        start = _ts(a.start.replace("-", "."))
        end = _ts(a.end.replace("-", "."))
        cfg = build_config_from_set(a.config, start, end, 1)
        if not a.no_swap:
            cfg["swap"] = load_swap_spec()
        bars = load_bars(a.bars_dir)
        print(f"HYDRA late-fill: delays {delays} M1 bars, window {a.start}..{a.end} "
              f"(end exclusive), workers {a.workers}, "
              f"swap={'off' if a.no_swap else 'xauusd-points'}", flush=True)

        def progress(row: dict[str, Any]) -> None:
            pf = "n/a" if row["profit_factor"] is None else f"{row['profit_factor']:.2f}"
            print(f"delay {row['delay_bars']} bar(s): trades={row['trades']} net={row['net_profit']:.2f} "
                  f"PF={pf} win={row['win_rate_pct']:.2f}% maxDD={row['max_drawdown']:.2f} "
                  f"final={row['final_balance']:.2f} filled={row['filled_orders']} "
                  f"missed={row['missed_before_eligible']} rejected={row['rejected_at_placement']} "
                  f"elapsed={row['elapsed_seconds']:.2f}s", flush=True)

        payload = run_late_fill_suite(
            cfg, bars, delays=delays, workers=a.workers,
            preset_path=a.config, bars_dir=a.bars_dir, progress=progress)
        validate_evidence(payload)
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(out, payload)
    b = payload["base"]
    print(f"base (delay 0): trades={b['trades']} net={b['net_profit']:.2f} "
          f"PF={b['profit_factor']:.2f} win={b['win_rate_pct']:.2f}% "
          f"maxDD={b['max_drawdown']:.2f} final={b['final_balance']:.2f}", flush=True)
    print(f"result: {'PASS' if payload['pass'] else 'FAIL'} "
          f"(base_reference_ok={payload['criteria']['base_reference']['ok']}, "
          f"delays_all_net_positive={payload['criteria']['delays_all_net_positive']}) "
          f"runtime={payload['runtime_seconds']:.1f}s", flush=True)
    print(f"wrote {out}", flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
