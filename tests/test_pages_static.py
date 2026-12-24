"""Integrity tests for the read-only GitHub Pages snapshot (public/static).

Run: python tests/test_pages_static.py -v
The snapshot itself is produced by `python build_pages_data.py` from the local SQLite store.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

import build_pages_data as pages  # noqa: E402
from exporter import SUMMARY_ROWS, TRADE_COLS  # noqa: E402
from ingest_mt5 import get_run, list_runs  # noqa: E402

STATIC = APP / "public" / "static"
WINNER = "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"
RUN_IDS = {
    "baseline", "holdout", "noise", "random", "delay", "monte_carlo", "parameter_grid",
}
EXPORT_FILES = {"workbook.xlsx", "trades.csv", "summary.csv", "monthly.csv", "symbols.csv"}
MONTHLY_COLS = ["month", "net", "return_pct", "trades", "wins", "win_rate", "start_balance", "end_balance"]
SYMBOL_COLS = ["symbol", "trades", "long", "short", "wins", "losses", "win_rate", "net_profit", "pips",
               "profit_factor", "gross_profit", "gross_loss"]

WIN_ABS = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]")
UNC = re.compile(r"\\\\[^\s\\]+\\[^\s]+")
POSIX_ABS = re.compile(r"(?<![\w.:])/[A-Za-z0-9._\-]+(?:/[A-Za-z0-9._\-]*)*")
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
SENSITIVE_KEY = re.compile(r"email|e-mail|e_mail|login|account|password|passwd|secret|token|api[_-]?key|cookie|credential|authorization", re.I)


def strict_load(path: Path):
    def reject(token):
        raise AssertionError(f"non-strict JSON constant {token!r} in {path}")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject)


def walk(value, path="$"):
    if isinstance(value, dict):
        for key, child in value.items():
            yield f"{path}.{key}", key, child
            yield from walk(child, f"{path}.{key}")
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from walk(child, f"{path}[{i}]")


def leaf_strings(value):
    for path, key, child in walk(value):
        if isinstance(child, str):
            yield path, child


class SnapshotIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert STATIC.is_dir(), "public/static missing — run: python build_pages_data.py"
        cls.manifest = strict_load(STATIC / "runs.json")
        cls.runs = cls.manifest["runs"]
        cls.ids = [r["id"] for r in cls.runs]
        cls.payloads = {i: strict_load(STATIC / "runs" / f"{i}.json") for i in cls.ids}

    def test_manifest_and_coverage(self):
        self.assertEqual(set(self.manifest), {"runs"})
        self.assertEqual(len(self.runs), 19)
        self.assertEqual(len(set(self.ids)), 19)
        self.assertIn(WINNER, self.ids)
        # Manifest matches the live read-only view of the store.
        self.assertEqual(self.runs, list_runs())
        self.assertEqual({p.stem for p in (STATIC / "runs").glob("*.json")}, set(self.ids))
        self.assertEqual({p.stem for p in (STATIC / "vet").glob("*.json")}, set(self.ids))
        export_dirs = {p.name for p in (STATIC / "exports").iterdir() if p.is_dir()}
        self.assertEqual(export_dirs, set(self.ids))
        for run_id in self.ids:
            files = {p.name for p in (STATIC / "exports" / run_id).iterdir() if p.is_file()}
            self.assertEqual(files, EXPORT_FILES, run_id)
        # Only the expected artifact kinds are published: no raw reports, DB, logs or backups.
        files = [p.relative_to(STATIC).as_posix() for p in STATIC.rglob("*") if p.is_file()]
        allowed = {"runs.json"}
        for run_id in self.ids:
            allowed |= {f"runs/{run_id}.json", f"vet/{run_id}.json", f"exports/{run_id}/workbook.xlsx",
                        f"exports/{run_id}/trades.csv", f"exports/{run_id}/summary.csv",
                        f"exports/{run_id}/monthly.csv", f"exports/{run_id}/symbols.csv"}
        self.assertEqual(set(files), allowed)
        self.assertEqual(len(files), 1 + 19 * (2 + 5))
        for p in STATIC.rglob("*"):
            if p.is_file():
                self.assertNotIn(p.suffix.lower(), {".html", ".htm", ".sqlite", ".log", ".db", ".pyc"})

    def test_run_payloads_are_scrubbed_but_complete(self):
        for run_id, payload in self.payloads.items():
            original = get_run(run_id)
            self.assertIsNotNone(original)
            self.assertNotIn("source_file", payload, run_id)
            self.assertEqual(payload["source_name"], original["source_name"])
            expected = dict(original)
            expected.pop("source_file", None)
            self.assertEqual(payload, expected, run_id)
            self.assertEqual(payload["id"], run_id)
            for path, key, _ in walk(payload):
                self.assertNotEqual(key, "source_path", f"{run_id} {path}")
                self.assertNotEqual(key, "source_file", f"{run_id} {path}")

    def test_no_absolute_paths_emails_or_sensitive_fields(self):
        def check_json(name, value):
            for path, key, child in walk(value):
                self.assertIsNone(SENSITIVE_KEY.search(str(key)), f"{name} sensitive field {path}")
                if isinstance(child, str):
                    self.assertIsNone(WIN_ABS.search(child), f"{name} Windows path at {path}: {child[:120]!r}")
                    self.assertIsNone(UNC.search(child), f"{name} UNC path at {path}: {child[:120]!r}")
                    self.assertIsNone(POSIX_ABS.search(child), f"{name} POSIX path at {path}: {child[:120]!r}")
                    self.assertIsNone(EMAIL.search(child), f"{name} email at {path}: {child[:120]!r}")
                if isinstance(child, float):
                    self.assertTrue(math.isfinite(child), f"{name} non-finite float at {path}")

        check_json("runs.json", self.manifest)
        for run_id, payload in self.payloads.items():
            check_json(f"runs/{run_id}.json", payload)
            report = strict_load(STATIC / "vet" / f"{run_id}.json")
            check_json(f"vet/{run_id}.json", report)

    def test_vetting_reports_cover_all_runs_with_default_config(self):
        expected_cfg = pages.vetting.validate_config({})
        for run_id in self.ids:
            report = strict_load(STATIC / "vet" / f"{run_id}.json")
            self.assertEqual(report["version"], "0.3.0")
            self.assertEqual(report["run"]["id"], run_id)
            self.assertEqual(report["total"], 7)
            self.assertEqual(len(report["gates"]), 7)
            self.assertEqual({g["id"] for g in report["gates"]}, RUN_IDS)
            self.assertEqual(report["config"], expected_cfg)
            self.assertEqual(report["passed"] + report["failed"] + report["insufficient"], 7)
            self.assertIn(report["verdict"], {"ADVANCE", "HOLD", "REJECT"})
            self.assertEqual(report["evidence_level"], "report-only")
            self.assertIn("not live approval", report["disclaimer"].lower())

    def test_winner_vetting_is_reject_with_return_compounded_mc(self):
        report = strict_load(STATIC / "vet" / f"{WINNER}.json")
        self.assertEqual(report["verdict"], "REJECT")
        self.assertEqual((report["passed"], report["failed"], report["insufficient"]), (5, 1, 1))
        gates = {g["id"]: g for g in report["gates"]}
        self.assertEqual(gates["monte_carlo"]["risk_basis"], "return_compounded")
        self.assertEqual(gates["monte_carlo"]["paths"], 1000)
        self.assertEqual(len(gates["monte_carlo"]["samples"]), 1000)
        self.assertEqual(gates["delay"]["status"], "fail")
        self.assertEqual(gates["parameter_grid"]["status"], "insufficient")
        self.assertEqual(gates["parameter_grid"]["available_count"], 3)
        self.assertEqual(gates["parameter_grid"]["required_grid_size"], 49)

    def test_exports_are_valid_and_match_payloads(self):
        for run_id in self.ids:
            payload = self.payloads[run_id]
            out = STATIC / "exports" / run_id
            workbook = (out / "workbook.xlsx").read_bytes()
            self.assertTrue(workbook.startswith(b"PK\x03\x04"), run_id)
            with zipfile.ZipFile(io.BytesIO(workbook)) as zf:
                self.assertIsNone(zf.testzip(), run_id)
                names = set(zf.namelist())
                self.assertIn("xl/workbook.xml", names)
                self.assertIn("xl/worksheets/sheet1.xml", names)

            trades = (out / "trades.csv").read_text(encoding="utf-8-sig")
            rows = list(csv.reader(io.StringIO(trades)))
            self.assertEqual(rows[0], TRADE_COLS, run_id)
            self.assertEqual(len(rows) - 1, len(payload["trades"]), run_id)

            summary = (out / "summary.csv").read_text(encoding="utf-8-sig")
            srows = list(csv.reader(io.StringIO(summary)))
            self.assertEqual(srows[0], ["metric", "value", "unit"], run_id)
            self.assertEqual(len(srows) - 1, len(SUMMARY_ROWS), run_id)
            metrics = payload["analytics"]["metrics"]
            self.assertEqual(srows[1][:2], ["Total net profit", str(metrics.get("net_profit"))], run_id)

            monthly = (out / "monthly.csv").read_text(encoding="utf-8-sig")
            mrows = list(csv.reader(io.StringIO(monthly)))
            self.assertEqual(mrows[0], MONTHLY_COLS, run_id)
            self.assertEqual(len(mrows) - 1, len(payload["analytics"]["monthly"]), run_id)

            symbols = (out / "symbols.csv").read_text(encoding="utf-8-sig")
            yrows = list(csv.reader(io.StringIO(symbols)))
            self.assertEqual(yrows[0], SYMBOL_COLS, run_id)
            self.assertEqual(len(yrows) - 1, len(payload["analytics"]["by_symbol"]), run_id)

            for text in (trades, summary, monthly, symbols):
                self.assertIsNone(WIN_ABS.search(text), f"Windows path in CSV for {run_id}")
                self.assertIsNone(UNC.search(text), f"UNC path in CSV for {run_id}")

        winner_wb = (STATIC / "exports" / WINNER / "workbook.xlsx").stat().st_size
        self.assertGreater(winner_wb, 100_000)
        winner_trades = (STATIC / "exports" / WINNER / "trades.csv").stat().st_size
        self.assertGreater(winner_trades, 50_000)

    def test_workbook_sheets_and_cells_are_clean(self):
        from openpyxl import load_workbook
        path = STATIC / "exports" / WINNER / "workbook.xlsx"
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            self.assertEqual(wb.sheetnames, ["Summary Metrics", "Monthly Returns", "Symbol Breakdown",
                                             "Full Cleaned Trade List"])
            payload = self.payloads[WINNER]
            trade_rows = 0
            for row in wb["Full Cleaned Trade List"].iter_rows(values_only=True):
                if row[0] == TRADE_COLS[0]:
                    continue
                trade_rows += 1
                for cell in row:
                    if isinstance(cell, str):
                        self.assertIsNone(WIN_ABS.search(cell), f"Windows path inside workbook: {cell[:100]!r}")
                        self.assertIsNone(UNC.search(cell), f"UNC path inside workbook: {cell[:100]!r}")
                        self.assertIsNone(EMAIL.search(cell), f"email inside workbook: {cell[:100]!r}")
            self.assertEqual(trade_rows, len(payload["trades"]))
        finally:
            wb.close()


class GeneratorSafety(unittest.TestCase):
    def test_scrub_removes_only_local_path_fields(self):
        src = {
            "id": "x", "source_file": "C:\\Users\\me\\report.html", "source_path": "/home/me/report.html",
            "source_name": "report.html", "metadata": {"symbol": "XAUUSD", "inputs": {"risk": 2.0}},
            "nested": {"source_path": "/tmp/secret", "ok": True}, "trades": [{"net_profit": 1.25}],
        }
        out = pages.scrub_payload(src)
        self.assertNotIn("source_file", out)
        self.assertNotIn("source_path", out)
        self.assertNotIn("source_path", out["nested"])
        self.assertEqual(out["source_name"], "report.html")
        self.assertEqual(out["metadata"], src["metadata"])
        self.assertEqual(out["trades"], src["trades"])
        # Input is not mutated.
        self.assertIn("source_file", src)

    def test_validator_rejects_absolute_paths_emails_secrets_and_nonfinite(self):
        bad_payloads = [
            {"comment": r"C:\Users\me\report.html"},
            {"comment": "C:/Users/me/report.html"},
            {"comment": "/home/me/report.html"},
            {"comment": "see /var/log/piplens.log"},
            {"comment": r"\\fileserver\share\report.html"},
            {"name": "person@example.com"},
            {"metadata": {"account": 12345}},
            {"metadata": {"login": "trader"}},
            {"metadata": {"password": "hunter2"}},
            {"metadata": {"api_key": "abc"}},
            {"source_path": "/tmp/anything"},
            {"metrics": {"pf": float("nan")}},
            {"metrics": {"pf": float("inf")}},
        ]
        for bad in bad_payloads:
            with self.subTest(bad=bad):
                with self.assertRaises(pages.StaticSnapshotError):
                    pages.validate_public_json(bad, "test")
        good = {"comment": "TP/SL hit; 12:30; http://example.invalid/not-a-local-path", "a/b": "x/y",
                "name": "Thai Ninja Master v1.11 — per-model A (winner)", "metrics": {"pf": 12.5}}
        pages.validate_public_json(good, "test")  # must not raise

    def test_clean_rebuild_into_custom_out_dir(self):
        # One full rebuild into a temp --out proves stale files are removed and output is relocatable.
        with tempfile.TemporaryDirectory(prefix="piplens-pages-") as td:
            out = Path(td) / "static-out"
            out.mkdir()
            (out / "stale.txt").write_text("stale", encoding="utf-8")
            (out / "runs").mkdir()
            (out / "runs" / "old-run.json").write_text("{}", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(APP / "build_pages_data.py"), "--out", str(out)],
                cwd=str(APP), capture_output=True, text=True, timeout=900,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertFalse((out / "stale.txt").exists())
            self.assertFalse((out / "runs" / "old-run.json").exists())
            self.assertEqual({p.stem for p in (out / "runs").glob("*.json")}, set(self.ids()))
            self.assertEqual({p.stem for p in (out / "vet").glob("*.json")}, set(self.ids()))
            self.assertEqual(len(list((out / "exports").glob("*/workbook.xlsx"))), 19)
            # Built content is equivalent to the committed snapshot except for vetting's generated_at.
            rebuilt = strict_load(out / "vet" / f"{WINNER}.json")
            committed = strict_load(STATIC / "vet" / f"{WINNER}.json")
            rebuilt.pop("generated_at")
            committed.pop("generated_at")
            self.assertEqual(rebuilt, committed)

    @staticmethod
    def ids():
        return [r["id"] for r in list_runs()]


if __name__ == "__main__":
    unittest.main(verbosity=2)
