#!/usr/bin/env python3
"""Browser QA for forward-validation plan/result evidence in Vetting.

Serves ONLY the built static dist at /piplens/ (no FastAPI, no Vite). Covers:
- attach the real registered HYDRA forward_plan.json -> PENDING card (candidate, plan id short/full,
  future forward_start, registered_at, frozen thresholds, baseline, provenance/limits), keyed
  "Forward validation PENDING" caveat appended while the original five caveats stay, no gate or
  verdict change (forward is separate evidence, not an 8th gate), storage piplens.forwardproof.<runId>;
- reload persists; run switch away/back keeps per-run isolation; remove plan clears everything;
- local synthetic result JSONs generated via `proof.forward_validation evaluate` in .tmp (NOT
  committed evidence, no claim about any strategy): pending -> PENDING with provisional stats,
  failed -> FAILED with failure reasons, passed -> PASSED with evaluated stats; criteria table,
  evaluated_at/as_of/elapsed_days/source hash, caveat status text, chip;
- result validation: different-plan mismatch rejected, result-without-plan rejected, tampered
  plan (threshold / start / plan_id) rejected, forged "passed" result inconsistent with criteria
  rejected; previously attached evidence and storage stay unchanged;
- zero /api requests, no console/page errors, mobile 390 no horizontal overflow.

Run after building the static edition:
    $env:TEMP="$PWD\\.tmp"; $env:TMP=$env:TEMP; $env:VITE_STATIC="1"; $env:VITE_BASE="./"; npm run build:pages
    python tests/qa_forward_proof_ui.py
Log: qa_forward_proof_ui.log  Screenshot: screenshots/forward_proof_ui.png
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import traceback
import urllib.parse
from datetime import date, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[1]
DIST = APP / "dist"
PLAN = APP / "proof" / "results" / "forward-validation" / "hydra" / "forward_plan.json"
HYDRA = "hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter"
OTHER = "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"
LOG_PATH = APP / "qa_forward_proof_ui.log"
SHOT_DIR = APP / "screenshots"
TMP = APP / ".tmp"
PREFIX = "/piplens"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
KEY_PREFIX = "piplens.forwardproof"
GATE_IDS = ["baseline", "holdout", "noise", "random", "delay", "monte_carlo", "parameter_grid"]
DEFAULT_CAVEATS = ["caveat-retrospective-holdout", "caveat-no-bar-tick-replay", "caveat-no-true-random-benchmark",
                   "caveat-late-fill-proxy", "caveat-no-live-approval"]
FORWARD_CAVEAT = "forward-validation-caveat"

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


def js_fmt(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    quantum = Decimal(1).scaleb(-digits)
    rounded = Decimal(str(float(value))).quantize(quantum, rounding=ROUND_HALF_UP)
    if digits == 0:
        return f"{int(rounded):,}"
    return f"{rounded:,.{digits}f}"


def js_money(value, digits: int = 2, sign: bool = True) -> str:
    v = float(value)
    body = f"${js_fmt(abs(v), digits)}"
    if v < 0:
        return "−" + body
    return ("+" if sign and v > 0 else "") + body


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


def gates_html(page) -> dict:
    return page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('article.vet-gate')]"
        ".map(e => [e.getAttribute('data-gate-id'), e.outerHTML]))")


def verdict_state(page) -> dict:
    return page.evaluate(
        "() => { const el = document.querySelector('[data-testid=\"vet-verdict\"]');"
        " return { verdict: el.getAttribute('data-verdict'),"
        " counts: [...el.querySelectorAll('.vet-count-box b')].map(b => b.innerText.trim()) }; }")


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


def caveat_card(page):
    return page.locator(".vet-caveat-card", has_text="What this does not prove")


def caveat_text(page) -> str:
    return compact(caveat_card(page).inner_text())


def caveat_ids(page):
    return caveat_card(page).locator("li").evaluate_all("els => els.map(e => e.getAttribute('data-testid'))")


def testid_text(page, testid: str) -> str:
    loc = page.locator(f'[data-testid="{testid}"]')
    return compact(loc.inner_text()) if loc.count() else ""


def forward_storage(page, run_id: str = HYDRA):
    raw = page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{run_id}")
    return json.loads(raw) if raw else None


def wait_forward_status(page, status: str, timeout: int = 30000) -> None:
    page.wait_for_selector('[data-testid="forward-summary"]', timeout=timeout)
    page.wait_for_function(
        "(s) => document.querySelector('[data-testid=\"forward-status\"]')?.innerText.trim() === s", arg=status, timeout=timeout)


def wait_forward_plan(page, plan_id: str, timeout: int = 30000) -> None:
    page.wait_for_function(
        "(id) => document.querySelector('[data-testid=\"forward-plan-id\"]')?.innerText.trim() === id", arg=plan_id, timeout=timeout)


def wait_forward_result(page, status: str, timeout: int = 30000) -> None:
    page.locator('[data-testid="forward-result-summary"]').wait_for(state="visible", timeout=timeout)
    wait_forward_status(page, status, timeout)


def wait_forward_absent(page, timeout: int = 15000) -> None:
    page.wait_for_function(
        "() => !document.querySelector('[data-testid=\"forward-summary\"]')"
        " && !document.querySelector('[data-testid=\"forwardproof-attached-chip\"]')", timeout=timeout)


def wait_error_contains(page, needle: str, timeout: int = 15000) -> str:
    page.wait_for_function(
        "(t) => (document.querySelector('[data-testid=\"forwardproof-error\"]')?.innerText || '').toLowerCase().includes(t)",
        arg=needle.lower(), timeout=timeout)
    return compact(page.locator('[data-testid="forwardproof-error"]').inner_text())


def criteria_map(page) -> dict:
    return page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('[data-testid=\"forward-criteria-table\"] tbody tr')]"
        ".map(tr => [tr.getAttribute('data-criterion'), { met: tr.getAttribute('data-met'),"
        " cells: [...tr.querySelectorAll('td')].map(td => td.innerText.trim()) }]))")


def wait_storage_result(page, status: str, run_id: str = HYDRA) -> dict:
    page.wait_for_function(
        "(args) => { const raw = localStorage.getItem('piplens.forwardproof.' + args.run);"
        " if (!raw) return false; try { return JSON.parse(raw).result?.status === args.status; } catch { return false; } }",
        arg={"run": run_id, "status": status}, timeout=15000)
    stored = forward_storage(page, run_id)
    assert stored and stored["result"]["status"] == status, stored
    return stored


# ---------------------------------------------------------------------------
# Synthetic fixtures (test temp only; never committed as evidence)
# ---------------------------------------------------------------------------
def build_statement(window_start: date, as_of: date, wins: int, losses: int, win_amount: float, loss_amount: float) -> dict:
    """A synthetic RunPayload whose closed trades sit inside (forward_start, as_of]."""
    trades = []
    span = (as_of - window_start).days
    total = wins + losses
    for index in range(total):
        offset = min(1 + (index * span) // max(total, 1), span)
        close_day = window_start + timedelta(days=offset)
        amount = win_amount if index < wins else -loss_amount
        trades.append({
            "open_time": f"{close_day.isoformat()} 09:00:00",
            "close_time": f"{close_day.isoformat()} 10:00:00",
            "net_profit": amount,
        })
    return {
        "id": "synthetic-forward-qa-fixture", "sha256": None,
        "metadata": {"strategy": "HydraBreakoutScalperRebuild", "symbol": "XAUUSD", "timeframe": "M30",
                     "to_date": as_of.isoformat()},
        "trades": trades,
    }


def evaluate_fixture(work: Path, name: str, statement: dict, as_of: str) -> dict:
    forward_path = work / f"{name}_forward.json"
    out_path = work / f"{name}_result.json"
    forward_path.write_text(json.dumps(statement, indent=2), encoding="utf-8")
    cmd = [sys.executable, "-X", "utf8", "-m", "proof.forward_validation", "evaluate",
           "--plan", str(PLAN), "--forward-file", str(forward_path), "--as-of", as_of, "--out", str(out_path)]
    proc = subprocess.run(cmd, cwd=str(APP), capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"forward_validation evaluate failed for {name} (as_of {as_of}):\n{proc.stdout}\n{proc.stderr}")
    return json.loads(out_path.read_text(encoding="utf-8"))


def main() -> int:
    assert DIST.is_dir(), "dist missing — build the static edition first"
    index_html = (DIST / "index.html").read_text(encoding="utf-8")
    assert 'src="./assets/' in index_html, "dist is not a relative-base static build — rebuild with VITE_STATIC=1 VITE_BASE=./"
    assert PLAN.is_file(), f"real forward plan missing: {PLAN}"
    assert Path(CHROME).is_file(), CHROME
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    assert plan["schema"] == "piplens.forward_validation.plan/1"
    assert plan["status"] == "pending"
    assert plan["plan_id"] == "1fe6942487810d475ad8f0ffac1c0271952f48ff042efd4b592d1ce10800e7a9"
    assert plan["window"]["forward_start"] == "2026-12-26"
    assert plan["thresholds"] == {"min_days": 30, "min_trades": 30, "min_profit_factor": 1.2}
    assert plan["candidate"]["run_id"] == HYDRA

    hydra_report = json.loads((DIST / "static" / "vet" / f"{HYDRA}.json").read_text(encoding="utf-8"))
    other_report = json.loads((DIST / "static" / "vet" / f"{OTHER}.json").read_text(encoding="utf-8"))
    hydra_original = {g["id"]: g["status"] for g in hydra_report["gates"]}
    other_original = {g["id"]: g["status"] for g in other_report["gates"]}
    hydra_verdict = expected_verdict(hydra_original)
    other_verdict = expected_verdict(other_original)

    # ---- synthetic forward fixtures via the real proof.forward_validation CLI ----------------
    TMP.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="forward_qa_", dir=TMP))
    start = date.fromisoformat(plan["window"]["forward_start"])
    pending = evaluate_fixture(work, "pending",
                               build_statement(start, date(2027, 1, 5), 3, 2, 10, 5), "2027-01-05")
    failed = evaluate_fixture(work, "failed",
                              build_statement(start, date(2027, 1, 26), 15, 20, 10, 12), "2027-01-26")
    passed = evaluate_fixture(work, "passed",
                              build_statement(start, date(2027, 1, 26), 25, 10, 15, 10), "2027-01-26")
    assert pending["status"] == "pending" and failed["status"] == "failed" and passed["status"] == "passed", (
        pending["status"], failed["status"], passed["status"])
    for result in (pending, failed, passed):
        assert result["plan_id"] == plan["plan_id"]
        assert result["forward_start"] == plan["window"]["forward_start"]
    assert pending["stats"] is None and pending["provisional_stats"]["trades"] == 5
    assert pending["provisional_stats"]["net_profit"] == 20 and pending["provisional_stats"]["profit_factor"] == 3.0
    assert len(pending["pending_reasons"]) == 2 and pending["failure_reasons"] == []
    assert failed["stats"]["trades"] == 35 and failed["stats"]["net_profit"] == -90 and failed["stats"]["profit_factor"] == 0.625
    assert failed["provisional_stats"] is None and len(failed["failure_reasons"]) == 2 and failed["pending_reasons"] == []
    assert passed["stats"]["trades"] == 35 and passed["stats"]["net_profit"] == 275 and passed["stats"]["profit_factor"] == 3.75
    assert passed["provisional_stats"] is None and passed["pending_reasons"] == [] and passed["failure_reasons"] == []
    pending_path = work / "pending_result.json"
    failed_path = work / "failed_result.json"
    passed_path = work / "passed_result.json"

    # ---- other valid plan (different plan_id) + tampered/forged fixtures ----------------------
    alt_content = copy.deepcopy(plan)
    del alt_content["plan_id"]
    alt_content["thresholds"]["min_days"] = 20
    alt_id = hashlib.sha256(json.dumps(alt_content, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                       allow_nan=False).encode("utf-8")).hexdigest()
    alt_plan = {"plan_id": alt_id, **alt_content}
    assert alt_id != plan["plan_id"]
    alt_path = work / "alt_plan.json"
    alt_path.write_text(json.dumps(alt_plan, indent=2), encoding="utf-8")

    tampered_plan = copy.deepcopy(plan); tampered_plan["thresholds"]["min_days"] = 14
    tampered_plan_path = work / "tampered_threshold_plan.json"
    tampered_plan_path.write_text(json.dumps(tampered_plan, indent=2), encoding="utf-8")
    tampered_start = copy.deepcopy(plan); tampered_start["window"]["forward_start"] = "2026-12-20"
    tampered_start_path = work / "tampered_start_plan.json"
    tampered_start_path.write_text(json.dumps(tampered_start, indent=2), encoding="utf-8")
    malformed_plan_path = work / "malformed_plan.json"
    malformed_plan_path.write_text('{"plan":', encoding="utf-8")
    forged_pass = copy.deepcopy(failed); forged_pass["status"] = "passed"; forged_pass["failure_reasons"] = []
    forged_pass_path = work / "forged_pass_result.json"
    forged_pass_path.write_text(json.dumps(forged_pass, indent=2), encoding="utf-8")
    malformed_result_path = work / "malformed_result.json"
    malformed_result_path.write_text('{"schema":', encoding="utf-8")

    log(f"QA_FORWARD_PROOF temp={work.relative_to(APP)} synthetic_fixtures=not_committed_evidence")
    log(f"QA_FORWARD_PROOF real_plan id={plan['plan_id']} start={plan['window']['forward_start']} "
        f"thresholds={plan['thresholds']} baseline={plan['candidate']['baseline']}")
    log(f"QA_FORWARD_PROOF synthetic_results pending={pending['as_of']}/{pending['provisional_stats']['trades']}trades "
        f"failed={failed['stats']['net_profit']}/{failed['stats']['profit_factor']} "
        f"passed={passed['stats']['net_profit']}/{passed['stats']['profit_factor']} "
        f"alt_plan_id={alt_id}")

    global PORT
    server = ThreadingHTTPServer(("127.0.0.1", 0), DistHandler)
    PORT = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log(f"QA_FORWARD_PROOF server=http://127.0.0.1:{PORT}{PREFIX}/ dist_only=True chrome={CHROME}")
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
                assert verdict_state(page) == hydra_verdict, verdict_state(page)
                assert page.locator('[data-testid="forwardproof-panel"]').count() == 1
                assert page.locator('[data-testid="forwardplan-file-input"]').count() == 1
                assert page.locator('[data-testid="forwardresult-file-input"]').count() == 1
                assert page.locator("button", has_text="Attach forward plan (.json)").count() == 1
                assert page.locator("button", has_text="Attach forward result (.json)").count() == 1
                for testid in ("forward-summary", "forward-status", "forward-result-summary", "forward-criteria-table",
                               "forwardproof-attached-chip", "forwardproof-error", "forward-limits"):
                    assert page.locator(f'[data-testid="{testid}"]').count() == 0, testid
                assert forward_storage(page) is None
                assert caveat_ids(page) == DEFAULT_CAVEATS, caveat_ids(page)
                pre_caveat = caveat_text(page)
                for phrase in ("Retrospective holdout, not untouched out-of-sample data.", "No live approval.",
                               "Even a full pass only earns independent forward/demo testing"):
                    assert phrase in pre_caveat, phrase
                assert "Forward validation" not in pre_caveat
                original_gates = gates_html(page)
                original_caveat = pre_caveat
                original_headline = compact(page.locator(".vet-metrics").inner_text())
                original_charts = compact(page.locator(".vet-charts").inner_text())
                panel_hint = testid_text(page, "forwardproof-panel")
                assert "forward_plan.json" in panel_hint and "PENDING" in panel_hint
                ok("Pre-attach: forward panel with plan/result attach controls; no summary/chip/storage; original seven "
                   "gates, verdict counts, headline, charts and five caveats unchanged (no forward bullet)")

                # ------------------------------------------------ attach real plan
                page.locator('[data-testid="forwardplan-file-input"]').set_input_files(str(PLAN))
                wait_forward_status(page, "PENDING")
                assert page.locator('[data-testid="forwardproof-error"]').count() == 0
                assert page.locator('[data-testid="forward-result-summary"]').count() == 0
                assert page.locator("button", has_text="Remove forward plan").count() == 1
                assert page.locator("button", has_text="Remove forward result").count() == 0
                status_el = page.locator('[data-testid="forward-status"]')
                assert compact(status_el.inner_text()) == "PENDING"
                assert "vet-status-insufficient" in (status_el.get_attribute("class") or "")
                assert testid_text(page, "forward-plan-id") == plan["plan_id"]
                assert "1fe694248781" in testid_text(page, "forward-plan-id-short")
                assert testid_text(page, "forward-candidate-run") == plan["candidate"]["run_id"]
                assert testid_text(page, "forward-candidate-strategy") == "HydraBreakoutScalperRebuild"
                assert testid_text(page, "forward-candidate-symbol") == "XAUUSD"
                assert testid_text(page, "forward-candidate-timeframe") == "M30"
                assert testid_text(page, "forward-start") == "2026-12-26"
                assert testid_text(page, "forward-registered-at") == "2026-12-26T08:50:12+00:00"
                assert testid_text(page, "forward-thresholds") == "30 days / 30 trades / PF ≥ 1.20", testid_text(page, "forward-thresholds")
                assert testid_text(page, "forward-threshold-days") == "30 days"
                assert testid_text(page, "forward-threshold-trades") == "30"
                assert testid_text(page, "forward-threshold-pf") == "1.20"
                assert testid_text(page, "forward-baseline-trades") == "4,541"
                assert testid_text(page, "forward-baseline-net") == "+$2,518,885.04"
                assert testid_text(page, "forward-baseline-pf") == "4.01×"
                assert testid_text(page, "forward-source-hash") == plan["candidate"]["source_sha256"]
                assert testid_text(page, "forward-declared-source-hash") == plan["candidate"]["declared_source_sha256"]
                prov = testid_text(page, "forward-provenance")
                assert prov.count("not supplied") == 3, prov
                assert "not independently authenticated" in prov
                assert "EA sha256" in prov and "config sha256" in prov and "manifest sha256" in prov
                note = testid_text(page, "forward-pending-note")
                assert "No evaluation result attached" in note and "not a pass" in note, note
                panel_text = testid_text(page, "forwardproof-panel")
                for needle in ("Forward validation plan & result", "cannot verify that the registered EA or config actually ran",
                               "Evidence on the submitted statement", "not a guarantee or live-trading approval",
                               "Forward validation on a real forward statement is evidence that the candidate survived one",
                               "The plan_id detects edits to the plan file"):
                    assert needle in panel_text, needle
                assert "C:\\\\" not in panel_text and "Users\\\\" not in panel_text
                assert testid_text(page, "forward-limits").count("Forward validation on a real forward statement") == 1
                chip = testid_text(page, "forwardproof-attached-chip")
                assert chip == "Forward validation PENDING", chip
                ids = caveat_ids(page)
                assert ids == DEFAULT_CAVEATS + [FORWARD_CAVEAT], ids
                assert "No live approval." in caveat_text(page)
                assert "Retrospective holdout, not untouched out-of-sample data." in caveat_text(page)
                caveat = testid_text(page, FORWARD_CAVEAT)
                for needle in ("Forward validation PENDING:", "plan 1fe694248781 registered 2026-12-26;",
                               "no evaluation result attached yet", "forward window starts 2026-12-26",
                               "This is evidence from submitted forward data, not a guarantee or live-trading approval."):
                    assert needle in caveat, (needle, caveat)
                stored = forward_storage(page)
                assert stored is not None and list(stored.keys()) == ["plan"], stored.keys() if stored else None
                assert stored["plan"]["plan_id"] == plan["plan_id"]
                assert gate_map(page) == hydra_original
                assert gates_html(page) == original_gates, "forward plan attach changed a gate card"
                assert verdict_state(page) == hydra_verdict, "forward plan attach changed verdict counts"
                assert compact(page.locator(".vet-metrics").inner_text()) == original_headline
                assert compact(page.locator(".vet-charts").inner_text()) == original_charts
                pending_plan_caveat = caveat_text(page)
                pending_plan_chip = chip
                page.locator('[data-testid="forwardproof-panel"]').scroll_into_view_if_needed()
                page.screenshot(path=str(SHOT_DIR / "forward_proof_ui_pending.png"), full_page=False, animations="disabled")
                ok("Attach real forward_plan.json -> PENDING card: candidate run/strategy/XAUUSD/M30, full+short plan_id, "
                   "forward_start 2026-12-26, registered_at, thresholds 30d/30t/PF 1.20, baseline 4541/+$2,518,885.04/4.01x, "
                   "provenance 'not supplied' + source hashes, limits; keyed Forward validation PENDING caveat appended "
                   "beside unchanged No live approval + retrospective holdout; all seven gate outerHTML unchanged; "
                   "verdict counts unchanged; storage {plan} only; chip Forward validation PENDING; no paths rendered")

                # ------------------------------------------------ reload persists plan
                page.reload(wait_until="domcontentloaded")
                wait_for_vetting(page)
                wait_forward_status(page, "PENDING")
                assert testid_text(page, "forward-plan-id") == plan["plan_id"]
                assert caveat_text(page) == pending_plan_caveat
                assert caveat_ids(page) == DEFAULT_CAVEATS + [FORWARD_CAVEAT]
                assert gate_map(page) == hydra_original and gates_html(page) == original_gates
                assert verdict_state(page) == hydra_verdict
                assert forward_storage(page)["plan"]["plan_id"] == plan["plan_id"]
                assert testid_text(page, "forwardproof-attached-chip") == pending_plan_chip
                ok("Reload same context: real plan re-verifies from localStorage (canonical SHA-256), PENDING summary, "
                   "candidate facts, forward caveat and chip persist; gates/verdict unchanged")

                # ------------------------------------------------ run switch away and back
                page.locator("select.run-select").select_option(OTHER)
                page.wait_for_function("(id) => new URLSearchParams(location.search).get('run') === id", arg=OTHER)
                wait_for_vetting(page)
                wait_gate_statuses(page, other_original)
                wait_forward_absent(page)
                assert caveat_ids(page) == DEFAULT_CAVEATS, caveat_ids(page)
                assert caveat_text(page) == original_caveat
                assert gate_map(page) == other_original and verdict_state(page) == other_verdict
                assert forward_storage(page, OTHER) is None
                assert forward_storage(page, HYDRA) is not None
                ok("Run switch to other run: no forward summary/chip, its five original caveats and gate statuses/verdict; "
                   "no forward key leaked to that run; HYDRA key retained")

                page.locator("select.run-select").select_option(HYDRA)
                page.wait_for_function("(id) => new URLSearchParams(location.search).get('run') === id", arg=HYDRA)
                wait_for_vetting(page)
                wait_forward_status(page, "PENDING")
                assert testid_text(page, "forward-plan-id") == plan["plan_id"]
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                assert caveat_text(page) == pending_plan_caveat
                ok("Switch back to HYDRA: forward plan auto-loads PENDING with identical caveat; seven gates and verdict "
                   "still identical to pre-attach")

                # ------------------------------------------------ pending result
                page.locator('[data-testid="forwardresult-file-input"]').set_input_files(str(pending_path))
                wait_forward_result(page, "PENDING")
                wait_storage_result(page, "pending")
                assert page.locator('[data-testid="forwardproof-error"]').count() == 0
                assert "PENDING" in testid_text(page, "forward-status")
                assert "Pending is not a pass" in testid_text(page, "forward-pending-note")
                assert "Provisional statistics" in testid_text(page, "forward-stats-title")
                assert "NOT validation evidence" in testid_text(page, "forward-stats-title")
                assert testid_text(page, "forward-stats-trades") == "5"
                assert testid_text(page, "forward-stats-net") == "+$20.00"
                assert testid_text(page, "forward-stats-pf") == "3.00×"
                assert testid_text(page, "forward-evaluated-at") == pending["evaluated_at"]
                assert testid_text(page, "forward-as-of") == "2027-01-05"
                assert testid_text(page, "forward-elapsed-days") == "10"
                assert testid_text(page, "forward-result-source-hash") == pending["provenance"]["source_sha256"]
                assert testid_text(page, "forward-result-source-format") == "run-json"
                pending_reasons = testid_text(page, "forward-pending-reasons")
                assert "elapsed days 10 < min_days 30" in pending_reasons and "forward trades 5 < min_trades 30" in pending_reasons, pending_reasons
                assert page.locator('[data-testid="forward-failure-reasons"]').count() == 0
                crit = criteria_map(page)
                assert list(crit.keys()) == ["min_days", "min_trades", "data_coverage", "net_profit_positive", "profit_factor_at_least"], crit.keys()
                assert crit["min_days"]["met"] == "false" and crit["min_days"]["cells"][3] == "Not met"
                assert crit["min_trades"]["met"] == "false" and crit["min_trades"]["cells"][3] == "Not met"
                assert crit["data_coverage"]["met"] == "true" and crit["data_coverage"]["cells"][3] == "Met"
                assert crit["net_profit_positive"]["met"] == "true" and crit["net_profit_positive"]["cells"][3] == "Met"
                assert crit["profit_factor_at_least"]["met"] == "true" and crit["profit_factor_at_least"]["cells"][3] == "Met"
                acct = testid_text(page, "forward-accounting")
                assert "Included forward trades 5 of 5 input" in acct, acct
                assert "pre-window leakage excluded 0" in acct and "post-window excluded 0" in acct
                caveat = testid_text(page, FORWARD_CAVEAT)
                assert "Forward validation PENDING:" in caveat and "evaluation as of 2027-01-05 is still PENDING after 10 elapsed days" in caveat, caveat
                assert "elapsed days 10 < min_days 30" in caveat
                assert testid_text(page, "forwardproof-attached-chip") == "Forward validation PENDING"
                stored = forward_storage(page)
                assert sorted(stored.keys()) == ["plan", "result"] and stored["result"]["status"] == "pending"
                assert stored["result"]["provisional_stats"]["trades"] == 5 and stored["result"]["stats"] is None
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                assert compact(page.locator(".vet-metrics").inner_text()) == original_headline
                ok("Attach synthetic pending result -> still PENDING (never a pass): provisional stats 5 trades/+$20.00/PF "
                   "3.00 shown and labelled NOT validation evidence; evaluated_at, as_of 2027-01-05, elapsed 10, source "
                   "hash, accounting, 5 criteria rows (min_days/min_trades Not met, coverage/net/PF Met), both pending "
                   "reasons, caveat 'still PENDING after 10 elapsed days'; storage {plan,result pending}; gates unchanged")

                # ------------------------------------------------ failed result
                page.locator('[data-testid="forwardresult-file-input"]').set_input_files(str(failed_path))
                wait_forward_result(page, "FAILED")
                wait_storage_result(page, "failed")
                assert page.locator('[data-testid="forwardproof-error"]').count() == 0
                assert "FAILED" in testid_text(page, "forward-status")
                assert "vet-status-fail" in (page.locator('[data-testid="forward-status"]').get_attribute("class") or "")
                assert "result FAILED" in testid_text(page, "forward-stats-title")
                assert "Provisional" not in testid_text(page, "forward-stats-title")
                assert testid_text(page, "forward-stats-trades") == "35"
                assert testid_text(page, "forward-stats-net") == "−$90.00"
                assert testid_text(page, "forward-stats-pf") == "0.63×"
                assert testid_text(page, "forward-stats-win-rate") == "42.86%"
                assert testid_text(page, "forward-stats-gross-profit") == "+$150.00"
                assert testid_text(page, "forward-stats-gross-loss") == "−$240.00"
                assert testid_text(page, "forward-as-of") == "2027-01-26"
                assert testid_text(page, "forward-elapsed-days") == "31"
                failure = testid_text(page, "forward-failure-reasons")
                assert "net profit -90.0 is not > 0" in failure, failure
                assert "profit factor 0.625 is below the required 1.2" in failure, failure
                assert page.locator('[data-testid="forward-pending-reasons"]').count() == 0
                assert page.locator('[data-testid="forward-pending-note"]').count() == 0
                crit = criteria_map(page)
                assert crit["min_days"]["met"] == "true" and crit["min_trades"]["met"] == "true"
                assert crit["data_coverage"]["met"] == "true"
                assert crit["net_profit_positive"]["met"] == "false" and crit["profit_factor_at_least"]["met"] == "false"
                assert crit["net_profit_positive"]["cells"][3] == "Not met" and crit["profit_factor_at_least"]["cells"][3] == "Not met"
                caveat = testid_text(page, FORWARD_CAVEAT)
                assert "Forward validation FAILED:" in caveat and "FAILED the frozen criteria" in caveat
                assert "net profit -90.0 is not > 0" in caveat
                assert testid_text(page, "forwardproof-attached-chip") == "Forward validation FAILED"
                assert forward_storage(page)["result"]["status"] == "failed"
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                ok("Attach synthetic failed result -> FAILED badge: evaluated stats 35 trades/−$90.00/PF 0.63/42.86%/"
                   "gross +$150/−$240, failure reasons both shown, min_days/min_trades/coverage Met while net+PF Not met, "
                   "provisional/pending UI gone, caveat 'Forward validation FAILED ... FAILED the frozen criteria', "
                   "storage result failed; gates/verdict unchanged")

                # ------------------------------------------------ passed result
                page.locator('[data-testid="forwardresult-file-input"]').set_input_files(str(passed_path))
                wait_forward_result(page, "PASSED")
                wait_storage_result(page, "passed")
                assert page.locator('[data-testid="forwardproof-error"]').count() == 0
                assert testid_text(page, "forward-status") == "PASSED"
                assert "vet-status-pass" in (page.locator('[data-testid="forward-status"]').get_attribute("class") or "")
                assert "result PASSED" in testid_text(page, "forward-stats-title")
                assert testid_text(page, "forward-stats-trades") == "35"
                assert testid_text(page, "forward-stats-net") == "+$275.00"
                assert testid_text(page, "forward-stats-pf") == "3.75×"
                assert testid_text(page, "forward-stats-win-rate") == "71.43%"
                assert testid_text(page, "forward-stats-wins") == "25 / 10 / 0"
                assert testid_text(page, "forward-stats-gross-profit") == "+$375.00"
                assert testid_text(page, "forward-stats-gross-loss") == "−$100.00"
                expected_dd = f"{js_money(passed['stats']['max_drawdown'], 2, False)} ({js_fmt(passed['stats']['max_drawdown_pct'], 2)}%)"
                assert testid_text(page, "forward-stats-max-dd") == expected_dd, (testid_text(page, "forward-stats-max-dd"), expected_dd)
                assert testid_text(page, "forward-evaluated-at") == passed["evaluated_at"]
                assert testid_text(page, "forward-as-of") == "2027-01-26"
                assert testid_text(page, "forward-elapsed-days") == "31"
                assert testid_text(page, "forward-result-source-hash") == passed["provenance"]["source_sha256"]
                assert page.locator('[data-testid="forward-pending-note"]').count() == 0
                assert page.locator('[data-testid="forward-pending-reasons"]').count() == 0
                assert page.locator('[data-testid="forward-failure-reasons"]').count() == 0
                crit = criteria_map(page)
                assert all(row["met"] == "true" and row["cells"][3] == "Met" for row in crit.values()), crit
                assert crit["min_days"]["cells"][1] == "≥ 30 days" and crit["min_days"]["cells"][2] == "31 days"
                assert crit["min_trades"]["cells"][1] == "≥ 30" and crit["min_trades"]["cells"][2] == "35"
                assert crit["net_profit_positive"]["cells"][1] == "> 0" and crit["net_profit_positive"]["cells"][2] == "+$275.00"
                assert crit["profit_factor_at_least"]["cells"][1] == "≥ 1.20" and crit["profit_factor_at_least"]["cells"][2] == "3.75"
                caveat = testid_text(page, FORWARD_CAVEAT)
                for needle in ("Forward validation PASSED:", "plan 1fe694248781 registered 2026-12-26;",
                               "evaluated as of 2027-01-26: 31 elapsed days and 35 forward trades with PF 3.75 met the frozen criteria",
                               "(30 days / 30 trades / PF ≥ 1.20)", "This is evidence from submitted forward data, not a guarantee or live-trading approval."):
                    assert needle in caveat, (needle, caveat)
                assert testid_text(page, "forwardproof-attached-chip") == "Forward validation PASSED"
                assert "No live approval." in caveat_text(page)
                stored = forward_storage(page)
                assert sorted(stored.keys()) == ["plan", "result"] and stored["result"]["status"] == "passed"
                assert stored["result"]["plan_id"] == plan["plan_id"]
                assert gates_html(page) == original_gates, "forward PASSED changed a gate card"
                assert gate_map(page) == hydra_original
                assert verdict_state(page) == hydra_verdict, "forward PASSED changed verdict counts"
                assert compact(page.locator(".vet-metrics").inner_text()) == original_headline
                assert compact(page.locator(".vet-charts").inner_text()) == original_charts
                page.locator('[data-testid="forwardproof-panel"]').scroll_into_view_if_needed()
                page.wait_for_timeout(150)
                page.locator('[data-testid="forwardproof-panel"]').screenshot(
                    path=str(SHOT_DIR / "forward_proof_ui.png"), animations="disabled", timeout=120000)
                page.screenshot(path=str(SHOT_DIR / "forward_proof_ui_viewport.png"), full_page=False, animations="disabled")
                ok(f"Attach synthetic passed result -> PASSED badge + evaluated stats 35 trades/+$275.00/PF 3.75/71.43%/"
                   f"gross +$375/−$100/maxDD {expected_dd} (from result.max_drawdown), all 5 criteria Met, no reasons/pending note, caveat "
                   "'Forward validation PASSED ... met the frozen criteria', chip PASSED, storage result passed; "
                   "screen screenshots/forward_proof_ui.png + _viewport.png; seven gates/verdict/headline/charts unchanged")

                # ------------------------------------------------ mobile 390 with forward evidence
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(250)
                box = page.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth})")
                assert box["sw"] <= box["iw"] + 1 and box["bw"] <= box["iw"] + 1, ("mobile horizontal overflow with forward evidence", box)
                overflow = page.evaluate(
                    "() => { const el = document.querySelector('[data-testid=\"forward-criteria-table\"]');"
                    " const wrap = el.closest('.vet-mini-table-wrap'); return wrap ? getComputedStyle(wrap).overflowX : null; }")
                assert overflow == "auto", overflow
                page.locator('[data-testid="forwardproof-panel"]').scroll_into_view_if_needed()
                page.screenshot(path=str(SHOT_DIR / "forward_proof_ui_mobile.png"), full_page=False, animations="disabled")
                page.set_viewport_size({"width": 1600, "height": 1100})
                page.wait_for_timeout(200)
                ok(f"Mobile 390x844 with forward plan+passed result: no horizontal overflow {box}; criteria table inside "
                   "overflow-x:auto wrap; screenshot forward_proof_ui_mobile.png; restored 1600x1100")

                # ------------------------------------------------ remove result (plan stays)
                page.locator("button", has_text="Remove forward result").click()
                page.wait_for_function("() => !document.querySelector('[data-testid=\"forward-result-summary\"]')")
                wait_forward_status(page, "PENDING")
                assert page.locator('[data-testid="forwardproof-error"]').count() == 0
                assert page.locator("button", has_text="Remove forward result").count() == 0
                assert page.locator("button", has_text="Remove forward plan").count() == 1
                assert testid_text(page, "forward-plan-id") == plan["plan_id"]
                assert "No evaluation result attached" in testid_text(page, "forward-pending-note")
                assert testid_text(page, "forwardproof-attached-chip") == "Forward validation PENDING"
                caveat = testid_text(page, FORWARD_CAVEAT)
                assert "Forward validation PENDING:" in caveat and "no evaluation result attached yet" in caveat
                assert forward_storage(page) == {"plan": plan}
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                ok("Remove forward result only: result card/criteria/reasons gone, status and caveat back to PENDING "
                   "'no evaluation result attached yet', chip PENDING, plan still attached and verified, storage {plan} only; "
                   "gates/verdict unchanged")

                # ------------------------------------------------ remove plan clears all
                page.locator("button", has_text="Remove forward plan").click()
                wait_forward_absent(page)
                assert page.locator('[data-testid="forwardproof-error"]').count() == 0
                assert page.locator('[data-testid="forward-result-summary"]').count() == 0
                for button in ("Remove forward plan", "Remove forward result"):
                    assert page.locator("button", has_text=button).count() == 0
                assert forward_storage(page) is None
                assert caveat_ids(page) == DEFAULT_CAVEATS, caveat_ids(page)
                assert caveat_text(page) == original_caveat
                assert "Forward validation" not in caveat_text(page)
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                assert compact(page.locator(".vet-metrics").inner_text()) == original_headline
                ok("Remove forward plan: summary/chip/criteria/limits gone, storage piplens.forwardproof.<runId> cleared, "
                   "caveat list back to the original five bullets byte-identical, gates/verdict/headline unchanged")

                # ------------------------------------------------ re-attach plan + result; reload with result
                page.locator('[data-testid="forwardplan-file-input"]').set_input_files(str(PLAN))
                wait_forward_status(page, "PENDING")
                assert page.locator('[data-testid="forward-result-summary"]').count() == 0
                page.locator('[data-testid="forwardresult-file-input"]').set_input_files(str(passed_path))
                wait_forward_result(page, "PASSED")
                page.reload(wait_until="domcontentloaded")
                wait_for_vetting(page)
                wait_forward_result(page, "PASSED")
                assert testid_text(page, "forward-plan-id") == plan["plan_id"]
                assert testid_text(page, "forward-stats-net") == "+$275.00"
                assert testid_text(page, "forward-stats-pf") == "3.75×"
                assert all(row["met"] == "true" for row in criteria_map(page).values())
                assert "Forward validation PASSED:" in testid_text(page, FORWARD_CAVEAT)
                assert testid_text(page, "forwardproof-attached-chip") == "Forward validation PASSED"
                assert forward_storage(page)["result"]["status"] == "passed"
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                ok("Re-attach plan + passed result and reload: canonical plan re-verified, result re-validated against it, "
                   "PASSED status/stats/criteria/caveat/chip and {plan,result} storage persist; gates/verdict unchanged")

                # ------------------------------------------------ different valid plan replaces plan and drops result
                page.locator('[data-testid="forwardplan-file-input"]').set_input_files(str(alt_path))
                wait_forward_plan(page, alt_id)
                wait_forward_status(page, "PENDING")
                assert page.locator('[data-testid="forward-result-summary"]').count() == 0, "old result survived a different plan"
                assert testid_text(page, "forward-thresholds") == "20 days / 30 trades / PF ≥ 1.20"
                assert testid_text(page, "forwardproof-attached-chip") == "Forward validation PENDING"
                assert forward_storage(page) == {"plan": alt_plan}
                assert caveat_ids(page) == DEFAULT_CAVEATS + [FORWARD_CAVEAT]
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                ok("Attach a different valid plan (recomputed canonical plan_id, min_days 20): plan replaced, old passed "
                   "result dropped, status back to PENDING, thresholds now 20 days, storage {plan: alt} only, gates unchanged")

                # result for the original plan now does not match the attached alt plan
                alt_before = page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{HYDRA}")
                page.locator('[data-testid="forwardresult-file-input"]').set_input_files(str(passed_path))
                error = wait_error_contains(page, "plan_id does not match")
                assert "plan_id does not match" in error.lower(), error
                assert testid_text(page, "forward-status") == "PENDING"
                assert page.locator('[data-testid="forward-result-summary"]').count() == 0
                assert testid_text(page, "forward-plan-id") == alt_id
                assert page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{HYDRA}") == alt_before, "mismatch wrote storage"
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                log(f"  rejected mismatch: {error[:200]}")
                ok("Attach original-plan passed result while alt plan is attached: rejected inline 'plan_id does not match " 
                   "the attached forward plan'; status stays PENDING, no result shown, plan still alt, storage unchanged, "
                   "gates/verdict unchanged")

                # ------------------------------------------------ tampered plans rejected while alt plan attached
                saved = page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{HYDRA}")
                for path, needle in ((tampered_plan_path, "integrity"), (tampered_start_path, "integrity"),
                                     (malformed_plan_path, "not valid json")):
                    page.locator('[data-testid="forwardplan-file-input"]').set_input_files(str(path))
                    error = wait_error_contains(page, needle)
                    assert needle in error.lower(), (path.name, error)
                    assert testid_text(page, "forward-plan-id") == alt_id, f"{path.name} replaced the attached plan"
                    assert page.locator('[data-testid="forward-result-summary"]').count() == 0
                    assert page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{HYDRA}") == saved, f"{path.name} wrote storage"
                    assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                    log(f"  rejected {path.name}: {error[:200]}")
                ok("Attach tampered plan (thresholds changed, forward_start changed, plan_id stale) and malformed JSON while "
                   "alt plan is attached: each rejected inline (canonical plan_id integrity / not valid JSON); attached plan, "
                   "status, storage and gates unchanged")

                # ------------------------------------------------ restore real plan + passed result, then forged result
                page.locator('[data-testid="forwardplan-file-input"]').set_input_files(str(PLAN))
                wait_forward_plan(page, plan["plan_id"])
                wait_forward_status(page, "PENDING")
                page.wait_for_function("() => !document.querySelector('[data-testid=\"forwardproof-error\"]')")
                page.locator('[data-testid="forwardresult-file-input"]').set_input_files(str(passed_path))
                wait_forward_result(page, "PASSED")
                saved = page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{HYDRA}")
                page.locator('[data-testid="forwardresult-file-input"]').set_input_files(str(forged_pass_path))
                error = wait_error_contains(page, "inconsistent")
                assert "inconsistent" in error.lower(), error
                assert testid_text(page, "forward-status") == "PASSED"
                assert testid_text(page, "forward-stats-net") == "+$275.00"
                assert page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{HYDRA}") == saved, "forged result wrote storage"
                page.locator('[data-testid="forwardresult-file-input"]').set_input_files(str(malformed_result_path))
                error = wait_error_contains(page, "not valid json")
                assert testid_text(page, "forward-status") == "PASSED"
                assert page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{HYDRA}") == saved, "malformed result wrote storage"
                log(f"  rejected forged pass: inconsistent status; malformed result: not valid JSON")
                page.locator('[data-testid="forwardplan-file-input"]').set_input_files(str(tampered_plan_path))
                error = wait_error_contains(page, "integrity")
                assert testid_text(page, "forward-status") == "PASSED"
                assert testid_text(page, "forward-plan-id") == plan["plan_id"]
                assert page.evaluate("(k) => localStorage.getItem(k)", f"{KEY_PREFIX}.{HYDRA}") == saved, "tampered plan wrote storage"
                assert gates_html(page) == original_gates and verdict_state(page) == hydra_verdict
                # clear the error by re-attaching the real plan (same plan_id keeps the result)
                page.locator('[data-testid="forwardplan-file-input"]').set_input_files(str(PLAN))
                page.wait_for_function("() => !document.querySelector('[data-testid=\"forwardproof-error\"]')")
                wait_forward_result(page, "PASSED")
                assert forward_storage(page)["result"]["status"] == "passed"
                gate_map_final = gate_map(page)
                assert gate_map_final == hydra_original and verdict_state(page) == hydra_verdict
                ok("With real plan + passed result attached: forged 'passed' result that contradicts its failed criteria "
                   "is rejected 'status ... inconsistent'; malformed result JSON rejected; tampered plan while PASSED is "
                   "rejected 'integrity'; after every rejection the prior PASSED evidence, stats, plan, storage and gates "
                   "stay unchanged; re-attaching the real plan clears the alert and keeps PASSED")

                ctx.close()
            finally:
                browser.close()

        assert not ERRORS, ERRORS[:20]
        ok("No page errors and no console errors across pre-attach/attach-plan/reload/switch/pending/failed/passed/"
           "mobile/remove/re-attach/tampered/mismatch/forged flows")
        assert REQUESTS, "no requests recorded"
        for request in REQUESTS:
            parts = urllib.parse.urlsplit(request["url"])
            assert request["method"] == "GET", f"non-GET request: {request}"
            if parts.scheme in ("http", "https"):
                assert parts.hostname == "127.0.0.1" and parts.port == PORT, f"request left static QA server: {request['url']}"
                assert parts.path.startswith(PREFIX + "/"), f"request outside {PREFIX}/: {request['url']}"
            assert "/api/" not in parts.path and "/api/" not in request["url"], f"/api request in browser edition: {request['url']}"
        ok(f"Network: {len(REQUESTS)} requests, all GET to 127.0.0.1:{PORT}{PREFIX}/, zero /api/, no external hosts")

        result = {
            "passed": len(CHECKS), "checks": CHECKS, "requests": len(REQUESTS),
            "real_plan": {"plan_id": plan["plan_id"], "status": plan["status"],
                          "forward_start": plan["window"]["forward_start"], "thresholds": plan["thresholds"],
                          "baseline": plan["candidate"]["baseline"]},
            "synthetic_fixture_results": {
                "note": "test-temp synthetic statements evaluated with proof.forward_validation CLI; not evidence about any strategy",
                "pending": {"status": pending["status"], "as_of": pending["as_of"], "elapsed_days": pending["elapsed_days"],
                            "provisional_trades": pending["provisional_stats"]["trades"],
                            "pending_reasons": pending["pending_reasons"]},
                "failed": {"status": failed["status"], "as_of": failed["as_of"],
                           "stats": {k: failed["stats"][k] for k in ("trades", "net_profit", "profit_factor")},
                           "failure_reasons": failed["failure_reasons"]},
                "passed": {"status": passed["status"], "as_of": passed["as_of"],
                           "stats": {k: passed["stats"][k] for k in ("trades", "net_profit", "profit_factor")}},
            },
            "temp_fixture_dir": str(work.relative_to(APP)),
            "original_hydra_gate_statuses": hydra_original, "original_hydra_verdict": hydra_verdict,
            "final_hydra_gate_statuses_after_forward": gate_map_final,
            "screenshots": ["screenshots/forward_proof_ui.png", "screenshots/forward_proof_ui_viewport.png",
                            "screenshots/forward_proof_ui_pending.png", "screenshots/forward_proof_ui_mobile.png"],
            "rejected_invalid_fixtures": ["tampered threshold plan", "tampered forward_start plan", "malformed plan JSON",
                                          "result plan_id mismatch", "forged pass status", "malformed result JSON",
                                          "tampered plan while PASSED attached"],
        }
        log("QA_FORWARD_PROOF_RESULT " + json.dumps(result))
        return 0
    except Exception as exc:
        log("QA_FORWARD_PROOF_FAILURE " + repr(exc))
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
