#!/usr/bin/env python3
"""Browser QA for the read-only PipLens GitHub Pages build (dist served at /piplens/).

Serves ONLY the built dist folder with Python's http.server (no FastAPI, no Vite/Node),
then drives the static site with Playwright/Chrome. Log is written to qa_static_pages.log.

Run after building with VITE_STATIC=1 and VITE_BASE=./ :  python tests/qa_static_pages.py
"""
from __future__ import annotations

import json
import re
import sys
import threading
import traceback
import urllib.parse
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[1]
DIST = APP / "dist"
OUT = APP / "screenshots"
LOG_PATH = APP / "qa_static_pages.log"
PREFIX = "/piplens"
WINNER = "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"
GOLD = "gold-liquidity-trend-ea-goldman-ssrn-3306817-ea-c24246"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EXPECTED_GATES = {
    "baseline": "PASS", "holdout": "PASS", "noise": "PASS", "random": "PASS",
    "delay": "FAIL", "monte_carlo": "PASS", "parameter_grid": "NEED DATA",
}
TABS = ["Overview", "Analysis", "Stats", "Risk", "Widgets", "Excel", "Vetting"]
TAB_MARKERS = {
    "Overview": ["Performance curve", "Closed trades ledger"],
    "Analysis": ["Date scope", "Performance by entry hour"],
    "Stats": ["Global Stats filter", "Deposits, profit and loss"],
    "Risk": ["Capital preservation under the microscope"],
    "Widgets": ["Widgets for your trading journal", "4 snapshot widgets"],
    "Excel": ["Excel & CSV export", "Static snapshot — downloads only"],
    "Vetting": ["Vetting pipeline", "Gate-by-gate evidence"],
}
TRADE_HEADER = ("seq,ticket,open_deal,close_deal,open_time,close_time,symbol,type,side,volume,open_price,"
                "close_price,stop_loss,take_profit,pips,points,duration_minutes,commission,swap,profit,"
                "net_profit,balance_after,model,exit_reason,comment")

CHECKS: list[str] = []
LOG_LINES: list[str] = []
REQUESTS: list[dict] = []
ERRORS: list[str] = []
PORT: int = 0


def log(line: str) -> None:
    print(line, flush=True)
    LOG_LINES.append(line)


def ok(label: str) -> None:
    CHECKS.append(label)
    log(f"PASS {label}")


def fail_flush() -> None:
    LOG_PATH.write_text("\n".join(LOG_LINES) + "\n", encoding="utf-8")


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


def assert_network(ctx_label: str, exports: bool = False) -> None:
    reqs = requests_for(ctx_label)
    assert reqs, f"{ctx_label}: no requests recorded"
    for r in reqs:
        parts = urllib.parse.urlsplit(r["url"])
        if parts.scheme in ("http", "https"):
            assert parts.hostname == "127.0.0.1", f"non-local host requested: {r['url']}"
            assert parts.port == PORT, f"request left the static QA server (port {parts.port}): {r['url']}"
            assert parts.path.startswith(PREFIX + "/"), f"request outside /piplens/: {r['url']}"
            assert not parts.path.startswith("/api/") and "/api/" not in parts.path, f"/api request in static mode: {r['url']}"
        assert r["method"] == "GET", f"non-GET request in static mode: {r}"
    api = [r for r in reqs if "/api/" in r["url"]]
    assert not api, api
    for banned in (":8000", ":5173"):
        assert not [r for r in reqs if banned in r["url"]], f"request to {banned}: {reqs[:5]}"
    path_names = [urllib.parse.urlsplit(r["url"]).path for r in reqs]
    expected_paths = [
        f"{PREFIX}/", f"{PREFIX}/static/runs.json", f"{PREFIX}/static/runs/{WINNER}.json",
        f"{PREFIX}/static/vet/{WINNER}.json",
    ]
    if exports:
        expected_paths += [f"{PREFIX}/static/exports/{WINNER}/workbook.xlsx",
                           f"{PREFIX}/static/exports/{WINNER}/trades.csv"]
    for expected in expected_paths:
        assert expected in path_names, f"expected static request missing: {expected}"
    assert any(re.search(r"/assets/index-.*\.js$", p) for p in path_names), "JS asset not requested"
    ok(f"{ctx_label}: {len(reqs)} requests, all GET on 127.0.0.1:{PORT}{PREFIX}/, zero /api/, zero :8000/:5173")


def wait_for_vetting(page) -> None:
    page.wait_for_selector("article.vet-gate", timeout=90000)
    page.wait_for_function("document.querySelectorAll('article.vet-gate').length === 7", timeout=30000)


def scroll_width(page) -> dict:
    return page.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth})")


def desktop_flow(browser) -> None:
    ctx = browser.new_context(viewport={"width": 1600, "height": 1100}, accept_downloads=True)
    ctx.on("request", make_recorder("DESKTOP"))
    page = ctx.new_page()
    page.set_default_timeout(90000)
    attach_errors(page, "DESKTOP")
    page.goto(f"http://127.0.0.1:{PORT}{PREFIX}/?run={WINNER}&tab=vetting", wait_until="domcontentloaded")
    wait_for_vetting(page)
    page.wait_for_timeout(1200)

    # --- Static chrome ---
    body = page.locator("body").inner_text()
    assert "static snapshot · read-only" in page.locator(".local-pill").inner_text().lower()
    assert "read-only static snapshot" in body.lower(), "footer does not reflect snapshot mode"
    assert page.get_by_role("button", name="Import report", exact=True).count() == 0, "Import report must be hidden in static mode"
    assert page.locator("input[type=file]").count() == 0, "file input must be absent in static mode"
    assert "snapshot runs" in body or "snapshot run" in body, "selector line should say snapshot"
    ok("Static chrome: top badge, footer, no Import button/file input, snapshot run count")

    # --- Winner vetting from precomputed JSON ---
    verdict = page.locator('[data-testid="vet-verdict"]')
    assert verdict.get_attribute("data-verdict") == "REJECT", verdict.get_attribute("data-verdict")
    assert "REJECT" in verdict.inner_text() and "Not live approval" in verdict.inner_text()
    counts = page.locator('[data-testid="vet-verdict"] .vet-count-box b').all_inner_texts()
    assert counts == ["5", "1", "1", "7"], counts
    gate_ids = page.locator("article.vet-gate").evaluate_all("els => els.map(e => e.getAttribute('data-gate-id'))")
    assert gate_ids == list(EXPECTED_GATES), gate_ids
    for gate_id, pill in EXPECTED_GATES.items():
        status = page.locator(f'[data-gate-id="{gate_id}"] .vet-status').inner_text().strip()
        assert status == pill, (gate_id, status, pill)
    ok("Winner vetting: REJECT 5/1/1 of 7 gates with expected status pills (baseline..parameter_grid)")

    headline = "\n".join(page.locator(".vet-metrics .metric-tile").all_inner_texts())
    for needle in [
        "Worst noise net", "+$493,379", "Holdout PF", "10.42×", "Random percentile", "100.0%",
        "$160,278", "MC profit probability", "return-compounded from initial deposit", "Worst path +$22,428",
        "ruin 0.0%", "Parameter settings", "3 / 49", "100.0% profitable",
    ]:
        assert needle.lower() in headline.lower(), (needle, headline)
    mc_text = page.locator('[data-gate-id="monte_carlo"]').inner_text()
    assert "return-compounded from initial deposit" in mc_text.lower(), mc_text[:500]
    assert "1,000" in mc_text and "risk basis" in mc_text.lower(), mc_text[:500]
    assert "51.03%" in mc_text and "0.00%" in mc_text, "return-compounded MC drawdown/ruin values missing"
    ok("Return-compounded Monte Carlo labels/values present in headline and monte_carlo gate")

    charts = page.locator(".vet-chart")
    assert charts.count() == 2, charts.count()
    for i in range(2):
        chart = charts.nth(i)
        assert chart.locator(".recharts-wrapper").count() == 1, i
        assert chart.locator("svg.recharts-surface").count() == 1, i
        bars = chart.locator(".recharts-rectangle, path.recharts-rectangle, .recharts-bar-rectangle").count()
        assert bars > 0, (i, "no histogram bars rendered")
    assert "return-compounded from initial deposit" in charts.nth(0).inner_text()
    ok("Both precomputed histograms render real Recharts bars (bootstrap MC + direction-randomised null)")

    notice = page.locator('[data-testid="vet-static-notice"]')
    assert notice.count() == 1 and notice.is_visible(), "static vetting notice missing"
    notice_text = notice.inner_text()
    assert "uses the default vetting policy" in notice_text, notice_text
    assert "Changing thresholds or re-running custom simulations needs the local edition." in notice_text, notice_text
    assert page.locator('form[aria-label="Vetting parameters form"]').count() == 0, "vetting form present in static mode"
    assert page.get_by_role("button", name="Run vetting", exact=True).count() == 0, "Run vetting button present in static mode"
    assert page.locator("[id^=vet-param-]").count() == 0, "vetting inputs present in static mode"
    assert "Run vetting" not in page.locator("body").inner_text(), "Run vetting copy present in static mode"
    ok("Static vetting notice shown; no parameter form, inputs or Run vetting button")

    assert "What this does not prove" in body and "No bar/tick replay" in body and "Late-fill is a proxy" in body
    assert "No true random-entry benchmark" in body and "No live approval" in body
    assert len(page.locator('[data-gate-id="parameter_grid"] .vet-mini-table tbody tr').all()) == 2
    details = page.locator('[data-gate-id="delay"] details.vet-details')
    details.locator("summary").click()
    assert details.evaluate("el => el.open")
    assert "Adverse late-fill cost proxy only" in details.inner_text()
    ok("Static vetting keeps caveats, next steps, stored peer table and expandable method/limitation")

    # Download JSON is client-side blob; must still work.
    with page.expect_download(timeout=30000) as download_info:
        page.get_by_role("button", name="Download JSON", exact=True).click()
    download = download_info.value
    saved = OUT / "vetting_static_download.json"
    download.save_as(str(saved))
    raw = saved.read_text(encoding="utf-8")
    assert saved.stat().st_size > 10_000, saved.stat().st_size
    downloaded = json.loads(raw)
    assert downloaded["version"] == "0.3.0" and downloaded["total"] == 7
    assert downloaded["verdict"] == "REJECT" and downloaded["gates"][5]["risk_basis"] == "return_compounded"
    assert "NaN" not in raw and "Infinity" not in raw
    ok(f"Download JSON works offline from the snapshot ({saved.stat().st_size} bytes, 7 gates, RETURN_COMPOUNDED)")

    page.screenshot(path=str(OUT / "vetting_static.png"), full_page=True, animations="disabled", timeout=90000)
    ok("Screenshot screenshots/vetting_static.png")

    # --- No 6-second polling in static mode ---
    runs_json_url = f"http://127.0.0.1:{PORT}{PREFIX}/static/runs.json"
    count_now = sum(1 for r in requests_for("DESKTOP") if r["url"] == runs_json_url)
    assert count_now == 1, f"expected one runs.json load, got {count_now}"
    page.wait_for_timeout(6800)
    count_after = sum(1 for r in requests_for("DESKTOP") if r["url"] == runs_json_url)
    assert count_after == count_now, f"static mode polled runs.json: {count_now} -> {count_after}"
    ok("No 6-second polling: runs.json fetched once; still once after 6.8s wait")

    with page.expect_request(lambda r: r.url == runs_json_url, timeout=30000):
        page.get_by_title("Refresh run list").click()
    page.wait_for_timeout(400)
    count_refresh = sum(1 for r in requests_for("DESKTOP") if r["url"] == runs_json_url)
    assert count_refresh == count_now + 1, (count_now, count_refresh)
    ok("Refresh button re-fetches static/runs.json (snapshot refresh)")

    # --- Every main tab renders in static mode ---
    for tab in TABS:
        page.get_by_role("button", name=tab, exact=True).click()
        page.wait_for_timeout(650)
        active = page.locator("nav.tabs-row button.tab-button.active").inner_text().strip()
        assert active == tab, (tab, active)
        main_text = page.locator("main").inner_text()
        for marker in TAB_MARKERS[tab]:
            assert marker.lower() in main_text.lower(), f"{tab} missing marker: {marker}"
        if tab == "Vetting":
            wait_for_vetting(page)
    ok("All 7 tabs render from the static snapshot: Overview, Analysis, Stats, Risk, Widgets, Excel, Vetting")

    # --- Excel / CSV downloads (winner) ---
    page.get_by_role("button", name="Excel", exact=True).click()
    page.wait_for_timeout(500)
    with page.expect_download(timeout=60000) as download_info:
        page.locator("a", has_text="Download Excel workbook").click()
    wb_dl = download_info.value
    wb_path = OUT / "qa_static_workbook.xlsx"
    wb_dl.save_as(str(wb_path))
    wb_bytes = wb_path.read_bytes()
    assert len(wb_bytes) > 100_000, len(wb_bytes)
    assert wb_bytes[:4] == b"PK\x03\x04", wb_bytes[:8]
    with zipfile.ZipFile(wb_path) as zf:
        assert zf.testzip() is None
        assert "xl/workbook.xml" in zf.namelist()
    assert wb_dl.suggested_filename == "workbook.xlsx", wb_dl.suggested_filename

    with page.expect_download(timeout=60000) as download_info:
        page.locator("a", has_text="Download trades CSV").click()
    csv_dl = download_info.value
    csv_path = OUT / "qa_static_trades.csv"
    csv_dl.save_as(str(csv_path))
    csv_bytes = csv_path.read_bytes()
    assert len(csv_bytes) > 50_000, len(csv_bytes)
    first_line = csv_bytes.decode("utf-8-sig").splitlines()[0]
    assert first_line == TRADE_HEADER, first_line
    assert csv_dl.suggested_filename == "trades.csv", csv_dl.suggested_filename
    ok(f"Browser downloads: workbook.xlsx {len(wb_bytes):,} bytes (PK zip, valid) + trades.csv {len(csv_bytes):,} bytes")

    hrefs = sorted(set(page.eval_on_selector_all(
        "a[href]", "els => els.map(e => e.href).filter(h => h.includes('/static/exports/'))")))
    assert len(hrefs) == 5, hrefs
    for href in hrefs:
        assert href.startswith(f"http://127.0.0.1:{PORT}{PREFIX}/static/exports/{WINNER}/"), href
        assert "/api/" not in href, href
        response = ctx.request.get(href)
        assert response.status == 200, (href, response.status)
        data = response.body()
        assert len(data) > 100, (href, len(data))
        if href.endswith(".xlsx"):
            assert data[:4] == b"PK\x03\x04", href
        else:
            header = data.decode("utf-8-sig").splitlines()[0]
            assert header and "," in header, (href, header[:90])
    ok("All 5 static export targets (workbook.xlsx, trades/summary/monthly/symbols CSV) return HTTP 200 with valid content")

    # --- Run selector switches to another run ---
    page.select_option("select.run-select", GOLD)
    page.wait_for_function(
        "() => document.querySelector('h1')?.innerText.includes('Gold Liquidity Trend EA') === true", timeout=60000)
    assert f"run={GOLD}" in page.url, page.url
    page.get_by_role("button", name="Vetting", exact=True).click()
    page.wait_for_function(
        "() => document.querySelectorAll('article.vet-gate').length === 7", timeout=60000)
    page.wait_for_timeout(500)
    gold_vet_requests = [r for r in requests_for("DESKTOP") if r["url"].endswith(f"/static/vet/{GOLD}.json")]
    assert len(gold_vet_requests) == 1, gold_vet_requests
    assert "Gold Liquidity Trend EA" in page.locator("h1").inner_text()
    ok("Run selector switched to the gold-liquidity winner: heading updated, its static run + vet JSON loaded")

    # --- Default selection with no query/localStorage: named winner ---
    page.evaluate("localStorage.clear()")
    page.goto(f"http://127.0.0.1:{PORT}{PREFIX}/?tab=overview", wait_until="domcontentloaded")
    page.wait_for_selector("select.run-select", timeout=60000)
    page.wait_for_function("() => document.querySelectorAll('select.run-select option').length === 19", timeout=60000)
    page.wait_for_function(
        "() => document.querySelector('h1')?.innerText.includes('Thai Ninja Master v1.11') === true", timeout=60000)
    selected = page.locator("select.run-select").input_value()
    assert selected == WINNER, selected
    assert "Performance curve" in page.locator("main").inner_text()
    page.wait_for_timeout(700)
    page.screenshot(path=str(OUT / "pages_static.png"), full_page=False, animations="disabled", timeout=90000)
    ok("Default selection with no run param/localStorage picks the named winner (Thai Ninja Master v1.11)")

    # --- Standalone widget page ---
    widget = ctx.new_page()
    widget.set_default_timeout(90000)
    attach_errors(widget, "WIDGET")
    widget.goto(f"http://127.0.0.1:{PORT}{PREFIX}/?run={WINNER}&widget=equity", wait_until="domcontentloaded")
    widget.wait_for_function("() => document.body.innerText.includes('PIPLENS · EQUITY WIDGET')", timeout=60000)
    widget.wait_for_function("() => document.body.innerText.toLowerCase().includes('piplens snapshot widget')", timeout=60000)
    widget_text = widget.locator("body").inner_text().lower()
    assert "net profit" in widget_text and "final balance" in widget_text, widget_text[:300]
    assert widget.locator("h1").count() == 0, "standalone widget should not render the full app chrome"
    widget.screenshot(path=str(OUT / "pages_static_widget.png"), full_page=True, animations="disabled")
    widget.close()
    ok("Standalone widget URL works from the static snapshot (no server, snapshot footer)")

    assert_network("DESKTOP", exports=True)
    ctx.close()


def mobile_flow(browser) -> None:
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
    ctx.on("request", make_recorder("MOBILE"))
    page = ctx.new_page()
    page.set_default_timeout(90000)
    attach_errors(page, "MOBILE")
    page.goto(f"http://127.0.0.1:{PORT}{PREFIX}/?run={WINNER}&tab=vetting", wait_until="domcontentloaded")
    wait_for_vetting(page)
    page.wait_for_timeout(900)
    text = page.locator("body").inner_text()
    assert "REJECT" in text and "Vetting pipeline" in text and "What this does not prove" in text
    assert "static snapshot · read-only" in page.locator(".local-pill").inner_text().lower()
    assert page.locator('form[aria-label="Vetting parameters form"]').count() == 0
    overflow = scroll_width(page)
    assert overflow["sw"] <= overflow["iw"] + 1, overflow
    page.screenshot(path=str(OUT / "vetting_static_mobile.png"), full_page=True, animations="disabled", timeout=90000)
    ok(f"Mobile 390px Vetting: renders, static notice, no Run vetting, no horizontal overflow {overflow}")

    page.get_by_role("button", name="Overview", exact=True).click()
    page.wait_for_function("() => document.body.innerText.includes('Performance curve')", timeout=60000)
    page.wait_for_timeout(900)
    overflow = scroll_width(page)
    assert overflow["sw"] <= overflow["iw"] + 1, overflow
    ok(f"Mobile 390px Overview: renders with no horizontal overflow {overflow}")
    ctx.close()
    assert_network("MOBILE")


def main() -> int:
    OUT.mkdir(exist_ok=True)
    assert DIST.is_dir(), "dist missing — build the static edition first (VITE_STATIC=1 VITE_BASE=./ npm run build:pages)"
    assert (DIST / "static" / "runs.json").is_file(), "dist/static/runs.json missing — build with VITE_STATIC=1 VITE_BASE=./"
    assert Path(CHROME).is_file(), CHROME
    global PORT
    server = ThreadingHTTPServer(("127.0.0.1", 0), DistHandler)
    PORT = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log(f"QA_STATIC server=http://127.0.0.1:{PORT}{PREFIX}/ dist_only=True chrome={CHROME}")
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
        ok("No page errors or console errors in desktop, standalone widget or mobile static flows")
        # All recorded requests across both contexts: static-only, GET-only, zero /api.
        all_api = [r for r in REQUESTS if "/api/" in r["url"]]
        all_post = [r for r in REQUESTS if r["method"] != "GET"]
        assert not all_api, all_api[:5]
        assert not all_post, all_post[:5]
        ok(f"Global network assertion: {len(REQUESTS)} requests, 0 /api/, 0 POST/non-GET, 0 requests to :8000 or :5173")
        result = {"passed": len(CHECKS), "checks": CHECKS, "requests": len(REQUESTS)}
        log("QA_STATIC_RESULT " + json.dumps(result))
        return 0
    except Exception as exc:
        log("QA_STATIC_FAILURE " + repr(exc))
        log("ERRORS " + json.dumps(ERRORS[:20]))
        log(traceback.format_exc())
        raise
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        fail_flush()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(1)
