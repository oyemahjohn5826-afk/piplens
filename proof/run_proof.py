"""Run a real MT5 Strategy Tester proof suite for the rebuilt HYDRA EA.

Every reported outcome comes from a report produced by terminal64.exe in the
portable terminal passed with --terminal. Nothing here simulates, edits or
invents a trading result. Failed and timed-out runs are recorded as failed and
are excluded from profitability statistics.

Typical use (from the fxblue-app directory):
    python -m proof.run_proof --preset <hydra.set> --terminal <portable dir> \
        --expert "HYDRA Rebuild\\HydraBreakoutScalperRebuild.ex5" \
        --symbol XAUUSD --period M30 --from 2025-01-01 --to 2025-01-31 \
        --deposit 500 --leverage 500 --seed 20261226 --out-dir proof/results/smoke \
        --count 49 --limit 2
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .generator import DEFAULT_COUNT, DEFAULT_SEED, GenerationError, write_generated
from .setfile import SetFileError, read_set
from .util import atomic_write_bytes, atomic_write_json, atomic_write_text, sha256_bytes, sha256_file, utc_now

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = "piplens.proof.manifest/1"
HOLDOUT_RUN_ID = "holdout_base"
METRICS_KEYS = (
    "net_profit", "profit_factor", "trades",
    "max_balance_drawdown_abs", "max_balance_drawdown_pct",
    "max_equity_drawdown_abs", "max_equity_drawdown_pct",
    "win_rate", "final_balance", "total_return_pct",
)


class ProofError(RuntimeError):
    """Invalid proof setup or incompatible resume state."""


def _iso_date(value: str, label: str) -> str:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ProofError(f"{label}: expected YYYY-MM-DD, got {value!r}") from exc
    return parsed.isoformat()


def _validate_proof_args(args: argparse.Namespace) -> None:
    args.start = _iso_date(args.start, "--from")
    args.end = _iso_date(args.end, "--to")
    if args.start >= args.end:
        raise ProofError("--from must be earlier than --to (the to-date is exclusive in the tester config)")
    if args.count < 1:
        raise ProofError("--count must be at least 1")
    if args.limit is not None and args.limit < 0:
        raise ProofError("--limit must be >= 0")
    if args.timeout_sec <= 0:
        raise ProofError("--timeout-sec must be > 0")
    if args.deposit <= 0 or args.leverage <= 0:
        raise ProofError("--deposit and --leverage must be positive")
    if bool(args.oos_from) != bool(args.oos_to):
        raise ProofError("--oos-from and --oos-to must be given together")
    if args.attest_holdout_untouched and not args.oos_from:
        raise ProofError("--attest-holdout-untouched requires --oos-from and --oos-to")
    if args.oos_from:
        args.oos_from = _iso_date(args.oos_from, "--oos-from")
        args.oos_to = _iso_date(args.oos_to, "--oos-to")
        if args.oos_from >= args.oos_to:
            raise ProofError("--oos-from must be earlier than --oos-to")
        # Tester dates are treated as half-open [from, to).
        if not (args.oos_to <= args.start or args.oos_from >= args.end):
            raise ProofError("OOS window overlaps the in-sample window; choose disjoint periods")


def _normalize_expert(expert: str) -> str:
    value = str(expert).strip().replace("/", "\\")
    while value.startswith(".\\"):
        value = value[2:]
    parts = [p for p in value.split("\\") if p]
    if not parts or ".." in parts or any(p == "." for p in parts):
        raise ProofError(f"invalid expert relative path: {expert!r}")
    if ":" in value or value.startswith("\\"):
        raise ProofError(f"--expert must be relative to MQL5\\Experts: {expert!r}")
    if not parts[-1].lower().endswith(".ex5"):
        raise ProofError(f"--expert must be an .ex5 file: {expert!r}")
    return "\\".join(parts)


def _preflight(args: argparse.Namespace) -> tuple[Path, Path, Path, str]:
    terminal = Path(args.terminal).expanduser().resolve()
    if not terminal.is_dir():
        raise ProofError(f"terminal directory not found: {terminal}")
    terminal_exe = terminal / "terminal64.exe"
    if not terminal_exe.is_file():
        raise ProofError(f"terminal64.exe not found in {terminal}")
    expert = _normalize_expert(args.expert)
    expert_path = terminal / "MQL5" / "Experts" / Path(*expert.split("\\"))
    if not expert_path.is_file():
        raise ProofError(f"expert not found under MQL5\\Experts: {expert_path}")
    if not Path(args.preset).is_file():
        raise ProofError(f"preset not found: {args.preset}")
    return terminal, terminal_exe, expert_path, expert


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a real MT5 proof suite for HYDRA")
    parser.add_argument("--preset", "--base-set", dest="preset", required=True, help="HYDRA HF MT5 .set (or UTF-8 .txt)")
    parser.add_argument("--terminal", required=True, help="portable MT5 terminal directory (use an isolated copy)")
    parser.add_argument("--expert", required=True, help=r"expert path relative to MQL5\Experts, e.g. HYDRA Rebuild\HydraBreakoutScalperRebuild.ex5")
    parser.add_argument("--symbol", default="XAUUSD")
    parser.add_argument("--period", default="M30")
    parser.add_argument("--from", dest="start", required=True, help="IS FromDate, YYYY-MM-DD")
    parser.add_argument("--to", dest="end", required=True, help="IS ToDate, YYYY-MM-DD (exclusive tester boundary)")
    parser.add_argument("--deposit", type=float, default=500.0)
    parser.add_argument("--leverage", type=int, default=500)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT, help="total IS configs incl. base (default 49)")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--limit", type=int, default=None, help="max new IS runs in this invocation (holdout is extra)")
    parser.add_argument("--resume", action="store_true", help="reuse a compatible manifest, skip valid completed runs, retry failed/pending")
    parser.add_argument("--timeout-sec", type=int, default=600)
    parser.add_argument("--model", type=int, default=1, help="MT5 tester model; default 1 = 1 minute OHLC")
    parser.add_argument("--execution-mode", type=int, default=239)
    parser.add_argument("--oos-from", default=None, help="optional OOS FromDate, YYYY-MM-DD")
    parser.add_argument("--oos-to", default=None, help="optional OOS ToDate, YYYY-MM-DD")
    parser.add_argument("--attest-holdout-untouched", action="store_true",
                        help="explicit user attestation that the OOS history was never used before this proof")
    parser.add_argument("--dry-run", action="store_true", help="generate configs and manifest only; launch no terminal")
    return parser


def _mt5_date(value: str) -> str:
    return value.replace("-", ".")


def build_tester_ini(*, inputs: Mapping[str, str], expert: str, symbol: str, period: str,
                     start: str, end: str, deposit: float, leverage: int, model: int,
                     execution_mode: int, report: str) -> str:
    """Build the UTF-16-ready tester INI body. ``report`` is relative, without extension."""
    if any(ch in report for ch in ("\r", "\n")):
        raise ProofError("report path must be one line")
    lines = [
        "[Tester]",
        f"Expert={expert}",
        f"Symbol={symbol}",
        f"Period={period}",
        "Optimization=0",
        f"Model={model}",
        f"FromDate={_mt5_date(start)}",
        f"ToDate={_mt5_date(end)}",
        "ForwardMode=0",
        f"Deposit={deposit:g}",
        "Currency=USD",
        "ProfitInPips=0",
        f"Leverage={leverage}",
        f"ExecutionMode={execution_mode}",
        "OptimizationCriterion=0",
        "Visual=0",
        f"Report={report}",
        "ReplaceReport=1",
        "ShutdownTerminal=1",
        "[TesterInputs]",
    ]
    for key, value in inputs.items():
        if str(value) != "":
            lines.append(f"{key}={value}")
    return "\r\n".join(lines) + "\r\n"


# ---------------------------------------------------------------------------
# Report metrics (reuse the PipLens ingest parser; never invent a value)
# ---------------------------------------------------------------------------
def _empty_metrics() -> dict[str, Any]:
    metrics: dict[str, Any] = {key: None for key in METRICS_KEYS}
    metrics.update({
        "trades_reconstructed": None, "parse_error": None,
        "summary_source": None,
    })
    return metrics


def _finite_or_none(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _first_number(value: Any) -> float | None:
    number = _finite_or_none(value)
    if number is not None:
        return number
    if value is None:
        return None
    text = (str(value).replace("\u00a0", " ").replace("−", "-").replace("–", "-")
            .replace(",", "").replace(" ", ""))
    match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
    return float(match.group()) if match else None


def _money_pair(value: Any) -> tuple[float | None, float | None]:
    number = _finite_or_none(value)
    if number is not None:
        return number, None
    if value is None:
        return None, None
    text = (str(value).replace("\u00a0", " ").replace("−", "-").replace("–", "-")
            .replace(",", "").replace(" ", ""))
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", text)
    return (float(nums[0]) if nums else None, float(nums[1]) if len(nums) > 1 else None)


def extract_metrics(report_path: Path | str) -> dict[str, Any]:
    """Parse net/PF/trades/DD from a real MT5 HTML report.

    Values missing from the report stay None. If the report has no Orders/Deals
    tables the parse error is recorded and the run is still a real report; it
    simply contributes no profitability value.
    """
    metrics = _empty_metrics()
    try:
        import ingest_mt5  # lazy: the generator/tests do not need pandas

        parsed = ingest_mt5.parse_html_report(Path(report_path))
        meta = parsed["meta"]
        summary = meta.get("report_summary") or {}
        metrics["summary_source"] = "ingest_mt5.parse_html_report"
        metrics["net_profit"] = _first_number(summary.get("total_net_profit"))
        metrics["profit_factor"] = _first_number(summary.get("profit_factor"))
        trades_value = _first_number(summary.get("total_trades"))
        metrics["trades"] = int(trades_value) if trades_value is not None else None
        bal_abs, bal_pct = _money_pair(summary.get("balance_dd_maximal"))
        eq_abs, eq_pct = _money_pair(summary.get("equity_dd_maximal"))
        metrics["max_balance_drawdown_abs"] = bal_abs
        metrics["max_balance_drawdown_pct"] = bal_pct
        metrics["max_equity_drawdown_abs"] = eq_abs
        metrics["max_equity_drawdown_pct"] = eq_pct
        _, win_pct = _money_pair(summary.get("profit_trades"))
        metrics["win_rate"] = win_pct

        orders = parsed["orders_df"]
        deals = parsed["deals_df"]
        trades, diag = ingest_mt5.reconstruct_trades(deals, orders)
        metrics["trades_reconstructed"] = len(trades)
        if trades:
            analytics = ingest_mt5.build_analytics(
                meta, ingest_mt5._orders_json(orders), ingest_mt5._deals_json(deals), trades, diag
            )
            am = analytics.get("metrics") or {}
            for key in ("win_rate", "final_balance", "total_return_pct"):
                if metrics.get(key) is None:
                    metrics[key] = _finite_or_none(am.get(key))
            if metrics["net_profit"] is None:
                metrics["net_profit"] = _finite_or_none(am.get("net_profit"))
            if metrics["profit_factor"] is None:
                metrics["profit_factor"] = _finite_or_none(am.get("profit_factor"))
            if metrics["trades"] is None:
                metrics["trades"] = am.get("total_trades")
            for key in ("max_balance_drawdown_abs", "max_balance_drawdown_pct",
                        "max_equity_drawdown_abs", "max_equity_drawdown_pct"):
                if metrics.get(key) is None:
                    metrics[key] = _finite_or_none(am.get(key))
            metrics["summary_source"] = "ingest_mt5.parse_html_report+reconstruct_trades+build_analytics"
    except Exception as exc:  # keep the report-based run, but expose no invented metrics
        metrics["parse_error"] = f"{type(exc).__name__}: {exc}"
    # Strict-JSON cleanup: selected metrics end up as plain float/int/None.
    for key in ("net_profit", "profit_factor", "max_balance_drawdown_abs", "max_balance_drawdown_pct",
                "max_equity_drawdown_abs", "max_equity_drawdown_pct", "win_rate", "final_balance",
                "total_return_pct"):
        metrics[key] = _finite_or_none(metrics.get(key))
    if metrics.get("trades") is not None:
        metrics["trades"] = int(metrics["trades"])
    if metrics.get("trades_reconstructed") is not None:
        metrics["trades_reconstructed"] = int(metrics["trades_reconstructed"])
    return metrics


# ---------------------------------------------------------------------------
# Manifest state, summaries, holdout
# ---------------------------------------------------------------------------
def _provenance(args: argparse.Namespace, terminal: Path, terminal_exe: Path,
                expert_path: Path, expert: str) -> dict[str, Any]:
    return {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "runner": "proof.run_proof/1",
        "terminal": str(terminal),
        "terminal_exe": str(terminal_exe),
        "terminal_exe_sha256": sha256_file(terminal_exe),
        "expert": expert,
        "expert_path": str(expert_path),
        "expert_sha256": sha256_file(expert_path),
        "symbol": args.symbol.upper(),
        "period": args.period,
        "from_date": args.start,
        "to_date": args.end,
        "deposit": args.deposit,
        "leverage": args.leverage,
        "model": args.model,
        "execution_mode": args.execution_mode,
        "oos_from_date": args.oos_from,
        "oos_to_date": args.oos_to,
        "timeout_sec": args.timeout_sec,
        "data_origin": "historical MetaTrader Strategy Tester data; not live or forward data",
        "attest_holdout_untouched": bool(getattr(args, "attest_holdout_untouched", False)),
    }


_RESUME_PROV_KEYS = (
    "terminal", "terminal_exe_sha256", "expert", "expert_sha256", "symbol", "period",
    "from_date", "to_date", "deposit", "leverage", "model", "execution_mode",
    "oos_from_date", "oos_to_date",
)


def _check_resume_compatible(manifest: Mapping[str, Any], args: argparse.Namespace,
                             provenance: Mapping[str, Any], preset_sha: str) -> None:
    if manifest.get("schema") != SCHEMA:
        raise ProofError(f"unsupported manifest schema: {manifest.get('schema')!r}")
    if manifest.get("seed") != args.seed or manifest.get("count") != args.count:
        raise ProofError("resume mismatch: seed/count differ from the existing manifest")
    if (manifest.get("base_set") or {}).get("sha256") != preset_sha:
        raise ProofError("resume mismatch: preset content differs from the existing manifest")
    old = manifest.get("provenance") or {}
    for key in _RESUME_PROV_KEYS:
        a, b = old.get(key), provenance.get(key)
        if key == "terminal":
            a, b = os.path.normcase(str(a)), os.path.normcase(str(b))
        if a != b:
            raise ProofError(f"resume mismatch: provenance {key} differs ({a!r} != {b!r})")


def _config_entries(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    return list(manifest["configs"])


def _new_is_run(config: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": config["id"], "phase": "is", "config_id": config["id"],
        "role": config["role"], "config_file": config["file"],
        "config_sha256": config["sha256"], "status": "pending",
        "attempt_count": 0, "attempts": [],
    }


def _ensure_is_runs(manifest: dict[str, Any]) -> None:
    runs = manifest.setdefault("runs", {})
    for config in manifest["configs"]:
        run = runs.get(config["id"])
        if run is None:
            runs[config["id"]] = _new_is_run(config)
        elif run.get("config_sha256") != config["sha256"]:
            raise ProofError(f"manifest run/config hash mismatch for {config['id']}")


def _ensure_holdout_run(manifest: dict[str, Any]) -> dict[str, Any]:
    runs = manifest["runs"]
    if HOLDOUT_RUN_ID in runs:
        return runs[HOLDOUT_RUN_ID]
    base_config = next(c for c in manifest["configs"] if c["id"] == "base")
    run = _new_is_run(base_config)
    run.update({"id": HOLDOUT_RUN_ID, "phase": "oos", "config_id": "base", "role": "base"})
    runs[HOLDOUT_RUN_ID] = run
    return run


def _initial_holdout(args: argparse.Namespace) -> dict[str, Any]:
    requested = bool(args.oos_from)
    attested = bool(args.attest_holdout_untouched and requested)
    label = "attested_untouched" if attested else "historical_not_certified"
    return {
        "requested": requested,
        "status": "not_certified",
        "attestation": label,
        "certification": label,
        "attested_by_user": attested,
        "is": {"from_date": args.start, "to_date": args.end},
        "oos": ({"from_date": args.oos_from, "to_date": args.oos_to} if requested else None),
        "candidate_config_id": "base",
        "run_id": HOLDOUT_RUN_ID,
        "reason": "no OOS window configured; historical data was not certified untouched" if not requested
                  else "holdout not opened yet: IS suite incomplete",
        "report_path": None, "report_sha256": None, "metrics": None,
    }


def _apply_holdout_attestation(manifest: dict[str, Any], args: argparse.Namespace) -> None:
    holdout = manifest["holdout"]
    if holdout.get("requested") and args.attest_holdout_untouched:
        holdout["attestation"] = "attested_untouched"
        holdout["certification"] = "attested_untouched"
        holdout["attested_by_user"] = True
    if not holdout.get("requested"):
        holdout["attestation"] = "historical_not_certified"
        holdout["certification"] = "historical_not_certified"
        holdout["attested_by_user"] = False


def _is_run_ok(run: Mapping[str, Any] | None) -> bool:
    return bool(run and run.get("status") == "valid")


def _run_resumable(run: Mapping[str, Any], out_dir: Path) -> bool:
    """A completed run is reusable only if its report still has the recorded hash."""
    if run.get("status") != "valid":
        return False
    rel = run.get("report_path")
    digest = run.get("report_sha256")
    if not rel or not digest:
        return False
    path = out_dir / rel
    try:
        return path.is_file() and sha256_file(path) == digest
    except OSError:
        return False


def _refresh_holdout(manifest: dict[str, Any], *, executed_oos_now: bool,
                     loaded_valid_oos: bool, dry_run: bool) -> None:
    holdout = manifest["holdout"]
    if not holdout.get("requested"):
        holdout["status"] = "not_certified"
        holdout["reason"] = "no OOS window configured; historical data was not certified untouched"
        return
    is_runs = [manifest["runs"][c["id"]] for c in manifest["configs"]]
    n_valid = sum(1 for r in is_runs if r.get("status") == "valid")
    n_failed = sum(1 for r in is_runs if r.get("status") == "failed")
    n_pending = len(is_runs) - n_valid - n_failed
    run = manifest["runs"].get(HOLDOUT_RUN_ID)
    if run is not None and run.get("status") == "valid":
        reused = bool(loaded_valid_oos and not executed_oos_now)
        holdout["status"] = "reused" if reused else "executed_once"
        holdout["reason"] = ("base candidate OOS report was reused from this manifest (hash verified)"
                             if reused else "base candidate executed once on the OOS window")
        holdout["report_path"] = run.get("report_path")
        holdout["report_sha256"] = run.get("report_sha256")
        holdout["metrics"] = run.get("metrics")
        holdout["attempt_count"] = run.get("attempt_count")
        return
    if run is not None and run.get("status") == "failed":
        holdout["status"] = "failed"
        holdout["reason"] = f"OOS base run failed: {run.get('error') or 'unknown error'}"
        holdout["report_path"] = run.get("report_path")
        holdout["report_sha256"] = run.get("report_sha256")
        holdout["metrics"] = run.get("metrics")
        return
    holdout["status"] = "not_certified"
    if n_valid == len(is_runs) and n_failed == 0 and n_pending == 0:
        holdout["reason"] = ("IS complete; holdout not opened in this dry-run invocation" if dry_run
                             else "IS complete; holdout_base is pending execution")
    else:
        holdout["reason"] = (f"holdout not opened: IS suite incomplete "
                             f"({n_valid}/{len(is_runs)} valid, {n_failed} failed, {n_pending} pending)")
    holdout["report_path"] = None
    holdout["report_sha256"] = None
    holdout["metrics"] = None


def _gate(manifest: Mapping[str, Any], valid: int, failed: int, pending: int) -> tuple[str, str]:
    count = int(manifest["count"])
    holdout = manifest["holdout"]
    h_req = bool(holdout.get("requested"))
    h_status = holdout.get("status")
    if valid == count and failed == 0 and pending == 0:
        if h_req:
            if h_status in ("executed_once", "reused"):
                return ("pass", f"all {count} IS runs valid; 0 failed; OOS base holdout {h_status} "
                                f"(attestation={holdout.get('attestation')})")
            if h_status == "failed":
                return ("fail", f"all {count} IS runs valid, but the OOS base holdout failed")
            return ("incomplete", f"all {count} IS runs valid; OOS base holdout is {h_status}")
        return ("pass", f"all {count} IS runs valid; 0 failed; no OOS window requested "
                        f"(holdout not_certified, historical_not_certified)")
    if pending == 0:
        if failed:
            return ("fail", f"{valid}/{count} IS runs valid; {failed} failed; holdout={h_status}")
        if h_req and h_status == "failed":
            return ("fail", f"{valid}/{count} IS runs valid; {failed} failed; OOS base holdout failed")
    return ("incomplete",
            f"{valid}/{count} IS runs valid; {failed} failed; {pending} not completed; "
            f"holdout={h_status}; gate needs all planned IS runs valid and no failures")


def build_summary(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Current summary over the IS suite; failed and pending runs never enter profitability."""
    configs = manifest["configs"]
    runs = manifest["runs"]
    is_runs = [runs.get(c["id"]) or {"id": c["id"], "status": "pending"} for c in configs]
    count = len(configs)
    valid = sum(1 for r in is_runs if r.get("status") == "valid")
    failed = sum(1 for r in is_runs if r.get("status") == "failed")
    pending = count - valid - failed
    profitable = 0
    for run in is_runs:
        if run.get("status") != "valid":
            continue
        net = (run.get("metrics") or {}).get("net_profit")
        if isinstance(net, (int, float)) and math.isfinite(net) and net > 0:
            profitable += 1
    outliers = [
        {"id": r.get("id"), "error": r.get("error"), "timed_out": bool(r.get("timed_out"))}
        for r in is_runs if r.get("status") == "failed"
    ]
    gate_status, gate_reason = _gate(manifest, valid, failed, pending)
    holdout = manifest.get("holdout") or {}
    return {
        "planned_is": count,
        "attempted": valid + failed,
        "passed": valid,
        "valid": valid,
        "failed": failed,
        "pending": pending,
        "profitable": profitable,
        "profitable_pct": (round(profitable / valid * 100.0, 2) if valid else None),
        "outlier_failures": outliers,
        "gate_status": gate_status,
        "gate_reason": gate_reason,
        "gate_scope": "execution integrity only: all planned IS runs valid and zero failed runs; "
                      "profitability is reported separately, not used as a gate threshold",
        "summary_basis": "latest attempt per IS run; failed, pending and OOS runs excluded from profitability",
        "holdout_status": holdout.get("status"),
        "holdout_attestation": holdout.get("attestation"),
        "metrics_missing": sum(
            1 for r in is_runs if r.get("status") == "valid"
            and ((r.get("metrics") or {}).get("net_profit") is None)
        ),
    }


def _result_events(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for run in manifest["runs"].values():
        for attempt in run.get("attempts", []):
            event = {"run_id": run["id"], "phase": run.get("phase"), "config_id": run.get("config_id")}
            event.update(attempt)
            events.append(event)
    return events


def save_state(out_dir: Path, manifest: dict[str, Any]) -> None:
    """Persist manifest and results together after every run (atomic replace each file)."""
    manifest["updated_utc"] = utc_now()
    manifest["summary"] = build_summary(manifest)
    atomic_write_json(out_dir / "manifest.json", manifest)
    events = _result_events(manifest)
    text = "".join(json.dumps(e, ensure_ascii=False, allow_nan=False) + "\n" for e in events)
    atomic_write_bytes(out_dir / "results.jsonl", text.encode("utf-8"))


def _verify_config_files(out_dir: Path, manifest: Mapping[str, Any]) -> None:
    for cfg in manifest["configs"]:
        path = out_dir / cfg["file"]
        if not path.is_file():
            raise ProofError(f"generated config missing: {path}")
        if sha256_file(path) != cfg["sha256"]:
            raise ProofError(f"generated config hash mismatch: {path}")


# ---------------------------------------------------------------------------
# Real MT5 execution
# ---------------------------------------------------------------------------
def _report_files(stem: Path) -> list[Path]:
    return [Path(str(stem) + suffix) for suffix in (".htm", ".html")]


def _remove_own_reports(terminal_stem: Path, out_stem: Path) -> None:
    for path in _report_files(terminal_stem) + _report_files(out_stem):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _kill_started_tree(proc: subprocess.Popen[Any]) -> None:
    """Stop only the terminal process tree this runner launched."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        proc.kill()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()


def execute_mt5_run(spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict[str, Any]:
    """Launch one tester run, collect its report/metrics, and return an attempt record."""
    out_dir = Path(ctx["out_dir"])
    terminal = Path(ctx["terminal"])
    terminal_exe = Path(ctx["terminal_exe"])
    run_id = spec["id"]
    attempt_no = int(spec["attempt"])
    cfg_path = Path(spec["config_path"])
    started_utc = utc_now()
    t0 = time.perf_counter()
    logs_dir = out_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_rel = Path("logs") / f"{run_id}.attempt{attempt_no}.log"
    log_path = out_dir / log_rel
    result: dict[str, Any] = {
        "status": "failed", "from_date": spec["from_date"], "to_date": spec["to_date"],
        "started_utc": started_utc, "finished_utc": None, "elapsed_sec": None,
        "exit_code": None, "timed_out": False, "terminated_tree": False,
        "ini_path": None, "ini_sha256": None, "log_path": log_rel.as_posix(),
        "command": None, "report_path": None, "report_sha256": None, "report_size": None,
        "metrics": None, "error": None,
    }
    try:
        parsed = read_set(cfg_path)
        ident = sha256_bytes(str(out_dir.resolve()).encode("utf-8"))[:10]
        terminal_rel = Path("proof_reports") / ident / run_id
        terminal_stem = terminal / terminal_rel
        terminal_stem.parent.mkdir(parents=True, exist_ok=True)
        ini_rel = Path("inis") / f"{run_id}.ini"
        ini_path = out_dir / ini_rel
        ini_text = build_tester_ini(
            inputs=parsed.inputs, expert=ctx["expert"], symbol=ctx["symbol"], period=ctx["period"],
            start=spec["from_date"], end=spec["to_date"], deposit=ctx["deposit"],
            leverage=int(ctx["leverage"]), model=int(ctx["model"]),
            execution_mode=int(ctx["execution_mode"]),
            report=str(terminal_rel).replace("/", "\\"),
        )
        atomic_write_text(ini_path, ini_text, encoding="utf-16")
        result["ini_path"] = ini_rel.as_posix()
        result["ini_sha256"] = sha256_file(ini_path)
        reports_dir = out_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        out_stem = reports_dir / run_id
        _remove_own_reports(terminal_stem, out_stem)
        command = [str(terminal_exe), "/portable", "/config:" + str(ini_path)]
        result["command"] = command
        with open(log_path, "wb") as log_handle:
            proc = subprocess.Popen(
                command, cwd=str(terminal), stdin=subprocess.DEVNULL,
                stdout=log_handle, stderr=subprocess.STDOUT, close_fds=True,
            )
        exit_code: int | None = None
        try:
            exit_code = proc.wait(timeout=int(ctx["timeout_sec"]))
        except subprocess.TimeoutExpired:
            result["timed_out"] = True
            _kill_started_tree(proc)
            result["terminated_tree"] = True
            exit_code = proc.poll()
            result["exit_code"] = exit_code
            result["error"] = (f"timeout after {ctx['timeout_sec']}s; "
                               f"stopped only the started terminal process tree (pid {proc.pid})")
            return result
        except BaseException:
            _kill_started_tree(proc)
            raise
        result["exit_code"] = exit_code
        # Give the report writer a short grace period after a clean process exit.
        found: Path | None = None
        deadline = time.monotonic() + 2.0
        while True:
            found = next((p for p in _report_files(terminal_stem) if p.is_file()), None)
            if found is not None or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        if exit_code != 0:
            result["error"] = f"terminal64.exe exited with code {exit_code}"
            return result
        if found is None:
            result["error"] = f"report not found after clean exit: {terminal_stem.name}.htm"
            return result
        suffix = ".html" if found.suffix.lower() == ".html" else ".htm"
        target = reports_dir / (run_id + suffix)
        atomic_write_bytes(target, found.read_bytes())
        result["report_path"] = target.relative_to(out_dir).as_posix()
        result["report_size"] = target.stat().st_size
        result["report_sha256"] = sha256_file(target)
        if result["report_size"] < 1000:
            result["error"] = f"report too small ({result['report_size']} bytes)"
            return result
        result["metrics"] = extract_metrics(target)
        result["status"] = "valid"
        return result
    except (ProofError, SetFileError, OSError, ValueError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        result["finished_utc"] = utc_now()
        result["elapsed_sec"] = round(time.perf_counter() - t0, 3)
        try:
            with open(log_path, "a", encoding="utf-8") as log_handle:
                log_handle.write(
                    f"\n[proof.runner] run={run_id} attempt={attempt_no} status={result.get('status')} "
                    f"exit_code={result.get('exit_code')} timed_out={result.get('timed_out')} "
                    f"report={result.get('report_path')} error={result.get('error')} "
                    f"elapsed_sec={result.get('elapsed_sec')}\n"
                )
        except OSError:
            pass


def _record_attempt(manifest: dict[str, Any], run_id: str, attempt_fields: Mapping[str, Any]) -> None:
    run = manifest["runs"][run_id]
    attempt = dict(attempt_fields)
    run.setdefault("attempts", []).append(attempt)
    run["attempt_count"] = len(run["attempts"])
    for key in (
        "status", "from_date", "to_date", "started_utc", "finished_utc", "elapsed_sec",
        "exit_code", "timed_out", "terminated_tree", "ini_path", "ini_sha256", "log_path",
        "command", "report_path", "report_sha256", "report_size", "metrics", "error",
    ):
        run[key] = attempt.get(key)
    run["status"] = attempt["status"]


def _attempt(manifest: dict[str, Any], out_dir: Path, ctx: Mapping[str, Any],
             run_id: str, *, phase: str, config: Mapping[str, Any], from_date: str,
             to_date: str, executor: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]]) -> dict[str, Any]:
    run = manifest["runs"][run_id]
    attempt_no = len(run.get("attempts", [])) + 1
    spec = {
        "id": run_id, "phase": phase, "config_id": config["id"],
        "config_file": config["file"], "config_path": str(out_dir / config["file"]),
        "config_sha256": config["sha256"], "from_date": from_date, "to_date": to_date,
        "attempt": attempt_no,
    }
    returned = executor(spec, ctx)
    if not isinstance(returned, Mapping):
        raise ProofError(f"executor returned non-mapping for {run_id}")
    if returned.get("status") not in ("valid", "failed"):
        raise ProofError(f"executor returned invalid status for {run_id}: {returned.get('status')!r}")
    attempt_fields = {"attempt": attempt_no}
    attempt_fields.update(dict(returned))
    # The caller owns attempt numbering; do not let an executor overwrite it.
    attempt_fields["attempt"] = attempt_no
    _record_attempt(manifest, run_id, attempt_fields)
    save_state(out_dir, manifest)
    return attempt_fields


def _load_or_create(args: argparse.Namespace, preset: Path, out_dir: Path,
                    provenance: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
    manifest_path = out_dir / "manifest.json"
    if manifest_path.exists():
        if not args.resume:
            raise ProofError(f"{out_dir} already has a proof manifest; pass --resume or choose a fresh --out-dir")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProofError(f"cannot read existing manifest: {exc}") from exc
        _check_resume_compatible(manifest, args, provenance, sha256_file(preset))
        _verify_config_files(out_dir, manifest)
        _ensure_is_runs(manifest)
        holdout = manifest.get("holdout")
        if not isinstance(holdout, dict) or holdout.get("requested") != bool(args.oos_from):
            raise ProofError("resume mismatch: existing holdout configuration differs")
        _apply_holdout_attestation(manifest, args)
        manifest["provenance"]["timeout_sec"] = args.timeout_sec
        manifest["provenance"]["attest_holdout_untouched"] = holdout.get("attested_by_user", False)
        return manifest, False
    if out_dir.exists() and any(out_dir.iterdir()):
        if args.resume:
            raise ProofError(f"no manifest to resume in non-empty {out_dir}")
        raise ProofError(f"out-dir is not empty and has no manifest: {out_dir}")
    try:
        manifest = write_generated(preset, out_dir, count=args.count, seed=args.seed)
    except (GenerationError, SetFileError, OSError) as exc:
        raise ProofError(str(exc)) from exc
    manifest["schema"] = SCHEMA
    manifest["provenance"] = dict(provenance)
    (out_dir / "reports").mkdir(parents=True, exist_ok=True)
    (out_dir / "logs").mkdir(parents=True, exist_ok=True)
    manifest["runs"] = {}
    _ensure_is_runs(manifest)
    manifest["holdout"] = _initial_holdout(args)
    manifest["summary"] = {}
    atomic_write_bytes(out_dir / "results.jsonl", b"")
    return manifest, True


def run_proof(args: argparse.Namespace,
              executor: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Generate/load the suite, execute due runs sequentially, and return the manifest."""
    _validate_proof_args(args)
    terminal, terminal_exe, expert_path, expert = _preflight(args)
    preset = Path(args.preset).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    provenance = _provenance(args, terminal, terminal_exe, expert_path, expert)
    manifest, fresh = _load_or_create(args, preset, out_dir, provenance)
    executor = executor or execute_mt5_run
    ctx: dict[str, Any] = {
        "out_dir": str(out_dir), "terminal": str(terminal), "terminal_exe": str(terminal_exe),
        "expert": expert, "symbol": args.symbol.upper(), "period": args.period,
        "deposit": float(args.deposit), "leverage": int(args.leverage), "model": int(args.model),
        "execution_mode": int(args.execution_mode), "timeout_sec": int(args.timeout_sec),
    }

    # On resume, only a valid run whose report hash still verifies is skipped.
    if args.resume and not fresh:
        for config in manifest["configs"]:
            run = manifest["runs"][config["id"]]
            if run.get("status") == "valid" and not _run_resumable(run, out_dir):
                run["status"] = "pending"
        existing_oos = manifest["runs"].get(HOLDOUT_RUN_ID)
    else:
        existing_oos = None
    loaded_valid_oos = bool(existing_oos and _run_resumable(existing_oos, out_dir))
    if args.resume and existing_oos is not None and existing_oos.get("status") == "valid" and not loaded_valid_oos:
        existing_oos["status"] = "pending"

    is_configs = manifest["configs"]
    pending_is = [c for c in is_configs if manifest["runs"][c["id"]].get("status") != "valid"]
    if args.dry_run:
        to_run: list[dict[str, Any]] = []
    else:
        to_run = pending_is if args.limit is None else pending_is[:args.limit]
    for index, config in enumerate(to_run, start=1):
        print(f"[IS {index}/{len(to_run)}] {config['id']} starting ...", flush=True)
        attempt = _attempt(
            manifest, out_dir, ctx, config["id"], phase="is", config=config,
            from_date=args.start, to_date=args.end, executor=executor,
        )
        metrics = attempt.get("metrics") or {}
        print(f"[IS {index}/{len(to_run)}] {config['id']} {attempt['status']} "
              f"net={metrics.get('net_profit')} pf={metrics.get('profit_factor')} "
              f"trades={metrics.get('trades')} elapsed={attempt.get('elapsed_sec')}s "
              f"error={attempt.get('error')}", flush=True)

    # Locked-holdout protocol: only open the OOS window after every IS config
    # has a valid report. The neighbours are never run on OOS; only base is.
    executed_oos_now = False
    holdout = manifest["holdout"]
    if holdout.get("requested") and not args.dry_run:
        is_valid_all = all(r.get("status") == "valid" for r in
                           (manifest["runs"][c["id"]] for c in is_configs))
        if is_valid_all and not loaded_valid_oos:
            cfg = _ensure_holdout_run(manifest)
            config = next(c for c in is_configs if c["id"] == "base")
            print(f"[OOS 1/1] {HOLDOUT_RUN_ID} starting ({args.oos_from}..{args.oos_to}) ...", flush=True)
            attempt = _attempt(
                manifest, out_dir, ctx, HOLDOUT_RUN_ID, phase="oos", config=config,
                from_date=args.oos_from, to_date=args.oos_to, executor=executor,
            )
            executed_oos_now = True
            metrics = attempt.get("metrics") or {}
            print(f"[OOS 1/1] {HOLDOUT_RUN_ID} {attempt['status']} "
                  f"net={metrics.get('net_profit')} pf={metrics.get('profit_factor')} "
                  f"trades={metrics.get('trades')} elapsed={attempt.get('elapsed_sec')}s "
                  f"error={attempt.get('error')}", flush=True)
    _refresh_holdout(manifest, executed_oos_now=executed_oos_now,
                     loaded_valid_oos=loaded_valid_oos, dry_run=bool(args.dry_run))
    save_state(out_dir, manifest)
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        manifest = run_proof(args)
    except ProofError as exc:
        print(f"proof error: {exc}", file=sys.stderr)
        return 2
    except (GenerationError, SetFileError) as exc:
        print(f"proof error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(manifest["summary"], ensure_ascii=False, indent=2))
    print(f"manifest: {Path(args.out_dir).resolve() / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
