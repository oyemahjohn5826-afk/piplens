#!/usr/bin/env python3
"""Browser QA for the real-execution proof panel in Vetting (dist-only static server at /piplens/).

Serves ONLY the built static dist folder (no FastAPI, no Vite). Covers the real worker manifest
attached to the HYDRA snapshot run: evidence summary, 49-row neighbour table, window mismatch,
parameter_grid override (partial => insufficient; pass/fail synthetic fixtures for the other
branches), unchanged other gates, localStorage persistence, reload, run switch, Remove, malformed
JSON / inconsistent counts rejection, zero /api/ calls and no console errors.

Run after building the static edition:
    $env:TEMP="$PWD\\.tmp"; $env:TMP=$env:TEMP; $env:VITE_STATIC="1"; $env:VITE_BASE="./"; npm run build:pages
    python tests/qa_proof_ui.py
Log: qa_proof_ui.log   Screenshot: screenshots/proof_ui.png
"""
from __future__ import annotations

import copy
import hashlib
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
PROOF = APP / "proof" / "results" / "smoke-2025-05-01_2025-05-08" / "manifest.json"
HYDRA = "hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter"
OTHER = "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"
LOG_PATH = APP / "qa_proof_ui.log"
SHOT = APP / "screenshots" / "proof_ui.png"
SHOT_MOBILE = APP / "screenshots" / "proof_ui_mobile.png"
TMP = APP / ".tmp"
PREFIX = "/piplens"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
GATE_IDS = ["baseline", "holdout", "noise", "random", "delay", "monte_carlo", "parameter_grid"]
STATUS_LABEL = {"pass": "PASS", "fail": "FAIL", "insufficient": "NEED DATA"}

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


def other_gate_html(page) -> dict:
    return page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('article.vet-gate')]"
        ".filter(e => e.getAttribute('data-gate-id') !== 'parameter_grid')"
        ".map(e => [e.getAttribute('data-gate-id'), e.outerHTML]))")


def wait_gate_statuses(page, expected: dict, timeout: int = 120000) -> None:
    page.wait_for_function(
        "(exp) => { const got = Object.fromEntries([...document.querySelectorAll('article.vet-gate')]"
        ".map(e => [e.getAttribute('data-gate-id'), e.getAttribute('data-gate-status')])); "
        "return Object.keys(exp).every(k => got[k] === exp[k]); }", arg=expected, timeout=timeout)


def stat(page, name: str) -> str:
    return compact(page.locator(f'[data-testid="{name}"]').inner_text())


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


def mismatch_text(manifest: dict, report: dict) -> str:
    p = manifest["provenance"]
    r = report["run"]
    pwin = f"{p['from_date']}→{p['to_date']}"
    rwin = f"{r.get('from_date') or '—'}→{r.get('to_date') or '—'}"
    return f"Proof window {pwin} differs from this run’s report period {rwin}; evidence is not for the full report period."


def wait_proof_attached(page, manifest: dict | None = None) -> None:
    page.locator('[data-testid="proof-summary"]').wait_for(state="visible", timeout=30000)
    if manifest is not None:
        planned = len(manifest["configs"])
        page.wait_for_function(
            "(n) => document.querySelectorAll('[data-testid=\"proof-table\"] tbody tr').length === n",
            arg=planned, timeout=30000)
        page.wait_for_function(
            "() => !!document.querySelector('[data-testid=\"proof-panel\"]')", timeout=10000)


def assert_summary(page, manifest: dict, report: dict) -> None:
    s = manifest["summary"]
    p = manifest["provenance"]
    h = manifest.get("holdout") or {}
    assert int(stat(page, "proof-stat-planned").replace(",", "")) == s["planned_is"], "planned count"
    assert int(stat(page, "proof-stat-valid").replace(",", "")) == s["valid"], "valid count"
    assert int(stat(page, "proof-stat-failed").replace(",", "")) == s["failed"], "failed count"
    assert int(stat(page, "proof-stat-pending").replace(",", "")) == s["pending"], "pending count"
    assert stat(page, "proof-stat-profitable").replace(" ", "") == f"{s['profitable']}/{s['valid']}", "profitable count"
    assert stat(page, "proof-stat-profitable-pct") == pct_text(s.get("profitable_pct")), "profitable pct"
    assert stat(page, "proof-worker-gate") == s["gate_status"], "worker gate_status"
    assert stat(page, "proof-seed") == (str(manifest["seed"]) if manifest.get("seed") is not None else "—")
    assert stat(page, "proof-window") == f"{p['from_date']}→{p['to_date']} · {p.get('symbol', '—')} · {p.get('period', '—')}", "window/symbol/period"
    expert = basename(p.get("expert") or "") or basename(p.get("expert_path") or "")
    expert_text = stat(page, "proof-expert")
    assert expert in expert_text, ("expert basename missing", expert, expert_text)
    if p.get("expert_sha256"):
        assert p["expert_sha256"][:12] in expert_text, ("expert short hash missing", expert_text)
    assert stat(page, "proof-strategy") == ((report.get("run") or {}).get("strategy") or "—")
    assert stat(page, "proof-created") == utc_label(manifest.get("created_utc") or "")
    assert stat(page, "proof-updated") == utc_label(manifest.get("updated_utc") or "")
    status = (h.get("status") or s.get("holdout_status") or "not_recorded")
    attestation = (h.get("attestation") or s.get("holdout_attestation") or "not_recorded")
    assert stat(page, "proof-holdout-status") == status
    assert stat(page, "proof-holdout-attestation") == attestation
    holdout_label = stat(page, "proof-holdout-verdict")
    attested = status in ("executed_once", "reused", "attested_untouched") and attestation == "attested_untouched"
    if attested:
        assert "user assertion" in holdout_label and "not independently verified" in holdout_label, holdout_label
    else:
        assert "not certified" in holdout_label.lower(), holdout_label
    panel_text = page.locator('[data-testid="proof-panel"]').inner_text()
    for banned in ("C:\\", "Users\\", "\\proof\\", "proof\\results", str(p.get("terminal") or "\0")):
        assert banned not in panel_text, f"absolute provenance path rendered: {banned}"
    for phrase in ("What this evidence proves", "What this evidence does not prove", "random-entry",
                   "late-fill", "bar/tick", "forward", "untouched"):
        assert phrase.lower() in panel_text.lower(), ("evidence prose missing", phrase)
    assert "stored-report counting" in panel_text or "real-execution" in panel_text.lower()


def assert_rows(page, manifest: dict) -> None:
    rows = page.locator('[data-testid="proof-table"] tbody tr')
    assert rows.count() == len(manifest["configs"]), (rows.count(), len(manifest["configs"]))
    metas = rows.evaluate_all(
        "els => els.map(e => ({id: e.getAttribute('data-config-id'), status: e.getAttribute('data-status'), text: e.innerText}))")
    assert [m["id"] for m in metas] == [c["id"] for c in manifest["configs"]], "row order / config ids"
    runs = manifest.get("runs") or {}
    for index, (cfg, meta) in enumerate(zip(manifest["configs"], metas)):
        run = runs.get(cfg["id"])
        expected_status = run.get("status") if run else "pending"
        assert meta["status"] == expected_status, (cfg["id"], meta["status"], expected_status)
        text = compact(meta["text"])
        assert cfg["id"] in meta["text"], (cfg["id"], meta["text"][:100])
        if expected_status == "valid":
            metrics = run.get("metrics") or {}
            if not metrics and run.get("attempts"):
                metrics = run["attempts"][-1].get("metrics") or {}
            last = run["attempts"][-1] if run.get("attempts") else {}
            elapsed = run.get("elapsed_sec", last.get("elapsed_sec"))
            sha = run.get("report_sha256") or last.get("report_sha256")
            for needle in (js_money(metrics.get("net_profit")),
                           js_fmt(metrics.get("profit_factor")) if metrics.get("profit_factor") is not None else "—",
                           js_fmt(metrics.get("trades"), 0) if metrics.get("trades") is not None else "—",
                           (js_fmt(elapsed) + " s") if elapsed is not None else "—",
                           (sha[:12] if sha else "—")):
                assert needle in text, (cfg["id"], needle, text)
        else:
            assert expected_status in text.lower(), (cfg["id"], expected_status, text[:160])
            assert "—" in text, (cfg["id"], "missing-metric dash absent", text[:160])
        if cfg.get("role") == "base" or index == 0:
            assert "no changes" in text.lower(), (cfg["id"], "base row has no 'no changes' description")
        for change in cfg.get("changed") or []:
            assert str(change.get("input")) in text, (cfg["id"], change.get("input"))
            if change.get("to") is not None:
                assert str(change.get("to")) in text, (cfg["id"], change.get("to"))
            if isinstance(change.get("delta_pct"), (int, float)):
                delta = float(change["delta_pct"])
                rounded = Decimal(str(delta)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                shown = f"+{rounded:.2f}%" if delta > 0 else f"{rounded:.2f}%"
                assert shown in text, (cfg["id"], shown, text)


def assert_gate(page, manifest: dict, report: dict, before_other_html: dict, original_statuses: dict) -> None:
    s = manifest["summary"]
    p = manifest["provenance"]
    cfg = report.get("config") or {}
    required = int(cfg.get("required_grid_size", 49) or 49)
    required_pct = cfg.get("required_profitable_pct", 100)
    if required_pct is None:
        required_pct = 100
    expected = expected_gate_status(manifest, cfg)
    statuses = gate_map(page)
    assert list(statuses) == GATE_IDS, statuses
    assert statuses["parameter_grid"] == expected, ("parameter_grid status", statuses["parameter_grid"], expected, s)
    for gid, status in original_statuses.items():
        if gid != "parameter_grid":
            assert statuses[gid] == status, ("non-grid gate changed", gid, statuses[gid], status)
    assert other_gate_html(page) == before_other_html, "other gate card DOM changed after attaching proof"
    card = page.locator('article.vet-gate[data-gate-id="parameter_grid"]')
    assert compact(card.locator(".vet-status").inner_text()) == STATUS_LABEL[expected], "gate status pill"
    text = compact(card.text_content() or "")
    assert f"{s['valid']}/{s['planned_is']} real MT5" in text, ("gate summary lacks real counts", text[:500])
    pct = pct_text(s.get("profitable_pct"))
    assert f"{s['profitable']}/{s['valid']} profitable ({pct})" in text, ("gate summary lacks profitability", text[:500])
    assert "Real-execution proof attached for" in text
    assert "Real MT5 Strategy Tester reruns were used" in text and "stored-report counting" in text, "gate limitation not replaced"
    for phrase in ("tunability", "out-of-sample"):
        assert phrase in text, ("gate limitation missing scope caveat", phrase)
    assert "stored peer setting" not in text.lower(), "old stored-peer table still rendered in proof mode"
    assert "only 1 distinct stored setting" not in text.lower(), "old stored-peer summary still rendered"
    tiles = [compact(t).upper() for t in card.locator(".vet-gate-metric").all_inner_texts()]
    assert any("AVAILABLE SETTINGS" in t and f"{s['valid']} / {s['planned_is']}" in t for t in tiles), tiles
    assert any("REQUIRED SETTINGS" in t and str(required) in t for t in tiles), tiles
    assert any("PROFITABLE SETTINGS" in t and f"{s['profitable']} / {s['valid']}" in t for t in tiles), tiles
    assert any("PROFITABLE %" in t and pct in t for t in tiles), tiles
    assert any("FAILED RUNS" in t and str(s["failed"]) in t for t in tiles), tiles
    assert any("PENDING RUNS" in t and str(s["pending"]) in t for t in tiles), tiles
    gate_rows = page.locator('[data-testid="proof-gate-table"] tbody tr')
    assert gate_rows.count() == len(manifest["configs"]), ("gate proof rows", gate_rows.count())
    if expected == "pass":
        assert f"{s['valid']}/{s['planned_is']} real MT5 neighbour runs valid" in text
        assert "below the required" not in text and "failed;" not in text
    if expected == "fail":
        assert ("below the required" in text) or ("failed" in text), text[:500]
    if expected == "insufficient":
        assert "INCOMPLETE" in text, "insufficient proof gate must say INCOMPLETE"
    # mismatch warning
    r = report["run"]
    mismatch = not (p["from_date"][:10] == str(r.get("from_date") or "")[:10] and p["to_date"][:10] == str(r.get("to_date") or "")[:10])
    warning = page.locator('[data-testid="proof-window-warning"]')
    if mismatch:
        expected_msg = mismatch_text(manifest, report)
        assert warning.count() == 1 and warning.is_visible(), "window mismatch warning missing"
        assert compact(warning.inner_text()) == expected_msg, ("window warning text", compact(warning.inner_text()), expected_msg)
        assert expected_msg in text, "gate card did not carry the window mismatch warning"
        gwarning = card.locator('[data-testid="proof-gate-warning"]')
        assert gwarning.count() == 1 and compact(gwarning.inner_text()) == expected_msg
    else:
        assert warning.count() == 0, "unexpected window mismatch warning"
    # verdict + headline
    exp_verdict = expected_verdict(statuses)
    got_verdict = verdict_state(page)
    assert got_verdict == exp_verdict, ("verdict/counts", got_verdict, exp_verdict, statuses)
    assert page.locator('[data-testid="vet-verdict"]').get_attribute("data-verdict") == exp_verdict["verdict"]
    headline = compact(page.locator(".vet-metrics").inner_text())
    assert "parameter settings" in headline.lower() and f"{s['valid']} / {s['planned_is']}" in headline, headline
    assert "real mt5 proof attached" in headline.lower(), headline
    steps = compact(page.locator(".vet-caveat-card", has_text="Next steps").inner_text())
    assert "attached real-execution proof" in steps.lower(), steps
    assert "ingest at least" not in steps.lower(), ("stale stored-neighbour next step still rendered", steps)


def wait_attach_state(page, stats: dict, grid_status: str, timeout: int = 30000) -> None:
    page.wait_for_function(
        "({stats, grid}) => { const el = document.querySelector('article.vet-gate[data-gate-id=\"parameter_grid\"]'); "
        "if (!el || el.getAttribute('data-gate-status') !== grid) return false; "
        "return Object.entries(stats).every(([k, v]) => (document.querySelector('[data-testid=\"proof-stat-' + k + '\"]')?.innerText || '').trim() === v); }",
        arg={"stats": stats, "grid": grid_status}, timeout=timeout)


def synthetic_manifest(source: dict, kind: str) -> dict:
    """Synthetic fixtures (clearly not real execution evidence) to exercise pass/fail UI branches."""
    m = copy.deepcopy(source)
    configs = m["configs"]
    n = len(configs)
    runs = m.setdefault("runs", {})
    for index, cfg in enumerate(configs):
        cid = cfg["id"]
        run = runs.get(cid) or {"id": cid, "phase": "is", "config_id": cid, "role": cfg.get("role", "neighbour")}
        net = float(10 + index)
        status = "valid"
        if kind == "fail_profit" and index == n - 1:
            net = -1.0
        metrics = {"net_profit": net, "profit_factor": 1.5 if net > 0 else 0.8, "trades": 50 + index, "parse_error": None}
        sha = hashlib.sha256(f"synthetic-{kind}-{cid}".encode()).hexdigest()
        run.update({"id": cid, "phase": "is", "config_id": cid, "role": cfg.get("role", "neighbour"),
                    "config_file": cfg.get("file"), "attempt_count": 1})
        if cfg.get("sha256"):
            run["config_sha256"] = cfg["sha256"]
        if kind == "fail_run" and index == n - 1:
            status = "failed"
            run.update({"status": "failed", "attempt_count": 1, "elapsed_sec": 600.0, "timed_out": True,
                        "error": "timed out", "metrics": None, "report_sha256": None, "report_path": None,
                        "attempts": [{"attempt": 1, "status": "failed", "elapsed_sec": 600.0, "error": "timed out",
                                      "timed_out": True, "metrics": None}]})
        else:
            run.update({"status": "valid", "elapsed_sec": round(12.5 + index / 10, 3), "timed_out": False, "error": None,
                        "metrics": metrics, "report_sha256": sha, "report_path": f"reports/{cid}.htm",
                        "attempts": [{"attempt": 1, "status": "valid", "elapsed_sec": round(12.5 + index / 10, 3),
                                      "report_sha256": sha, "metrics": metrics}]})
        runs[cid] = run
    valid = sum(1 for idx, c in enumerate(configs) if runs[c["id"]]["status"] == "valid")
    failed = sum(1 for c in configs if runs[c["id"]]["status"] == "failed")
    profitable = sum(1 for c in configs if runs[c["id"]]["status"] == "valid" and (runs[c["id"]].get("metrics") or {}).get("net_profit", 0) > 0)
    summary = m["summary"]
    summary.update({"planned_is": n, "attempted": valid + failed, "passed": valid, "valid": valid, "failed": failed,
                    "pending": n - valid - failed, "profitable": profitable,
                    "profitable_pct": round(profitable / valid * 100.0, 2) if valid else None,
                    "outlier_failures": [{"id": c["id"], "error": "timed out", "timed_out": True}
                                         for c in configs if runs[c["id"]]["status"] == "failed"],
                    "gate_status": "pass" if failed == 0 and valid == n else ("fail" if failed else "incomplete"),
                    "gate_reason": f"synthetic {kind} fixture — not real execution evidence",
                    "metrics_missing": 0})
    m["count"] = n
    m["updated_utc"] = "2026-12-26T08:00:00+00:00"
    return m


def snapshot_real_manifest() -> tuple[dict, Path]:
    raw_bytes = PROOF.read_bytes()
    text = raw_bytes.decode("utf-8")
    manifest = json.loads(text)
    # Sanity: the real manifest must be internally consistent before using it as a QA oracle.
    s = manifest["summary"]
    assert s["planned_is"] == len(manifest["configs"]), "real manifest planned_is != configs"
    assert s["valid"] + s["failed"] + s["pending"] == s["planned_is"]
    out = TMP / "qa-proof-ui-real-manifest-snapshot.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(raw_bytes)
    return manifest, out


def main() -> int:
    assert DIST.is_dir(), "dist missing — build the static edition first"
    index_html = (DIST / "index.html").read_text(encoding="utf-8")
    assert 'src="./assets/' in index_html, "dist is not a relative-base static build — rebuild with VITE_STATIC=1 VITE_BASE=./"
    assert PROOF.is_file(), f"real proof manifest missing: {PROOF}"
    assert Path(CHROME).is_file(), CHROME
    HYDRA_REPORT = json.loads((DIST / "static" / "vet" / f"{HYDRA}.json").read_text(encoding="utf-8"))
    OTHER_REPORT = json.loads((DIST / "static" / "vet" / f"{OTHER}.json").read_text(encoding="utf-8"))
    expected_hydra_original = {g["id"]: g["status"] for g in HYDRA_REPORT["gates"]}
    expected_other_original = {g["id"]: g["status"] for g in OTHER_REPORT["gates"]}
    manifest, snapshot_path = snapshot_real_manifest()
    s = manifest["summary"]
    p = manifest["provenance"]
    log(f"QA_PROOF source={PROOF.relative_to(APP)} snapshot={snapshot_path.relative_to(APP)} bytes={snapshot_path.stat().st_size} "
        f"real_state valid={s['valid']}/{s['planned_is']} failed={s['failed']} pending={s['pending']} profitable={s['profitable']} "
        f"pct={s['profitable_pct']} worker_gate={s['gate_status']} window={p['from_date']}→{p['to_date']}")
    assert snapshot_path.exists()

    global PORT
    server = ThreadingHTTPServer(("127.0.0.1", 0), DistHandler)
    PORT = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log(f"QA_PROOF server=http://127.0.0.1:{PORT}{PREFIX}/ dist_only=True chrome={CHROME}")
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
                page.locator('[data-testid="proof-panel"]').wait_for(state="visible", timeout=30000)
                original_statuses = gate_map(page)
                assert original_statuses == expected_hydra_original, (original_statuses, expected_hydra_original)
                assert verdict_state(page) == expected_verdict(original_statuses)
                before_other_html = other_gate_html(page)
                panel = page.locator('[data-testid="proof-panel"]')
                panel_text = compact(panel.inner_text())
                assert "Real-execution proof" in panel_text
                assert "Upload the manifest produced by the MT5 proof worker. It attaches only to this run on this device." in panel_text
                attach_btn = page.locator("button", has_text="Attach proof manifest (.json)")
                assert attach_btn.count() == 1 and attach_btn.is_visible()
                assert page.locator('[data-testid="proof-file-input"]').count() == 1
                assert page.locator('[data-testid="proof-summary"]').count() == 0
                assert page.get_by_role("button", name="Remove proof", exact=True).count() == 0
                ok("Pre-attach: proof panel near the top with explanation, Attach button/file input, no evidence, Remove absent")

                # ------------------------------------------------------------- attach real manifest
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(snapshot_path))
                wait_proof_attached(page, manifest)
                assert_summary(page, manifest, HYDRA_REPORT)
                assert_rows(page, manifest)
                assert_gate(page, manifest, HYDRA_REPORT, before_other_html, original_statuses)
                expected_grid = expected_gate_status(manifest, HYDRA_REPORT["config"])
                page.locator('[data-testid="proof-panel"]').scroll_into_view_if_needed()
                SHOT.parent.mkdir(parents=True, exist_ok=True)
                page.locator('[data-testid="proof-panel"]').screenshot(path=str(SHOT), animations="disabled", timeout=120000)
                stored = page.evaluate("(id) => localStorage.getItem('piplens.proof.' + id)", HYDRA)
                assert stored, "proof not stored in localStorage under piplens.proof.<runId>"
                stored_obj = json.loads(stored)
                assert stored_obj.get("schema") == "piplens.proof.manifest/1", stored_obj.get("schema")
                assert stored_obj["summary"]["valid"] == s["valid"]
                ok(f"Real manifest attached: summary counts/window/expert hash match manifest; {len(manifest['configs'])} neighbour rows; "
                   f"window warning; parameter_grid {expected_grid} (worker gate_status={s['gate_status']}); other gates DOM-identical; "
                   f"verdict {expected_verdict(gate_map(page))['verdict']} {expected_verdict(gate_map(page))['counts']}; screenshot proof_ui.png")

                # mobile overflow sanity with the proof panel open
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(150)
                box = page.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth})")
                assert box["sw"] <= box["iw"] + 1 and box["bw"] <= box["iw"] + 1, ("mobile horizontal overflow with proof", box)
                page.locator('[data-testid="proof-panel"]').scroll_into_view_if_needed()
                page.screenshot(path=str(SHOT_MOBILE), full_page=False, animations="disabled")
                page.set_viewport_size({"width": 1600, "height": 1100})
                page.wait_for_timeout(150)
                ok(f"Mobile 390px proof panel: no horizontal overflow {box}")

                # ------------------------------------------------------------- reload persists
                page.reload(wait_until="domcontentloaded")
                wait_for_vetting(page)
                wait_proof_attached(page, manifest)
                wait_gate_statuses(page, {**original_statuses, "parameter_grid": expected_grid})
                assert_summary(page, manifest, HYDRA_REPORT)
                assert_gate(page, manifest, HYDRA_REPORT, before_other_html, original_statuses)
                ok("Reload same context: proof evidence, counts, warning and derived parameter_grid persist for the same run")

                # ------------------------------------------------------------- switch to another run
                page.locator("select.run-select").select_option(OTHER)
                page.wait_for_function("(id) => new URLSearchParams(location.search).get('run') === id", arg=OTHER)
                wait_for_vetting(page)
                wait_gate_statuses(page, expected_other_original)
                page.wait_for_function("() => !document.querySelector('[data-testid=\"proof-summary\"]')", timeout=30000)
                panel_text = compact(page.locator('[data-testid="proof-panel"]').inner_text())
                assert "Upload the manifest produced by the MT5 proof worker. It attaches only to this run on this device." in panel_text
                assert page.get_by_role("button", name="Remove proof", exact=True).count() == 0
                assert gate_map(page) == expected_other_original, (gate_map(page), expected_other_original)
                assert verdict_state(page) == expected_verdict(expected_other_original)
                assert "real mt5 proof attached" not in page.locator(".vet-metrics").inner_text().lower()
                assert page.evaluate("(id) => localStorage.getItem('piplens.proof.' + id)", OTHER) is None
                assert page.evaluate("(id) => localStorage.getItem('piplens.proof.' + id)", HYDRA), "HYDRA proof lost on run switch"
                ok("Run switch: other run has no evidence, its original gate statuses/verdict, and HYDRA proof stays stored per run")

                # ------------------------------------------------------------- switch back persists
                page.locator("select.run-select").select_option(HYDRA)
                page.wait_for_function("(id) => new URLSearchParams(location.search).get('run') === id", arg=HYDRA)
                wait_for_vetting(page)
                wait_proof_attached(page, manifest)
                wait_gate_statuses(page, {**original_statuses, "parameter_grid": expected_grid})
                assert_summary(page, manifest, HYDRA_REPORT)
                assert_gate(page, manifest, HYDRA_REPORT, before_other_html, original_statuses)
                ok("Switch back: HYDRA proof auto-loads from localStorage and the derived gate applies again")

                # ------------------------------------------------------------- remove clears
                page.get_by_role("button", name="Remove proof", exact=True).click()
                page.wait_for_function("() => !document.querySelector('[data-testid=\"proof-summary\"]')", timeout=15000)
                wait_gate_statuses(page, original_statuses)
                assert page.locator('[data-testid="proof-window-warning"]').count() == 0
                assert verdict_state(page) == expected_verdict(original_statuses)
                assert page.get_by_role("button", name="Remove proof", exact=True).count() == 0
                assert compact(page.locator('[data-testid="proof-panel"]').inner_text()).find("Upload the manifest produced by the MT5 proof worker. It attaches only to this run on this device.") >= 0
                assert page.evaluate("(id) => localStorage.getItem('piplens.proof.' + id)", HYDRA) is None
                page.reload(wait_until="domcontentloaded")
                wait_for_vetting(page)
                page.wait_for_function("() => !!document.querySelector('[data-testid=\"proof-panel\"]') && !document.querySelector('[data-testid=\"proof-summary\"]')", timeout=30000)
                assert gate_map(page) == original_statuses
                ok("Remove proof: clears localStorage, restores original parameter_grid + verdict, absent after reload")

                # ------------------------------------------------------------- malformed / inconsistent
                bad = TMP / "qa-proof-ui-invalid.json"
                bad.write_text("{ this is not valid JSON", encoding="utf-8")
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(bad))
                page.locator('[data-testid="proof-error"]').wait_for(state="visible", timeout=15000)
                err = compact(page.locator('[data-testid="proof-error"]').inner_text())
                assert "not valid JSON" in err, err
                assert page.locator('[data-testid="proof-summary"]').count() == 0
                assert gate_map(page) == original_statuses
                obj = copy.deepcopy(manifest)
                obj["summary"]["valid"] = int(obj["summary"]["valid"]) + 1
                inconsistent = TMP / "qa-proof-ui-inconsistent.json"
                inconsistent.write_text(json.dumps(obj), encoding="utf-8")
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(inconsistent))
                page.wait_for_function("() => (document.querySelector('[data-testid=\"proof-error\"]')?.innerText || '').includes('inconsistent')", timeout=15000)
                err2 = compact(page.locator('[data-testid="proof-error"]').inner_text())
                assert "inconsistent" in err2.lower() and "summary" in err2.lower(), err2
                assert page.locator('[data-testid="proof-summary"]').count() == 0
                assert gate_map(page) == original_statuses
                ok("Malformed JSON and count-inconsistent manifests show readable inline alerts and attach nothing")

                # ------------------------------------------------------------- synthetic gate branches
                syn_pass = synthetic_manifest(manifest, "pass")
                syn_fail_profit = synthetic_manifest(manifest, "fail_profit")
                syn_fail_run = synthetic_manifest(manifest, "fail_run")
                n = len(syn_pass["configs"])
                paths = {}
                for label, obj in (("pass", syn_pass), ("fail-profit", syn_fail_profit), ("fail-run", syn_fail_run)):
                    path = TMP / f"qa-proof-ui-synthetic-{label}.json"
                    path.write_text(json.dumps(obj), encoding="utf-8")
                    paths[label] = path

                # all-valid profitable => pass, despite HYDRA other gates still failing (verdict stays REJECT)
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(paths["pass"]))
                wait_attach_state(page, {"valid": str(n), "failed": "0", "pending": "0", "profitable": f"{n} / {n}", "profitable-pct": "100.00%"}, "pass")
                assert_summary(page, syn_pass, HYDRA_REPORT)
                assert_gate(page, syn_pass, HYDRA_REPORT, before_other_html, original_statuses)
                assert expected_verdict({**original_statuses, "parameter_grid": "pass"})["verdict"] == "REJECT"
                ok(f"Synthetic pass branch (fixture, not real evidence): {n}/{n} valid profitable -> parameter_grid pass; other gates unchanged -> REJECT")

                # profitability below 100% => fail even though worker integrity gate_status is 'pass'
                assert syn_fail_profit["summary"]["gate_status"] == "pass" and syn_fail_profit["summary"]["profitable_pct"] < 100
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(paths["fail-profit"]))
                wait_attach_state(page, {"valid": str(n), "failed": "0", "pending": "0", "profitable": f"{n - 1} / {n}", "profitable-pct": f"{syn_fail_profit['summary']['profitable_pct']:.2f}%"}, "fail")
                assert_summary(page, syn_fail_profit, HYDRA_REPORT)
                assert_gate(page, syn_fail_profit, HYDRA_REPORT, before_other_html, original_statuses)
                card_text = compact(page.locator('article.vet-gate[data-gate-id="parameter_grid"]').text_content() or "")
                assert "below the required 100%" in card_text, card_text[:500]
                ok("Synthetic fail branch: profitable_pct below threshold -> parameter_grid fail (ignores worker gate_status=pass)")

                # one failed run => fail even with 100% of the remaining valid runs profitable
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(paths["fail-run"]))
                wait_attach_state(page, {"valid": str(n - 1), "failed": "1", "pending": "0", "profitable": f"{n - 1} / {n - 1}", "profitable-pct": "100.00%"}, "fail")
                assert_summary(page, syn_fail_run, HYDRA_REPORT)
                assert_gate(page, syn_fail_run, HYDRA_REPORT, before_other_html, original_statuses)
                card_text = compact(page.locator('article.vet-gate[data-gate-id="parameter_grid"]').text_content() or "")
                assert "1 failed" in card_text
                ok("Synthetic fail branch: any failed run -> parameter_grid fail, pending=0, profitable counts exclude the failed run")

                page.get_by_role("button", name="Remove proof", exact=True).click()
                page.wait_for_function("() => !document.querySelector('[data-testid=\"proof-summary\"]')", timeout=15000)
                wait_gate_statuses(page, original_statuses)
                assert page.evaluate("(id) => localStorage.getItem('piplens.proof.' + id)", HYDRA) is None
                ok("Synthetic fixtures removed; localStorage clear and original gate status restored")

                # --------------------------------------------- existing Run vetting keeps proof attached
                page.locator('[data-testid="proof-file-input"]').set_input_files(str(snapshot_path))
                wait_proof_attached(page, manifest)
                wait_gate_statuses(page, {**original_statuses, "parameter_grid": expected_grid})
                actions_before = page.locator(".vet-actions").inner_text()
                page.get_by_role("button", name="Run vetting", exact=True).click()
                page.wait_for_function(
                    "(old) => { const b = document.querySelector('form[aria-label=\"Vetting parameters form\"] button[type=submit]'); "
                    "const t = document.querySelector('.vet-actions')?.innerText || ''; "
                    "return !!b && !b.disabled && t.includes('Last run') && t !== old; }",
                    arg=actions_before, timeout=180000)
                wait_proof_attached(page, manifest)
                assert page.locator('[data-testid="proof-summary"]').is_visible()
                assert stat(page, "proof-stat-valid") == str(s["valid"])
                assert page.locator('[data-testid="proof-window-warning"]').count() == 1
                assert gate_map(page)["parameter_grid"] == expected_grid, (
                    "Run vetting dropped the proof-derived gate",
                    gate_map(page), expected_grid)
                ok("Browser Run vetting re-run keeps the proof attached and the proof-derived parameter_grid gate applied")

                ctx.close()
            finally:
                browser.close()

        assert not ERRORS, ERRORS[:20]
        ok("No page errors and no console errors across attach/reload/switch/remove/malformed/synthetic flows")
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
        result = {"passed": len(CHECKS), "checks": CHECKS, "requests": len(REQUESTS),
                  "real_manifest_state": {k: s.get(k) for k in ("planned_is", "valid", "failed", "pending", "profitable", "profitable_pct", "gate_status")},
                  "real_parameter_grid_expected": expected_grid,
                  "screenshot": str(SHOT.relative_to(APP)),
                  "synthetic_fixtures_for_gate_branches_only": ["pass", "fail-profit", "fail-run"]}
        log("QA_PROOF_RESULT " + json.dumps(result))
        return 0
    except Exception as exc:
        log("QA_PROOF_FAILURE " + repr(exc))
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
