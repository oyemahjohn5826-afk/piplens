"""Browser QA for PipLens v0.3.0 report-only vetting pipeline.

Run: python tests/qa_vetting.py
Requires: backend on 8000 (v0.3.0), Vite on 5173, built dist for production URL.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[1]
OUT = APP / "screenshots"
OUT.mkdir(exist_ok=True)
BASE = "http://127.0.0.1:5173"
PROD = "http://127.0.0.1:8000"
RUN = "tn-master-rebuild-v1-11-sample-mt5-report-5e4449"
URL_PATH = f"/?run={RUN}&tab=vetting"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EXPECTED = {
    "baseline": "PASS", "holdout": "PASS", "noise": "PASS", "random": "PASS",
    "delay": "FAIL", "monte_carlo": "PASS", "parameter_grid": "NEED DATA",
}
CHECKS: list[str] = []


def ok(label: str) -> None:
    CHECKS.append(label)
    print(f"PASS {label}", flush=True)


def attach_errors(page, errors: list[str], label: str) -> None:
    page.on("pageerror", lambda e: errors.append(f"{label} PAGEERROR {e}"))
    page.on(
        "console",
        lambda m: errors.append(f"{label} CONSOLE {m.text}")
        if m.type == "error" and "favicon" not in m.text.lower() else None,
    )


def wait_for_vetting(page) -> None:
    page.wait_for_selector("article.vet-gate", timeout=90000)
    page.wait_for_function("document.querySelectorAll('article.vet-gate').length === 7", timeout=30000)


def assert_common_labels(page) -> None:
    body = page.locator("body").inner_text()
    low = body.lower()
    for needle in [
        "Vetting pipeline", "Report-only robustness screen", "Pipeline verdict", "Not live approval",
        "Read this as research triage, not a live green light", "Retrospective holdout",
        "No bars or ticks stored", "Trade-level proxies", "Independent forward test still required",
        "Stress parameters", "Holdout %", "Min profit factor", "Noise paths", "Noise bps",
        "Random paths", "Beat percentile %", "Delay bars", "Delay bps/bar", "MC paths", "MC drop %",
        "Required grid size", "Run vetting", "Reset defaults", "Download JSON", "Method & limitation",
        "What this does not prove", "No bar/tick replay", "No true random-entry benchmark",
        "Late-fill is a proxy", "No live approval", "Next steps", "Evidence: report-only",
        "Baseline profitability", "Chronological holdout", "Price-shock histories",
        "Direction-randomised null", "Late-fill cost stress", "Monte Carlo: skip + resample",
        "Parameter neighbourhood", "Monte Carlo net distribution", "Tail evidence from seeded paths",
    ]:
        assert needle.lower() in low, f"missing copy: {needle}"
    assert "0.3.0" in body, "engine/app version not shown"
    assert "not placeholders" in low or "no placeholder distribution" in low


def assert_winner_report(page) -> None:
    wait_for_vetting(page)
    page.wait_for_timeout(900)  # let recharts finish its initial animation
    verdict = page.locator('[data-testid="vet-verdict"]')
    assert verdict.get_attribute("data-verdict") == "REJECT", verdict.get_attribute("data-verdict")
    assert "REJECT" in verdict.inner_text() and "5" in verdict.inner_text() and "Not live approval" in verdict.inner_text()
    gate_ids = page.locator("article.vet-gate").evaluate_all("els => els.map(e => e.getAttribute('data-gate-id'))")
    assert gate_ids == list(EXPECTED), gate_ids
    for gate_id, pill in EXPECTED.items():
        status = page.locator(f'[data-gate-id="{gate_id}"] .vet-status').inner_text().strip()
        assert status == pill, (gate_id, status, pill)
        assert page.locator(f'[data-gate-id="{gate_id}"]').get_attribute("data-gate-status") in {"pass", "fail", "insufficient"}
    counts = page.locator('[data-testid="vet-verdict"] .vet-count-box b').all_inner_texts()
    assert counts == ["5", "1", "1", "7"], counts

    headline = page.locator(".vet-metrics .metric-tile").all_inner_texts()
    assert len(headline) == 5, headline
    joined = "\n".join(headline)
    for needle in [
        "Worst noise net", "+$493,379", "Holdout PF", "10.42×", "Random percentile", "100.0%",
        "$160,278", "MC profit probability", "return-compounded from initial deposit", "Worst path +$22,428",
        "ruin 0.0%", "Parameter settings", "3 / 49", "100.0% profitable",
    ]:
        assert needle.lower() in joined.lower(), (needle, joined)
    for tile in headline:
        lines = [line.strip() for line in tile.splitlines() if line.strip()]
        assert lines and lines[-2 if len(lines) > 2 else -1] != "—", tile
        assert "—" not in lines[1:2], tile

    holdout_text = page.locator('[data-gate-id="holdout"]').inner_text()
    holdout_low = holdout_text.lower()
    assert "retrospective split" in holdout_low and "220 trades" in holdout_low
    assert "retrospective holdout" in holdout_low and "train slice" in holdout_low and "holdout slice" in holdout_low
    assert "2025-12-31" in holdout_text and "2026-11-27" in holdout_text
    delay_text = page.locator('[data-gate-id="delay"]').inner_text()
    assert "−$215,981" in delay_text or "-$215,981" in delay_text or "215,981" in delay_text, delay_text
    assert "3 bars" in delay_text and "Loss" in delay_text and "1 bar" in delay_text
    grid_text = page.locator('[data-gate-id="parameter_grid"]').inner_text()
    assert "uniform 0.074" in grid_text and "uniform 0.075" in grid_text
    grid_low = grid_text.lower()
    assert "base setting #1" in grid_low and "stored peer setting" in grid_low
    assert page.locator('[data-gate-id="parameter_grid"] .vet-mini-table tbody tr').count() == 2
    noise_text = page.locator('[data-gate-id="noise"]').inner_text()
    noise_low = noise_text.lower()
    assert "100 of 100" in noise_low and "100" in noise_low
    assert "sensitivity coverage" in noise_low and "100.00%" in noise_low
    random_text = page.locator('[data-gate-id="random"]').inner_text()
    assert "$870,323" in random_text or "870,322" in random_text
    assert "160,278" in random_text
    mc_text = page.locator('[data-gate-id="monte_carlo"]').inner_text()
    assert "1,000" in mc_text and "51.03%" in mc_text and "0.00%" in mc_text
    mc_low = mc_text.lower()
    assert "risk basis" in mc_low and "return-compounded from initial deposit" in mc_low
    assert "109.26%" not in page.locator("body").inner_text()

    charts = page.locator(".vet-chart")
    assert charts.count() == 2, charts.count()
    for i in range(2):
        chart = charts.nth(i)
        assert chart.locator(".recharts-wrapper").count() == 1, (i, chart.inner_text()[:300])
        assert chart.locator("svg.recharts-surface").count() == 1
        bar_marks = chart.locator(".recharts-rectangle, path.recharts-rectangle, .recharts-bar-rectangle").count()
        assert bar_marks > 0, (i, "no histogram bars rendered", chart.inner_text()[:300])
    assert "Actual net $870,323" in charts.nth(0).inner_text()
    assert "return-compounded from initial deposit" in charts.nth(0).inner_text()
    assert "percentile rank 100.0%" in charts.nth(1).inner_text()
    ok("Winner Vetting UI: REJECT, 7 gates/status pills, real headline metrics, return-compounded MC, histograms, holdout/delay/grid details")

    # Methods/limitations are real expandable content on the card.
    details = page.locator('[data-gate-id="delay"] details.vet-details')
    assert not details.get_attribute("open")
    details.locator("summary").click()
    assert details.evaluate("el => el.open")
    method_text = details.inner_text()
    assert "Adverse late-fill cost proxy only" in method_text and "not actual bar-by-bar fill simulation" in method_text
    details.locator("summary").click()
    ok("Expandable method & limitation text on gate cards")
    assert_common_labels(page)
    ok("All required labels, limitations, caveats and next steps are present")
    overflow = page.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth})")
    assert overflow["sw"] <= overflow["iw"] + 1, overflow
    ok("No horizontal page overflow at desktop")


def desktop_flow(browser, errors: list[str]) -> None:
    ctx = browser.new_context(viewport={"width": 1600, "height": 1100}, accept_downloads=True)
    page = ctx.new_page()
    page.set_default_timeout(90000)
    attach_errors(page, errors, "DEV")
    page.goto(f"{BASE}{URL_PATH}", wait_until="domcontentloaded")
    assert_winner_report(page)
    page.screenshot(path=str(OUT / "vetting.png"), full_page=True, animations="disabled", timeout=90000)
    ok("Desktop screenshot screenshots/vetting.png")

    holdout_input = page.get_by_label(re.compile(r"^Holdout %"))
    assert holdout_input.input_value() == "20"
    holdout_input.fill("25")
    with page.expect_response(
        lambda r: r.url.endswith("/vet") and r.request.method == "POST", timeout=90000
    ) as response_info:
        page.get_by_role("button", name="Run vetting", exact=True).click()
    response = response_info.value
    assert response.status == 200, response.text()
    payload = response.request.post_data_json
    assert payload["holdout_pct"] == 25, payload
    assert set(payload) == {
        "holdout_pct", "min_profit_factor", "noise_paths", "noise_bps", "random_paths",
        "random_beat_pct", "delay_bars", "delay_bps_per_bar", "monte_carlo_paths",
        "monte_carlo_drop_pct", "required_grid_size",
    }, payload
    page.wait_for_function(
        "() => { const el = document.querySelector('[data-gate-id=\"holdout\"]'); return !!el && el.innerText.includes('275 trades'); }",
        timeout=90000,
    )
    page.wait_for_function(
        "() => document.querySelector('.vet-metrics')?.innerText.includes('last 25%') === true", timeout=90000,
    )
    holdout_text = page.locator('[data-gate-id="holdout"]').inner_text()
    assert "Retrospective holdout" in holdout_text and "275 trades" in holdout_text
    assert page.locator(".vet-metrics").inner_text().find("last 25%") >= 0
    assert page.locator('[data-gate-id="holdout"] .vet-status').inner_text().strip() == "PASS"
    assert holdout_input.input_value() == "25"
    # Headline for the new split should have changed to the actual recomputed PF.
    new_pf = response.json()["gates"][1]["holdout"]["profit_factor"]
    expected_pf = "∞" if new_pf is None else f"{new_pf:.2f}×"
    assert expected_pf in page.locator(".vet-metrics").inner_text(), (expected_pf, page.locator(".vet-metrics").inner_text())
    ok("Changed Holdout % to 25, POST /vet with config, report and UI updated (275 holdout trades)")

    with page.expect_download(timeout=30000) as download_info:
        page.get_by_role("button", name="Download JSON", exact=True).click()
    download = download_info.value
    saved = OUT / "vetting_download.json"
    download.save_as(str(saved))
    raw = saved.read_text(encoding="utf-8")
    assert saved.stat().st_size > 10000, saved.stat().st_size
    assert download.suggested_filename.endswith(".json"), download.suggested_filename
    assert "NaN" not in raw and "Infinity" not in raw
    downloaded = json.loads(raw)
    assert downloaded["version"] == "0.3.0" and downloaded["total"] == 7
    assert len(downloaded["gates"]) == 7
    assert downloaded["config"]["holdout_pct"] == 25
    assert downloaded["gates"][1]["holdout"]["trades"] == 275
    assert downloaded["gates"][5]["risk_basis"] == "return_compounded"
    assert len(downloaded["gates"][2]["samples"]) == 100
    assert len(downloaded["gates"][3]["samples"]) == 1000
    assert len(downloaded["gates"][5]["samples"]) == 1000
    ok(f"Downloaded JSON is non-empty/valid ({saved.stat().st_size} bytes, holdout 25, 7 gates, real samples)")

    page.get_by_role("button", name="Reset defaults", exact=True).click()
    assert holdout_input.input_value() == "20"
    ok("Reset defaults restores the form inputs")
    ctx.close()


def mobile_flow(browser, errors: list[str]) -> None:
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
    page = ctx.new_page()
    page.set_default_timeout(90000)
    attach_errors(page, errors, "MOBILE")
    page.goto(f"{BASE}{URL_PATH}", wait_until="domcontentloaded")
    wait_for_vetting(page)
    page.wait_for_timeout(1200)
    body = page.locator("body").inner_text()
    assert "Vetting pipeline" in body and "REJECT" in body and "What this does not prove" in body
    overflow = page.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, bw: document.body.scrollWidth})")
    assert overflow["sw"] <= overflow["iw"] + 1, overflow
    # Long internal tables may scroll locally; they must not widen the page.
    page.screenshot(path=str(OUT / "vetting_mobile.png"), full_page=True, animations="disabled", timeout=90000)
    ok("Mobile 390px: Vetting renders with no horizontal page overflow; screenshots/vetting_mobile.png")
    ctx.close()


def production_flow(browser, errors: list[str]) -> None:
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = ctx.new_page()
    page.set_default_timeout(90000)
    attach_errors(page, errors, "PROD")
    page.goto(f"{PROD}{URL_PATH}", wait_until="domcontentloaded")
    wait_for_vetting(page)
    page.wait_for_timeout(800)
    assert page.locator("article.vet-gate").count() == 7
    assert page.locator('[data-testid="vet-verdict"]').get_attribute("data-verdict") == "REJECT"
    assert "Vetting pipeline" in page.locator("body").inner_text()
    page.screenshot(path=str(OUT / "vetting_production.png"), full_page=True, animations="disabled", timeout=90000)
    ok("Production http://127.0.0.1:8000 serves built v0.3.0 Vetting SPA")
    ctx.close()


def main() -> int:
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, headless=True, args=["--disable-gpu", "--force-device-scale-factor=1"])
        try:
            desktop_flow(browser, errors)
            mobile_flow(browser, errors)
            production_flow(browser, errors)
        finally:
            browser.close()
    assert not errors, errors[:20]
    ok("No page errors or console errors in dev desktop, dev mobile or production")
    print("QA_VETTING_RESULT", json.dumps({"passed": len(CHECKS), "checks": CHECKS}), flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("QA_VETTING_FAILURE", repr(exc), flush=True)
        print("ERRORS", json.dumps(errors if "errors" in globals() else []), flush=True)
        raise
