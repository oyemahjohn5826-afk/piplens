"""Multi-window HYDRA HF parity suite over saved, real MT5 oracle reports.

No MT5 is launched here: every window points at an oracle report already on disk
(see proof/HYDRA_ENGINE.md).  Run:

    python -m proof.hydra_parity_suite

Writes aggregate evidence to proof/results/hydra-parity/suite/parity_suite.json
and one parity payload per window under the same directory.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from proof.hydra_parity import DEFAULT_PRESET, run_parity  # noqa: E402
from proof.util import sha256_file, utc_now  # noqa: E402

# Saved real MT5 Strategy Tester reports (gitignored artifacts).  Window 1 is the
# original smoke oracle; window 2 is the fresh 2025-05-08..2025-05-22 base run.
WINDOWS: tuple[dict[str, str], ...] = (
    {"id": "2025-05-01_2025-05-08", "from_date": "2025-05-01", "to_date": "2025-05-08",
     "report": "proof/results/smoke-2025-05-01_2025-05-08/reports/base.htm"},
    {"id": "2025-05-08_2025-05-22", "from_date": "2025-05-08", "to_date": "2025-05-22",
     "report": "proof/results/parity-window-2025-05-08_2025-05-22/reports/base.htm"},
)
DEFAULT_OUT_DIR = "proof/results/hydra-parity/suite"
SCHEMA = "hydra-parity-suite/1"


def summarise_window(window_id: str, from_date: str, to_date: str,
                     payload: dict[str, Any]) -> dict[str, Any]:
    """The aggregate row for one run_parity payload (exact verdict never softened)."""
    c = payload["comparison"]
    return {
        "id": window_id,
        "from_date": from_date,
        "to_date": to_date,
        "report": payload["oracle"]["report"],
        "report_sha256": payload["oracle"]["report_sha256"],
        "swap_spec": payload.get("swap_spec"),
        "verdict": payload["verdict"],
        "exact": payload["verdict"] == "EXACT_PARITY",
        "oracle_trades": c["oracle_trades"],
        "simulated_trades": c["simulated_trades"],
        "entries_matched": c["entries_matched"],
        "strict_trade_matches": c["strict_trade_matches"],
        "entry_coverage": c["entry_coverage"],
        "strict_coverage": c["strict_coverage"],
        "first_divergence": c["first_divergence"],
        "metrics": c["metrics"],
    }


def run_suite(windows: list[dict[str, str]], preset_path: Path | str, bars_dir: Path | str,
              out_dir: Path | str, seed: int = 1,
              runner: Callable[..., dict[str, Any]] = run_parity) -> dict[str, Any]:
    out_dir = Path(out_dir)
    rows: list[dict[str, Any]] = []
    for w in windows:
        out = out_dir / w["id"] / "parity.json"
        payload = runner(APP_ROOT / w["report"], Path(preset_path), Path(bars_dir),
                         w["from_date"], w["to_date"], out, seed)
        rows.append(summarise_window(w["id"], w["from_date"], w["to_date"], payload))
    aggregate: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_utc": utc_now(),
        "preset": {"path": str(preset_path), "sha256": sha256_file(preset_path)},
        "bars_dir": str(bars_dir),
        "seed": seed,
        "windows": rows,
        "total_windows": len(rows),
        "exact_windows": sum(1 for r in rows if r["exact"]),
        "all_exact": bool(rows) and all(r["exact"] for r in rows),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "parity_suite.json").write_text(
        json.dumps(aggregate, indent=2, default=str, allow_nan=False) + "\n", encoding="utf-8")
    return aggregate


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="HYDRA Python replay vs saved MT5 oracle reports")
    ap.add_argument("--preset", default=str(APP_ROOT / DEFAULT_PRESET))
    ap.add_argument("--bars-dir",
                    default=str(APP_ROOT.parent.parent / "hydra-breakout-scalper" / "_data"))
    ap.add_argument("--out-dir", default=str(APP_ROOT / DEFAULT_OUT_DIR))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--no-swap", action="store_true",
                    help="price-only replay (old behaviour; ignores the captured swap spec)")
    a = ap.parse_args(argv)
    missing = [w["report"] for w in WINDOWS if not (APP_ROOT / w["report"]).is_file()]
    if missing:
        print("missing oracle report(s): " + ", ".join(missing), file=sys.stderr)
        return 2
    runner = run_parity
    if a.no_swap:
        runner = lambda *args: run_parity(*args, swap_spec=None)
    agg = run_suite(list(WINDOWS), a.preset, a.bars_dir, a.out_dir, a.seed, runner=runner)
    print(json.dumps({
        "all_exact": agg["all_exact"],
        "exact_windows": agg["exact_windows"],
        "total_windows": agg["total_windows"],
        "windows": [{k: r[k] for k in ("id", "verdict", "oracle_trades", "simulated_trades",
                                        "entries_matched", "strict_trade_matches")}
                    for r in agg["windows"]],
    }, indent=2))
    return 0 if agg["all_exact"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
