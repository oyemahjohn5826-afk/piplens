"""Parity harness: Python HYDRA replay vs the real MT5 smoke oracle.

The oracle is the MT5 Strategy Tester HTML report at
``proof/results/smoke-2025-05-01_2025-05-08/reports/base.htm`` (expert sha256
16440e9f... = HYDRA rebuild commit 13f9f68).  Trades are parsed with
``ingest_mt5.parse_html_report`` + ``reconstruct_trades`` (the same parser the
proof worker uses) and compared with the simulated trades from
``proof.hydra_engine``.

Run:  python -m proof.hydra_parity
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from proof.hydra_engine import (  # noqa: E402
    build_config_from_set,
    load_bars,
    load_swap_spec,
    run_backtest,
    _ts,
)
from proof.util import sha256_file, utc_now  # noqa: E402

ORACLE_REPORT = "proof/results/smoke-2025-05-01_2025-05-08/reports/base.htm"
DEFAULT_PRESET = "tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
DEFAULT_WINDOW = ("2025-05-01", "2025-05-08")
DEFAULT_OUT = "proof/results/hydra-parity/parity.json"
_DEFAULT_SWAP = object()   # parity harness default: apply the captured XAUUSD spec


# ---------------------------------------------------------------------------
# Oracle loading / normalisation
# ---------------------------------------------------------------------------
def load_oracle_trades(report_path: Path | str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return (trades, meta) from an MT5 HTML report using the proof parser."""
    import ingest_mt5

    report_path = Path(report_path)
    parsed = ingest_mt5.parse_html_report(report_path)
    trades, info = ingest_mt5.reconstruct_trades(parsed["deals_df"], parsed["orders_df"])
    meta = dict(parsed["meta"])
    meta["reconstruct"] = info
    return trades, meta


def normalise_trade(t: dict[str, Any]) -> dict[str, Any]:
    """Canonical comparable fields (times as 'YYYY-MM-DD HH:MM:SS', prices 2 dp)."""
    return {
        "side": str(t["side"]).lower(),
        "open_time": str(t["open_time"]),
        "close_time": str(t["close_time"]),
        "volume": round(float(t["volume"]), 2),
        "open_price": round(float(t["open_price"]), 2),
        "close_price": round(float(t["close_price"]), 2),
        "net_profit": round(float(t.get("net_profit", 0.0)), 2),
        "balance_after": (round(float(t["balance_after"]), 2)
                          if t.get("balance_after") is not None else None),
        "strategy": t.get("strategy"),
    }


def entry_key(t: dict[str, Any]) -> tuple:
    return (t["side"], t["open_time"], t["open_price"], t["volume"])


def strict_key(t: dict[str, Any]) -> tuple:
    return (t["side"], t["open_time"], t["close_time"], t["open_price"], t["close_price"], t["volume"])


def compute_metrics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [normalise_trade(t) for t in trades]
    rows.sort(key=lambda t: (t["close_time"], t["open_time"], t["side"], t["open_price"]))
    gp = sum(t["net_profit"] for t in rows if t["net_profit"] > 0)
    gl = sum(t["net_profit"] for t in rows if t["net_profit"] < 0)
    wins = sum(1 for t in rows if t["net_profit"] > 0)
    return {
        "trades": len(rows),
        "net_profit": round(sum(t["net_profit"] for t in rows), 2),
        "gross_profit": round(gp, 2),
        "gross_loss": round(gl, 2),
        "profit_factor": round(gp / abs(gl), 2) if gl else None,
        "win_rate_pct": round(100.0 * wins / len(rows), 2) if rows else 0.0,
        "final_balance": rows[-1]["balance_after"] if rows else None,
    }


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------
def compare_trades(simulated: list[dict[str, Any]], oracle: list[dict[str, Any]]) -> dict[str, Any]:
    sim = sorted((normalise_trade(t) for t in simulated),
                 key=lambda t: (t["close_time"], t["open_time"], t["side"], t["open_price"],
                                t["open_price"]))
    orc = sorted((normalise_trade(t) for t in oracle),
                 key=lambda t: (t["close_time"], t["open_time"], t["side"], t["open_price"],
                                t["open_price"]))
    # A second, time-only ordering for sequence comparison when close times tie.
    sim_seq = sorted(sim, key=lambda t: (t["close_time"], t["open_time"], t["side"], t["open_price"]))
    orc_seq = sorted(orc, key=lambda t: (t["close_time"], t["open_time"], t["side"], t["open_price"]))

    sim_entries = Counter(entry_key(t) for t in sim)
    orc_entries = Counter(entry_key(t) for t in orc)
    matched_entries = sum((sim_entries & orc_entries).values())

    sim_strict = Counter(strict_key(t) for t in sim)
    orc_strict = Counter(strict_key(t) for t in orc)
    matched_strict = sum((sim_strict & orc_strict).values())

    # Exit-only matches (entry matched by time/side/price but close differs).
    matched_exits = 0
    sim_by_entry: dict[tuple, list[dict[str, Any]]] = {}
    orc_by_entry: dict[tuple, list[dict[str, Any]]] = {}
    for t in sim:
        sim_by_entry.setdefault(entry_key(t), []).append(t)
    for t in orc:
        orc_by_entry.setdefault(entry_key(t), []).append(t)
    for k in orc_by_entry:
        if k in sim_by_entry:
            sc = Counter((x["close_time"], x["close_price"]) for x in sim_by_entry[k])
            oc = Counter((x["close_time"], x["close_price"]) for x in orc_by_entry[k])
            matched_exits += sum((sc & oc).values())

    first_div = None
    n = max(len(sim_seq), len(orc_seq))
    for i in range(n):
        a = orc_seq[i] if i < len(orc_seq) else None
        b = sim_seq[i] if i < len(sim_seq) else None
        if a is not None and b is not None and strict_key(a) == strict_key(b):
            continue
        fields = ["side", "open_time", "close_time", "open_price", "close_price", "volume", "net_profit"]
        mismatch = []
        if a is None or b is None:
            mismatch = ["missing_trade"]
        else:
            mismatch = [f for f in fields if a.get(f) != b.get(f)]
        first_div = {"index": i, "fields": mismatch, "oracle": a, "simulated": b}
        break

    n_orc = len(orc)
    n_sim = len(sim)
    result = {
        "oracle_trades": n_orc,
        "simulated_trades": n_sim,
        "trade_count_delta": n_sim - n_orc,
        "entries_matched": matched_entries,
        "entry_coverage": round(matched_entries / n_orc, 6) if n_orc else None,
        "strict_trade_matches": matched_strict,
        "strict_coverage": round(matched_strict / n_orc, 6) if n_orc else None,
        "exits_matched_among_entries": matched_exits,
        "first_divergence": first_div,
        "metrics": {
            "oracle": compute_metrics(orc),
            "simulated": compute_metrics(sim),
        },
    }
    result["metrics"]["delta"] = {
        k: (round(result["metrics"]["simulated"][k] - result["metrics"]["oracle"][k], 2)
            if isinstance(result["metrics"]["oracle"].get(k), (int, float))
            and isinstance(result["metrics"]["simulated"].get(k), (int, float)) else None)
        for k in ("trades", "net_profit", "gross_profit", "gross_loss", "profit_factor", "win_rate_pct")
    }
    exact = (
        first_div is None
        and n_orc == n_sim
        and matched_strict == n_orc
        and result["metrics"]["oracle"]["net_profit"] == result["metrics"]["simulated"]["net_profit"]
    )
    result["verdict"] = "EXACT_PARITY" if exact else "INCOMPLETE"
    return result


# ---------------------------------------------------------------------------
# End-to-end run
# ---------------------------------------------------------------------------
def run_parity(report_path: Path | str, preset_path: Path | str, bars_dir: Path | str,
               start_date: str = DEFAULT_WINDOW[0], end_date: str = DEFAULT_WINDOW[1],
               out_path: Path | str | None = None, seed: int = 1,
               swap_spec: Any = _DEFAULT_SWAP) -> dict[str, Any]:
    report_path, preset_path, bars_dir = Path(report_path), Path(preset_path), Path(bars_dir)
    start = _ts(start_date.replace("-", "."))
    end = _ts(end_date.replace("-", "."))
    cfg = build_config_from_set(preset_path, start, end, seed)
    bars = load_bars(bars_dir)
    if swap_spec is _DEFAULT_SWAP:
        swap_spec = load_swap_spec()
    backtest = run_backtest(cfg, bars, swap=swap_spec)

    oracle_trades, oracle_meta = load_oracle_trades(report_path)
    cmp = compare_trades(backtest["trades"], oracle_trades)
    summary = oracle_meta.get("report_summary", {}) or {}

    payload: dict[str, Any] = {
        "schema": "hydra-parity/1",
        "generated_utc": utc_now(),
        "window": {"from_date": start_date, "to_date": end_date},
        "engine": {
            "module": "proof.hydra_engine",
            "version": backtest.get("engine_version"),
            "source_commit": backtest.get("source_commit"),
            "oracle_expert_sha256": backtest.get("oracle_expert_sha256"),
            "source_note": ("port of hydra-breakout-scalper commit 13f9f68 = the ex5 build the "
                            "oracle report was produced with (not the newer src HEAD)"),
        },
        "preset": {"path": str(preset_path), "sha256": sha256_file(preset_path)},
        "bars_dir": str(bars_dir),
        "oracle": {
            "report": str(report_path),
            "report_sha256": sha256_file(report_path),
            "strategy": oracle_meta.get("strategy"),
            "symbol": oracle_meta.get("symbol"),
            "timeframe": oracle_meta.get("timeframe"),
            "reported_summary": summary,
            "reconstructed_trades": len(oracle_trades),
            "reconstruct": oracle_meta.get("reconstruct"),
        },
        "engine_metrics": backtest["metrics"],
        "swap_spec": swap_spec,
        "engine_open_positions": len(backtest.get("open_trades", [])),
        "comparison": cmp,
        "verdict": cmp["verdict"],
        "notes": [
            "Comparison keys: entry=(side, open_time, open_price, volume); "
            "strict=(entry + close_time, close_price).",
            "Oracle trades come from ingest_mt5.parse_html_report + reconstruct_trades.",
        ],
    }
    out = Path(out_path) if out_path else (APP_ROOT / DEFAULT_OUT)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, default=str, allow_nan=False) + "\n", encoding="utf-8")
    # Keep the raw simulated trades next to the report for scrutiny.
    (out.parent / "simulated_trades.json").write_text(
        json.dumps(backtest["trades"], indent=1, default=str), encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HYDRA Python replay vs MT5 smoke oracle parity")
    ap.add_argument("--report", default=str(APP_ROOT / ORACLE_REPORT))
    ap.add_argument("--preset", default=str(APP_ROOT / DEFAULT_PRESET))
    ap.add_argument("--bars-dir",
                    default=str(APP_ROOT.parent.parent / "hydra-breakout-scalper" / "_data"))
    ap.add_argument("--from", dest="start", default=DEFAULT_WINDOW[0])
    ap.add_argument("--to", dest="end", default=DEFAULT_WINDOW[1])
    ap.add_argument("--out", default=None)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--no-swap", action="store_true",
                    help="price-only replay (old behaviour; ignores the captured swap spec)")
    a = ap.parse_args(argv)
    swap_spec = None if a.no_swap else _DEFAULT_SWAP
    payload = run_parity(a.report, a.preset, a.bars_dir, a.start, a.end, a.out, a.seed, swap_spec)
    c = payload["comparison"]
    print(json.dumps({
        "verdict": payload["verdict"],
        "oracle_trades": c["oracle_trades"], "simulated_trades": c["simulated_trades"],
        "entries_matched": c["entries_matched"], "strict_trade_matches": c["strict_trade_matches"],
        "oracle_metrics": c["metrics"]["oracle"], "simulated_metrics": c["metrics"]["simulated"],
        "first_divergence": c["first_divergence"],
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = [
    "load_oracle_trades", "normalise_trade", "entry_key", "strict_key", "compute_metrics",
    "compare_trades", "run_parity", "main", "DEFAULT_WINDOW",
]

_ = _dt  # keep for callers importing helpers
