#!/usr/bin/env python3
"""Browser QA for the bar-history random-entry benchmark evidence UI in Vetting.

Serves ONLY the built static dist at /piplens/ (no FastAPI, no Vite). Covers:
- real bar_evidence.json attach on the HYDRA run: validated evidence card, numbers/sources,
  limitations/methodology, bar-history random gate (PASS), caveat replacement, other gates
  unchanged, bar-scoped headline + histogram, localStorage persistence, reload, run switch;
- mismatch warning on another run, and restoration after Remove;
- malformed / wrong-schema / tampered-pass / length-mismatch rejection with inline alerts;
- attaching the real worker manifest together with the bar evidence: parameter_grid is still
  proof-overridden, random stays bar-overridden, the proof window warning is shown and the
  verdict counts are recomputed from the final seven gates;
- zero /api/ requests, no console/page errors, mobile 390 no horizontal overflow.

Run after building the static edition:
    $env:TEMP="$PWD\\.tmp"; $env:TMP=$env:TEMP; $env:VITE_STATIC="1"; $env:VITE_BASE="./"; npm run build:pages
    python tests/qa_bar_proof_ui.py
Log: qa_bar_proof_ui.log   Screenshot: screenshots/bar_proof_ui.png
"""
from __future__ import annotations

import copy
import json
import sys
import threading
import traceback
import urllib.parse
from decimal import Decimal, ROUND_HALF_UP
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[1]
DIST = APP / "dist"
BAR = APP / "proof" / "results" / "hydra-bar-benchmark" / "bar_evidence.json"
MANIFEST = APP / "proof" / "results" / "smoke-2025-05-01_2025-05-08" / "manifest.json"
HYDRA = "hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter"
OTHER = "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"
LOG_PATH = APP / "qa_bar_proof_ui.log"
SHOT = APP / "screenshots" / "bar_proof_ui.png"
SHOT_MOBILE = APP / "screenshots" / "bar_proof_ui_mobile.png"
SHOT_GATE = APP / "screenshots" / "bar_proof_ui_gate.png"
TMP = APP / ".tmp"
PREFIX = "/piplens"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
GATE_IDS = ["baseline", "holdout", "noise", "random", "delay", "monte_carlo", "parameter_grid"]
STATUS_LABEL = {"pass": "PASS", "fail": "FAIL", "insufficient": "NEED DATA"}
OTHER_GATES_WHEN_BAR_ONLY = ["baseline", "holdout", "noise", "delay", "monte_carlo", "parameter_grid"]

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


def compact(text: str) -> str:
    return " ".join(str(text).split())


class DistHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def translate_path(self, path):
        clean = urllib.parse.urlsplit(path).path
        if clean == PREFIX or clean.startswith(PREFIX + "/"):
            return super().translate_path(clean[len(PREFIX):] or "/")
        return str(DIST / "__not_found__")

    def log_message(self, format, *args):
        pass


def attach_errors(page, label: str) -> None:
    page.on("pageerror", lambda e: ERRORS.append(f"{label} PAGEERROR {e}"))

    def on_console(m):
        if m.type != "error":
            return
        url = (m.location or {}).get("url", "") if isinstance(m.location, dict) else ""
        text = m.text
        if "favicon" in text.lower() or "favicon" in url.lower():
            return
        ERRORS.append(f"{label} CONSOLE {text} @ {url}")
    page.on("console", on_console)


def wait_for_vetting(page, timeout: int = 120000) -> None:
    page.wait_for_selector("article.vet-gate", timeout=timeout)
    page.wait_for_function("document.querySelectorAll('article.vet-gate').length === 7", timeout=30000)


def gate_map(page) -> dict:
    return page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('article.vet-gate')]"
        ".map(e => [e.getAttribute('data-gate-id'), e.getAttribute('data-gate-status')]))")


def gates_html(page, exclude=()) -> dict:
    return page.evaluate(
        "(ex) => Object.fromEntries([...document.querySelectorAll('article.vet-gate')]"
        ".filter(e => !ex.includes(e.getAttribute('data-gate-id')))"
        ".map(e => [e.getAttribute('data-gate-id'), e.outerHTML]))", list(exclude))


def verdict_state(page) -> dict:
    root = page.locator('[data-testid="vet-verdict"]')
    return {"verdict": root.get_attribute("data-verdict"),
            "counts": [compact(t) for t in root.locator(".vet-count-box b").all_inner_texts()]}


def expected_verdict(statuses: dict) -> dict:
    passed = sum(1 for v in statuses.values() if v == "pass")
    failed = sum(1 for v in statuses.values() if v == "fail")
    insufficient = sum(1 for v in statuses.values() if v == "insufficient")
    return {"verdict": "REJECT" if failed else "HOLD" if insufficient else "ADVANCE",
            "counts": [str(passed), str(failed), str(insufficient), "7"]}


def wait_gate_statuses(page, expected: dict, timeout: int = 120000) -> None:
    page.wait_for_function(
        "(exp) => { const got = Object.fromEntries([...document.querySelectorAll('article.vet-gate')]"
        ".map(e => [e.getAttribute('data-gate-id'), e.getAttribute('data-gate-status')])); "
        "return Object.keys(exp).every(k => got[k] === exp[k]); }", arg=expected, timeout=timeout)


def stat(page, name: str) -> str:
    return compact(page.locator(f'[data-testid="{name}"]').inner_text())


def ls_get(page, name: str, run_id: str):
    return page.evaluate("(k) => localStorage.getItem(k)", f"piplens.{name}.{run_id}")


def js_fmt(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    quantum = Decimal(1).scaleb(-digits)
    rounded = Decimal(str(float(value))).quantize(quantum, rounding=ROUND_HALF_UP)
    if digits == 0:
        return f"{int(rounded):,}"
    return f"{rounded:,.{digits}f}"


def js_money(value, digits: int = 2, sign: bool = True) -> str:
    if value is None:
        return "—"
    v = float(value)
    body = f"${js_fmt(abs(v), digits)}"
    if v < 0:
        return "−" + body
    return ("+" if sign and v > 0 else "") + body


def pct_text(value) -> str:
    return "—" if value is None else f"{float(value):.2f}%"


def utc_label(value: str) -> str:
    return (value.replace("T", " ")[:19] + " UTC") if value else "—"


def basename(path: str) -> str:
    parts = [p for p in str(path or "").replace("\\", "/").split("/") if p]
    return parts[-1] if parts else ""


def expected_gate_status(manifest: dict, config: dict) -> str:
    s = manifest["summary"]
    required = config.get("required_grid_size", 49) or 49
    required_pct = config.get("required_profitable_pct", 100)
    if required_pct is None:
        required_pct = 100
    pct = s.get("profitable_pct")
    if s["failed"] > 0:
        return "fail"
    if s["valid"] >= required and (pct is None or pct < required_pct):
        return "fail"
    if (s["valid"] == s["planned_is"] and s["valid"] >= required and s["failed"] == 0
            and pct is not None and pct >= required_pct):
        return "pass"
    return "insufficient"


def proof_mismatch_text(manifest: dict, report: dict) -> str:
    p = manifest["provenance"]
    r = report["run"]
    pwin = f"{p['from_date']}→{p['to_date']}"
    rwin = f"{r.get('from_date') or '—'}→{r.get('to_date') or '—'}"
    return f"Proof window {pwin} differs from this run’s report period {rwin}; evidence is not for the full report period."


def bar_mismatch_text(bar: dict, report: dict) -> str:
    w = bar["window"]
    r = report["run"]
    bwin = f"{w['from_date']}→{w['to_date']}"
    rwin = f"{r.get('from_date') or '—'}→{r.get('to_date') or '—'}"
    return f"Bar-benchmark window {bwin} differs from this run’s report period {rwin}; the bar evidence does not cover the full report period."


def wait_bar_attached(page, timeout: int = 30000) -> None:
    page.locator('[data-testid="barproof-summary"]').wait_for(state="visible", timeout=timeout)
    page.wait_for_function(
        "() => !!document.querySelector('article.vet-gate[data-gate-id=\"random\"] [data-testid=\"gate-barproof-chip\"]')",
        timeout=15000)


def wait_bar_detached(page, timeout: int = 15000) -> None:
    page.wait_for_function(
        "() => !document.querySelector('[data-testid=\"barproof-summary\"]') "
        "&& !document.querySelector('[data-testid=\"gate-barproof-chip\"]')", timeout=timeout)


def wait_proof_attached(page, manifest: dict, timeout: int = 30000) -> None:
    page.locator('[data-testid="proof-summary"]').wait_for(state="visible", timeout=timeout)
    page.wait_for_function(
        "(n) => document.querySelectorAll('[data-testid=\"proof-table\"] tbody tr').length === n",
        arg=len(manifest["configs"]), timeout=timeout)


def assert_bar_summary(page, bar: dict, report: dict) -> None:
    run = report["run"]
    w = bar["window"]
    a = bar["actual"]
    d = bar["random"]["distribution"]
    comp = bar["comparison"]
    panel = page.locator('[data-testid="barproof-panel"]')
    panel_text = compact(panel.inner_text())
    assert "Produced by the Python bar benchmark from real M1 bars. Attaches only to this run on this device." in panel_text
    assert stat(page, "bar-status") == ("PASS" if comp["pass"] else "FAIL")
    assert stat(page, "bar-window") == f"{w['from_date']}→{w['to_date']} · {run.get('symbol') or '—'} · {run.get('timeframe') or '—'}"
    assert stat(page, "bar-actual") == js_fmt(a["total_return"], 4), stat(page, "bar-actual")
    assert stat(page, "bar-p50") == js_fmt(d["p50"], 4)
    assert stat(page, "bar-p95") == js_fmt(comp["p95"], 4)
    assert stat(page, "bar-p99") == js_fmt(d["p99"], 4)
    assert stat(page, "bar-percentile") == f"{js_fmt(comp['percentile_rank'], 2)}%"
    assert stat(page, "bar-trades") == js_fmt(bar["trades"]["used"], 0)
    assert stat(page, "bar-bars") == js_fmt(bar["bars"]["count_in_window"], 0)
    assert stat(page, "bar-paths") == f"{js_fmt(bar['random']['paths_valid'], 0)} / {js_fmt(bar['random']['paths_requested'], 0)}"
    assert stat(page, "bar-seed") == str(bar["parameters"]["seed"])
    assert stat(page, "bar-spread") == f"${js_fmt(bar["parameters"]["spread_usd"], 2)}/oz round trip"
    assert stat(page, "bar-runtime") == f"{js_fmt(bar['elapsed_seconds'], 3)} s"
    run_source = bar["sources"]["run_report"]
    feed_source = bar["sources"]["bars"]
    run_text = stat(page, "bar-source-run")
    feed_text = stat(page, "bar-source-bars")
    assert basename(run_source["path"]) in run_text and run_source["sha256"][:12] in run_text
    assert basename(feed_source["path"]) in feed_text and feed_source["sha256"][:12] in feed_text
    # Paths must be reduced to basenames/short hashes; never render local paths.
    for banned in ("C:\\", "Users\\", run_source["path"], feed_source["path"]):
        assert banned not in panel_text, f"local path rendered in bar panel: {banned[:80]}"
    costs = stat(page, "bar-costs").lower()
    assert "cost assumptions" in costs and f"${js_fmt(bar['parameters']['spread_usd'], 2)}/oz round trip" in costs
    assert "commission/swap rate" in costs and "assumption, not a measurement" in costs
    prose = compact(page.locator('[data-testid="bar-prose"]').inner_text())
    for phrase in ("Bar-level random-entry null", "not an EA/tick replay", "same number of M1 entry bars",
                   "uniformly, with replacement", "long/short multiset", "holding-time multiset",
                   "same trade count, long/short mix and holding-time multiset", "equal-weighted sums",
                   "What this bar evidence does not prove"):
        assert phrase in prose, ("bar prose missing", phrase)
    limits_text = compact(page.locator('[data-testid="bar-limitations"]').inner_text())
    for limitation in bar["limitations"]:
        assert compact(limitation) in limits_text, ("limitation not displayed", limitation[:80])
    for phrase in ("Feed mismatch degrades the comparison", "The spread is an assumption, not a measurement",
                   "not an EA replay, tick simulation or execution-quality audit"):
        assert phrase in limits_text, ("key limitation missing", phrase)


def assert_bar_gate(page, bar: dict, report: dict, before_other_html: dict) -> None:
    comp = bar["comparison"]
    expected = "pass" if comp["pass"] else "fail"
    statuses = gate_map(page)
    assert list(statuses) == GATE_IDS, statuses
    assert statuses["random"] == expected, ("random gate status", statuses["random"], expected)
    assert gates_html(page, exclude=("random",)) == before_other_html, "a non-random gate card changed after attaching bar evidence"
    card = page.locator('article.vet-gate[data-gate-id="random"]')
    assert compact(card.locator(".vet-status").inner_text()) == STATUS_LABEL[expected]
    assert compact(card.locator("h4").inner_text()) == "Bar-history random-entry null"
    assert card.locator('[data-testid="gate-barproof-chip"]').count() == 1
    assert "Bar benchmark applied" in compact(card.inner_text())
    text = compact(card.text_content() or "")
    actual = js_fmt(bar["actual"]["total_return"], 4)
    p95 = js_fmt(comp["p95"], 4)
    assert f"actual normalized total {actual}" in text
    assert f"{'above' if comp['pass'] else 'is not above'} the random-entry p95 threshold {p95}" in text, text[:600]
    assert ("PASSED" if comp["pass"] else "FAILED") in text
    assert "percentile rank " + js_fmt(comp["percentile_rank"], 2) + "%" in text
    assert js_fmt(bar["trades"]["used"], 0) + " trades" in text
    assert js_fmt(bar["bars"]["count_in_window"], 0) + " M1 bars" in text
    assert "not an EA/tick replay" in text and "Bar-level null only" in text
    low = text.lower()
    assert "direction-randomised report-only proxy" not in low
    assert "does not recreate random entries" not in low
    assert "bar-level entry-timing null on the supplied m1 bars only" in low
    assert "bar feed may differ" in low and "cost assumptions" in low
    assert "method & limitation" in low
    # Tile labels + values from the evidence.
    tiles = [compact(t).upper() for t in card.locator(".vet-gate-metric").all_inner_texts()]
    expected_tiles = {
        "ACTUAL NORMALIZED TOTAL": actual,
        "RANDOM P95": p95,
        "RANDOM P50": js_fmt(bar["random"]["distribution"]["p50"], 4),
        "RANDOM P99": js_fmt(bar["random"]["distribution"]["p99"], 4),
        "PERCENTILE RANK": js_fmt(comp["percentile_rank"], 2) + "%",
        "VALID RANDOM PATHS": js_fmt(bar["random"]["paths_valid"], 0),
        "TRADES USED": js_fmt(bar["trades"]["used"], 0),
        "M1 BARS IN WINDOW": js_fmt(bar["bars"]["count_in_window"], 0),
    }
    for label, value in expected_tiles.items():
        assert any(label in t and value in t for t in tiles), (label, value, tiles)
    assert len(tiles) == 8
    # Caveat swap: only the no-random-entry bullet changes; all other disclaimers stay.
    caveat_card = page.locator(".vet-caveat-card", has_text="What this does not prove")
    caveat = compact(caveat_card.inner_text())
    new_bullet = page.locator('[data-testid="bar-random-caveat"]')
    assert new_bullet.count() == 1
    new_text = compact(new_bullet.inner_text())
    assert f"Bar-level random-entry null {'passed' if comp['pass'] else 'failed'} on supplied M1 bars." in new_text
    assert f"Actual normalized total {actual} {'is above' if comp['pass'] else 'is not above'} the p95 threshold {p95}" in new_text
    assert "This is a bar-based null, not EA/tick replay." in new_text
    assert "No true random-entry benchmark." not in caveat
    assert "The null flips realised direction signs" not in caveat
    for phrase in ("Retrospective holdout, not untouched out-of-sample data.",
                   "No bar/tick replay.", "Late-fill is a proxy.", "No live approval."):
        assert phrase in caveat, ("other caveat lost", phrase)
    # Bar-scoped headline + histogram replace the direction-flipped proxy readout.
    headline = compact(page.locator(".vet-metrics").inner_text())
    low_headline = headline.lower()
    assert "bar-history p95 " + p95 in low_headline, headline
    assert js_fmt(comp["percentile_rank"], 1) + "%" in headline, headline
    assert "null p95 threshold" not in low_headline
    charts = compact(page.locator(".vet-charts").inner_text())
    assert "Bar-history random-entry null" in charts
    assert "random-entry path totals" in charts
    assert "Bar benchmark evidence" in charts
    assert "bar-level only, not EA/tick replay" in charts
    assert "Direction-randomised null" not in charts
    assert actual in charts and p95 in charts
    # Verdict/counts recomputed from the final gates.
    assert verdict_state(page) == expected_verdict(statuses), (verdict_state(page), expected_verdict(statuses))


def write_bad_fixtures(bar: dict) -> dict[str, Path]:
    out: dict[str, Path] = {}
    malformed = TMP / "qa-bar-proof-ui-invalid.json"
    malformed.write_text("{ this is not valid JSON", encoding="utf-8")
    out["malformed"] = malformed

    wrong_schema = copy.deepcopy(bar)
    wrong_schema["schema"] = "piplens.proof.manifest/1"
    p = TMP / "qa-bar-proof-ui-wrong-schema.json"
    p.write_text(json.dumps(wrong_schema), encoding="utf-8")
    out["wrong-schema"] = p

    tampered = copy.deepcopy(bar)
    tampered["comparison"]["pass"] = not tampered["comparison"]["pass"]
    p = TMP / "qa-bar-proof-ui-tampered-pass.json"
    p.write_text(json.dumps(tampered), encoding="utf-8")
    out["tampered-pass"] = p

    lengths = copy.deepcopy(bar)
    lengths["random"]["path_totals"] = lengths["random"]["path_totals"][:-1]
    p = TMP / "qa-bar-proof-ui-lengths.json"
    p.write_text(json.dumps(lengths), encoding="utf-8")
    out["lengths-mismatch"] = p
    return out


def main() -> int:
    assert DIST.is_dir(), "dist missing — build the static edition first"
    index_html = (DIST / "index.html").read_text(encoding="utf-8")
    assert 'src="./assets/' in index_html, "dist is not a relative-base static build — rebuild with VITE_STATIC=1 VITE_BASE=./"
    assert BAR.is_file(), f"real bar evidence missing: {BAR}"
    assert MANIFEST.is_file(), f"real worker manifest missing: {MANIFEST}"
    assert Path(CHROME).is_file(), CHROME
    bar = json.loads(BAR.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    hydra_report = json.loads((DIST / "static" / "vet" / f"{HYDRA}.json").read_text(encoding="utf-8"))
    other_report = json.loads((DIST / "static" / "vet" / f"{OTHER}.json").read_text(encoding="utf-8"))
    hydra_original = {g["id"]: g["status"] for g in hydra_report["gates"]}
    other_original = {g["id"]: g["status"] for g in other_report["gates"]}
    expected_grid = expected_gate_status(manifest, hydra_report["config"])
    log(f"QA_BAR_PROOF source={BAR.relative_to(APP)} bytes={BAR.stat().st_size} schema={bar['schema']} "
        f"actual={bar['actual']['total_return']} p95={bar['comparison']['p95']} pass={bar['comparison']['pass']} "
        f"percentile={bar['comparison']['percentile_rank']} paths={bar['random']['paths_valid']}/{bar['random']['paths_requested']} "
        f"trades={bar['trades']['used']} bars={bar['bars']['count_in_window']} window={bar['window']['from_date']}→{bar['window']['to_date']}")
    log(f"QA_BAR_PROOF hydra_original={hydra_original} other_original={other_original} expected_proof_grid={expected_grid}")

    global PORT
    server = ThreadingHTTPServer(("127.0.0.1", 0), DistHandler)
    PORT = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log(f"QA_BAR_PROOF server=http://127.0.0.1:{PORT}{PREFIX}/ dist_only=True chrome={CHROME}")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=CHROME, headless=True,
                                         args=["--disable-gpu", "--force-device-scale-factor=1"])
            try:
                ctx = browser.new_context(viewport={"width": 1600, "height": 1100})
                ctx.on("request", lambda r: REQUESTS.append({"method": r.method, "url": r.url, "type": r.resource_type}))
                page = ctx.new_page()
                page.set_default_timeout(60000)
                attach_errors(page, "DESKTOP")
                page.goto(f"http://127.0.0.1:{PORT}{PREFIX}/?run={HYDRA}&tab=vetting", wait_until="domcontentloaded")
                wait_for_vetting(page)
                page.locator('[data-testid="barproof-panel"]').wait_for(state="visible", timeout=30000)
                original_statuses = gate_map(page)
                assert original_statuses == hydra_original, (original_statuses, hydra_original)
                assert verdict_state(page) == expected_verdict(original_statuses)
                before_other_html = gates_html(page, exclude=("random",))
                original_random_html = page.locator('article.vet-gate[data-gate-id="random"]').evaluate("(e) => e.outerHTML")
                original_caveat_text = compact(page.locator(".vet-caveat-card", has_text="What this does not prove").inner_text())
                original_headline = compact(page.locator(".vet-metrics").inner_text())
                original_charts = compact(page.locator(".vet-charts").inner_text())
                assert page.locator('[data-testid="proof-panel"]').count() == 1
                assert page.locator('[data-testid="barproof-panel"]').count() == 1
                assert page.locator('[data-testid="barproof-summary"]').count() == 0
                assert page.locator('[data-testid="barproof-error"]').count() == 0
                assert page.locator("button", has_text="Attach bar benchmark (.json)").count() == 1
                assert page.locator("button", has_text="Remove bar evidence").count() == 0
                assert page.locator('[data-testid="barproof-file-input"]').count() == 1
                pre_panel = compact(page.locator('[data-testid="barproof-panel"]').inner_text())
                assert "Produced by the Python bar benchmark from real M1 bars. Attaches only to this run on this device." in pre_panel
                assert "Validated in this browser and kept in local storage for this run only." in pre_panel
                assert "No true random-entry benchmark." in original_caveat_text
                assert "Direction-randomised null" in original_charts
                assert page.locator('[data-testid="barproof-attached-chip"]').count() == 0
                ok("Pre-attach: real bar evidence panel with explanation, attach button/input, no evidence, Remove absent; original random gate/caveat/chart present")

                # ------------------------------------------------------------- attach real bar evidence
                page.locator('[data-testid="barproof-file-input"]').set_input_files(str(BAR))
                wait_bar_attached(page)
                assert page.locator('[data-testid="barproof-error"]').count() == 0
                assert page.locator('[data-testid="proof-panel"]').count() == 1
                assert page.locator('[data-testid="barproof-panel"]').count() == 1
                assert page.locator('[data-testid="proof-summary"]').count() == 0
                assert page.locator('[data-testid="barproof-attached-chip"]').count() == 1
                assert page.locator("button", has_text="Remove bar evidence").count() == 1
                assert page.locator('[data-testid="barproof-window-warning"]').count() == 0, "HYDRA bar evidence window should match the report"
                assert page.locator('[data-testid="barproof-gate-warning"]').count() == 0
                assert_bar_summary(page, bar, hydra_report)
                assert_bar_gate(page, bar, hydra_report, before_other_html)
                stored = ls_get(page, "barproof", HYDRA)
                assert stored, "bar evidence not stored under piplens.barproof.<runId>"
                assert json.loads(stored).get("schema") == "piplens.proof.bar_benchmark/1"
                assert json.loads(stored)["comparison"]["pass"] is True
                assert ls_get(page, "proof", HYDRA) is None, "bar evidence must be independent of the proof manifest key"
                page.locator('[data-testid="barproof-panel"]').scroll_into_view_if_needed()
                SHOT.parent.mkdir(parents=True, exist_ok=True)
                page.locator('[data-testid="barproof-panel"]').screenshot(path=str(SHOT), animations="disabled", timeout=120000)
                page.locator('article.vet-gate[data-gate-id="random"]').scroll_into_view_if_needed()
                page.locator('article.vet-gate[data-gate-id="random"]').screenshot(path=str(SHOT_GATE), animations="disabled", timeout=120000)
                ok(f"Real bar evidence attached: card shows real actual/p50/p95/p99/percentile/trades/bars/seed/spread/runtime + safe sources; "
                   f"random gate PASS with bar title/summary/metrics/limitation; other six gate cards DOM-identical; caveat swapped; "
                   f"bar histogram + headline updated; storage piplens.barproof.{HYDRA} set; proof key untouched")

                # mobile overflow sanity with the bar panel open
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(200)
                box = page.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth})")
                assert box["sw"] <= box["iw"] + 1 and box["bw"] <= box["iw"] + 1, ("mobile horizontal overflow with bar evidence", box)
                page.locator('[data-testid="barproof-panel"]').scroll_into_view_if_needed()
                page.screenshot(path=str(SHOT_MOBILE), full_page=False, animations="disabled")
                page.set_viewport_size({"width": 1600, "height": 1100})
                page.wait_for_timeout(200)
                ok(f"Mobile 390px with bar evidence: no horizontal overflow {box}; screenshot bar_proof_ui_mobile.png")

                # ------------------------------------------------------------- reload persists
                page.reload(wait_until="domcontentloaded")
                wait_for_vetting(page)
                wait_bar_attached(page)
                wait_gate_statuses(page, original_statuses)
                assert_bar_summary(page, bar, hydra_report)
                assert_bar_gate(page, bar, hydra_report, before_other_html)
                ok("Reload same context: bar evidence card, bar-derived random gate, caveat and storage all persist for the same run")

                # ------------------------------------------------------------- switch to another run
                page.locator("select.run-select").select_option(OTHER)
                page.wait_for_function("(id) => new URLSearchParams(location.search).get('run') === id", arg=OTHER)
                wait_for_vetting(page)
                wait_gate_statuses(page, other_original)
                wait_bar_detached(page)
                assert page.locator('[data-testid="proof-summary"]').count() == 0
                assert page.locator('[data-testid="barproof-summary"]').count() == 0
                assert gate_map(page) == other_original, (gate_map(page), other_original)
                assert verdict_state(page) == expected_verdict(other_original)
                other_panel = compact(page.locator('[data-testid="barproof-panel"]').inner_text())
                assert "No true random-entry benchmark." in compact(page.locator(".vet-caveat-card", has_text="What this does not prove").inner_text())
                assert "Direction-randomised null" in compact(page.locator(".vet-charts").inner_text())
                assert "bar-history p95" not in compact(page.locator(".vet-metrics").inner_text()).lower()
                assert ls_get(page, "barproof", OTHER) is None
                assert ls_get(page, "barproof", HYDRA), "HYDRA bar evidence lost on run switch"
                other_original_random_html = page.locator('article.vet-gate[data-gate-id="random"]').evaluate("(e) => e.outerHTML")
                other_original_caveat = compact(page.locator(".vet-caveat-card", has_text="What this does not prove").inner_text())
                other_original_headline = compact(page.locator(".vet-metrics").inner_text())
                other_original_charts = compact(page.locator(".vet-charts").inner_text())
                ok("Run switch to winner: no bar evidence, original random gate/caveat/chart/verdict, HYDRA bar evidence still stored per run")

                # ------------------------------------------------------------- mismatch on OTHER, then remove
                page.locator('[data-testid="barproof-file-input"]').set_input_files(str(BAR))
                wait_bar_attached(page)
                expected_mismatch = bar_mismatch_text(bar, other_report)
                warn = page.locator('[data-testid="barproof-window-warning"]')
                assert warn.count() == 1 and warn.is_visible(), "bar window mismatch warning missing on other run"
                assert compact(warn.inner_text()) == expected_mismatch, (compact(warn.inner_text()), expected_mismatch)
                gwarn = page.locator('[data-testid="barproof-gate-warning"]')
                assert gwarn.count() == 1 and compact(gwarn.inner_text()) == expected_mismatch
                assert expected_mismatch in compact(page.locator('article.vet-gate[data-gate-id="random"]').text_content() or "")
                assert gate_map(page)["random"] == ("pass" if bar["comparison"]["pass"] else "fail")
                assert verdict_state(page) == expected_verdict(gate_map(page))
                assert page.locator('[data-testid="bar-random-caveat"]').count() == 1
                assert "No true random-entry benchmark." not in compact(page.locator(".vet-caveat-card", has_text="What this does not prove").inner_text())
                assert ls_get(page, "barproof", OTHER), "mismatched bar evidence should still be stored for this run"
                page.locator("button", has_text="Remove bar evidence").click()
                wait_bar_detached(page)
                wait_gate_statuses(page, other_original)
                assert page.locator('[data-testid="barproof-window-warning"]').count() == 0
                assert page.locator('article.vet-gate[data-gate-id="random"]').evaluate("(e) => e.outerHTML") == other_original_random_html, "Remove did not restore the original random gate on other run"
                assert compact(page.locator(".vet-caveat-card", has_text="What this does not prove").inner_text()) == other_original_caveat
                assert compact(page.locator(".vet-metrics").inner_text()) == other_original_headline
                assert compact(page.locator(".vet-charts").inner_text()) == other_original_charts
                assert ls_get(page, "barproof", OTHER) is None
                assert ls_get(page, "barproof", HYDRA), "HYDRA bar evidence lost while removing other run's evidence"
                ok(f"Mismatch on other run: panel + gate warning shown ({expected_mismatch[:80]}…), status still derived, caveat swapped; Remove restores original gate/caveat/headline/chart and clears other run key only")

                # ------------------------------------------------------------- switch back persists
                page.locator("select.run-select").select_option(HYDRA)
                page.wait_for_function("(id) => new URLSearchParams(location.search).get('run') === id", arg=HYDRA)
                wait_for_vetting(page)
                wait_bar_attached(page)
                wait_gate_statuses(page, original_statuses)
                assert_bar_summary(page, bar, hydra_report)
                assert_bar_gate(page, bar, hydra_report, before_other_html)
                ok("Switch back to HYDRA: bar evidence auto-loads from localStorage and the bar random gate/caveat apply again")

                # ------------------------------------------------------------- remove restores everything
                page.locator("button", has_text="Remove bar evidence").click()
                wait_bar_detached(page)
                wait_gate_statuses(page, original_statuses)
                assert page.locator('[data-testid="barproof-error"]').count() == 0
                assert page.locator('article.vet-gate[data-gate-id="random"]').evaluate("(e) => e.outerHTML") == original_random_html, "Remove did not restore the original random gate DOM"
                assert compact(page.locator(".vet-caveat-card", has_text="What this does not prove").inner_text()) == original_caveat_text, "Remove did not restore original caveat"
                assert compact(page.locator(".vet-metrics").inner_text()) == original_headline, "Remove did not restore original headline"
                assert compact(page.locator(".vet-charts").inner_text()) == original_charts, "Remove did not restore original chart"
                assert verdict_state(page) == expected_verdict(original_statuses)
                assert ls_get(page, "barproof", HYDRA) is None
                assert page.locator("button", has_text="Remove bar evidence").count() == 0
                assert page.locator('[data-testid="barproof-attached-chip"]').count() == 0
                page.reload(wait_until="domcontentloaded")
                wait_for_vetting(page)
                wait_gate_statuses(page, original_statuses)
                wait_bar_detached(page)
                assert gate_map(page) == original_statuses
                ok("Remove bar evidence: clears localStorage, restores original random gate/caveat/headline/chart + verdict exactly, absent after reload")

                # ------------------------------------------------------------- malformed / inconsistent rejection
                bad = write_bad_fixtures(bar)
                bad_cases = [
                    ("malformed", "not valid json"),
                    ("wrong-schema", "unsupported bar benchmark schema"),
                    ("tampered-pass", "pass flag is inconsistent"),
                    ("lengths-mismatch", "path_totals has"),
                ]
                for label, needle in bad_cases:
                    page.locator('[data-testid="barproof-file-input"]').set_input_files(str(bad[label]))
                    page.wait_for_function(
                        "(t) => (document.querySelector('[data-testid=\"barproof-error\"]')?.innerText || '').toLowerCase().includes(t)",
                        arg=needle, timeout=15000)
                    err = compact(page.locator('[data-testid="barproof-error"]').inner_text())
                    assert needle in err.lower(), (label, err)
                    assert page.locator('[data-testid="barproof-summary"]').count() == 0, f"{label} unexpectedly attached evidence"
                    assert gate_map(page) == original_statuses, f"{label} changed gates"
                    assert page.locator('article.vet-gate[data-gate-id="random"]').evaluate("(e) => e.outerHTML") == original_random_html, f"{label} changed random card"
                    assert "No true random-entry benchmark." in compact(page.locator(".vet-caveat-card", has_text="What this does not prove").inner_text())
                    assert ls_get(page, "barproof", HYDRA) is None, f"{label} wrote storage"
                    log(f"  rejected {label}: {err[:180]}")
                ok("Malformed JSON, wrong schema, tampered pass flag and path_totals length mismatch each show a readable inline alert and attach nothing / change nothing")

                # ------------------------------------------------------------- reattach bar, then attach real manifest
                page.locator('[data-testid="barproof-file-input"]').set_input_files(str(BAR))
                wait_bar_attached(page)
                assert page.locator('[data-testid="barproof-error"]').count() == 0
                assert_bar_gate(page, bar, hydra_report, before_other_html)
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(MANIFEST))
                wait_proof_attached(page, manifest)
                statuses = gate_map(page)
                assert statuses["random"] == ("pass" if bar["comparison"]["pass"] else "fail"), statuses
                assert statuses["parameter_grid"] == expected_grid, (statuses, expected_grid)
                for gid in ("baseline", "holdout", "noise", "delay", "monte_carlo"):
                    assert statuses[gid] == original_statuses[gid], ("non-overridden gate changed", gid, statuses[gid], original_statuses[gid])
                    assert gates_html(page, exclude=("random", "parameter_grid"))[gid] == before_other_html[gid], ("non-overridden gate DOM changed", gid)
                assert verdict_state(page) == expected_verdict(statuses), (verdict_state(page), expected_verdict(statuses))
                grid = page.locator('article.vet-gate[data-gate-id="parameter_grid"]')
                s = manifest["summary"]
                p = manifest["provenance"]
                grid_text = compact(grid.text_content() or "")
                assert f"{s['valid']}/{s['planned_is']} real MT5 neighbour runs valid" in grid_text, grid_text[:600]
                assert f"{s['profitable']}/{s['valid']} profitable ({pct_text(s.get('profitable_pct'))})" in grid_text
                assert "Real MT5 Strategy Tester reruns were used" in grid_text
                assert grid.locator('[data-testid="gate-proof-chip"]').count() == 1
                assert page.locator('[data-testid="proof-gate-table"] tbody tr').count() == len(manifest["configs"])
                assert "stored peer setting" not in grid_text.lower()
                random_card = page.locator('article.vet-gate[data-gate-id="random"]')
                assert random_card.locator('[data-testid="gate-barproof-chip"]').count() == 1
                assert random_card.locator('[data-testid="gate-proof-chip"]').count() == 0
                rtext = compact(random_card.text_content() or "")
                assert "Bar-history random-entry null PASSED" in rtext and "actual normalized total 0.9824" in rtext
                assert "direction-randomised report-only proxy" not in rtext.lower()
                # Both mismatch-warning paths: proof window differs, bar window matches on HYDRA.
                expected_proof_mismatch = proof_mismatch_text(manifest, hydra_report)
                pwarn = page.locator('[data-testid="proof-window-warning"]')
                assert pwarn.count() == 1 and compact(pwarn.inner_text()) == expected_proof_mismatch
                pgwarn = page.locator('[data-testid="proof-gate-warning"]')
                assert pgwarn.count() == 1 and compact(pgwarn.inner_text()) == expected_proof_mismatch
                assert page.locator('[data-testid="barproof-window-warning"]').count() == 0
                assert page.locator('[data-testid="barproof-gate-warning"]').count() == 0
                assert page.locator('[data-testid="proof-summary"]').is_visible()
                assert page.locator('[data-testid="barproof-summary"]').is_visible()
                assert page.locator('[data-testid="bar-random-caveat"]').count() == 1
                assert ls_get(page, "proof", HYDRA) and ls_get(page, "barproof", HYDRA)
                headline = compact(page.locator(".vet-metrics").inner_text()).lower()
                assert "real mt5 proof attached" in headline and "49 / 49" in headline
                assert "bar-history p95" in headline and "random percentile" in headline
                ok(f"Both attached: parameter_grid still proof-overridden ({statuses['parameter_grid']}, 49 proof rows, MT5 proof chip), random stays bar-overridden ({statuses['random']}, bar chip), both evidence panels visible, proof window mismatch warning shown once in panel + grid card, bar window matches, verdict counts recomputed "
                   f"{expected_verdict(statuses)}; both localStorage keys stored")

                # ------------------------------------------------------------- remove bar while proof remains
                page.locator("button", has_text="Remove bar evidence").click()
                wait_bar_detached(page)
                wait_gate_statuses(page, statuses)
                assert page.locator('article.vet-gate[data-gate-id="random"]').evaluate("(e) => e.outerHTML") == original_random_html, "removing bar proof while manifest attached did not restore the original random gate"
                assert page.locator('article.vet-gate[data-gate-id="parameter_grid"] [data-testid="gate-proof-chip"]').count() == 1
                assert page.locator('[data-testid="proof-summary"]').is_visible()
                assert page.locator('[data-testid="proof-gate-table"] tbody tr').count() == len(manifest["configs"])
                assert compact(page.locator(".vet-caveat-card", has_text="What this does not prove").inner_text()) == original_caveat_text
                assert ls_get(page, "barproof", HYDRA) is None and ls_get(page, "proof", HYDRA)
                assert verdict_state(page) == expected_verdict(statuses)
                # Removing the manifest too restores the original grid gate/card.
                page.get_by_role("button", name="Remove proof", exact=True).click()
                page.wait_for_function("() => !document.querySelector('[data-testid=\"proof-summary\"]')", timeout=15000)
                wait_gate_statuses(page, original_statuses)
                assert page.locator('article.vet-gate[data-gate-id="parameter_grid"]').evaluate("(e) => e.outerHTML") == before_other_html["parameter_grid"]
                assert page.locator('article.vet-gate[data-gate-id="random"]').evaluate("(e) => e.outerHTML") == original_random_html
                assert ls_get(page, "proof", HYDRA) is None and ls_get(page, "barproof", HYDRA) is None
                assert verdict_state(page) == expected_verdict(original_statuses)
                ok("Independence on Remove: removing bar while manifest stays attached restores original random gate/caveat but keeps proof parameter_grid override; removing manifest then restores original grid card; both keys clear; verdict counts track final gates")

                ctx.close()
            finally:
                browser.close()

        assert not ERRORS, ERRORS[:20]
        ok("No page errors and no console errors across attach/reload/switch/mismatch/remove/malformed/both-attached flows")
        assert REQUESTS, "no requests recorded"
        for r in REQUESTS:
            parts = urllib.parse.urlsplit(r["url"])
            assert r["method"] == "GET", f"non-GET request: {r}"
            if parts.scheme in ("http", "https"):
                assert parts.hostname == "127.0.0.1" and parts.port == PORT, f"request left static QA server: {r['url']}"
                assert parts.path.startswith(PREFIX + "/"), f"request outside {PREFIX}/: {r['url']}"
            assert "/api/" not in parts.path and "/api/" not in r["url"], f"/api request in browser edition: {r['url']}"
        api = [r for r in REQUESTS if "/api/" in r["url"]]
        assert not api, api[:5]
        ok(f"Network: {len(REQUESTS)} requests, all GET to 127.0.0.1:{PORT}{PREFIX}/, zero /api/, no external hosts")
        result = {
            "passed": len(CHECKS), "checks": CHECKS, "requests": len(REQUESTS),
            "real_bar_state": {k: bar["comparison"][k] for k in ("p95", "percentile_rank", "pass", "verdict")},
            "real_bar_actual": bar["actual"]["total_return"],
            "real_bar_paths": bar["random"]["paths_valid"], "real_bar_trades": bar["trades"]["used"],
            "real_bar_bars": bar["bars"]["count_in_window"],
            "hydra_original_statuses": original_statuses,
            "hydra_combined_expected_grid": expected_grid,
            "screenshot": str(SHOT.relative_to(APP)),
            "mobile_screenshot": str(SHOT_MOBILE.relative_to(APP)),
            "gate_screenshot": str(SHOT_GATE.relative_to(APP)),
            "synthetic_invalid_fixtures": ["malformed", "wrong-schema", "tampered-pass", "lengths-mismatch"],
        }
        log("QA_BAR_PROOF_RESULT " + json.dumps(result))
        return 0
    except Exception as exc:
        log("QA_BAR_PROOF_FAILURE " + repr(exc))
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
