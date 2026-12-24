#!/usr/bin/env python3
"""Build the read-only static snapshot published by GitHub Pages.

Reads the existing local SQLite store through ingest_mt5, reuses the existing
exporter workbook/CSV layout, and writes strict JSON + downloads under
public/static/. The output is staged and swapped in only after every file has
been checked for local absolute paths, sensitive fields and non-finite numbers.
Run: python build_pages_data.py [--out DIR]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import vetting
from exporter import SUMMARY_ROWS, TRADE_COLS, workbook_bytes
from ingest_mt5 import get_run, list_runs

DEFAULT_OUT = ROOT / "public" / "static"
MONTHLY_COLS = ["month", "net", "return_pct", "trades", "wins", "win_rate", "start_balance", "end_balance"]
SYMBOL_COLS = ["symbol", "trades", "long", "short", "wins", "losses", "win_rate", "net_profit", "pips",
               "profit_factor", "gross_profit", "gross_loss"]


class StaticSnapshotError(ValueError):
    """Snapshot content would publish a local path, sensitive field or non-strict JSON."""


_WIN_ABS = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]")
_UNC_ABS = re.compile(r"\\\\[^\s\\]+\\[^\s]+|(?<!:)//[A-Za-z0-9._$-]+/[^\s\"'<>]*")
_FILE_URI = re.compile(r"file:/[^\s\"'<>]*", re.IGNORECASE)
_POSIX_ABS = re.compile(r"(?<![\w.:/])/[A-Za-z0-9._\-]+(?:/[A-Za-z0-9._\-]*)*")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_SENSITIVE_KEY = re.compile(
    r"email|e-mail|e_mail|login|account|password|passwd|secret|token|api[_-]?key|cookie|credential|authorization",
    re.IGNORECASE,
)
_PATH_RULES = (
    ("Windows absolute path", _WIN_ABS),
    ("UNC/network path", _UNC_ABS),
    ("file URI", _FILE_URI),
    ("POSIX absolute path", _POSIX_ABS),
)
_DROP_KEYS = {"source_path"}


def scrub_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy without local path fields: top-level source_file and any source_path."""
    def scrub(value: Any, top: bool = False) -> Any:
        if isinstance(value, dict):
            return {key: scrub(child) for key, child in value.items()
                    if key not in _DROP_KEYS and not (top and key == "source_file")}
        if isinstance(value, list):
            return [scrub(child) for child in value]
        return value
    return scrub(payload, top=True)


def validate_public_json(value: Any, label: str = "payload") -> None:
    """Fail if a JSON value carries a local path, sensitive field, email or non-finite number."""
    def fail(path: str, message: str) -> None:
        raise StaticSnapshotError(f"{label}: {message} at {path}")

    def check(item: Any, path: str) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                sub = f"{path}.{key}"
                if _SENSITIVE_KEY.search(str(key)):
                    fail(sub, f"blocked sensitive field {key!r}")
                check(child, sub)
        elif isinstance(item, list):
            for index, child in enumerate(item):
                check(child, f"{path}[{index}]")
        elif isinstance(item, str):
            for name, pattern in _PATH_RULES:
                match = pattern.search(item)
                if match:
                    fail(path, f"{name} {match.group(0)[:80]!r} in {item[:140]!r}")
            match = _EMAIL.search(item)
            if match:
                fail(path, f"email-like value {match.group(0)!r}")
        elif isinstance(item, float):
            if not math.isfinite(item):
                fail(path, f"non-finite number {item!r}")
        elif isinstance(item, (bool, int)) or item is None:
            return
        else:
            fail(path, f"unsupported JSON value type {type(item).__name__}")

    check(value, "$")


def _json_bytes(value: Any, label: str) -> bytes:
    try:
        text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise StaticSnapshotError(f"{label}: not strict JSON ({exc})") from exc
    return (text + "\n").encode("utf-8")


def _write_json(path: Path, value: Any, label: str) -> int:
    data = _json_bytes(value, label)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return len(data)


def _csv_bytes(rows: list[dict], cols: list[str]) -> bytes:
    """Same DictWriter layout as server.py's CSV endpoints (UTF-8 with BOM)."""
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: row.get(key) for key in cols})
    return out.getvalue().encode("utf-8-sig")


def _summary_csv_bytes(payload: dict[str, Any]) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(["metric", "value", "unit"])
    metrics = payload["analytics"]["metrics"]
    for label, key, unit in SUMMARY_ROWS:
        writer.writerow([label, metrics.get(key), unit])
    return out.getvalue().encode("utf-8-sig")


def _write_exports(payload: dict[str, Any], outdir: Path) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    files = {
        "workbook.xlsx": workbook_bytes(payload),
        "trades.csv": _csv_bytes(payload["trades"], TRADE_COLS),
        "summary.csv": _summary_csv_bytes(payload),
        "monthly.csv": _csv_bytes(payload["analytics"]["monthly"], MONTHLY_COLS),
        "symbols.csv": _csv_bytes(payload["analytics"]["by_symbol"], SYMBOL_COLS),
    }
    written = []
    for name, data in files.items():
        path = outdir / name
        path.write_bytes(data)
        written.append(path)
    return written


def _assert_safe_output(out: Path) -> None:
    resolved = out.resolve()
    home = Path.home().resolve()
    if (resolved == Path(resolved.anchor) or resolved == home or resolved == ROOT
            or resolved == (ROOT / "public").resolve() or ROOT.is_relative_to(resolved)):
        raise StaticSnapshotError(f"Refusing to clean unsafe output directory: {resolved}")


def _publish(staging: Path, out: Path) -> None:
    """Replace files in `out` with the validated staging tree.

    Files are copied rather than renaming directories: the workspace ACL denies
    deleting subdirectories, and Vite may be watching public/ while we publish.
    Old files are removed first so runs dropped from the store leave no stale data.
    """
    if out.exists() and not out.is_dir():
        raise StaticSnapshotError(f"Output path exists and is not a directory: {out}")
    out.mkdir(parents=True, exist_ok=True)
    for path in sorted(out.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_file() or path.is_symlink():
            path.unlink()
    for path in sorted(out.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass  # empty leftover directory is harmless; its stale files are gone
    shutil.copytree(staging, out, dirs_exist_ok=True)


def build_snapshot(out: Path = DEFAULT_OUT) -> dict[str, Any]:
    """Build and validate a snapshot in a temp dir, then publish the checked files."""
    out = Path(out)
    _assert_safe_output(out)
    staging = Path(tempfile.mkdtemp(prefix="piplens-static-build-"))

    runs = list_runs()
    if not runs:
        raise StaticSnapshotError("No runs found in the local SQLite store; refusing to publish an empty snapshot.")
    ids = [str(r["id"]) for r in runs]
    if len(set(ids)) != len(ids):
        raise StaticSnapshotError("Duplicate run ids in manifest; refusing to publish.")
    counts = {"files": 0, "bytes": 0, "runs": 0, "vetting": 0, "export_files": 0}

    def add_file(size: int) -> None:
        counts["files"] += 1
        counts["bytes"] += size

    try:
        manifest = {"runs": runs}
        validate_public_json(manifest, "runs.json")
        add_file(_write_json(staging / "runs.json", manifest, "runs.json"))

        for run_id in ids:
            original = get_run(run_id)
            if original is None:
                raise StaticSnapshotError(f"Stored run vanished while building snapshot: {run_id}")
            payload = scrub_payload(original)
            label = f"runs/{run_id}.json"
            validate_public_json(payload, label)
            add_file(_write_json(staging / "runs" / f"{run_id}.json", payload, label))
            counts["runs"] += 1

            report = vetting.load_vetting_report(run_id)
            if report is None:
                raise StaticSnapshotError(f"No vetting report for stored run: {run_id}")
            vet_label = f"vet/{run_id}.json"
            validate_public_json(report, vet_label)
            add_file(_write_json(staging / "vet" / f"{run_id}.json", report, vet_label))
            counts["vetting"] += 1

            for path in _write_exports(payload, staging / "exports" / run_id):
                add_file(path.stat().st_size)
                counts["export_files"] += 1

        _publish(staging, out)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    counts["out"] = str(out.resolve())
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the read-only PipLens GitHub Pages data snapshot.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output directory (default: public/static)")
    args = parser.parse_args(argv)
    try:
        stats = build_snapshot(args.out)
    except StaticSnapshotError as exc:
        print(f"ERROR: static snapshot not published: {exc}", file=sys.stderr)
        return 1
    print(
        f"PipLens static snapshot: {stats['runs']} runs, {stats['vetting']} vetting files, "
        f"{stats['export_files']} export files, {stats['files']} files total, {stats['bytes']:,} bytes -> {stats['out']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
