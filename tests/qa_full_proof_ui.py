#!/usr/bin/env python3
"""Browser QA for ALL four Vetting evidence attachments (proof, bar, altered-history, late-fill).

Serves ONLY the built static dist at /piplens/ (no FastAPI, no Vite). Covers:
- attach altered-history evidence alone: real FAIL card + noise gate override + caveat/headline,
  other six gate cards DOM-identical, storage piplens.alteredproof.<runId>;
- attach late-fill evidence alone (with altered attached): real PASS card with delay table,
  base reference, order-accounting counters, delay gate override + caveat;
- attach the real proof manifest and bar benchmark on top: parameter_grid pass 49/49, random
  bar-harness pass, noise FAIL 93/100, delay pass (43.42/46.02/41.47), all caveats composed,
  final counts 6 pass / 1 fail / 0 insufficient, verdict REJECT, baseline/holdout/MC unchanged;
- localStorage persists all four across reload and run switch away/back;
- removing each evidence item restores ONLY its gate/caveat/headline/storage key, then re-attach;
- malformed/tampered altered-history and late-fill files show inline alerts and change nothing;
- zero /api requests, no console/page errors, mobile 390 no horizontal overflow.

Run after building the static edition:
    $env:TEMP="$PWD\\.tmp"; $env:TMP=$env:TEMP; $env:VITE_STATIC="1"; $env:VITE_BASE="./"; npm run build:pages
    python tests/qa_full_proof_ui.py
Log: qa_full_proof_ui.log  Screenshots: screenshots/full_proof_ui_*.png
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
MANIFEST = APP / "proof" / "results" / "smoke-2025-05-01_2025-05-08" / "manifest.json"
BAR = APP / "proof" / "results" / "hydra-bar-benchmark" / "bar_evidence.json"
ALTERED = APP / "proof" / "results" / "hydra-altered-history" / "altered_evidence.json"
LATE = APP / "proof" / "results" / "hydra-late-fill" / "late_fill_evidence.json"
HYDRA = "hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter"
OTHER = "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"
LOG_PATH = APP / "qa_full_proof_ui.log"
SHOT_DIR = APP / "screenshots"
TMP = APP / ".tmp"
PREFIX = "/piplens"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
GATE_IDS = ["baseline", "holdout", "noise", "random", "delay", "monte_carlo", "parameter_grid"]
PREFIXES = {"proof": "piplens.proof", "barproof": "piplens.barproof",
            "alteredproof": "piplens.alteredproof", "latefillproof": "piplens.latefillproof"}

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


def table_rows(page, testid: str):
    return page.evaluate(
        "(id) => [...document.querySelectorAll('[data-testid=\"' + id + '\"] tbody tr')]"
        ".map(tr => [...tr.querySelectorAll('td')].map(td => td.innerText.trim()))", testid)


def gate_metrics(page, gid: str) -> dict:
    return page.evaluate(
        "(gid) => { const card = document.querySelector('article.vet-gate[data-gate-id=\"' + gid + '\"]');"
        " if (!card) return {}; const o = {};"
        " card.querySelectorAll('.vet-gate-metric').forEach(m => {"
        " o[m.querySelector('dt').textContent.trim()] = m.querySelector('dd').innerText.trim(); }); return o; }", gid)


def gate_text(page, gid: str) -> str:
    return compact(page.locator(f'article.vet-gate[data-gate-id="{gid}"]').text_content() or "")


def gate_html(page, gid: str) -> str:
    return page.locator(f'article.vet-gate[data-gate-id="{gid}"]').evaluate("(e) => e.outerHTML")


def caveat_card(page):
    return page.locator(".vet-caveat-card", has_text="What this does not prove")


def caveat_text(page) -> str:
    return compact(caveat_card(page).inner_text())


def caveat_ids(page):
    return caveat_card(page).locator("li").evaluate_all("els => els.map(e => e.getAttribute('data-testid'))")


def wait_altered_attached(page, timeout: int = 30000) -> None:
    page.locator('[data-testid="alteredproof-summary"]').wait_for(state="visible", timeout=timeout)
    page.wait_for_function(
        "() => !!document.querySelector('article.vet-gate[data-gate-id=\"noise\"] [data-testid=\"gate-alteredproof-chip\"]')",
        timeout=15000)


def wait_altered_detached(page, timeout: int = 15000) -> None:
    page.wait_for_function(
        "() => !document.querySelector('[data-testid=\"alteredproof-summary\"]')"
        " && !document.querySelector('[data-testid=\"gate-alteredproof-chip\"]')", timeout=timeout)


def wait_late_attached(page, timeout: int = 30000) -> None:
    page.locator('[data-testid="latefillproof-summary"]').wait_for(state="visible", timeout=timeout)
    page.wait_for_function(
        "() => !!document.querySelector('article.vet-gate[data-gate-id=\"delay\"] [data-testid=\"gate-latefillproof-chip\"]')",
        timeout=15000)


def wait_late_detached(page, timeout: int = 15000) -> None:
    page.wait_for_function(
        "() => !document.querySelector('[data-testid=\"latefillproof-summary\"]')"
        " && !document.querySelector('[data-testid=\"gate-latefillproof-chip\"]')", timeout=timeout)


def wait_bar_attached(page, timeout: int = 30000) -> None:
    page.locator('[data-testid="barproof-summary"]').wait_for(state="visible", timeout=timeout)
    page.wait_for_function(
        "() => !!document.querySelector('article.vet-gate[data-gate-id=\"random\"] [data-testid=\"gate-barproof-chip\"]')",
        timeout=15000)


def wait_proof_attached(page, manifest: dict, timeout: int = 30000) -> None:
    page.locator('[data-testid="proof-summary"]').wait_for(state="visible", timeout=timeout)
    page.wait_for_function(
        "(n) => document.querySelectorAll('[data-testid=\"proof-table\"] tbody tr').length === n",
        arg=len(manifest["configs"]), timeout=timeout)


def wait_all_attached(page, manifest: dict, expected_statuses: dict) -> None:
    wait_proof_attached(page, manifest)
    wait_bar_attached(page)
    wait_altered_attached(page)
    wait_late_attached(page)
    wait_gate_statuses(page, expected_statuses)


def ls_get(page, prefix: str, run_id: str):
    return page.evaluate("(k) => localStorage.getItem(k)", f"{PREFIXES[prefix]}.{run_id}")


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


def pf_text(value) -> str:
    return "∞*" if value is None else js_fmt(value, 2)


def late_table_expected(late: dict):
    rows = []
    for r in late["results"]:
        rows.append([
            f"{r['delay_bars']} bar" + ("" if r["delay_bars"] == 1 else "s"),
            js_fmt(r["trades"], 0),
            js_money(r["net_profit"], 2, True),
            pf_text(r["profit_factor"]),
            f"{js_fmt(r['win_rate_pct'], 2)}%",
            f"{js_money(r['max_drawdown'], 2, False)} ({js_fmt(r['max_drawdown_pct'], 2)}%)",
            js_fmt(r["gap_through_fills"], 0),
            js_fmt(r["trigger_price_fills"], 0),
        ])
    return rows


def late_counter_expected(late: dict):
    rows = []
    for r in late["results"]:
        rows.append([
            f"{r['delay_bars']} bar" + ("" if r["delay_bars"] == 1 else "s"),
            js_fmt(r["pending_orders_placed"], 0), js_fmt(r["filled_orders"], 0),
            js_fmt(r["missed_before_eligible"], 0), js_fmt(r["canceled_after_eligible_unfilled"], 0),
            js_fmt(r["unfilled_at_end"], 0), js_fmt(r["rejected_at_placement"], 0),
            js_fmt(r["triggered_while_ineligible"], 0),
        ])
    return rows


def delay_gate_table_expected(late: dict):
    rows = []
    for r in late["results"]:
        rows.append([
            f"{r['delay_bars']} bar" + ("" if r["delay_bars"] == 1 else "s"),
            js_fmt(r["trades"], 0), js_money(r["net_profit"], 2, True), pf_text(r["profit_factor"]),
            f"{js_fmt(r['win_rate_pct'], 2)}%",
            f"{js_money(r['max_drawdown'], 2, False)} ({js_fmt(r['max_drawdown_pct'], 2)}%)",
            f"{js_fmt(r['gap_through_fills'], 0)} / {js_fmt(r['trigger_price_fills'], 0)}",
        ])
    return rows


def assert_summary(page, name: str, expected: str) -> None:
    got = compact(page.locator(f'[data-testid="{name}"]').inner_text())
    assert compact(expected) in got, (name, got[:300], expected)


def assert_altered_card(page, altered: dict):
    assert compact(page.locator('[data-testid="altered-status"]').inner_text()) == ("PASS" if altered["pass"] else "FAIL")
    assert_summary(page, "altered-window", f"{altered['window']['from_date']}→{altered['window']['to_date']}")
    assert compact(page.locator('[data-testid="altered-seed"]').inner_text()) == str(altered["seed"])
    assert compact(page.locator('[data-testid="altered-paths"]').inner_text()) == js_fmt(altered["paths"], 0)
    assert compact(page.locator('[data-testid="altered-profitable"]').inner_text()) == (
        f"{js_fmt(altered['profitable_count'], 0)} / {js_fmt(altered['paths'], 0)}")
    assert compact(page.locator('[data-testid="altered-profitable-pct"]').inner_text()) == f"{js_fmt(altered['profitable_pct'], 2)}%"
    req = altered["required_profitable_pct"]
    req_text = f"{int(req)}%" if float(req).is_integer() else f"{js_fmt(req, 2)}%"
    assert compact(page.locator('[data-testid="altered-required-pct"]').inner_text()) == req_text
    assert compact(page.locator('[data-testid="altered-worst"]').inner_text()) == js_money(altered["worst_net"], 2, True)
    assert compact(page.locator('[data-testid="altered-median"]').inner_text()) == js_money(altered["median_net"], 2, True)
    assert compact(page.locator('[data-testid="altered-best"]').inner_text()) == js_money(altered["best_net"], 2, True)
    base = altered["base_metrics"]
    base_text = compact(page.locator('[data-testid="altered-base"]').inner_text())
    for needle in [f"{js_fmt(base['trades'], 0)} trades", f"net {js_money(base['net_profit'], 2, True)}",
                   f"PF {js_fmt(base['profit_factor'], 2)}", f"win {js_fmt(base['win_rate_pct'], 2)}%",
                   f"max DD {js_money(base['max_drawdown'], 2, False)}"]:
        assert needle in base_text, (needle, base_text)
    method = compact(page.locator('[data-testid="altered-method"]').inner_text())
    assert altered["alteration"]["method"] in method, method[:300]
    assert "Within each server/UTC calendar day" in method
    lim = page.locator('[data-testid="altered-limitations"] li').all_inner_texts()
    assert len(lim) == len(altered["scope"]), (len(lim), len(altered["scope"]))
    joined = compact(" ".join(lim))
    assert "Modified histories are synthetic replay tests, not out-of-sample (OOS) data" in joined, joined[:200]
    assert "M15/H1/H4/D1 pivot bars are unchanged" in joined
    panel_text = compact(page.locator('[data-testid="alteredproof-panel"]').inner_text())
    for forbidden in ["hydra-breakout-scalper", "Users\\", "C:\\", "_data"]:
        assert forbidden not in panel_text, f"local path leaked into altered panel: {forbidden}"


def assert_late_card(page, late: dict):
    assert compact(page.locator('[data-testid="latefill-status"]').inner_text()) == ("PASS" if late["pass"] else "FAIL")
    assert_summary(page, "latefill-window", f"{late['window']['from_date']}→{late['window']['to_date']}")
    assert compact(page.locator('[data-testid="latefill-delays"]').inner_text()) == (
        f"{' / '.join(str(d) for d in late['delays'])} M1 bars")
    assert "Matched the MT5 oracle reference" in compact(page.locator('[data-testid="latefill-reference"]').inner_text())
    base = late["base"]
    base_text = compact(page.locator('[data-testid="latefill-base"]').inner_text())
    for needle in [f"{js_fmt(base['trades'], 0)} trades", f"net {js_money(base['net_profit'], 2, True)}",
                   f"PF {pf_text(base['profit_factor'])}", f"win rate {js_fmt(base['win_rate_pct'], 2)}%",
                   f"max DD {js_money(base['max_drawdown'], 2, False)} ({js_fmt(base['max_drawdown_pct'], 2)}%)",
                   f"final balance {js_money(base['final_balance'], 2, False)}", "0 open", "MATCHED"]:
        assert needle in base_text, (needle, base_text)
    assert table_rows(page, "latefill-table") == late_table_expected(late), table_rows(page, "latefill-table")
    assert table_rows(page, "latefill-counters-table") == late_counter_expected(late), table_rows(page, "latefill-counters-table")
    lim_block = compact(page.locator('[data-testid="latefill-limitation"]').inner_text())
    for needle in ["Entry fills are delayed 1 / 2 / 3 M1 bars only", "not delayed", "M1 OHLC",
                   "deterministic N-bar", "not live-broker execution", "one week (2025-05-01→2025-05-08)",
                   "not out-of-sample or forward evidence"]:
        assert needle in lim_block, (needle, lim_block[:300])
    lim = page.locator('[data-testid="latefill-limitations"] li').all_inner_texts()
    assert len(lim) == len(late["limitations"]), (len(lim), len(late["limitations"]))
    joined = compact(" ".join(lim))
    assert "Bar-level MT5 '1 minute OHLC' tick/spread model, not live-broker execution" in joined, joined[:200]
    assert "Only entry fills are delayed" in joined
    method = compact(page.locator('[data-testid="latefill-method"]').inner_text())
    assert "eligible_at" in method, method[:300]
    assert "At the first eligible check" in method
    panel_text = compact(page.locator('[data-testid="latefillproof-panel"]').inner_text())
    for forbidden in ["hydra-breakout-scalper", "Users\\", "C:\\", "_data"]:
        assert forbidden not in panel_text, f"local path leaked into late-fill panel: {forbidden}"


def other_gate_html(page, keep: str) -> dict:
    return gates_html(page, exclude=(keep,))


def main() -> int:
    assert DIST.is_dir(), "dist missing — build the static edition first"
    index_html = (DIST / "index.html").read_text(encoding="utf-8")
    assert 'src="./assets/' in index_html, "dist is not a relative-base static build — rebuild with VITE_STATIC=1 VITE_BASE=./"
    for path in (MANIFEST, BAR, ALTERED, LATE):
        assert path.is_file(), f"real evidence missing: {path}"
    assert Path(CHROME).is_file(), CHROME
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    bar = json.loads(BAR.read_text(encoding="utf-8"))
    altered = json.loads(ALTERED.read_text(encoding="utf-8"))
    late = json.loads(LATE.read_text(encoding="utf-8"))
    hydra_report = json.loads((DIST / "static" / "vet" / f"{HYDRA}.json").read_text(encoding="utf-8"))
    other_report = json.loads((DIST / "static" / "vet" / f"{OTHER}.json").read_text(encoding="utf-8"))
    hydra_original = {g["id"]: g["status"] for g in hydra_report["gates"]}
    other_original = {g["id"]: g["status"] for g in other_report["gates"]}
    expected_grid = expected_gate_status(manifest, hydra_report["config"])

    # Sanity-check the REAL evidence snapshot this QA is built around.
    assert altered["schema"] == "piplens.proof.altered_history/1" and altered["pass"] is False
    assert altered["paths"] == 100 and altered["profitable_count"] == 93 and altered["profitable_pct"] == 93.0
    assert altered["required_profitable_pct"] == 100.0 and altered["worst_net"] == -129.61
    assert altered["median_net"] == 145.49 and altered["best_net"] == 922.23 and altered["seed"] == 20261226
    assert late["schema"] == "piplens.proof.late_fill/1" and late["pass"] is True
    assert late["delays"] == [1, 2, 3]
    assert [r["net_profit"] for r in late["results"]] == [43.42, 46.02, 41.47]
    assert [r["profit_factor"] for r in late["results"]] == [1.19, 1.22, 1.18]
    assert [r["trades"] for r in late["results"]] == [96, 95, 91]
    assert [r["gap_through_fills"] for r in late["results"]] == [12, 9, 7]
    assert [r["trigger_price_fills"] for r in late["results"]] == [84, 86, 84]
    assert late["base"]["trades"] == 95 and late["base"]["net_profit"] == 69.37 and late["base"]["profit_factor"] == 1.32
    assert bar["comparison"]["pass"] is True
    assert expected_grid == "pass", expected_grid

    final_statuses = {
        "baseline": "pass", "holdout": "pass", "noise": "fail", "random": "pass",
        "delay": "pass", "monte_carlo": "pass", "parameter_grid": "pass",
    }
    assert hydra_original == {"baseline": "pass", "holdout": "pass", "noise": "insufficient", "random": "pass",
                              "delay": "fail", "monte_carlo": "pass", "parameter_grid": "insufficient"}, hydra_original
    assert final_statuses["noise"] == ("pass" if altered["pass"] else "fail")
    assert final_statuses["delay"] == ("pass" if late["pass"] else "fail")
    assert final_statuses["parameter_grid"] == expected_grid

    altered_pass_only = {**hydra_original, "noise": "fail"}
    altered_late = {**altered_pass_only, "delay": "pass"}
    proof_altered_late = {**altered_late, "parameter_grid": "pass"}

    log(f"QA_FULL_PROOF source altered={ALTERED.relative_to(APP)} bytes={ALTERED.stat().st_size} pass={altered['pass']} "
        f"profitable={altered['profitable_count']}/{altered['paths']} worst={altered['worst_net']} required={altered['required_profitable_pct']}")
    log(f"QA_FULL_PROOF source late={LATE.relative_to(APP)} bytes={LATE.stat().st_size} pass={late['pass']} delays={late['delays']} "
        f"nets={[r['net_profit'] for r in late['results']]} pfs={[r['profit_factor'] for r in late['results']]} base={late['base']['net_profit']}")
    log(f"QA_FULL_PROOF hydra_original={hydra_original} other_original={other_original} final_expected={final_statuses} expected_proof_grid={expected_grid}")

    global PORT
    server = ThreadingHTTPServer(("127.0.0.1", 0), DistHandler)
    PORT = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log(f"QA_FULL_PROOF server=http://127.0.0.1:{PORT}{PREFIX}/ dist_only=True chrome={CHROME}")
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

                # ------------------------------------------------ pre-attach
                assert gate_map(page) == hydra_original, (gate_map(page), hydra_original)
                assert verdict_state(page) == expected_verdict(hydra_original)
                for prefix, summary in [("proof", "proof-summary"), ("barproof", "barproof-summary")]:
                    assert page.locator(f'[data-testid="{prefix}-panel"]').count() == 1
                    assert page.locator(f'[data-testid="{summary}"]').count() == 0
                    assert ls_get(page, prefix, HYDRA) is None
                for prefix, panel, summary, btn in [
                    ("alteredproof", "alteredproof-panel", "alteredproof-summary", "Attach altered-history evidence (.json)"),
                    ("latefillproof", "latefillproof-panel", "latefillproof-summary", "Attach late-fill evidence (.json)"),
                ]:
                    assert page.locator(f'[data-testid="{panel}"]').count() == 1
                    assert page.locator(f'[data-testid="{summary}"]').count() == 0
                    assert page.locator(f'[data-testid="{prefix}-file-input"]').count() == 1
                    assert page.locator("button", has_text=btn).count() == 1
                    assert ls_get(page, prefix, HYDRA) is None
                assert page.locator('[data-testid="alteredproof-error"]').count() == 0
                assert page.locator('[data-testid="latefillproof-error"]').count() == 0
                assert page.locator('[data-testid="alteredproof-attached-chip"]').count() == 0
                assert page.locator('[data-testid="latefillproof-attached-chip"]').count() == 0
                for btn in ["Remove altered evidence", "Remove late-fill evidence"]:
                    assert page.locator("button", has_text=btn).count() == 0
                pre_caveat = caveat_text(page)
                assert caveat_ids(page) == ["caveat-retrospective-holdout", "caveat-no-bar-tick-replay",
                                            "caveat-no-true-random-benchmark", "caveat-late-fill-proxy",
                                            "caveat-no-live-approval"], caveat_ids(page)
                for phrase in ["Retrospective holdout, not untouched out-of-sample data.", "No bar/tick replay.",
                               "No true random-entry benchmark.", "Late-fill is a proxy.", "No live approval."]:
                    assert phrase in pre_caveat, phrase
                original_html = gates_html(page)
                original_headline = compact(page.locator(".vet-metrics").inner_text())
                original_charts = compact(page.locator(".vet-charts").inner_text())
                original_caveat_text = pre_caveat
                ok("Pre-attach: four independent single evidence panels (proof, bar, altered, late); no summaries/chips/"
                   "errors; original noise insufficient / delay fail; original five caveats; no storage keys")

                # ------------------------------------------------ altered-history only
                page.locator('[data-testid="alteredproof-file-input"]').set_input_files(str(ALTERED))
                wait_altered_attached(page)
                assert page.locator('[data-testid="alteredproof-error"]').count() == 0
                assert page.locator('[data-testid="alteredproof-panel"]').count() == 1
                assert page.locator('[data-testid="alteredproof-attached-chip"]').count() == 1
                assert page.locator("button", has_text="Remove altered evidence").count() == 1
                assert_altered_card(page, altered)
                noise = page.locator('article.vet-gate[data-gate-id="noise"]')
                assert gate_map(page)["noise"] == "fail"
                noise_text = gate_text(page, "noise")
                noise_title = compact(noise.locator("h4").inner_text())
                assert noise_title == "Altered-history replay", noise_title
                expected_summary = (f"{altered['profitable_count']}/{altered['paths']} altered M1 histories profitable "
                                    f"({js_fmt(altered['profitable_pct'], 2)}%); required 100% → FAIL; worst −$129.61.")
                assert expected_summary in noise_text, noise_text[:600]
                assert noise.locator('[data-testid="gate-alteredproof-chip"]').count() == 1
                gm = gate_metrics(page, "noise")
                assert gm.get("Profitable histories") == "93 / 100", gm
                assert gm.get("Profitable %") == "93.00%", gm
                assert gm.get("Required profitable %") == "100.00%", gm
                assert gm.get("Worst net") == "−$129.61", gm
                assert gm.get("Median net") == "+$145.49", gm
                assert gm.get("Best net") == "+$922.23", gm
                assert gm.get("Paths") == "100", gm
                for needle in ["parity-tested HYDRA engine", "only M1 was altered", "M15/H1/H4/D1 pivot bars stayed original",
                               "One week (2025-05-01→2025-05-08)", "not out-of-sample or future data", "Synthetic altered-history replay"]:
                    assert needle.lower() in noise_text.lower(), (needle, noise_text[:800])
                assert "Derived from the attached altered-history evidence" in noise_text
                assert "price-shock proxy" not in noise_text.lower() or "replaces the price-shock proxy" in noise_text.lower()
                for gid in GATE_IDS:
                    if gid != "noise":
                        assert gate_html(page, gid) == original_html[gid], f"{gid} DOM changed after attaching altered-history"
                assert verdict_state(page) == expected_verdict(altered_pass_only), (verdict_state(page), expected_verdict(altered_pass_only))
                stored = ls_get(page, "alteredproof", HYDRA)
                assert stored and json.loads(stored)["schema"] == "piplens.proof.altered_history/1"
                assert json.loads(stored)["pass"] is False
                for prefix in ("proof", "barproof", "latefillproof"):
                    assert ls_get(page, prefix, HYDRA) is None, f"{prefix} key unexpectedly set"
                # caveats / headline
                ids = caveat_ids(page)
                assert ids == ["caveat-retrospective-holdout", "altered-history-caveat", "caveat-no-true-random-benchmark",
                               "caveat-late-fill-proxy", "caveat-no-live-approval"], ids
                alt_caveat = compact(page.locator('[data-testid="altered-history-caveat"]').inner_text())
                for needle in ["Altered M1 history replay FAIL:", "93/100 altered M1 histories profitable (93.00%)",
                               "required 100% → FAIL", "worst −$129.61.", "Only M1 was altered and higher-timeframe pivot bars stayed original",
                               "not full tick replay", "not out-of-sample"]:
                    assert needle in alt_caveat, (needle, alt_caveat)
                card_text = caveat_text(page)
                assert "No bar/tick replay." not in card_text and "No true random-entry benchmark." in card_text
                assert "Late-fill is a proxy." in card_text and "No live approval." in card_text
                assert "Retrospective holdout" in card_text
                headline = compact(page.locator(".vet-metrics").inner_text())
                assert "worst altered-history net" in headline.lower() and "−$129.61" in headline, headline
                assert "93 / 100 histories profitable" in headline and "required 100%" in headline, headline
                assert "worst noise net" not in headline.lower()
                ok("Altered-history only: real FAIL card (window/seed/paths/93-100/93.00%/required 100%/worst −$129.61/"
                   "median +$145.49/best +$922.23/base 95/+$69.37/1.32/method/4 scope limits, no local paths); noise gate "
                   "replaced (title/summary/metrics/limitation/chip); other six gates DOM-identical; caveat replaced; "
                   "headline now worst altered-history net; storage piplens.alteredproof.<runId> set; counts "
                   f"{expected_verdict(altered_pass_only)['counts']}")

                # ------------------------------------------------ late-fill evidence (altered stays attached)
                pre_late_html = gates_html(page)
                page.locator('[data-testid="latefillproof-file-input"]').set_input_files(str(LATE))
                wait_late_attached(page)
                assert page.locator('[data-testid="latefillproof-error"]').count() == 0
                assert page.locator('[data-testid="latefillproof-panel"]').count() == 1
                assert page.locator('[data-testid="latefillproof-attached-chip"]').count() == 1
                assert page.locator("button", has_text="Remove late-fill evidence").count() == 1
                assert_altered_card(page, altered)
                assert_late_card(page, late)
                delay = page.locator('article.vet-gate[data-gate-id="delay"]')
                assert gate_map(page)["delay"] == "pass"
                delay_text = gate_text(page, "delay")
                assert compact(delay.locator("h4").inner_text()) == "Late-fill replay"
                assert delay.locator('[data-testid="gate-latefillproof-chip"]').count() == 1
                for needle in ["Late-fill replay PASS", "1 bar: net +$43.42, PF 1.19", "2 bars: net +$46.02, PF 1.22",
                               "3 bars: net +$41.47, PF 1.18", "Base (0 delay) net +$69.37, PF 1.32 matches the MT5 oracle reference",
                               "Entry fills only; not live-broker execution"]:
                    assert needle in delay_text, (needle, delay_text[:900])
                gm = gate_metrics(page, "delay")
                assert gm.get("Base net") == "+$69.37", gm
                assert gm.get("Base PF") == "1.32×", gm
                assert gm.get("Delay 1 net") == "+$43.42" and gm.get("Delay 1 PF") == "1.19×", gm
                assert gm.get("Delay 2 net") == "+$46.02" and gm.get("Delay 2 PF") == "1.22×", gm
                assert gm.get("Delay 3 net") == "+$41.47" and gm.get("Delay 3 PF") == "1.18×", gm
                assert gm.get("Profitable horizons") == "3 / 3", gm
                assert table_rows(page, "delay-proof-table") == delay_gate_table_expected(late), table_rows(page, "delay-proof-table")
                for needle in ["Entry fills are delayed 1 / 2 / 3 M1 bars only", "not delayed", "M1 OHLC",
                               "deterministic N-bar", "not live-broker execution", "in-sample replay, not out-of-sample or forward evidence"]:
                    assert needle in delay_text, (needle, delay_text[:900])
                for stale in ["Adverse late-fill cost turns at least one horizon", "Delay bars tested", "Cost per bar",
                              "Worst delayed net"]:
                    assert stale not in delay_text, stale
                for gid in GATE_IDS:
                    if gid != "delay":
                        assert gate_html(page, gid) == pre_late_html[gid], f"{gid} DOM changed after attaching late-fill"
                ids = caveat_ids(page)
                assert ids == ["caveat-retrospective-holdout", "altered-history-caveat", "caveat-no-true-random-benchmark",
                               "late-fill-caveat", "caveat-no-live-approval"], ids
                late_caveat = compact(page.locator('[data-testid="late-fill-caveat"]').inner_text())
                for needle in ["Late-fill replay PASS:", "net +$43.42 / +$46.02 / +$41.47 and PF 1.19 / 1.22 / 1.18",
                               "entry fills delayed 1–3 M1 bars; exits/cancels were not delayed; "
                               "no order queue/partial fills/live-broker simulation", "M1 OHLC bar model, not live broker"]:
                    assert needle in late_caveat, (needle, late_caveat)
                card_text = caveat_text(page)
                assert "Late-fill is a proxy." not in card_text and "No bar/tick replay." not in card_text
                assert "No true random-entry benchmark." in card_text and "No live approval." in card_text
                assert "Altered M1 history replay FAIL:" in card_text
                assert ls_get(page, "latefillproof", HYDRA) and json.loads(ls_get(page, "latefillproof", HYDRA))["schema"] == "piplens.proof.late_fill/1"
                assert verdict_state(page) == expected_verdict(altered_late), (verdict_state(page), expected_verdict(altered_late))
                SHOT_DIR.mkdir(parents=True, exist_ok=True)
                page.locator('[data-testid="latefillproof-panel"]').scroll_into_view_if_needed()
                page.locator('[data-testid="latefillproof-panel"]').screenshot(path=str(SHOT_DIR / "full_proof_ui_latefill.png"), animations="disabled", timeout=120000)
                page.locator('article.vet-gate[data-gate-id="delay"]').scroll_into_view_if_needed()
                page.locator('article.vet-gate[data-gate-id="delay"]').screenshot(path=str(SHOT_DIR / "full_proof_ui_delay_gate.png"), animations="disabled", timeout=120000)
                ok("Late-fill attached (altered stays): real PASS card with delays table [1/2/3: 96/+$43.42/1.19/47.92%/$104.80; "
                   "95/+$46.02/1.22/49.47%/$82.64; 91/+$41.47/1.18/53.85%/$106.74], gap/trigger 12/84, 9/86, 7/84, order-accounting "
                   "counters, base 95/+$69.37/1.32 matched, limitation; delay gate replaced with real rows/metrics/limitation; "
                   "other six gate cards DOM-identical; late caveat replaced; verdict "
                   f"{expected_verdict(altered_late)['counts']}")

                # ------------------------------------------------ attach proof manifest
                pre_proof_html = gates_html(page)
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(MANIFEST))
                wait_proof_attached(page, manifest)
                assert gate_map(page)["parameter_grid"] == "pass"
                assert verdict_state(page) == expected_verdict(proof_altered_late), (verdict_state(page), expected_verdict(proof_altered_late))
                s = manifest["summary"]
                grid_text = gate_text(page, "parameter_grid")
                assert f"{s['valid']}/{s['planned_is']} real MT5 neighbour runs valid" in grid_text, grid_text[:500]
                assert f"{s['profitable']}/{s['valid']} profitable ({js_fmt(s['profitable_pct'], 2)}%)" in grid_text
                assert page.locator('[data-testid="proof-gate-table"] tbody tr').count() == len(manifest["configs"])
                assert page.locator('article.vet-gate[data-gate-id="parameter_grid"] [data-testid="gate-proof-chip"]').count() == 1
                for gid in GATE_IDS:
                    if gid != "parameter_grid":
                        assert gate_html(page, gid) == pre_proof_html[gid], f"{gid} DOM changed after attaching proof"
                expected_pm = proof_mismatch_text(manifest, hydra_report)
                pwarn = page.locator('[data-testid="proof-window-warning"]')
                assert pwarn.count() == 1 and compact(pwarn.inner_text()) == expected_pm, compact(pwarn.inner_text())
                pgwarn = page.locator('[data-testid="proof-gate-warning"]')
                assert pgwarn.count() == 1 and compact(pgwarn.inner_text()) == expected_pm
                assert expected_pm in grid_text
                assert page.locator('[data-testid="proof-stat-valid"]').inner_text().strip() == "49"
                assert ls_get(page, "proof", HYDRA) and json.loads(ls_get(page, "proof", HYDRA))["schema"] == "piplens.proof.manifest/1"
                for prefix in ("alteredproof", "latefillproof"):
                    assert ls_get(page, prefix, HYDRA), f"{prefix} lost while attaching proof"
                assert ls_get(page, "barproof", HYDRA) is None, "bar evidence was not attached yet"
                assert caveat_ids(page) == ["caveat-retrospective-holdout", "altered-history-caveat",
                                            "caveat-no-true-random-benchmark", "late-fill-caveat", "caveat-no-live-approval"]
                ok("Proof manifest attached on top: parameter_grid PASS 49/49 with 49 proof rows + MT5 proof chip; proof window "
                   "mismatch warning shown in panel and grid card; other six gate cards DOM-identical; noise/delay replay "
                   f"overrides kept; counts {expected_verdict(proof_altered_late)['counts']}; both replay storage keys intact")

                # ------------------------------------------------ attach bar benchmark -> all four
                pre_bar_html = gates_html(page)
                page.locator('[data-testid="barproof-file-input"]').set_input_files(str(BAR))
                wait_bar_attached(page)
                assert gate_map(page) == final_statuses, (gate_map(page), final_statuses)
                random = page.locator('article.vet-gate[data-gate-id="random"]')
                assert compact(random.locator("h4").inner_text()) == "Bar-history random-entry null"
                assert random.locator('[data-testid="gate-barproof-chip"]').count() == 1
                rtext = gate_text(page, "random")
                assert "Bar-history random-entry null PASSED" in rtext
                assert f"actual normalized total {js_fmt(bar['actual']['total_return'], 4)}" in rtext, rtext[:500]
                assert f"p95 threshold {js_fmt(bar['comparison']['p95'], 4)}" in rtext, rtext[:500]
                assert "Bar-level null only — not an EA/tick replay" in rtext
                for gid in GATE_IDS:
                    if gid != "random":
                        assert gate_html(page, gid) == pre_bar_html[gid], f"{gid} DOM changed after attaching bar evidence"
                assert page.locator('[data-testid="barproof-window-warning"]').count() == 0
                assert page.locator('[data-testid="barproof-error"]').count() == 0
                assert verdict_state(page) == {"verdict": "REJECT", "counts": ["6", "1", "0", "7"]}, verdict_state(page)
                for gid in ("baseline", "holdout", "monte_carlo"):
                    assert gate_html(page, gid) == original_html[gid], f"{gid} not identical to pre-attach baseline"
                # all four caveats composed
                ids = caveat_ids(page)
                assert ids == ["caveat-retrospective-holdout", "altered-history-caveat", "bar-random-caveat",
                               "late-fill-caveat", "caveat-no-live-approval"], ids
                card_text = caveat_text(page)
                for needle in ["Retrospective holdout, not untouched out-of-sample data.", "Altered M1 history replay FAIL:",
                               "Bar-level random-entry null passed on supplied M1 bars.", "Late-fill replay PASS:",
                               "No live approval."]:
                    assert needle in card_text, needle
                for gone in ["No bar/tick replay.", "No true random-entry benchmark.", "Late-fill is a proxy."]:
                    assert gone not in card_text, gone
                for prefix, summary in [("proof", "proof-summary"), ("barproof", "barproof-summary"),
                                        ("alteredproof", "alteredproof-summary"), ("latefillproof", "latefillproof-summary")]:
                    assert page.locator(f'[data-testid="{summary}"]').is_visible(), summary
                    assert page.locator(f'[data-testid="{prefix}-attached-chip"]').count() == 1
                    assert ls_get(page, prefix, HYDRA), f"{prefix} not stored"
                assert json.loads(ls_get(page, "proof", HYDRA))["schema"] == "piplens.proof.manifest/1"
                assert json.loads(ls_get(page, "barproof", HYDRA))["schema"] == "piplens.proof.bar_benchmark/1"
                assert json.loads(ls_get(page, "alteredproof", HYDRA))["schema"] == "piplens.proof.altered_history/1"
                assert json.loads(ls_get(page, "latefillproof", HYDRA))["schema"] == "piplens.proof.late_fill/1"
                headline = compact(page.locator(".vet-metrics").inner_text())
                for needle in ["Worst altered-history net", "Bar-history p95", "Holdout PF", "MC profit probability",
                               "Parameter settings", "49 / 49", "real MT5 proof attached"]:
                    assert needle.lower() in headline.lower(), (needle, headline)
                assert "worst noise net" not in headline.lower()
                assert "Bar-history random-entry null" in compact(page.locator(".vet-charts").inner_text())
                for gid, chip in [("parameter_grid", "gate-proof-chip"), ("random", "gate-barproof-chip"),
                                  ("noise", "gate-alteredproof-chip"), ("delay", "gate-latefillproof-chip")]:
                    assert page.locator(f'article.vet-gate[data-gate-id="{gid}"] [data-testid="{chip}"]').count() == 1
                page.locator('[data-testid="alteredproof-panel"]').scroll_into_view_if_needed()
                page.locator('[data-testid="alteredproof-panel"]').screenshot(path=str(SHOT_DIR / "full_proof_ui_altered.png"), animations="disabled", timeout=120000)
                page.locator('article.vet-gate[data-gate-id="noise"]').scroll_into_view_if_needed()
                page.locator('article.vet-gate[data-gate-id="noise"]').screenshot(path=str(SHOT_DIR / "full_proof_ui_noise_gate.png"), animations="disabled", timeout=120000)
                page.locator(".vet-metrics").scroll_into_view_if_needed()
                page.screenshot(path=str(SHOT_DIR / "full_proof_ui_top.png"), animations="disabled")
                all_four_html = gates_html(page)
                all_four_headline = compact(page.locator(".vet-metrics").inner_text())
                all_four_caveat = caveat_text(page)
                ok("All four attached: parameter_grid PASS 49/49, bar random PASS, noise FAIL 93/100 (worst −$129.61), "
                   "delay PASS real rows (43.42/1.19, 46.02/1.22, 41.47/1.18); baseline/holdout/MC gate DOM identical to "
                   "pre-attach; caveats replaced for altered/bar/late while holdout + no-live-approval remain; verdict "
                   "REJECT with counts 6 pass / 1 fail / 0 need-data / 7; four storage schema keys; noise/delay/random/grid chips")

                # ------------------------------------------------ mobile 390 with all four attached
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(250)
                box = page.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth})")
                assert box["sw"] <= box["iw"] + 1 and box["bw"] <= box["iw"] + 1, ("mobile horizontal overflow with all four evidence files", box)
                page.locator('[data-testid="latefillproof-panel"]').scroll_into_view_if_needed()
                page.screenshot(path=str(SHOT_DIR / "full_proof_ui_mobile.png"), full_page=False, animations="disabled")
                page.set_viewport_size({"width": 1600, "height": 1100})
                page.wait_for_timeout(200)
                ok(f"Mobile 390x844 with all four attached: no horizontal overflow {box}; screenshot full_proof_ui_mobile.png")

                # ------------------------------------------------ reload persists all four
                page.reload(wait_until="domcontentloaded")
                wait_for_vetting(page)
                wait_all_attached(page, manifest, final_statuses)
                assert verdict_state(page) == {"verdict": "REJECT", "counts": ["6", "1", "0", "7"]}
                assert gate_map(page) == final_statuses
                assert gate_html(page, "noise") == all_four_html["noise"], "reloaded noise gate differs"
                assert gate_html(page, "delay") == all_four_html["delay"], "reloaded delay gate differs"
                assert gate_html(page, "random") == all_four_html["random"], "reloaded random gate differs"
                assert gate_html(page, "parameter_grid") == all_four_html["parameter_grid"], "reloaded grid gate differs"
                assert caveat_ids(page) == ["caveat-retrospective-holdout", "altered-history-caveat", "bar-random-caveat",
                                            "late-fill-caveat", "caveat-no-live-approval"]
                assert caveat_text(page) == all_four_caveat
                assert compact(page.locator(".vet-metrics").inner_text()) == all_four_headline
                assert_altered_card(page, altered)
                assert_late_card(page, late)
                for prefix in PREFIXES:
                    assert ls_get(page, prefix, HYDRA), f"{prefix} lost on reload"
                ok("Reload same context: all four summaries, gate overrides, caveats, headline and storage persist; "
                   "noise/delay/random/grid cards byte-identical to pre-reload")

                # ------------------------------------------------ run switch away and back
                page.locator("select.run-select").select_option(OTHER)
                page.wait_for_function("(id) => new URLSearchParams(location.search).get('run') === id", arg=OTHER)
                wait_for_vetting(page)
                wait_gate_statuses(page, other_original)
                page.wait_for_function(
                    "() => !document.querySelector('[data-testid=\"proof-summary\"]')"
                    " && !document.querySelector('[data-testid=\"barproof-summary\"]')"
                    " && !document.querySelector('[data-testid=\"alteredproof-summary\"]')"
                    " && !document.querySelector('[data-testid=\"latefillproof-summary\"]')")
                assert gate_map(page) == other_original
                assert verdict_state(page) == expected_verdict(other_original)
                assert caveat_text(page) == original_caveat_text, "switch away did not restore the original caveat list"
                assert caveat_ids(page) == ["caveat-retrospective-holdout", "caveat-no-bar-tick-replay",
                                            "caveat-no-true-random-benchmark", "caveat-late-fill-proxy",
                                            "caveat-no-live-approval"], caveat_ids(page)
                for prefix in PREFIXES:
                    assert ls_get(page, prefix, OTHER) is None, f"{prefix} leaked to other run"
                    assert ls_get(page, prefix, HYDRA), f"{prefix} lost while switching away"
                for summary in ("proof-summary", "barproof-summary", "alteredproof-summary", "latefillproof-summary"):
                    assert page.locator(f'[data-testid="{summary}"]').count() == 0
                assert page.locator('[data-testid="alteredproof-attached-chip"]').count() == 0
                assert page.locator('[data-testid="latefillproof-attached-chip"]').count() == 0
                ok("Run switch to other run: all four summaries absent, gate statuses/verdict back to that run's originals, "
                   "original caveat list (no bar/tick replay, no random-entry, late-fill proxy) restored; per-run keys isolated")

                page.locator("select.run-select").select_option(HYDRA)
                page.wait_for_function("(id) => new URLSearchParams(location.search).get('run') === id", arg=HYDRA)
                wait_for_vetting(page)
                wait_all_attached(page, manifest, final_statuses)
                assert verdict_state(page) == {"verdict": "REJECT", "counts": ["6", "1", "0", "7"]}
                for gid in ("noise", "delay", "random", "parameter_grid"):
                    assert gate_html(page, gid) == all_four_html[gid], f"{gid} differs after switching back"
                assert caveat_text(page) == all_four_caveat
                assert compact(page.locator(".vet-metrics").inner_text()) == all_four_headline
                ok("Switch back to HYDRA: all four evidence files auto-load from localStorage; gate cards, caveats and headline "
                   "are identical to before the switch")

                # ------------------------------------------------ remove altered, then re-attach
                page.locator("button", has_text="Remove altered evidence").click()
                wait_altered_detached(page)
                wait_gate_statuses(page, {**final_statuses, "noise": "insufficient"})
                assert page.locator('[data-testid="alteredproof-error"]').count() == 0
                assert gate_html(page, "noise") == original_html["noise"], "Remove altered did not restore the original noise gate DOM"
                for gid in GATE_IDS:
                    if gid != "noise":
                        assert gate_html(page, gid) == all_four_html[gid], f"Remove altered changed {gid}"
                ids = caveat_ids(page)
                assert ids == ["caveat-retrospective-holdout", "caveat-no-bar-tick-replay", "bar-random-caveat",
                               "late-fill-caveat", "caveat-no-live-approval"], ids
                card_text = caveat_text(page)
                assert "No bar/tick replay." in card_text and "Altered M1 history replay FAIL:" not in card_text
                assert "Late-fill replay PASS:" in card_text and "Bar-level random-entry null passed on supplied M1 bars." in card_text
                assert "No live approval." in card_text
                headline = compact(page.locator(".vet-metrics").inner_text())
                assert "worst noise net" in headline.lower() and "worst altered-history net" not in headline.lower(), headline
                assert ls_get(page, "alteredproof", HYDRA) is None
                for prefix in ("proof", "barproof", "latefillproof"):
                    assert ls_get(page, prefix, HYDRA), f"{prefix} lost while removing altered"
                assert verdict_state(page) == expected_verdict({**final_statuses, "noise": "insufficient"})
                ok("Remove altered-history only: clears piplens.alteredproof.<runId>, restores original noise card/status "
                   "insufficient and the original no-bar/tick-replay caveat + Worst noise net headline; bar/late/proof "
                   "overrides, their caveats and keys stay; verdict counts track the remaining gates")

                page.locator('[data-testid="alteredproof-file-input"]').set_input_files(str(ALTERED))
                wait_altered_attached(page)
                wait_gate_statuses(page, final_statuses)
                assert gate_html(page, "noise") == all_four_html["noise"]
                assert caveat_text(page) == all_four_caveat and verdict_state(page) == {"verdict": "REJECT", "counts": ["6", "1", "0", "7"]}

                # ------------------------------------------------ remove late-fill, then re-attach
                page.locator("button", has_text="Remove late-fill evidence").click()
                wait_late_detached(page)
                without_late = {**final_statuses, "delay": "fail"}
                wait_gate_statuses(page, without_late)
                assert gate_html(page, "delay") == original_html["delay"], "Remove late-fill did not restore the original delay gate DOM"
                for gid in GATE_IDS:
                    if gid != "delay":
                        assert gate_html(page, gid) == all_four_html[gid], f"Remove late-fill changed {gid}"
                ids = caveat_ids(page)
                assert ids == ["caveat-retrospective-holdout", "altered-history-caveat", "bar-random-caveat",
                               "caveat-late-fill-proxy", "caveat-no-live-approval"], ids
                card_text = caveat_text(page)
                assert "Late-fill is a proxy." in card_text and "Late-fill replay PASS:" not in card_text
                assert "Altered M1 history replay FAIL:" in card_text and "Bar-level random-entry null passed on supplied M1 bars." in card_text
                assert "No live approval." in card_text
                assert ls_get(page, "latefillproof", HYDRA) is None
                for prefix in ("proof", "barproof", "alteredproof"):
                    assert ls_get(page, prefix, HYDRA), f"{prefix} lost while removing late-fill"
                assert verdict_state(page) == expected_verdict(without_late), (verdict_state(page), expected_verdict(without_late))
                ok("Remove late-fill only: clears piplens.latefillproof.<runId>, restores original delay card/status fail "
                   "and the original Late-fill is a proxy caveat; altered/bar/proof overrides, caveats and keys stay; "
                   f"verdict counts {expected_verdict(without_late)['counts']}")

                page.locator('[data-testid="latefillproof-file-input"]').set_input_files(str(LATE))
                wait_late_attached(page)
                wait_gate_statuses(page, final_statuses)
                assert gate_html(page, "delay") == all_four_html["delay"]
                assert caveat_text(page) == all_four_caveat and verdict_state(page) == {"verdict": "REJECT", "counts": ["6", "1", "0", "7"]}

                # ------------------------------------------------ remove proof, then re-attach
                page.get_by_role("button", name="Remove proof", exact=True).click()
                page.wait_for_function("() => !document.querySelector('[data-testid=\"proof-summary\"]')", timeout=15000)
                without_proof = {**final_statuses, "parameter_grid": "insufficient"}
                wait_gate_statuses(page, without_proof)
                assert gate_html(page, "parameter_grid") == original_html["parameter_grid"], "Remove proof did not restore the original grid gate DOM"
                for gid in GATE_IDS:
                    if gid != "parameter_grid":
                        assert gate_html(page, gid) == all_four_html[gid], f"Remove proof changed {gid}"
                assert caveat_text(page) == all_four_caveat, "Remove proof changed caveats"
                assert ls_get(page, "proof", HYDRA) is None
                for prefix in ("barproof", "alteredproof", "latefillproof"):
                    assert ls_get(page, prefix, HYDRA), f"{prefix} lost while removing proof"
                assert verdict_state(page) == expected_verdict(without_proof), (verdict_state(page), expected_verdict(without_proof))
                print_headline = compact(page.locator(".vet-metrics").inner_text())
                assert "real MT5 proof attached" not in print_headline.lower()
                ok("Remove proof manifest only: clears piplens.proof.<runId>, restores original parameter_grid card/status "
                   "insufficient; bar/altered/late overrides, caveats and keys stay; headline drops real-MT5-proof note")

                page.locator('[data-testid="proof-file-input"]').set_input_files(str(MANIFEST))
                wait_proof_attached(page, manifest)
                wait_gate_statuses(page, final_statuses)
                assert gate_html(page, "parameter_grid") == all_four_html["parameter_grid"]
                assert verdict_state(page) == {"verdict": "REJECT", "counts": ["6", "1", "0", "7"]}

                # ------------------------------------------------ remove bar, then re-attach
                page.locator("button", has_text="Remove bar evidence").click()
                page.wait_for_function(
                    "() => !document.querySelector('[data-testid=\"barproof-summary\"]')"
                    " && !document.querySelector('[data-testid=\"gate-barproof-chip\"]')", timeout=15000)
                wait_gate_statuses(page, final_statuses)
                assert gate_html(page, "random") == original_html["random"], "Remove bar did not restore the original random gate DOM"
                for gid in GATE_IDS:
                    if gid != "random":
                        assert gate_html(page, gid) == all_four_html[gid], f"Remove bar changed {gid}"
                ids = caveat_ids(page)
                assert ids == ["caveat-retrospective-holdout", "altered-history-caveat", "caveat-no-true-random-benchmark",
                               "late-fill-caveat", "caveat-no-live-approval"], ids
                card_text = caveat_text(page)
                assert "No true random-entry benchmark." in card_text and "Bar-level random-entry null passed" not in card_text
                assert "Altered M1 history replay FAIL:" in card_text and "Late-fill replay PASS:" in card_text
                assert "No live approval." in card_text
                assert ls_get(page, "barproof", HYDRA) is None
                for prefix in ("proof", "alteredproof", "latefillproof"):
                    assert ls_get(page, prefix, HYDRA), f"{prefix} lost while removing bar"
                assert verdict_state(page) == {"verdict": "REJECT", "counts": ["6", "1", "0", "7"]}
                ok("Remove bar evidence only: clears piplens.barproof.<runId>, restores original random card/status and the "
                   "original No true random-entry benchmark caveat; proof/altered/late overrides, caveats and keys stay")

                page.locator('[data-testid="barproof-file-input"]').set_input_files(str(BAR))
                wait_bar_attached(page)
                wait_gate_statuses(page, final_statuses)
                assert gate_html(page, "random") == all_four_html["random"]
                assert caveat_text(page) == all_four_caveat and verdict_state(page) == {"verdict": "REJECT", "counts": ["6", "1", "0", "7"]}
                ok("Re-attach each removed file returns the exact all-four state (gates, caveats, headline, verdict)")

                # ------------------------------------------------ malformed / tampered rejection (existing evidence retained)
                TMP.mkdir(parents=True, exist_ok=True)
                bad_altered_json = TMP / "qa_full_proof_ui_bad_altered.json"
                bad_altered_json.write_text("{this is not json", encoding="utf-8")
                tampered_altered = copy.deepcopy(altered); tampered_altered["pass"] = True
                bad_altered_pass = TMP / "qa_full_proof_ui_bad_altered_pass.json"
                bad_altered_pass.write_text(json.dumps(tampered_altered), encoding="utf-8")
                bad_late_json = TMP / "qa_full_proof_ui_bad_late.json"
                bad_late_json.write_text("{this is not json", encoding="utf-8")
                tampered_late = copy.deepcopy(late)
                tampered_late["delays"] = [1, 3]
                tampered_late["results"] = [r for r in tampered_late["results"] if r["delay_bars"] != 2]
                del tampered_late["per_delay"]["2"]
                tampered_late["criteria"]["per_delay_net_positive"] = {"1": True, "3": True}
                bad_late_delays = TMP / "qa_full_proof_ui_bad_late_delays.json"
                bad_late_delays.write_text(json.dumps(tampered_late), encoding="utf-8")

                saved_altered = ls_get(page, "alteredproof", HYDRA)
                saved_late = ls_get(page, "latefillproof", HYDRA)
                saved_gates = gate_map(page)
                saved_state = verdict_state(page)
                for path, testid, needle in [
                    (bad_altered_json, "alteredproof-error", "not valid json"),
                    (bad_altered_pass, "alteredproof-error", "pass flag is inconsistent"),
                ]:
                    page.locator('[data-testid="alteredproof-file-input"]').set_input_files(str(path))
                    page.wait_for_function(
                        "(t) => (document.querySelector('[data-testid=\"alteredproof-error\"]')?.innerText || '').toLowerCase().includes(t)",
                        arg=needle, timeout=15000)
                    err = compact(page.locator('[data-testid="alteredproof-error"]').inner_text())
                    assert needle in err.lower(), (path.name, err)
                    assert page.locator('[data-testid="alteredproof-summary"]').is_visible(), f"{path.name} dropped the previously attached evidence"
                    assert gate_map(page) == saved_gates and verdict_state(page) == saved_state, f"{path.name} changed gates"
                    assert ls_get(page, "alteredproof", HYDRA) == saved_altered, f"{path.name} wrote storage"
                    log(f"  rejected {path.name}: {err[:180]}")
                page.locator('[data-testid="alteredproof-file-input"]').set_input_files(str(ALTERED))
                page.wait_for_function("() => !document.querySelector('[data-testid=\"alteredproof-error\"]')", timeout=15000)
                assert page.locator('[data-testid="alteredproof-summary"]').is_visible()
                for path, testid, needle in [
                    (bad_late_json, "latefillproof-error", "not valid json"),
                    (bad_late_delays, "latefillproof-error", "delays must include 1, 2 and 3"),
                ]:
                    page.locator('[data-testid="latefillproof-file-input"]').set_input_files(str(path))
                    page.wait_for_function(
                        "(t) => (document.querySelector('[data-testid=\"latefillproof-error\"]')?.innerText || '').toLowerCase().includes(t)",
                        arg=needle, timeout=15000)
                    err = compact(page.locator('[data-testid="latefillproof-error"]').inner_text())
                    assert needle in err.lower(), (path.name, err)
                    assert page.locator('[data-testid="latefillproof-summary"]').is_visible(), f"{path.name} dropped the previously attached evidence"
                    assert gate_map(page) == saved_gates and verdict_state(page) == saved_state, f"{path.name} changed gates"
                    assert ls_get(page, "latefillproof", HYDRA) == saved_late, f"{path.name} wrote storage"
                    log(f"  rejected {path.name}: {err[:180]}")
                page.locator('[data-testid="latefillproof-file-input"]').set_input_files(str(LATE))
                page.wait_for_function("() => !document.querySelector('[data-testid=\"latefillproof-error\"]')", timeout=15000)
                assert page.locator('[data-testid="latefillproof-summary"]').is_visible()
                assert gate_map(page) == final_statuses
                assert caveat_text(page) == all_four_caveat
                ok("Malformed JSON, a tampered altered-history pass flag and a late-fill file missing delay 2 each show a readable "
                   "inline role=alert; previously attached evidence, gates, verdict, caveats and localStorage stay unchanged; "
                   "re-attaching the real files clears the alerts")

                ctx.close()
            finally:
                browser.close()

        assert not ERRORS, ERRORS[:20]
        ok("No page errors and no console errors across pre-attach/attach-four/reload/switch/remove/re-attach/malformed flows")
        assert REQUESTS, "no requests recorded"
        for r in REQUESTS:
            parts = urllib.parse.urlsplit(r["url"])
            assert r["method"] == "GET", f"non-GET request: {r}"
            if parts.scheme in ("http", "https"):
                assert parts.hostname == "127.0.0.1" and parts.port == PORT, f"request left static QA server: {r['url']}"
                assert parts.path.startswith(PREFIX + "/"), f"request outside {PREFIX}/: {r['url']}"
            assert "/api/" not in parts.path and "/api/" not in r["url"], f"/api request in browser edition: {r['url']}"
        ok(f"Network: {len(REQUESTS)} requests, all GET to 127.0.0.1:{PORT}{PREFIX}/, zero /api/, no external hosts")
        result = {
            "passed": len(CHECKS), "checks": CHECKS, "requests": len(REQUESTS),
            "real_altered_state": {k: altered[k] for k in ("paths", "profitable_count", "profitable_pct",
                                                          "required_profitable_pct", "worst_net", "median_net", "best_net", "pass")},
            "real_late_state": {"delays": late["delays"], "nets": [r["net_profit"] for r in late["results"]],
                               "pfs": [r["profit_factor"] for r in late["results"]], "pass": late["pass"],
                               "counters": {str(r["delay_bars"]): {k: r[k] for k in (
                                   "gap_through_fills", "trigger_price_fills", "missed_before_eligible",
                                   "canceled_after_eligible_unfilled", "unfilled_at_end", "rejected_at_placement",
                                   "triggered_while_ineligible")} for r in late["results"]}},
            "real_bar_pass": bar["comparison"]["pass"], "real_proof_valid": manifest["summary"]["valid"],
            "hydra_original_statuses": hydra_original, "final_expected_statuses": final_statuses,
            "screenshots": ["screenshots/full_proof_ui_altered.png", "screenshots/full_proof_ui_latefill.png",
                            "screenshots/full_proof_ui_noise_gate.png", "screenshots/full_proof_ui_delay_gate.png",
                            "screenshots/full_proof_ui_top.png", "screenshots/full_proof_ui_mobile.png"],
            "rejected_invalid_fixtures": ["malformed altered JSON", "altered pass flag lied", "malformed late JSON",
                                          "late missing delay 2"],
        }
        log("QA_FULL_PROOF_RESULT " + json.dumps(result))
        return 0
    except Exception as exc:
        log("QA_FULL_PROOF_FAILURE " + repr(exc))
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
