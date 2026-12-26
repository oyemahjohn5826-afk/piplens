#!/usr/bin/env python3
"""Browser-context parity + export QA for the PipLens on-the-go engine.

Starts its own Vite dev server on a free alternate port (cwd = project root, existing
dist/ and local services are untouched), loads tests/engine/harness.html in headless
Chrome through Playwright, runs buildRunFromFile against the real fixtures in the page,
then validates the returned Blob bytes with openpyxl / csv.

Run:  python tests/engine/run_engine_tests.py [--port N] [--keep]
Logs: tests/engine/engine_qa.log, tests/engine/vite_engine.log
      tests/engine/engine_parity_report.json, tests/engine/artifacts/*
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import math
import os
import socket
import subprocess
import sys
import time
import urllib.request
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ARTIFACTS = HERE / "artifacts"
REPORT_PATH = HERE / "engine_parity_report.json"
LOG_PATH = HERE / "engine_qa.log"
VITE_LOG = HERE / "vite_engine.log"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
WIN_RUNS = ROOT / "public" / "static" / "runs"
WIN_EXPORTS = ROOT / "public" / "static" / "exports" / "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"

LINES: list[str] = []


def say(msg: str = "") -> None:
    print(msg, flush=True)
    LINES.append(msg)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_vite(port: int) -> subprocess.Popen:
    node = os.environ.get("NODE_EXE") or "node"
    vite_bin = ROOT / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite_bin.exists():
        raise SystemExit(f"vite not installed at {vite_bin}")
    log = open(VITE_LOG, "w", encoding="utf-8")
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(
        [node, str(vite_bin), "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
        cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=creationflags,
    )
    deadline = time.time() + 90
    url = f"http://127.0.0.1:{port}/tests/engine/harness.html"
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"vite exited early with {proc.returncode}; see {VITE_LOG}")
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.5)
    proc.terminate()
    raise SystemExit(f"vite did not start on port {port}; see {VITE_LOG}")


class RawFixtureHandler(SimpleHTTPRequestHandler):
    """Serves project files as raw bytes with CORS so Vite never transforms the MT5 HTML report."""

    def end_headers(self):  # noqa: N802
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass


def start_fixture_server() -> tuple[ThreadingHTTPServer, int]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(RawFixtureHandler, directory=str(ROOT)))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def stop_vite(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        # Kill the whole process tree we started (cmd children, if any).
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


def _finite_or_none(o):
    if isinstance(o, float) and not math.isfinite(o):
        return None
    if isinstance(o, dict):
        return {k: _finite_or_none(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite_or_none(v) for v in o]
    return o


def build_xml_oracle() -> Path:
    """Run the real Python backend on the XML fixture and save its payload (no stored snapshot exists for XML)."""
    sys.path.insert(0, str(ROOT))
    import ingest_mt5 as ing
    xml_path = ROOT / "tests" / "fixtures" / "roundtrip_positionid.xml"
    parsed = ing.parse_xml_report(xml_path)
    meta, odf, ddf = parsed["meta"], parsed["orders_df"], parsed["deals_df"]
    trades, diag = ing.reconstruct_trades(ddf, odf)
    balances = [t["balance_after"] for t in trades if t.get("balance_after") is not None]
    meta.setdefault("initial_deposit", 10000.0)
    meta.setdefault("currency", "USD")
    meta.setdefault("timeframe", "M1")
    meta["final_balance"] = round(float(balances[-1]), 2) if balances else float(meta["initial_deposit"])
    meta["deal_count"] = int(len(ddf))
    meta["order_count"] = int(len(odf))
    meta["closed_trade_count"] = len(trades)
    meta["first_deal"] = ing.iso(ddf.time.min())
    meta["last_deal"] = ing.iso(ddf.time.max())
    orders = ing._orders_json(odf)
    deals = ing._deals_json(ddf)
    analytics = ing.build_analytics(meta, orders, deals, trades, diag)
    payload = _finite_or_none({"metadata": meta, "orders": orders, "deals": deals, "trades": trades, "analytics": analytics})
    out = ARTIFACTS / "xml_oracle.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return out


def verify_csv(name: str, ours: bytes, expected: bytes) -> tuple[bool, str]:
    a = ours.decode("utf-8-sig")
    b = expected.decode("utf-8-sig")
    if a == b:
        return True, f"{name}: byte-identical after BOM ({len(a.splitlines()) - 1} data rows)"
    al, bl = a.split("\r\n"), b.split("\r\n")
    for i in range(max(len(al), len(bl))):
        x = al[i] if i < len(al) else "<missing>"
        y = bl[i] if i < len(bl) else "<missing>"
        if x != y:
            return False, f"{name}: first diff at line {i}: ours={x[:220]!r} expected={y[:220]!r}"
    return False, f"{name}: differs only in line endings"


def strip_excel_value(v):
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    return v


def verify_workbook(kind_dir: Path, xlsx_path: Path) -> list[tuple[bool, str]]:
    from openpyxl import load_workbook
    out: list[tuple[bool, str]] = []
    raw = xlsx_path.read_bytes()
    out.append((raw[:4] == b"PK\x03\x04", f"workbook: zip magic {raw[:4]!r}, {len(raw)} bytes"))
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        bad = zf.testzip()
        names = zf.namelist()
        out.append((bad is None, f"workbook: zip integrity {'ok' if bad is None else bad}; entries={len(names)}"))
        out.append(("xl/workbook.xml" in names, "workbook: has xl/workbook.xml"))
    ours = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    ref_path = WIN_EXPORTS / "workbook.xlsx"
    ref = load_workbook(ref_path, read_only=True, data_only=True)
    expected_sheets = ["Summary Metrics", "Monthly Returns", "Symbol Breakdown", "Full Cleaned Trade List"]
    out.append((list(ours.sheetnames) == expected_sheets, f"workbook: sheet names {ours.sheetnames}"))
    out.append((list(ours.sheetnames) == list(ref.sheetnames), "workbook: sheet order matches reference"))
    for sn in ours.sheetnames:
        a = ours[sn]
        b = ref[sn]
        if a.max_row != b.max_row or a.max_column != b.max_column:
            out.append((False, f"workbook[{sn}]: shape ours={a.max_row}x{a.max_column} ref={b.max_row}x{b.max_column}"))
            continue
        diffs = 0
        known = 0
        first = ""
        for ra, rb in zip(a.iter_rows(values_only=True), b.iter_rows(values_only=True)):
            for i, (va, vb) in enumerate(zip(ra, rb)):
                # Known: the reference workbook was built from the stored snapshot's enriched metadata; the
                # report itself has no Model row and current ingest_mt5.py says "Not specified in HTML report".
                if sn == "Summary Metrics" and i == 1 and len(ra) > 0 and ra[0] == "Modelling quality" \
                        and va == "Not specified in HTML report" and vb == "Every tick based on real ticks":
                    known += 1
                    continue
                va2, vb2 = strip_excel_value(va), strip_excel_value(vb)
                if isinstance(va2, float) and isinstance(vb2, float):
                    if va2 == vb2 or math.isclose(va2, vb2, rel_tol=1e-9, abs_tol=1e-9):
                        continue
                elif va2 == vb2:
                    continue
                diffs += 1
                if not first:
                    first = f"row~{ra[0] if ra else '?'} col{i}: ours={va!r} ref={vb!r}"
        out.append((diffs == 0, f"workbook[{sn}]: {a.max_row - 1} data rows, cell diffs={diffs} (known snapshot modeling_quality diffs={known}) {first}"))
        if sn == "Full Cleaned Trade List":
            out.append((a.max_row - 1 == 1101, f"workbook trades sheet: {a.max_row - 1} trade rows (expect 1101)"))
            out.append((a.cell(row=1, column=1).value == "seq" and a.max_column == 25, f"workbook trades sheet headers: first={a.cell(row=1,column=1).value} cols={a.max_column}"))
    ours.close()
    ref.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--keep", action="store_true", help="keep generated artifacts (they are always refreshed)")
    args = ap.parse_args()
    port = args.port or free_port()
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    proc = None
    fixture_srv = None
    failures: list[str] = []
    passed = 0
    try:
        oracle_path = build_xml_oracle()
        say(f"[driver] python XML oracle written: {oracle_path.name} ({oracle_path.stat().st_size} bytes)")
        proc = start_vite(port)
        fixture_srv, fixture_port = start_fixture_server()
        say(f"[driver] vite dev server up on http://127.0.0.1:{port} (pid {proc.pid}), cwd={ROOT}")
        say(f"[driver] raw fixture server up on http://127.0.0.1:{fixture_port}")
        from playwright.sync_api import sync_playwright
        page_logs: list[str] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--disable-gpu", "--no-sandbox"])
            page = browser.new_page()
            page.on("console", lambda msg: page_logs.append(f"[console.{msg.type}] {msg.text}"))
            page.on("pageerror", lambda exc: page_logs.append(f"[pageerror] {exc}"))
            page.goto(f"http://127.0.0.1:{port}/tests/engine/harness.html?fixtures=http://127.0.0.1:{fixture_port}", wait_until="domcontentloaded", timeout=120000)
            try:
                page.wait_for_function("() => window.__RESULT !== undefined", timeout=300000)
            except Exception as exc:
                say(f"[driver] harness did not finish: {exc}")
                say("[driver] page log:\n" + "\n".join(page_logs[-40:]))
                raise
            result = page.evaluate("() => window.__RESULT")
            exports = page.evaluate("() => window.__EXPORTS || []")
            browser.close()
        say("[driver] page console: " + (" | ".join(page_logs[-10:]) or "(quiet)"))
        REPORT_PATH.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        if result.get("fatal"):
            say("[driver] FATAL: " + str(result["fatal"])[:3000])
            return 1
        checks = result.get("checks", [])
        for c in checks:
            if c["ok"]:
                passed += 1
                say(f"PASS {c['name']}" + (f"  [{c['detail']}]" if c.get("detail") else ""))
            else:
                failures.append(f"{c['name']}: {c.get('detail', '')}")
                say(f"FAIL {c['name']}  [{c.get('detail', '')}]")
        for case_name, case in result.get("cases", {}).items():
            say(f"[case] {case_name}: trades={case.get('trades')} orders={case.get('orders')} deals={case.get('deals')} metrics={json.dumps(case.get('metrics'))}")
            for part, st in (case.get("compare") or {}).items():
                if st.get("totalDiffs"):
                    say(f"  diffs[{part}] total={st['totalDiffs']} tol={st.get('toleranceDiffs')} maxDelta={st.get('maxDelta')}")
                    for d in st.get("diffs", [])[:8]:
                        say(f"    {d['path']}: ours={d.get('actual')!r} ref={d.get('expected')!r}")
                if st.get("firstTolerance"):
                    say(f"  numeric tolerance diffs[{part}] count={st['toleranceDiffs']} first={st['firstTolerance'][:3]}")

        # ---- exports on disk ----
        by_kind = {e["kind"]: e for e in exports}
        for kind, e in by_kind.items():
            data = base64.b64decode(e["base64"])
            (ARTIFACTS / e["filename"]).write_bytes(data)
            say(f"[export] {kind}: {e['filename']} {len(data)} bytes type={e['type']}")
        ref_names = {"trades": "trades.csv", "summary": "summary.csv", "monthly": "monthly.csv", "symbols": "symbols.csv"}
        for kind, ref_name in ref_names.items():
            ok, msg = verify_csv(kind, base64.b64decode(by_kind[kind]["base64"]), (WIN_EXPORTS / ref_name).read_bytes())
            (say("PASS " + msg) if ok else failures.append(msg)); passed += int(ok)
            if not ok:
                say("FAIL " + msg)
        wb_checks = verify_workbook(ARTIFACTS, ARTIFACTS / by_kind["workbook"]["filename"])
        for ok, msg in wb_checks:
            (say("PASS " + msg) if ok else failures.append(msg))
            passed += int(ok)
            if not ok:
                say("FAIL " + msg)
        say(f"[driver] harness duration {result.get('durationMs')} ms")
    finally:
        stop_vite(proc)
        if fixture_srv is not None:
            fixture_srv.shutdown()
            fixture_srv.server_close()
        say(f"[driver] vite stopped; passed={passed} failed={len(failures)}")
        for f in failures:
            say("  FAILURE: " + f)
        LOG_PATH.write_text("\n".join(LINES) + "\n", encoding="utf-8")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
