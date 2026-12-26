#!/usr/bin/env python3
"""Deterministic forward-validation ledger for PipLens proof candidates.

``register`` freezes a candidate's baseline, thresholds and forward window into a
self-checking ``forward_plan.json``. ``evaluate`` scores a *separately supplied*
forward statement against that plan. A plan never contains forward results, and a
pending evaluation is never a pass.

The JSON path is pure standard library. MT5 HTML reports are parsed lazily with the
existing ``ingest_mt5`` parser/reconstruction (pandas, bs4, lxml), so the JSON path
does not need those imports.

Run from the fxblue-app directory:
    python -X utf8 -m proof.forward_validation register --run-json <run.json> \
        --out-dir <new dir> --forward-start YYYY-MM-DD
    python -X utf8 -m proof.forward_validation evaluate --plan forward_plan.json \
        --forward-file <forward RunPayload.json or MT5 .html> \
        --as-of YYYY-MM-DD --out result.json
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from proof.util import atomic_write_json, sha256_file  # noqa: E402

PLAN_SCHEMA = "piplens.forward_validation.plan/1"
RESULT_SCHEMA = "piplens.forward_validation.result/1"
PLAN_FILENAME = "forward_plan.json"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PROVENANCE_LIMITS = [
    "Forward validation on a real forward statement is evidence that the candidate survived one "
    "pre-registered period; it is not a guarantee of future profit or live-trading approval.",
    "The evaluator cannot verify that the registered EA or config actually ran unless reliable "
    "source provenance (EA and config hashes bound to this statement) is provided. Hashes recorded "
    "here are taken from the supplied plan/manifest and are not independently authenticated.",
    "The source SHA-256 identifies the submitted file at evaluation time. It does not prove the "
    "file came from a broker account, that the trades were live, or that the statement was not edited.",
    "Metrics use closed trades whose close_time falls inside the forward window. Open positions, "
    "floating P&L, broker execution quality and live differences are not included.",
    "A pending result is not a pass; provisional statistics must not be reported as "
    "forward-validation evidence.",
    "Profit factor is undefined when gross loss is zero and is treated as not meeting the threshold.",
    "The plan_id detects edits to the plan file; it is not an external timestamp or notarisation "
    "and cannot by itself prove that registration happened before the forward period.",
]


class ForwardValidationError(ValueError):
    """Invalid plan, source data or evaluation request."""


# ---------------------------------------------------------------------------
# Strict JSON and canonical plan hashing
# ---------------------------------------------------------------------------
def _reject_constant(token: str) -> None:
    raise ForwardValidationError(f"non-finite JSON constant {token!r} is not allowed")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ForwardValidationError(f"duplicate JSON key {key!r} is not allowed")
        out[key] = value
    return out


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ForwardValidationError(f"non-finite JSON number {token!r} is not allowed")
    return value


def load_json_strict(path: Path | str) -> Any:
    """Load JSON rejecting NaN/Infinity, overflow-to-inf and duplicate object keys."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ForwardValidationError(f"{p}: not UTF-8 JSON: {exc}") from exc
    try:
        return json.loads(
            text,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
            object_pairs_hook=_no_duplicate_keys,
        )
    except json.JSONDecodeError as exc:
        raise ForwardValidationError(f"{p}: not valid JSON: {exc}") from exc


def _canonical_bytes(content: dict[str, Any]) -> bytes:
    return json.dumps(
        content, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _canonical_plan_id(content: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_bytes(content)).hexdigest()


# ---------------------------------------------------------------------------
# Dates, numbers and small validation helpers
# ---------------------------------------------------------------------------
def _utc_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if not isinstance(now, datetime):
        raise ForwardValidationError("now must be a datetime")
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _required_date(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not _DATE_ONLY.match(value.strip()):
        raise ForwardValidationError(f"{field} must be YYYY-MM-DD")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ForwardValidationError(f"{field} is not a valid date: {value!r}") from exc


def _parse_timestamp(value: Any, field: str) -> datetime:
    """Parse a trade timestamp; aware values become UTC, naive values keep their wall clock."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day)
    elif isinstance(value, str):
        s = value.strip()
        if not s:
            raise ForwardValidationError(f"{field} is empty")
        # MT5 reports use dots: 2027.01.05 10:00:00.
        s = re.sub(r"^(\d{4})\.(\d{2})\.(\d{2})", r"\1-\2-\3", s)
        if s.endswith(("Z", "z")):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError as exc:
            raise ForwardValidationError(f"{field} is not a valid timestamp: {value!r}") from exc
    else:
        raise ForwardValidationError(f"{field} must be a timestamp string")
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _date_or_none(value: Any, field: str) -> date | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _parse_timestamp(value, field).date()


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _as_text(value: Any) -> str | None:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return None


def _validate_thresholds(min_days: Any, min_trades: Any, min_profit_factor: Any) -> dict[str, Any]:
    if isinstance(min_days, bool) or not isinstance(min_days, int) or min_days < 0:
        raise ForwardValidationError("min_days must be an integer >= 0")
    if isinstance(min_trades, bool) or not isinstance(min_trades, int) or min_trades < 0:
        raise ForwardValidationError("min_trades must be an integer >= 0")
    if not _is_finite_number(min_profit_factor) or float(min_profit_factor) < 0:
        raise ForwardValidationError("min_profit_factor must be a finite number >= 0")
    return {
        "min_days": int(min_days),
        "min_trades": int(min_trades),
        "min_profit_factor": float(min_profit_factor),
    }


# ---------------------------------------------------------------------------
# Data loading: PipLens RunPayload JSON or MT5 HTML through ingest_mt5
# ---------------------------------------------------------------------------
def _load_dataset(path: Path | str, *, html: bool | None = None) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"input file not found: {p}")
    if html is None:
        html = p.suffix.lower() in (".htm", ".html")
    if html:
        try:
            import ingest_mt5  # local import: the JSON path stays standard-library only
        except ImportError as exc:  # pragma: no cover - depends on optional environment
            raise ForwardValidationError(
                "MT5 HTML reports need ingest_mt5 dependencies (pandas, beautifulsoup4, lxml)"
            ) from exc
        try:
            parsed = ingest_mt5.parse_html_report(p)
            trades, _diag = ingest_mt5.reconstruct_trades(
                parsed["deals_df"], parsed["orders_df"]
            )
        except Exception as exc:
            raise ForwardValidationError(f"could not parse MT5 HTML report {p}: {exc}") from exc
        meta = parsed.get("meta") or {}
        return {
            "trades": trades,
            "metadata": meta,
            "declared_source_sha256": None,
            "source_format": "mt5-html",
            "payload_id": p.stem,
        }

    payload = load_json_strict(p)
    if not isinstance(payload, dict):
        raise ForwardValidationError("RunPayload JSON must be an object")
    trades = payload.get("trades")
    if not isinstance(trades, list):
        raise ForwardValidationError("RunPayload JSON must contain a 'trades' list")
    meta = payload.get("metadata")
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise ForwardValidationError("RunPayload 'metadata' must be an object")
    declared = payload.get("sha256")
    return {
        "trades": trades,
        "metadata": meta,
        "declared_source_sha256": declared if isinstance(declared, str) else None,
        "source_format": "run-json",
        "payload_id": payload.get("id") or payload.get("run_id"),
    }


def _normalise_trades(trades: Any) -> list[dict[str, Any]]:
    if not isinstance(trades, list):
        raise ForwardValidationError("'trades' must be a list")
    out: list[dict[str, Any]] = []
    for i, trade in enumerate(trades):
        if not isinstance(trade, dict):
            raise ForwardValidationError(f"trade[{i}] must be an object")
        net = trade.get("net_profit")
        if not _is_finite_number(net):
            raise ForwardValidationError(f"trade[{i}].net_profit must be a finite number")
        close_raw = trade.get("close_time")
        if close_raw is None or (isinstance(close_raw, str) and not close_raw.strip()):
            raise ForwardValidationError(f"trade[{i}].close_time is missing")
        close_dt = _parse_timestamp(close_raw, f"trade[{i}].close_time")
        open_raw = trade.get("open_time")
        open_dt = None
        if open_raw is not None and not (isinstance(open_raw, str) and not open_raw.strip()):
            open_dt = _parse_timestamp(open_raw, f"trade[{i}].open_time")
        out.append({
            "index": i,
            "net_profit": float(net),
            "close_dt": close_dt,
            "open_dt": open_dt,
        })
    return out


# ---------------------------------------------------------------------------
# Statistics (closed trades, simple balance-based drawdown)
# ---------------------------------------------------------------------------
def _compute_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(records, key=lambda r: (r["close_dt"], r["index"]))
    nets = [r["net_profit"] for r in ordered]
    n = len(nets)
    gross_profit = round(math.fsum(x for x in nets if x > 0), 2)
    gross_loss = round(math.fsum(x for x in nets if x < 0), 2)
    net_profit = round(gross_profit + gross_loss, 2)
    wins = sum(1 for x in nets if x > 0)
    losses = sum(1 for x in nets if x < 0)
    profit_factor = round(gross_profit / abs(gross_loss), 4) if gross_loss < 0 else None
    win_rate_pct = round(wins / n * 100.0, 2) if n else 0.0

    # Goodness-of-fit is deliberately simple: closed-trade P&L curve starting at 0.
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    max_dd_pct: float | None = None
    for x in nets:
        equity += x
        if equity > peak:
            peak = equity
        dd = peak - equity
        if dd > max_dd:
            max_dd = dd
        if peak > 0:
            pct = dd / peak * 100.0
            if max_dd_pct is None or pct > max_dd_pct:
                max_dd_pct = pct
    return {
        "trades": n,
        "net_profit": net_profit,
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "profit_factor": profit_factor,
        "wins": wins,
        "losses": losses,
        "zero_pnl_trades": n - wins - losses,
        "win_rate_pct": win_rate_pct,
        "max_drawdown": round(max_dd, 2),
        "max_drawdown_pct": None if max_dd_pct is None else round(max_dd_pct, 2),
    }


# ---------------------------------------------------------------------------
# Provenance (optional proof manifest)
# ---------------------------------------------------------------------------
def _manifest_hash(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _HEX64.match(value.strip().lower()):
        raise ForwardValidationError(f"proof manifest {field} must be a 64-character sha256 hex string")
    return value.strip().lower()


def _empty_provenance() -> dict[str, Any]:
    return {
        "manifest_sha256": None,
        "ea_sha256": None,
        "config_sha256": None,
        "ea_sha256_source": None,
        "config_sha256_source": None,
    }


def _manifest_provenance(path: Path | str) -> dict[str, Any]:
    p = Path(path)
    manifest = load_json_strict(p)
    if not isinstance(manifest, dict):
        raise ForwardValidationError("proof manifest must be a JSON object")
    prov = manifest.get("provenance") if isinstance(manifest.get("provenance"), dict) else {}
    base = manifest.get("base_set") if isinstance(manifest.get("base_set"), dict) else {}
    ea = ea_src = None
    for field, value in (
        ("ea_sha256", manifest.get("ea_sha256")),
        ("expert_sha256", manifest.get("expert_sha256")),
        ("provenance.ea_sha256", prov.get("ea_sha256")),
        ("provenance.expert_sha256", prov.get("expert_sha256")),
    ):
        if value is not None:
            ea, ea_src = _manifest_hash(value, field), field
            break
    cfg = cfg_src = None
    for field, value in (
        ("config_sha256", manifest.get("config_sha256")),
        ("provenance.config_sha256", prov.get("config_sha256")),
        ("base_set.sha256", base.get("sha256")),
    ):
        if value is not None:
            cfg, cfg_src = _manifest_hash(value, field), field
            break
    return {
        "manifest_sha256": sha256_file(p),
        "ea_sha256": ea,
        "config_sha256": cfg,
        "ea_sha256_source": ea_src,
        "config_sha256_source": cfg_src,
    }


# ---------------------------------------------------------------------------
# Plan registration
# ---------------------------------------------------------------------------
def register_plan(
    *,
    run_json: Path | str | None = None,
    report: Path | str | None = None,
    out_dir: Path | str,
    proof_manifest: Path | str | None = None,
    forward_start: str | date | None = None,
    min_days: int = 30,
    min_trades: int = 30,
    min_profit_factor: float = 1.20,
    label: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Freeze a candidate into a pending plan. Never reads or stores forward results."""
    if (run_json is None) == (report is None):
        raise ForwardValidationError("exactly one of run_json or report is required")
    if label is not None and not isinstance(label, str):
        raise ForwardValidationError("label must be a string")
    thresholds = _validate_thresholds(min_days, min_trades, min_profit_factor)
    now_utc = _utc_now(now)
    start = now_utc.date() if forward_start is None else _required_date(forward_start, "forward_start")
    out_dir = Path(out_dir)
    plan_path = out_dir / PLAN_FILENAME
    if plan_path.exists():
        raise ForwardValidationError(
            f"{plan_path} already exists; refusing to overwrite a registered plan "
            "(use a new --out-dir; changed thresholds need a new plan)"
        )

    source_path = Path(report if report is not None else run_json)
    if not source_path.is_file():
        raise FileNotFoundError(f"source file not found: {source_path}")
    source_sha = sha256_file(source_path)
    dataset = _load_dataset(source_path, html=report is not None)
    records = _normalise_trades(dataset["trades"])
    # "Do not look at future data": the frozen baseline is only pre-forward-start closes.
    baseline_records = [r for r in records if r["close_dt"].date() < start]
    if not baseline_records:
        raise ForwardValidationError(
            "no baseline trades close before forward_start; cannot freeze a candidate baseline"
        )
    base_stats = _compute_stats(baseline_records)
    meta = dataset["metadata"]

    if report is not None:
        run_id = source_path.stem
    else:
        raw_id = dataset.get("payload_id")
        run_id = _as_text(str(raw_id)) if raw_id is not None else None
        run_id = run_id or source_path.stem

    candidate = {
        "run_id": run_id,
        "strategy": _as_text(meta.get("strategy")),
        "symbol": _as_text(meta.get("symbol")),
        "timeframe": _as_text(meta.get("timeframe")),
        "source_format": dataset["source_format"],
        "source_sha256": source_sha,
        "declared_source_sha256": dataset["declared_source_sha256"],
        "baseline": {
            "trades": base_stats["trades"],
            "net_profit": base_stats["net_profit"],
            "profit_factor": base_stats["profit_factor"],
        },
    }
    provenance = (
        _manifest_provenance(proof_manifest) if proof_manifest is not None else _empty_provenance()
    )
    content: dict[str, Any] = {
        "schema": PLAN_SCHEMA,
        "status": "pending",
        "label": label,
        "registered_at": _iso_utc(now_utc),
        "window": {"forward_start": start.isoformat()},
        "thresholds": thresholds,
        "candidate": candidate,
        "provenance": provenance,
        "provenance_limits": list(PROVENANCE_LIMITS),
    }
    plan = {"plan_id": _canonical_plan_id(content)}
    plan.update(content)
    atomic_write_json(plan_path, plan)
    return plan


# ---------------------------------------------------------------------------
# Plan verification
# ---------------------------------------------------------------------------
def _verify_plan(plan: Any) -> None:
    if not isinstance(plan, dict):
        raise ForwardValidationError("plan must be a JSON object")
    if plan.get("schema") != PLAN_SCHEMA:
        raise ForwardValidationError(f"unsupported plan schema: {plan.get('schema')!r}")
    pid = plan.get("plan_id")
    if not isinstance(pid, str) or not _HEX64.match(pid):
        raise ForwardValidationError("plan integrity check failed: missing or invalid plan_id")
    content = {k: v for k, v in plan.items() if k != "plan_id"}
    if _canonical_plan_id(content) != pid:
        raise ForwardValidationError(
            "plan integrity check failed: plan_id does not match canonical plan content "
            "(the plan was changed after registration; register a new plan for new thresholds)"
        )
    if plan.get("status") != "pending":
        raise ForwardValidationError("plan integrity check failed: plan status must be 'pending'")
    thresholds = plan.get("thresholds")
    if not isinstance(thresholds, dict):
        raise ForwardValidationError("plan thresholds must be an object")
    _validate_thresholds(
        thresholds.get("min_days"),
        thresholds.get("min_trades"),
        thresholds.get("min_profit_factor"),
    )
    window = plan.get("window")
    if not isinstance(window, dict):
        raise ForwardValidationError("plan window must be an object")
    _required_date(window.get("forward_start"), "plan window.forward_start")
    registered_at = plan.get("registered_at")
    if not isinstance(registered_at, str):
        raise ForwardValidationError("plan registered_at must be an ISO UTC string")
    try:
        registered = datetime.fromisoformat(registered_at)
    except ValueError as exc:
        raise ForwardValidationError("plan registered_at must be an ISO UTC string") from exc
    if registered.tzinfo is None:
        raise ForwardValidationError("plan registered_at must include a UTC offset")
    if not isinstance(plan.get("candidate"), dict):
        raise ForwardValidationError("plan candidate must be an object")
    provenance = plan.get("provenance")
    if not isinstance(provenance, dict):
        raise ForwardValidationError("plan provenance must be an object")
    limits = plan.get("provenance_limits")
    if not isinstance(limits, list) or not all(isinstance(x, str) for x in limits):
        raise ForwardValidationError("plan provenance_limits must be a list of strings")


def load_plan(path: Path | str) -> dict[str, Any]:
    plan = load_json_strict(path)
    _verify_plan(plan)
    return plan


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
def _check_candidate_metadata(candidate: dict[str, Any], meta: dict[str, Any]) -> None:
    for key in ("strategy", "symbol", "timeframe"):
        planned = _as_text(candidate.get(key))
        actual = _as_text(meta.get(key))
        if planned is not None and actual is not None and planned.casefold() != actual.casefold():
            raise ForwardValidationError(
                f"forward file {key} {actual!r} does not match registered candidate {planned!r}"
            )


def evaluate_plan(
    plan_path: Path | str,
    forward_file: Path | str,
    *,
    as_of: str | date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Score a separately supplied forward statement against a verified plan."""
    plan = load_plan(plan_path)
    thresholds = plan["thresholds"]
    min_days = int(thresholds["min_days"])
    min_trades = int(thresholds["min_trades"])
    min_pf = float(thresholds["min_profit_factor"])
    start = _required_date(plan["window"]["forward_start"], "plan window.forward_start")
    now_utc = _utc_now(now)
    end = now_utc.date() if as_of is None else _required_date(as_of, "as_of")
    if end < start:
        raise ForwardValidationError(f"as_of {end.isoformat()} is before forward_start {start.isoformat()}")
    elapsed_days = (end - start).days

    forward_path = Path(forward_file)
    dataset = _load_dataset(forward_path)
    meta = dataset["metadata"]
    _check_candidate_metadata(plan["candidate"], meta)
    records = _normalise_trades(dataset["trades"])

    included: list[dict[str, Any]] = []
    leak_close = leak_open = post_window = 0
    for rec in records:
        close_date = rec["close_dt"].date()
        if close_date < start:
            leak_close += 1
        elif close_date > end:
            post_window += 1
        elif rec["open_dt"] is not None and rec["open_dt"].date() < start:
            leak_open += 1
        else:
            included.append(rec)

    stats = _compute_stats(included)
    declared_to = _date_or_none(meta.get("to_date"), "metadata.to_date")
    last_close = max((r["close_dt"].date() for r in records), default=None)
    known_through = [d for d in (declared_to, last_close) if d is not None]
    data_through = max(known_through) if known_through else None
    coverage_met = data_through is not None and data_through >= end

    net_met = stats["net_profit"] > 0
    pf = stats["profit_factor"]
    pf_met = pf is not None and pf >= min_pf
    criteria: dict[str, dict[str, Any]] = {
        "min_days": {"required": min_days, "actual": elapsed_days, "met": elapsed_days >= min_days},
        "min_trades": {"required": min_trades, "actual": stats["trades"], "met": stats["trades"] >= min_trades},
        "data_coverage": {
            "required_through": end.isoformat(),
            "declared_to_date": declared_to.isoformat() if declared_to else None,
            "last_trade_close_date": last_close.isoformat() if last_close else None,
            "data_through": data_through.isoformat() if data_through else None,
            "met": coverage_met,
        },
        "net_profit_positive": {"requirement": "> 0", "actual": stats["net_profit"], "met": net_met},
        "profit_factor_at_least": {"required": min_pf, "actual": pf, "met": pf_met},
    }

    pending_reasons: list[str] = []
    if not criteria["min_days"]["met"]:
        pending_reasons.append(f"elapsed days {elapsed_days} < min_days {min_days}")
    if not criteria["min_trades"]["met"]:
        pending_reasons.append(f"forward trades {stats['trades']} < min_trades {min_trades}")
    if not coverage_met:
        through_text = data_through.isoformat() if data_through else "unknown"
        pending_reasons.append(
            f"forward data covers through {through_text}, before evaluation end {end.isoformat()}"
        )

    failure_reasons: list[str] = []
    if pending_reasons:
        status = "pending"
    elif net_met and pf_met:
        status = "passed"
    else:
        status = "failed"
        if not net_met:
            failure_reasons.append(f"net profit {stats['net_profit']} is not > 0")
        if not pf_met:
            if pf is None:
                failure_reasons.append(
                    "profit factor is undefined because gross loss is zero (not treated as a pass)"
                )
            else:
                failure_reasons.append(
                    f"profit factor {pf} is below the required {min_pf}"
                )

    plan_prov = plan["provenance"]
    result: dict[str, Any] = {
        "schema": RESULT_SCHEMA,
        "status": status,
        "plan_id": plan["plan_id"],
        "label": plan.get("label"),
        "evaluated_at": _iso_utc(now_utc),
        "forward_start": start.isoformat(),
        "as_of": end.isoformat(),
        "elapsed_days": elapsed_days,
        "thresholds": {
            "min_days": min_days,
            "min_trades": min_trades,
            "min_profit_factor": min_pf,
        },
        "criteria": criteria,
        "stats": None if status == "pending" else stats,
        "provisional_stats": stats if status == "pending" else None,
        "pending_reasons": pending_reasons,
        "failure_reasons": failure_reasons,
        "accounting": {
            "input_trades": len(records),
            "included_trades": len(included),
            "pre_window_leakage": leak_close + leak_open,
            "pre_window_leakage_by_close_time": leak_close,
            "pre_window_leakage_by_open_time": leak_open,
            "post_window_excluded": post_window,
        },
        "candidate": copy.deepcopy(plan["candidate"]),
        "provenance": {
            "source_sha256": sha256_file(forward_path),
            "source_format": dataset["source_format"],
            "declared_source_sha256": dataset["declared_source_sha256"],
            "manifest_sha256": plan_prov.get("manifest_sha256"),
            "ea_sha256": plan_prov.get("ea_sha256"),
            "config_sha256": plan_prov.get("config_sha256"),
        },
        "provenance_limits": list(plan["provenance_limits"]),
    }
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m proof.forward_validation",
        description="Deterministic forward-validation ledger: register a pending plan, then evaluate "
                    "a separately supplied forward statement without ever passing early.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    reg = sub.add_parser("register", help="freeze candidate baseline, thresholds and window in a pending plan")
    source = reg.add_mutually_exclusive_group(required=True)
    source.add_argument("--run-json", help="PipLens RunPayload JSON")
    source.add_argument("--report", help="MT5 HTML Strategy Tester report (uses ingest_mt5)")
    reg.add_argument("--proof-manifest", default=None,
                     help="optional proof manifest with EA/config sha256 provenance")
    reg.add_argument("--out-dir", required=True,
                     help=f"directory for {PLAN_FILENAME} (refuses to overwrite an existing plan)")
    reg.add_argument("--forward-start", default=None, help="YYYY-MM-DD (default: today UTC)")
    reg.add_argument("--min-days", type=int, default=30, help="minimum elapsed calendar days (default 30)")
    reg.add_argument("--min-trades", type=int, default=30,
                     help="minimum closed forward trades (default 30)")
    reg.add_argument("--min-profit-factor", type=float, default=1.20,
                     help="minimum profit factor (default 1.20)")
    reg.add_argument("--label", default=None, help="optional human label")

    ev = sub.add_parser("evaluate", help="evaluate a forward statement against a verified plan")
    ev.add_argument("--plan", required=True, help="forward_plan.json written by register")
    ev.add_argument("--forward-file", required=True,
                    help="RunPayload JSON or MT5 HTML report containing forward trades")
    ev.add_argument("--out", default=None,
                    help="result JSON path (if omitted the result JSON is printed to stdout)")
    ev.add_argument("--as-of", default=None, help="YYYY-MM-DD evaluation end (default: today UTC)")
    return parser


def _print_result_summary(result: dict[str, Any], out: Path | None = None) -> None:
    stats = result["stats"] if result["status"] != "pending" else result["provisional_stats"]
    pf = stats["profit_factor"]
    print(f"forward validation status: {result['status']}")
    print(f"plan_id: {result['plan_id']}")
    print(f"forward_start: {result['forward_start']}  as_of: {result['as_of']}  "
          f"elapsed_days: {result['elapsed_days']}")
    label = "provisional_stats" if result["status"] == "pending" else "stats"
    print(f"{label}: trades={stats['trades']} net={stats['net_profit']:.2f} "
          f"PF={'n/a' if pf is None else f'{pf:.4f}'} win_rate={stats['win_rate_pct']:.2f}% "
          f"max_dd={stats['max_drawdown']:.2f}")
    print(f"accounting: included={result['accounting']['included_trades']} "
          f"pre_window_leakage={result['accounting']['pre_window_leakage']} "
          f"post_window_excluded={result['accounting']['post_window_excluded']}")
    for reason in result["pending_reasons"] + result["failure_reasons"]:
        print(f"reason: {reason}")
    if result["status"] == "pending":
        print("NOTE: pending is not a pass; provisional statistics are not validation evidence.")
    print("NOTE: forward validation is evidence of surviving a pre-registered period, "
          "not a guarantee or live-trading approval.")
    if out is not None:
        print(f"wrote {out}")


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "register":
            plan = register_plan(
                run_json=args.run_json,
                report=args.report,
                out_dir=args.out_dir,
                proof_manifest=args.proof_manifest,
                forward_start=args.forward_start,
                min_days=args.min_days,
                min_trades=args.min_trades,
                min_profit_factor=args.min_profit_factor,
                label=args.label,
            )
            cand = plan["candidate"]
            base = cand["baseline"]
            base_pf = "n/a" if base["profit_factor"] is None else f"{base['profit_factor']:.4f}"
            print("forward validation plan registered")
            print(f"status: {plan['status']}")
            print(f"plan_id: {plan['plan_id']}")
            print(f"registered_at: {plan['registered_at']}")
            print(f"forward_start: {plan['window']['forward_start']}")
            thresholds = plan["thresholds"]
            print(f"thresholds: min_days={thresholds['min_days']} "
                  f"min_trades={thresholds['min_trades']} "
                  f"min_profit_factor={thresholds['min_profit_factor']:.2f}")
            print(f"candidate: run_id={cand['run_id']} strategy={cand['strategy']} "
                  f"symbol={cand['symbol']} timeframe={cand['timeframe']}")
            print(f"baseline: trades={base['trades']} net={base['net_profit']:.2f} PF={base_pf} "
                  f"(closes before forward_start only)")
            print(f"source_sha256: {cand['source_sha256']}")
            print(f"provenance: ea_sha256={plan['provenance']['ea_sha256']} "
                  f"config_sha256={plan['provenance']['config_sha256']}")
            print(f"wrote {Path(args.out_dir) / PLAN_FILENAME}")
            return 0

        result = evaluate_plan(args.plan, args.forward_file, as_of=args.as_of)
        out_path = Path(args.out) if args.out else None
        if out_path is not None:
            atomic_write_json(out_path, result)
            _print_result_summary(result, out=out_path)
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
