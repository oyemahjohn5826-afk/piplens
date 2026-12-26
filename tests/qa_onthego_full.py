#!/usr/bin/env python3
"""Browser QA for the full on-the-go PipLens browser edition (dist-only, static server at /piplens/).

Serves ONLY the built static dist folder with Python's http.server (no FastAPI, no Vite/Node).
Covers: precomputed snapshot vetting with in-browser rerun, header upload of the real MT5 sample,
IndexedDB persistence, uploaded-run browser vetting with peers, in-browser Excel/CSV downloads
for uploaded and snapshot runs, reload persistence, unsupported-file error, standalone widget,
mobile 390px layout, and a strict network assertion (static GETs only, zero /api/).

Run after building with VITE_STATIC=1 and VITE_BASE=./ :
    $env:TEMP="$PWD\\.tmp"; $env:TMP=$env:TEMP; $env:VITE_STATIC="1"; $env:VITE_BASE="./"; npm run build:pages
    python tests/qa_onthego_full.py
Log: qa_onthego_full.log
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import threading
import time
import traceback
import urllib.parse
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from openpyxl import load_workbook
from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[1]
DIST = APP / "dist"
OUT = APP / "screenshots" / "onthego"
LOG_PATH = APP / "qa_onthego_full.log"
PREFIX = "/piplens"
WINNER = "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"
GOLD = "gold-liquidity-trend-ea-goldman-ssrn-3306817-ea-c24246"
SAMPLE = APP / "mt5_reports" / "sample_mt5_report.html"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EXPECTED_GATES = {
    "baseline": "PASS", "holdout": "PASS", "noise": "PASS", "random": "PASS",
    "delay": "FAIL", "monte_carlo": "PASS", "parameter_grid": "NEED DATA",
}
SHEETS = ["Summary Metrics", "Monthly Returns", "Symbol Breakdown", "Full Cleaned Trade List"]
TRADE_HEADER = ("seq,ticket,open_deal,close_deal,open_time,close_time,symbol,type,side,volume,open_price,"
                "close_price,stop_loss,take_profit,pips,points,duration_minutes,commission,swap,profit,"
                "net_profit,balance_after,model,exit_reason,comment")
SUMMARY_HEADER = "metric,value,unit"
MONTHLY_HEADER = "month,net,return_pct,trades,wins,win_rate,start_balance,end_balance"
SYMBOL_HEADER = ("symbol,trades,long,short,wins,losses,win_rate,net_profit,pips,profit_factor,"
                 "gross_profit,gross_loss")
UPLOADED_PREFIX = "web-"

IDB_STATS_JS = """async () => {
  const db = await new Promise((res, rej) => { const r = indexedDB.open('piplens-browser-edition', 1); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
  const rows = await new Promise((res, rej) => { const r = db.transaction('runs', 'readonly').objectStore('runs').getAll(); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
  db.close();
  return rows.map(run => ({
    id: run.id, name: run.name, trades: run.trades ? run.trades.length : null,
    net: run.analytics && run.analytics.metrics ? run.analytics.metrics.net_profit : null,
    pf: run.analytics && run.analytics.metrics ? run.analytics.metrics.profit_factor : null,
    monthly: run.analytics && run.analytics.monthly ? run.analytics.monthly.length : null,
    symbols: run.analytics && run.analytics.by_symbol ? run.analytics.by_symbol.length : null,
    keys: Object.keys(run).sort(),
  }));
}"""

CHECKS: list[str] = []
LOG_LINES: list[str] = []
REQUESTS: list[dict] = []
ERRORS: list[str] = []
PORT: int = 0
SNAPSHOT_WINNER: dict = {}
PEER_IDS: list[str] = []


def log(line: str) -> None:
    print(line, flush=True)
    LOG_LINES.append(line)


def ok(label: str) -> None:
    CHECKS.append(label)
    log(f"PASS {label}")


class DistHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def translate_path(self, path):
        clean = urllib.parse.urlsplit(path).path
        if clean == PREFIX or clean.startswith(PREFIX + "/"):
            rel = clean[len(PREFIX):] or "/"
            return super().translate_path(rel)
        return str(DIST / "__not_found__")

    def log_message(self, format, *args):
        pass


def make_recorder(label: str):
    def on_request(request):
        REQUESTS.append({"ctx": label, "method": request.method, "url": request.url, "type": request.resource_type})
    return on_request


def attach_errors(page, label: str) -> None:
    page.on("pageerror", lambda e: ERRORS.append(f"{label} PAGEERROR {e}"))
    page.on("console", lambda m: ERRORS.append(f"{label} CONSOLE {m.text}")
            if m.type == "error" and "favicon" not in m.text.lower() else None)


def requests_for(ctx_label: str) -> list[dict]:
    return [r for r in REQUESTS if r["ctx"] == ctx_label]


def requests_paths(ctx_label: str) -> list[str]:
    return [urllib.parse.urlsplit(r["url"]).path for r in requests_for(ctx_label)]


def wait_for_vetting(page) -> None:
    page.wait_for_selector("article.vet-gate", timeout=120000)
    page.wait_for_function("document.querySelectorAll('article.vet-gate').length === 7", timeout=30000)


def wait_vet_button_idle(page) -> None:
    page.wait_for_function(
        "() => { const b = document.querySelector('form[aria-label=\"Vetting parameters form\"] button[type=submit]'); return !!b && !b.disabled; }",
        timeout=120000)


def gate_statuses(page) -> dict:
    return page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('article.vet-gate')].map(e => [e.getAttribute('data-gate-id'), "
        "e.querySelector('.vet-status').innerText.trim()]))")


def verdict_counts(page) -> list[str]:
    return page.locator('[data-testid="vet-verdict"] .vet-count-box b').all_inner_texts()


def assert_default_winner_report(page, label: str) -> None:
    assert page.locator('[data-testid="vet-verdict"]').get_attribute("data-verdict") == "REJECT"
    assert "REJECT" in page.locator('[data-testid="vet-verdict"]').inner_text()
    assert "Not live approval" in page.locator('[data-testid="vet-verdict"]').inner_text()
    counts = verdict_counts(page)
    assert counts == ["5", "1", "1", "7"], counts
    statuses = gate_statuses(page)
    assert list(statuses) == list(EXPECTED_GATES), statuses
    for gate_id, pill in EXPECTED_GATES.items():
        assert statuses[gate_id] == pill, (gate_id, statuses[gate_id], pill)
    headline = "\n".join(page.locator(".vet-metrics .metric-tile").all_inner_texts())
    for needle in ["Worst noise net", "+$493,379", "Holdout PF", "10.42×", "Random percentile", "100.0%",
                   "MC profit probability", "return-compounded from initial deposit", "Worst path +$22,428",
                   "ruin 0.0%", "Parameter settings", "3 / 49", "100.0% profitable"]:
        assert needle.lower() in headline.lower(), (needle, headline)
    charts = page.locator(".vet-chart")
    assert charts.count() == 2, charts.count()
    for i in range(2):
        chart = charts.nth(i)
        assert chart.locator(".recharts-wrapper").count() == 1, i
        assert chart.locator("svg.recharts-surface").count() == 1, i
        bars = chart.locator(".recharts-rectangle, path.recharts-rectangle, .recharts-bar-rectangle").count()
        assert bars > 0, (i, "no histogram bars rendered")
    body = page.locator("main").inner_text()
    for phrase in ["What this does not prove", "No bar/tick replay", "Late-fill is a proxy",
                   "No true random-entry benchmark", "No live approval"]:
        assert phrase in body, phrase
    ok(f"{label}: REJECT 5/1/1 of 7 gates, expected status pills, default headlines, both histograms and caveats")


def scroll_width(page) -> dict:
    return page.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth})")


def assert_no_overflow(page, label: str) -> dict:
    box = scroll_width(page)
    assert box["sw"] <= box["iw"] + 1 and box["bw"] <= box["iw"] + 1, (label, box)
    return box


def download_from(page, locator, dest: Path) -> tuple[Path, str]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with page.expect_download(timeout=180000) as info:
        locator.click()
    download = info.value
    name = download.suggested_filename
    download.save_as(str(dest))
    return dest, name


def csv_rows(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    assert raw[:3] == b"\xef\xbb\xbf", f"{path.name}: missing UTF-8 BOM"
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))


def verify_workbook(path: Path, stats: dict, label: str) -> None:
    data = path.read_bytes()
    assert data[:4] == b"PK\x03\x04", (label, data[:8])
    assert len(data) > 100_000, (label, len(data))
    with zipfile.ZipFile(path) as zf:
        assert zf.testzip() is None, label
        assert "xl/workbook.xml" in zf.namelist(), label
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        names = list(workbook.sheetnames)
        assert names == SHEETS, (label, names)
        rows = {name: workbook[name].max_row for name in names}
    finally:
        workbook.close()
    expected = {
        "Summary Metrics": 60,  # header + 9 metadata rows + 50 summary rows
        "Monthly Returns": stats["monthly"] + 1,
        "Symbol Breakdown": stats["symbols"] + 1,
        "Full Cleaned Trade List": stats["trades"] + 1,
    }
    assert rows == expected, (label, rows, expected)
    ok(f"{label}: workbook {len(data):,} B, valid PK zip, sheets {names}, rows {rows}")


def verify_all_exports(page, run_id: str, stats: dict, label: str) -> None:
    """Click all five browser download buttons on the Excel tab and validate their content."""
    # Excel workbook
    wb_path = OUT / f"{label}_workbook.xlsx"
    _, wb_name = download_from(page, page.locator("button", has_text="Download Excel workbook"), wb_path)
    assert wb_name == f"{run_id}.xlsx", (label, wb_name)
    verify_workbook(wb_path, stats, label)

    # Trades CSV (hero button)
    trades_path = OUT / f"{label}_trades.csv"
    _, trades_name = download_from(page, page.locator("button", has_text="Download trades CSV"), trades_path)
    assert trades_name == f"{run_id}_trades.csv", (label, trades_name)
    rows = csv_rows(trades_path)
    assert rows[0] == TRADE_HEADER.split(","), (label, rows[0][:5])
    assert len(rows) == stats["trades"] + 1, (label, len(rows), stats["trades"])
    assert trades_path.stat().st_size > 100_000, (label, trades_path.stat().st_size)
    ok(f"{label}: trades CSV {trades_path.stat().st_size:,} B, 25-column header, {len(rows) - 1} data rows")

    # Summary CSV (Summary Metrics card)
    summary_path = OUT / f"{label}_summary.csv"
    _, summary_name = download_from(page, page.locator("button", has_text="Summary CSV"), summary_path)
    assert summary_name == f"{run_id}_summary.csv", (label, summary_name)
    rows = csv_rows(summary_path)
    assert rows[0] == SUMMARY_HEADER.split(","), (label, rows[0])
    assert len(rows) == 51, (label, len(rows))
    assert any(r[0] == "Total net profit" and r[1] == "870322.98" for r in rows[1:]), label

    # Monthly CSV (Monthly Returns card)
    monthly_path = OUT / f"{label}_monthly.csv"
    monthly_card = page.locator(".card", has_text="Monthly Returns")
    _, monthly_name = download_from(page, monthly_card.get_by_role("button", name="CSV", exact=True), monthly_path)
    assert monthly_name == f"{run_id}_monthly_returns.csv", (label, monthly_name)
    rows = csv_rows(monthly_path)
    assert rows[0] == MONTHLY_HEADER.split(","), (label, rows[0])
    assert len(rows) == stats["monthly"] + 1, (label, len(rows), stats["monthly"])

    # Symbol CSV (Symbol Breakdown card)
    symbols_path = OUT / f"{label}_symbols.csv"
    symbols_card = page.locator(".card", has_text="Symbol Breakdown")
    _, symbols_name = download_from(page, symbols_card.get_by_role("button", name="CSV", exact=True), symbols_path)
    assert symbols_name == f"{run_id}_symbol_breakdown.csv", (label, symbols_name)
    rows = csv_rows(symbols_path)
    assert rows[0] == SYMBOL_HEADER.split(","), (label, rows[0])
    assert len(rows) == stats["symbols"] + 1, (label, len(rows), stats["symbols"])
    ok(f"{label}: summary/monthly/symbols CSVs valid (51 / {stats['monthly'] + 1} / {stats['symbols'] + 1} lines)")


def desktop_flow(browser) -> None:
    ctx = browser.new_context(viewport={"width": 1600, "height": 1100}, accept_downloads=True)
    ctx.on("request", make_recorder("DESKTOP"))
    page = ctx.new_page()
    page.set_default_timeout(120000)
    attach_errors(page, "DESKTOP")

    # ------------------------------------------------------------------ snapshot vetting
    page.goto(f"http://127.0.0.1:{PORT}{PREFIX}/?run={WINNER}&tab=vetting", wait_until="domcontentloaded")
    wait_for_vetting(page)
    page.wait_for_timeout(800)

    body = page.locator("body").inner_text()
    pill = page.locator(".local-pill").inner_text().lower()
    assert "online edition" in pill and "saved on this device" in pill, pill
    lower_body = body.lower()
    assert "browser edition · uploads saved on this device · no server required" in lower_body, "footer copy missing"
    assert "read-only" not in lower_body and "downloads only" not in lower_body, "stale read-only copy present"
    import_btn = page.get_by_role("button", name="Import report", exact=True)
    assert import_btn.is_visible() and import_btn.is_enabled(), "Import report missing in static mode"
    assert page.locator('input[data-testid="import-file"]').count() == 1, "header file input missing"
    assert page.locator("select.run-select option").count() == 20, "fresh context should show 20 snapshot runs"
    assert "20 snapshot + 0 uploaded" in body, "run count line should read 20 snapshot + 0 uploaded"
    ok("Static chrome: online-edition badge, browser-edition footer, visible Import report + file input, "
       "20 snapshot + 0 uploaded, no read-only copy")

    assert_default_winner_report(page, "Winner snapshot precomputed")

    form = page.locator('form[aria-label="Vetting parameters form"]')
    assert form.count() == 1 and form.is_visible(), "vetting form missing in static mode"
    assert page.get_by_role("button", name="Run vetting", exact=True).is_visible(), "Run vetting missing"
    assert page.locator("[id^=vet-param-]").count() == 11, "expected all 11 stress parameter inputs"
    assert page.locator('[data-testid="vet-static-notice"]').count() == 0, "old read-only notice still present"
    note = page.locator('[data-testid="vet-browser-note"]')
    assert note.count() == 1 and note.is_visible(), "browser vetting note missing"
    note_text = note.inner_text()
    for phrase in ["Vetting runs in your browser", "deterministic seed", "may differ slightly from the Python local edition",
                   "gates and report-only limits are the same", "Uploaded runs stay on this device"]:
        assert phrase in note_text, (phrase, note_text)
    ok("Vetting policy form enabled in static mode (11 inputs + Run vetting), browser note shown, old read-only notice gone")

    holdout = page.get_by_label(re.compile(r"^Holdout %"))
    assert holdout.input_value() == "20", holdout.input_value()
    holdout.fill("25")
    t0 = time.time()
    page.get_by_role("button", name="Run vetting", exact=True).click()
    page.wait_for_function(
        "() => { const el = document.querySelector('[data-gate-id=\"holdout\"]'); return !!el && el.innerText.includes('275 trades'); }",
        timeout=180000)
    wait_vet_button_idle(page)
    elapsed = time.time() - t0
    page.wait_for_timeout(300)
    holdout_text = page.locator('[data-gate-id="holdout"]').inner_text()
    assert "Retrospective holdout" in holdout_text and "275 trades" in holdout_text, holdout_text[:400]
    assert "last 25%" in holdout_text, holdout_text[:300]
    assert page.locator('[data-gate-id="holdout"] .vet-status').inner_text().strip() == "PASS"
    assert holdout.input_value() == "25"
    statuses = gate_statuses(page)
    assert statuses == EXPECTED_GATES, statuses
    assert verdict_counts(page) == ["5", "1", "1", "7"], verdict_counts(page)
    headline = "\n".join(page.locator(".vet-metrics .metric-tile").all_inner_texts())
    assert "275 trades" in headline and "retrospective last 25%" in headline, headline
    ok(f"Snapshot winner re-vetted in-browser after Holdout % -> 25 ({elapsed:.1f}s): 275 holdout trades, "
       "REJECT 5/1/1, statuses unchanged")

    dl_path = OUT / "vetting_snapshot_25.json"
    _, dl_name = download_from(page, page.get_by_role("button", name="Download JSON", exact=True), dl_path)
    assert dl_name == f"piplens-vetting-{WINNER}.json", dl_name
    raw = dl_path.read_text(encoding="utf-8")
    assert "NaN" not in raw and "Infinity" not in raw
    snap_vet = json.loads(raw)
    assert snap_vet["version"] == "0.3.0" and snap_vet["total"] == 7 and len(snap_vet["gates"]) == 7
    assert snap_vet["verdict"] == "REJECT" and snap_vet["passed"] == 5 and snap_vet["failed"] == 1 and snap_vet["insufficient"] == 1
    assert snap_vet["config"]["holdout_pct"] == 25, snap_vet["config"].get("holdout_pct")
    assert snap_vet["gates"][1]["id"] == "holdout"
    assert snap_vet["gates"][1]["holdout"]["trades"] == 275
    assert snap_vet["gates"][1]["train"]["trades"] == 826
    assert snap_vet["run"]["id"] == WINNER
    ok(f"Download JSON from browser-recomputed snapshot report: {dl_path.stat().st_size:,} B, 7 gates, holdout_pct 25, 275 holdout trades")

    # ------------------------------------------------------------------ header upload -> IndexedDB
    page.get_by_role("button", name="Overview", exact=True).click()
    page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Performance curve') === true")
    t0 = time.time()
    page.set_input_files('input[data-testid="import-file"]', str(SAMPLE))
    page.wait_for_function(
        "() => { const s = document.querySelector('select.run-select'); return !!s && s.value.startsWith('web-'); }",
        timeout=180000)
    upload_elapsed = time.time() - t0
    uploaded_id = page.locator("select.run-select").input_value()
    assert uploaded_id.startswith(UPLOADED_PREFIX), uploaded_id
    assert uploaded_id == "web-tn-master-rebuild-v1-11-sample-mt5-report-5e4449b3", uploaded_id
    page.wait_for_function(
        "() => document.querySelector('main')?.innerText.includes('$870,322.98') === true", timeout=60000)
    page.wait_for_function(
        "() => document.querySelector('nav.tabs-row button.tab-button.active')?.innerText.trim() === 'Overview'", timeout=30000)
    main_text = page.locator("main").inner_text()
    assert "$870,322.98" in main_text, "net profit $870,322.98 not shown"
    assert "1,101" in main_text, "1,101 trades not shown"
    assert "4.29" in main_text, "PF 4.29 not shown"
    notice = page.locator('[data-testid="import-notice"]')
    assert notice.is_visible(), "import success notice missing"
    notice_text = notice.inner_text()
    assert "Imported" in notice_text and "1,101 closed trades saved in this browser" in notice_text, notice_text
    assert "Uploaded on this device" in page.locator("header").inner_text(), "uploaded label missing in header"
    options = page.locator("select.run-select option").count()
    assert options == 21, options
    count_line = page.locator("select.run-select + div").inner_text()
    assert "20 snapshot + 1 uploaded" in count_line, count_line
    assert "sample_mt5_report.html" in count_line, count_line
    ok(f"Header upload -> selected {uploaded_id} in {upload_elapsed:.1f}s; Overview shows 1,101 trades / "
       "$870,322.98 / PF 4.29; success notice; 20 snapshot + 1 uploaded; header uploaded label")

    idb_rows = page.evaluate(IDB_STATS_JS)
    assert len(idb_rows) == 1, idb_rows
    stored = idb_rows[0]
    assert stored["id"] == uploaded_id
    assert stored["trades"] == 1101, stored
    assert abs(stored["net"] - 870322.98) < 0.001, stored
    assert abs(stored["pf"] - 4.29) < 0.001, stored
    assert stored["monthly"] == 47 and stored["symbols"] == 1, stored
    for key in ["id", "name", "source_name", "source_format", "sha256", "ingested_at", "metadata", "analytics", "trades", "orders", "deals"]:
        assert key in stored["keys"], (key, stored["keys"])
    stats = {"trades": stored["trades"], "monthly": stored["monthly"], "symbols": stored["symbols"]}
    ok(f"IndexedDB piplens-browser-edition/runs holds full uploaded payload: id {stored['id']}, 1,101 trades, net "
       f"$870,322.98, PF 4.29, 47 months, 1 symbol, keys {stored['keys']}")

    # ------------------------------------------------------------------ uploaded-run browser vetting
    t0 = time.time()
    page.get_by_role("button", name="Vetting", exact=True).click()
    wait_for_vetting(page)
    wait_vet_button_idle(page)
    vet_elapsed = time.time() - t0
    page.wait_for_timeout(400)
    verdict = page.locator('[data-testid="vet-verdict"]')
    assert verdict.get_attribute("data-verdict") == "REJECT"
    assert "Not live approval" in verdict.inner_text()
    assert verdict_counts(page) == ["5", "1", "1", "7"], verdict_counts(page)
    statuses = gate_statuses(page)
    assert statuses == EXPECTED_GATES, statuses
    assert page.locator('[data-testid="vet-uploaded-label"]').inner_text().strip() == "Uploaded on this device"
    assert page.locator('[data-testid="vet-browser-note"]').is_visible()
    assert page.locator('form[aria-label="Vetting parameters form"]').count() == 1
    grid_text = page.locator('[data-gate-id="parameter_grid"]').inner_text()
    assert "Only 3 distinct stored setting(s)" in grid_text, grid_text[:500]
    assert "49 are required" in grid_text and "NEED DATA" in grid_text, grid_text[:500]
    assert "3/3 available settings are profitable (100.00%)" in grid_text, grid_text[:700]
    assert "Never fabricate or copy peers" in page.locator("main").inner_text(), "next-steps caveat missing"
    assert page.locator('[data-gate-id="parameter_grid"] .vet-mini-table tbody tr').count() == 2, "expected 2 distinct peer rows"
    headline = "\n".join(page.locator(".vet-metrics .metric-tile").all_inner_texts())
    for label in ["Worst noise net", "Holdout PF", "Random percentile", "MC profit probability",
                  "return-compounded from initial deposit", "Parameter settings", "3 / 49", "100.0% profitable"]:
        assert label.lower() in headline.lower(), (label, headline)
    # The TS PRNG samples differ from Python by design (worst noise net / worst MC path differ);
    # gate statuses above are the shared contract and stay identical.
    holdout_text = page.locator('[data-gate-id="holdout"]').inner_text()
    assert "220 trades" in holdout_text, holdout_text[:300]
    ok(f"Uploaded run Vetting computed in browser ({vet_elapsed:.1f}s): REJECT 5/1/1, all 7 gates, parameter grid "
       "3 settings / 49 required (2 peer rows incl. snapshot peers), uploaded label + browser note + form")

    holdout = page.get_by_label(re.compile(r"^Holdout %"))
    assert holdout.input_value() == "20", holdout.input_value()
    holdout.fill("25")
    page.get_by_role("button", name="Run vetting", exact=True).click()
    page.wait_for_function(
        "() => { const el = document.querySelector('[data-gate-id=\"holdout\"]'); return !!el && el.innerText.includes('275 trades'); }",
        timeout=180000)
    wait_vet_button_idle(page)
    page.wait_for_timeout(300)
    holdout_text = page.locator('[data-gate-id="holdout"]').inner_text()
    assert "last 25%" in holdout_text and "275 trades" in holdout_text, holdout_text[:400]
    assert page.locator('[data-gate-id="holdout"] .vet-status').inner_text().strip() == "PASS"
    assert verdict_counts(page) == ["5", "1", "1", "7"] and gate_statuses(page) == EXPECTED_GATES
    assert holdout.input_value() == "25"
    headline = "\n".join(page.locator(".vet-metrics .metric-tile").all_inner_texts())
    assert "275 trades" in headline and "retrospective last 25%" in headline, headline
    assert "3 / 49" in headline, "parameter grid should be unchanged after another browser run"
    ok("Uploaded run custom Vetting: Holdout % 25 -> 275 holdout trades, REJECT 5/1/1, same gate statuses")

    dl_path = OUT / "vetting_uploaded_25.json"
    _, dl_name = download_from(page, page.get_by_role("button", name="Download JSON", exact=True), dl_path)
    assert dl_name == f"piplens-vetting-{uploaded_id}.json", dl_name
    raw = dl_path.read_text(encoding="utf-8")
    assert "NaN" not in raw and "Infinity" not in raw
    uploaded_vet = json.loads(raw)
    assert uploaded_vet["version"] == "0.3.0" and uploaded_vet["total"] == 7 and len(uploaded_vet["gates"]) == 7
    assert uploaded_vet["verdict"] == "REJECT" and uploaded_vet["passed"] == 5 and uploaded_vet["failed"] == 1 and uploaded_vet["insufficient"] == 1
    assert uploaded_vet["run"]["id"] == uploaded_id and uploaded_vet["run"]["strategy"] == "TN_Master_Rebuild_v1_11"
    assert uploaded_vet["config"]["holdout_pct"] == 25
    assert [g["id"] for g in uploaded_vet["gates"]] == list(EXPECTED_GATES)
    assert uploaded_vet["gates"][1]["holdout"]["trades"] == 275 and uploaded_vet["gates"][1]["train"]["trades"] == 826
    assert uploaded_vet["gates"][6]["available_count"] == 3 and uploaded_vet["gates"][6]["required_grid_size"] == 49
    assert uploaded_vet["evidence_level"] == "report-only"
    ok(f"Download JSON from uploaded browser-vetted run: {dl_path.stat().st_size:,} B, 7 gates, run id {uploaded_id}, holdout 25 -> 275")

    page.screenshot(path=str(OUT / "vetting_uploaded.png"), full_page=True, animations="disabled", timeout=120000)

    # ------------------------------------------------------------------ Excel tab static: uploaded run
    page.get_by_role("button", name="Excel", exact=True).click()
    page.wait_for_function("() => document.querySelector('main')?.innerText.toLowerCase().includes('excel & csv export') === true")
    page.wait_for_timeout(400)
    excel_text = page.locator("main").inner_text()
    note = page.locator('[data-testid="excel-browser-note"]')
    assert note.count() == 1 and note.is_visible()
    note_text = note.inner_text()
    assert "parsed in your browser and saved only in this browser" in note_text, note_text
    assert "Nothing is uploaded to a server" in note_text, note_text
    assert "Drop-folder ingestion" not in excel_text and "watch_reports.py" not in excel_text, "local-only panel leaked into static Excel"
    assert "downloads only" not in excel_text.lower() and "read-only" not in excel_text.lower()
    assert page.locator('[data-testid="excel-uploaded-label"]').inner_text().strip() == "Uploaded on this device"
    assert page.locator('input[data-testid="excel-import-file"]').count() == 1, "Excel browser upload file input missing"
    assert page.get_by_role("button", name="Click to choose a report", exact=False).count() >= 1, "Excel upload button missing"
    assert page.locator("main a[href*='/api/']").count() == 0, "static Excel still links to /api/"
    ok("Static Excel for uploaded run: honest browser note + upload card, no local-only watcher panel, no /api links, uploaded label")

    verify_all_exports(page, uploaded_id, stats, "uploaded")

    # Excel browser upload again (same sample -> same id, overwrite not duplicate)
    page.set_input_files('input[data-testid="excel-import-file"]', str(SAMPLE))
    excel_msg = page.locator('[data-testid="excel-import-msg"]')
    excel_msg.wait_for(state="visible", timeout=180000)
    page.wait_for_function(
        "() => { const el = document.querySelector('[data-testid=\"excel-import-msg\"]'); return !!el && el.innerText.includes('saved on this device'); }",
        timeout=180000)
    msg_text = excel_msg.inner_text()
    assert "Imported" in msg_text and "saved on this device" in msg_text, msg_text
    assert page.locator("select.run-select").input_value() == uploaded_id, "Excel upload should select the imported run"
    assert page.locator("select.run-select option").count() == 21, "re-importing the same file must not duplicate the run"
    idb_rows = page.evaluate(IDB_STATS_JS)
    assert len(idb_rows) == 1 and idb_rows[0]["id"] == uploaded_id, idb_rows
    ok("Excel tab browser upload works in static mode: same helper, message shown, uploaded run selected, same id overwritten (still 1 stored run, 21 selector options)")

    # ------------------------------------------------------------------ Excel tab static: snapshot run via browser downloads
    page.select_option("select.run-select", WINNER)
    page.wait_for_function(
        "() => document.querySelector('h1')?.innerText.includes('Thai Ninja Master v1.11') === true", timeout=60000)
    page.wait_for_function(
        "() => document.querySelector('main')?.innerText.toLowerCase().includes('download excel workbook') === true")
    page.wait_for_timeout(300)
    assert page.locator('[data-testid="excel-uploaded-label"]').count() == 0, "snapshot run must not show uploaded label"
    assert page.locator('input[data-testid="excel-import-file"]').count() == 1, "snapshot Excel should still offer browser upload"
    snap_stats = {
        "trades": len(SNAPSHOT_WINNER["trades"]),
        "monthly": len(SNAPSHOT_WINNER["analytics"]["monthly"]),
        "symbols": len(SNAPSHOT_WINNER["analytics"]["by_symbol"]),
    }
    assert snap_stats == {"trades": 1101, "monthly": 47, "symbols": 1}, snap_stats
    verify_all_exports(page, WINNER, snap_stats, "snapshot")
    ok(f"Snapshot run Excel: all five browser-built downloads work for the prebuilt snapshot run "
       f"(trades {snap_stats['trades']}, months {snap_stats['monthly']})")

    # ------------------------------------------------------------------ reload persistence (same context)
    page.select_option("select.run-select", uploaded_id)
    page.wait_for_function(
        "() => document.querySelector('h1')?.innerText.includes('TN Master Rebuild') === true", timeout=60000)
    page.get_by_role("button", name="Overview", exact=True).click()
    page.wait_for_function("() => document.querySelector('main')?.innerText.includes('$870,322.98') === true", timeout=60000)
    assert f"run={uploaded_id}" in page.url, page.url
    page.reload(wait_until="domcontentloaded")
    page.wait_for_function(
        "() => document.querySelector('select.run-select')?.value.startsWith('web-') === true", timeout=90000)
    page.wait_for_function("() => document.querySelector('main')?.innerText.includes('$870,322.98') === true", timeout=60000)
    assert page.locator("select.run-select").input_value() == uploaded_id, "selected uploaded run lost after reload"
    assert page.locator("select.run-select option").count() == 21
    assert "20 snapshot + 1 uploaded" in page.locator("select.run-select + div").inner_text()
    assert page.evaluate("localStorage.getItem('piplens.run')") == uploaded_id
    assert "Uploaded on this device" in page.locator("header").inner_text()
    assert page.locator('[data-testid="import-notice"]').count() == 0, "success notice should not reappear after reload"
    ok(f"Reload in same browser context: uploaded run {uploaded_id} loads from IndexedDB again, still selected, "
       "selector still 20 snapshot + 1 uploaded, localStorage remembers it")

    # ------------------------------------------------------------------ unsupported file -> readable error
    bad = OUT / "not_a_report.txt"
    bad.write_text("this is not an MT5 report", encoding="utf-8")
    page.set_input_files('input[data-testid="import-file"]', str(bad))
    alert = page.locator('[data-testid="app-error"]')
    alert.wait_for(state="visible", timeout=30000)
    alert_text = alert.inner_text()
    assert "Unsupported file type" in alert_text and "MT5 Strategy Tester report" in alert_text, alert_text
    assert page.locator("select.run-select option").count() == 21, "failed import must not add a run"
    assert page.locator("select.run-select").input_value() == uploaded_id, "failed import must not change selection"
    page.get_by_role("button", name="Dismiss error", exact=True).click()
    assert page.locator('[data-testid="app-error"]').count() == 0, "error alert did not dismiss"
    ok(f"Unsupported .txt upload shows a readable alert and keeps the run list/selection intact: {alert_text[:120]!r}")

    # ------------------------------------------------------------------ standalone widget with uploaded id
    widget = ctx.new_page()
    widget.set_default_timeout(120000)
    attach_errors(widget, "WIDGET_UPLOADED")
    widget.goto(f"http://127.0.0.1:{PORT}{PREFIX}/?run={uploaded_id}&widget=equity", wait_until="domcontentloaded")
    widget.wait_for_function("() => document.body.innerText.includes('PIPLENS · EQUITY WIDGET')", timeout=90000)
    widget.wait_for_function("() => document.body.innerText.toLowerCase().includes('piplens browser widget')", timeout=90000)
    widget_text = widget.locator("body").inner_text()
    widget_low = widget_text.lower()
    assert "tn_master_rebuild_v1_11" in widget_low and "net profit" in widget_low, widget_text[:300]
    assert "$870,323" in widget_text, widget_text[:300]
    assert widget.locator("h1").count() == 0, "standalone widget should not render the full app chrome"
    widget.screenshot(path=str(OUT / "widget_uploaded.png"), full_page=True, animations="disabled")
    widget.close()
    desktop_paths = requests_paths("DESKTOP")
    assert not any(("/static/runs/" in p or "/static/vet/" in p) and "web-" in p for p in desktop_paths), \
        "uploaded run must load from IndexedDB, never from static files"
    ok("Standalone widget URL works for the uploaded run id (loaded from IndexedDB, browser widget footer, no app chrome)")

    ctx.close()
    paths = requests_paths("DESKTOP")
    assert f"{PREFIX}/static/runs.json" in paths
    assert f"{PREFIX}/static/runs/{WINNER}.json" in paths and f"{PREFIX}/static/vet/{WINNER}.json" in paths
    assert any(re.search(r"/assets/index-[^/]+\.js$", p) for p in paths), "main JS asset not requested"
    for chunk, label in [("importFlow-", "importFlow"), ("browserVetting-", "browserVetting"), ("exports-", "exports")]:
        assert any(re.search(rf"/assets/{chunk}[^/]+\.js$", p) for p in paths), f"lazy chunk {label} not requested"
    for peer_id in PEER_IDS:
        assert f"{PREFIX}/static/runs/{peer_id}.json" in paths, f"peer payload not fetched for browser vetting: {peer_id}"
    assert PEER_IDS and len(PEER_IDS) == 2, PEER_IDS
    assert not any("/static/exports/" in p for p in paths), "static Excel should no longer fetch prebuilt /static/exports files"
    ok(f"Desktop network: {len(requests_for('DESKTOP'))} static GETs only, 0 /api/, 0 /static/exports/, browser-vetting "
       f"fetched exactly the peer payloads {PEER_IDS}")


def mobile_flow(browser) -> None:
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
    ctx.on("request", make_recorder("MOBILE"))
    page = ctx.new_page()
    page.set_default_timeout(120000)
    attach_errors(page, "MOBILE")
    page.goto(f"http://127.0.0.1:{PORT}{PREFIX}/?run={WINNER}&tab=overview", wait_until="domcontentloaded")
    page.wait_for_selector("select.run-select", timeout=90000)
    page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Performance curve') === true", timeout=60000)
    page.wait_for_timeout(900)
    pill = page.locator(".local-pill").inner_text().lower()
    assert "online edition" in pill and "saved on this device" in pill, pill
    assert page.get_by_role("button", name="Import report", exact=True).is_visible(), "Import report not visible on mobile"
    assert page.locator('input[data-testid="import-file"]').count() == 1
    assert "20 snapshot + 0 uploaded" in page.locator("body").inner_text()
    box = assert_no_overflow(page, "mobile overview")
    page.screenshot(path=str(OUT / "mobile_overview.png"), full_page=False, animations="disabled")
    ok(f"Mobile 390px Overview: Import report visible, online badge, no horizontal overflow {box}")

    page.get_by_role("button", name="Vetting", exact=True).click()
    wait_for_vetting(page)
    wait_vet_button_idle(page)
    page.wait_for_timeout(700)
    assert page.locator('form[aria-label="Vetting parameters form"]').is_visible(), "vetting form hidden on mobile static"
    assert page.get_by_role("button", name="Run vetting", exact=True).is_visible(), "Run vetting missing on mobile static"
    assert page.locator('[data-testid="vet-browser-note"]').is_visible()
    assert verdict_counts(page) == ["5", "1", "1", "7"]
    box = assert_no_overflow(page, "mobile vetting")
    page.screenshot(path=str(OUT / "mobile_vetting.png"), full_page=False, animations="disabled")
    ok(f"Mobile 390px Vetting: form + Run vetting + verdict render, no horizontal overflow {box}")

    page.get_by_role("button", name="Excel", exact=True).click()
    page.wait_for_function("() => document.querySelector('main')?.innerText.toLowerCase().includes('excel & csv export') === true")
    page.wait_for_timeout(700)
    assert page.locator('[data-testid="excel-browser-note"]').is_visible()
    assert page.locator('input[data-testid="excel-import-file"]').count() == 1
    text = page.locator("main").inner_text()
    assert "Import a report in your browser" in text and "Click to choose a report" in text, "Excel browser upload missing on mobile"
    assert "Drop-folder ingestion" not in text
    box = assert_no_overflow(page, "mobile excel")
    page.screenshot(path=str(OUT / "mobile_excel.png"), full_page=False, animations="disabled")
    ok(f"Mobile 390px Excel: browser upload card + note visible, no local watcher panel, no horizontal overflow {box}")

    ctx.close()
    mreqs = requests_for("MOBILE")
    assert mreqs and all(r["method"] == "GET" for r in mreqs)
    ok(f"Mobile network: {len(mreqs)} static GETs only, 0 /api/")


def assert_global_network() -> None:
    assert REQUESTS, "no requests recorded"
    for r in REQUESTS:
        parts = urllib.parse.urlsplit(r["url"])
        if parts.scheme in ("http", "https"):
            assert parts.hostname == "127.0.0.1", f"non-local host requested: {r['url']}"
            assert parts.port == PORT, f"request left the static QA server: {r['url']}"
            assert parts.path.startswith(PREFIX + "/"), f"request outside {PREFIX}/: {r['url']}"
            assert not parts.path.startswith("/api/") and "/api/" not in parts.path, f"/api request in browser edition: {r['url']}"
        assert r["method"] == "GET", f"non-GET request in browser edition: {r}"
        for banned in (":8000", ":5173"):
            assert banned not in r["url"], f"request to {banned}: {r['url']}"
    api = [r for r in REQUESTS if "/api/" in r["url"]]
    assert not api, api[:5]
    posts = [r for r in REQUESTS if r["method"] != "GET"]
    assert not posts, posts[:5]
    ok(f"Global network assertion: {len(REQUESTS)} requests across desktop + mobile, all GET on "
       f"127.0.0.1:{PORT}{PREFIX}/, 0 /api/, 0 POST, 0 :8000/:5173, 0 external hosts")


def load_snapshot_expectations() -> None:
    global SNAPSHOT_WINNER, PEER_IDS
    manifest = json.loads((DIST / "static" / "runs.json").read_text(encoding="utf-8"))
    SNAPSHOT_WINNER = json.loads((DIST / "static" / "runs" / f"{WINNER}.json").read_text(encoding="utf-8"))
    meta = SNAPSHOT_WINNER["metadata"]
    keys = ["strategy", "symbol", "timeframe", "from_date", "to_date"]
    PEER_IDS = sorted(
        run["id"] for run in manifest["runs"]
        if run["id"] != WINNER and all((run.get(k) or None) == (meta.get(k) or None) for k in keys)
    )


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    assert DIST.is_dir(), "dist missing — build the static edition first (VITE_STATIC=1 VITE_BASE=./ npm run build:pages)"
    index_html = (DIST / "index.html").read_text(encoding="utf-8")
    assert 'src="./assets/' in index_html, "dist/index.html is not a static (relative-base) build — rebuild with VITE_STATIC=1 VITE_BASE=./"
    assert (DIST / "static" / "runs.json").is_file(), "dist/static/runs.json missing"
    assert SAMPLE.is_file(), f"real MT5 sample missing: {SAMPLE}"
    assert Path(CHROME).is_file(), CHROME
    load_snapshot_expectations()
    assert len(PEER_IDS) == 2, PEER_IDS
    global PORT
    server = ThreadingHTTPServer(("127.0.0.1", 0), DistHandler)
    PORT = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log(f"QA_ONTHEGO server=http://127.0.0.1:{PORT}{PREFIX}/ dist_only=True chrome={CHROME} sample={SAMPLE.name} ({SAMPLE.stat().st_size:,} B) peers={PEER_IDS}")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROME, headless=True,
                                        args=["--disable-gpu", "--force-device-scale-factor=1"])
            try:
                desktop_flow(browser)
                mobile_flow(browser)
            finally:
                browser.close()
        assert not ERRORS, ERRORS[:20]
        ok("No page errors and no console errors across desktop upload/vetting/excel/reload/widget/mobile flows")
        assert_global_network()
        result = {"passed": len(CHECKS), "checks": CHECKS, "requests": len(REQUESTS), "uploaded_id": "web-tn-master-rebuild-v1-11-sample-mt5-report-5e4449b3"}
        log("QA_ONTHEGO_RESULT " + json.dumps(result))
        return 0
    except Exception as exc:
        log("QA_ONTHEGO_FAILURE " + repr(exc))
        log("ERRORS " + json.dumps(ERRORS[:20]))
        log(traceback.format_exc())
        raise
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        LOG_PATH.write_text("\n".join(LOG_LINES) + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(1)
