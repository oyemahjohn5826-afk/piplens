# Verification record — PipLens v0.1.1 (2026-12-21 12:28 local)

## Services running locally at hand-off

| Service | URL / process | Status |
|---|---|---|
| Vite dev frontend | http://127.0.0.1:5173 | serving, proxy `/api` → 8000 |
| FastAPI backend | http://127.0.0.1:8000 (`/docs` available) | `{"ok":true,"service":"PipLens","version":"0.1.1","runs":5}` |
| Production single-origin build | http://127.0.0.1:8000 | HTTP 200, latest bundle served |
| Watchdog drop-folder process | `python watch_reports.py` PID 19204 | monitoring `mt5_reports/` |

## Automated browser QA (Playwright + installed Chrome)

`python tests/qa_dashboard.py` → exit 0. `screenshots/qa_dashboard.log`:

```
PASS overview rendered with winning run metrics
PASS performance chart modes and time/trade axis toggle
PASS ledger search filters to Phantom trades
PASS ledger sortable by net profit (largest win first)
PASS ledger pagination advances
PASS Analysis tab: symbol, direction, hours, weekdays, holding time
PASS Stats tab: monthly matrix and scorecard
PASS Risk tab: drawdowns, ratios and interactive Monte Carlo reshuffle
PASS Widgets tab: Copy URL writes local standalone URL
PASS Widgets tab: PNG snapshot downloaded
PASS Widget standalone URL opens clean card-only page
PASS Excel tab: .xlsx and .csv downloads triggered from browser
PASS backtest run selector switches dataset instantly
PASS run selector returns to winning run
PASS no uncaught page errors or console errors
QA_RESULT {"passed": 15, "checks": [...], "runs": 5}
```

The QA verifies:
- a real Chrome render of the built app on both Vite (5173) and production (8000);
- all chart mode buttons and Time/Trade # toggle;
- ledger search, numeric sort and pagination;
- all six tab surfaces, including charts and matrix cells;
- Monte Carlo computed terminal percentile values (no placeholders), re-seed changes output;
- clipboard copied URL `?run=…&widget=equity`, opened standalone card-only page;
- html2canvas snapshot downloaded a 20KB+ PNG;
- clicking `.xlsx` and `.csv` links downloaded 100KB+ files;
- switching to a different local run updates metrics immediately and switching back;
- zero uncaught errors / console errors.

Screenshots: `screenshots/qa_overview.png`, `qa_analysis.png`, `qa_stats.png`,
`qa_risk.png`, `qa_risk_montecarlo.png`, `qa_widgets_full.png`,
`qa_widget_snapshot.png`, `qa_widget_standalone.png`, `qa_excel.png`,
`production_overview.png`.

## Ingestion verification

### Native HTML sample
`mt5_reports/sample_mt5_report.html` is the real winning v1.11 MT5 report
(5,191,854 bytes). Ingested metrics:
- Strategy `TN_Master_Rebuild_v1_11`, XAUUSD, M1, 2023-01-01 → 2026-12-01
- broker `DerivBVI-Server-02`, build 6380, deposit $10,000 USD, leverage 1:1000
- modelling `Every tick based on real ticks`, history quality `99% real ticks`
- 1,101 closed trades, net **$870,322.98**, final **$880,322.98**
- profit factor **4.29**, win rate **70.57%**, expectancy **$790.48**
- max balance DD **$22,183.61 / 45.62%**, max equity DD **$33,340 / 16.27%**

### CSV / XML round trips
`python tests/make_fixtures.py` generated CSV and XML from the stored deals and
parsed both back:

```
roundtrip_trades.csv orders 7629 deals 2202 trades 1101 net 870322.98 method hedging_profit_match
roundtrip_positionid.xml orders 7629 deals 2202 trades 1101 net 870322.98 method position_id
format round trips PASS
```

### Watcher
Dropped `tests/fixtures/roundtrip_trades.csv` into `mt5_reports/` as
`watch_roundtrip_csv.csv` while `watch_reports.py` was running. Log:

```
[watch] ingesting watch_roundtrip_csv.csv ...
[watch] OK watch-roundtrip-csv-watch-roundtrip-csv-7a3aba · net 870322.98 · trades 1101
```

API run count went 4 → 5 automatically without restart. The run is labelled
`CSV round-trip import — watcher test (1,101 trades)` in the selector.

### Automated hook
`thai-ninja-master/tools/run_tester.py` now calls
`fxblue-app/ingest_mt5.py <report>` after every tester report completion.

## Export verification (browser + direct)

Downloaded from UI:
- `screenshots/qa_download.xlsx` — four sheets
- `screenshots/qa_download_trades.csv` — 1,101 data rows + header

Direct API verification:

```
Summary Metrics      60 rows (header + 9 metadata + metric rows)
Monthly Returns      48 rows (header + 47 months)
Symbol Breakdown      2 rows (header + XAUUSD)
Full Cleaned Trade List 1102 rows (header + 1101 trades)
```

Trades CSV header: `seq,ticket,open_deal,close_deal,open_time,close_time,symbol,type,side,volume,open_price,close_price,stop_loss,take_profit,pips,points,duration_minutes,commission,swap,profit,net_profit,balance_after,model,exit_reason,comment`.

## Build verification

- `npx tsc --noEmit` → 0 errors
- `npm run build` → Vite 6.4.6 success, 2,196 modules, production JS ~1.04 MB (289 KB gzip), CSS 33.57 KB (7.85 KB gzip)
- Python MetaEditor not involved here; backend `python -m py_compile` clean via import/run.
- Browser console: no uncaught errors or console errors.

## Data inventory

- SQLite `data/backtests.sqlite`: 5 runs, 24.5 MB
- JSON mirrors: 5 files in `data/backtests/`
- exports: 27 files, ~2.1 MB
- run selector: winner v1.11 per-model, uniform 0.074, uniform 0.075,
  v1.12 hourly review, CSV watcher round-trip test.
- The bare URL default selects the named **winner** run; selection is stored in
  `localStorage` (`piplens.run`) and URL query `?run=<id>&tab=<tab>`.

## v0.2.0 — approved Analysis / Stats / Risk expansion

Verified on 2026-12-22 against the named winner run (`tn-master-rebuild-v1-11-sample-mt5-report-5e4449`, 1,101 trades).

- `npx tsc --noEmit` → exit 0.
- `npm run build` → Vite 6.4.6 success, 2,200 modules; production JS 1,135.90 kB (314.10 kB gzip), CSS 38.15 kB (8.69 kB gzip).
- FastAPI `/api/health` → `{"ok":true,"service":"PipLens","version":"0.2.0","mode":"local-first","runs":19}`.
- Built production bundle served by FastAPI at `http://127.0.0.1:8000` rendered the expanded Analysis dashboard with no browser errors. Built JS and CSS assets both returned HTTP 200.
- `tests/qa_expanded.py`: **26 checks passed** before the final Risk histogram toggle; this includes all Analysis sub-views, Stats sub-tabs, strategy tags, global side/symbol/date filters with zero-result state, Analysis and Stats CSV downloads, grid-to-chart handoff, and a sweep of **all 90 Stats chart presets** across 21 families. **80 charts drew data; 10 open/floating/leverage presets displayed the explicit closed-deal-data limitation** rather than fabricated values. No uncaught page or console errors were recorded.
- `tests/qa_risk_final.py` → `RISK_FINAL_PASS`: ruin projection table 10%–100%, balance/equity-proxy worst periods, daily/weekly return histogram, duration-vs-dollar and pips scatter data, legacy Monte Carlo, and the Weekly toggle entering its active state; no page errors.
- Screenshots: `screenshots/expanded_analysis_dashboard.png`, `expanded_analysis_calendar.png`, `expanded_analysis_insights.png`, `expanded_analysis_list.png`, `expanded_analysis_statement.png`, `expanded_stats_overview.png`, `expanded_stats_symbol.png`, `expanded_stats_openclosed.png`, `expanded_stats_strategy.png`, `expanded_risk.png`, `production_analysis_v020.png`.
- QA extras `tests/debug_filter.py`, `tests/debug_charts.py` were used to isolate filter-count and 90-chart coverage; they are not required to run the app.

### Known, intentionally labelled limitations

- Strategy Tester HTML gives closed deals only. Stats **Open positions**, floating P/L, hourly equity, open-position size and leverage history are unavailable; Open/Closed says so explicitly, and 10 Equity/floating chart presets state the requirement. The equity-risk panel is a close-marked proxy, not tick-level equity.
- The historical ruin table is PipLens' own deterministic bootstrap estimate (3,000 paths × 252-day horizon, fixed PRNG state 3306817), not a claim to reproduce FX Blue's proprietary formula.
- Analysis period returns within a filtered sub-scope are measured against that scope's opening balance; with a multi-year compounding backtest the percentage can be very large. Dollar values and trade counts remain exact from the report.
- Optional **A6 AI** and **S13 MAE/MFE** were excluded from the approved recommended scope and are not present in the UI.
- Legacy `tests/qa_dashboard.py` passed its first **8** checks unchanged after the expansion (Overview KPIs/chart modes/ledger search/sort/pagination, Analysis legacy insights, Stats legacy matrix). Its next step navigates to dev Risk with Playwright `wait_until="networkidle"`, which timed out at the raised 90 s limit because the now-larger interactive Risk page renders heavily in Vite dev. This was a navigation-wait timeout, not a page error: the dedicated `qa_risk_final.py` test and production Analysis smoke both passed with zero page errors. Widgets/Excel were not re-run in that legacy pass and their code was not changed.

## v0.3.0 — report-only Vetting pipeline (verified 2026-12-23; review fixes 2026-12-24)

All checks below were run after the implementation; none are inferred. Test-only files and the two docs were added without changing stored run data.

### Run and build evidence

- `python -m py_compile vetting.py server.py` → exit 0.
- `python tests/test_vetting.py -v` (with app root on `PYTHONPATH`) → **Ran 24 tests in 2.059s; OK** after the review fixes. Covers config ranges/rounding, baseline/PF/min trades, sorted holdout + losing holdout fail, noise/delay formulas, seed determinism, random p95/rank, Monte Carlo skip/resample/stats/ruin, **return-compounded vs fixed-dollar fallback**, **2-trade minimum-one holdout**, **sub-100% noise wording**, parameter dedupe/matching and 49-setting thresholds, zero/one-trade guards, strict JSON, verdict precedence, and read-only API GET/POST/404/422 using a temp SQLite DB. `vetting_review_green.log` is the captured log.
- `npm run types` → exit 0 (after adding the `net` baseline field to the Vetting report type).
- `npm run build` → exit 0 with `TEMP`/`TMP` set to the project `.tmp` (the default system temp hit an esbuild `Access is denied` on temp-file removal): final review build Vite 6.4.6, **2,201 modules**, JS **1,165.07 kB (321.82 kB gzip)**, CSS **46.34 kB (10.34 kB gzip)**; `dist/index.html` 0.90 kB. The earlier v0.3.0 build was 1,164.81 kB JS.
- After the session pause both services were down. For the review fixes: started detached `python server.py --port 8000` **PID 11608** (stdout `api.log`, stderr `api_error_review.log`) and `npm run dev` Vite **PID 12356** on 5173 (stdout `vite.log`); both were left running at handoff. No other services were stopped.
- Live `GET http://127.0.0.1:8000/api/health` → `{"ok":true,"service":"PipLens","version":"0.3.0","mode":"local-first","runs":19}`. Live `GET /api/runs/tn-master-rebuild-v1-11-sample-mt5-report-5e4449/vet` → HTTP 200, `verdict=REJECT`, `total=7`, `pass=5`, `fail=1`, `insufficient=1`, version `0.3.0`, measured ~4.72 s (stdlib Python with default 100/1000/1000 paths). Saved response: `vetting_live_review.json`.
- API tests in `tests/test_vetting.py::ApiTests` (FastAPI TestClient + temp DB) confirm default GET 200 with 7 gates/contract, POST override 200, no-body POST 200 defaults, invalid/out-of-range/unknown config 422, unknown GET/POST 404, health/info version `0.3.0`, and identical run-row snapshots before/after GET+POST.

### Browser QA (`tests/qa_vetting.py`) → exit 0, 11 checks

Captured output (trimmed):

```
PASS Winner Vetting UI: REJECT, 7 gates/status pills, real headline metrics, return-compounded MC, histograms, holdout/delay/grid details
PASS Expandable method & limitation text on gate cards
PASS All required labels, limitations, caveats and next steps are present
PASS No horizontal page overflow at desktop
PASS Desktop screenshot screenshots/vetting.png
PASS Changed Holdout % to 25, POST /vet with config, report and UI updated (275 holdout trades)
PASS Downloaded JSON is non-empty/valid (76187 bytes, holdout 25, 7 gates, real samples)
PASS Reset defaults restores the form inputs
PASS Mobile 390px: Vetting renders with no horizontal page overflow; screenshots/vetting_mobile.png
PASS Production http://127.0.0.1:8000 serves built v0.3.0 Vetting SPA
PASS No page errors or console errors in dev desktop, dev mobile or production
QA_VETTING_RESULT {"passed": 11, ...}
```

- Real dev URL `http://127.0.0.1:5173/?run=tn-master-rebuild-v1-11-sample-mt5-report-5e4449&tab=vetting` and production `http://127.0.0.1:8000/?run=...&tab=vetting` both rendered. The Vetting test confirmed 7 `article.vet-gate` cards in stable order, each status pill text (`PASS`/`FAIL`/`NEED DATA`), five non-placeholder headline metrics, two recharts histograms with rendered bars, exact live figures, and the expandable method/limitation.
- Holdout input changed via the real form to 25 and **Run vetting** sent POST with all 11 visible config fields; response 200; UI report updated to **275** holdout trades and the new PF; download JSON parsed cleanly (76,187 bytes, no NaN/Infinity, holdout 25, real sample counts 100/1000/1000, `risk_basis="return_compounded"`). Reset defaults restored 20 in the form. QA now asserts the return-compounded basis copy, new MC metrics, and absence of the old `109.26%` figure.
- Artifacts: `screenshots/vetting.png` (1600×3816 full page), `screenshots/vetting_mobile.png` (390px wide, full page), `screenshots/vetting_production.png`, `screenshots/vetting_download.json`. Captured screenshot files were inspected after QA.

### Regression sanity

- `python tests/qa_risk_final.py` → `RISK_FINAL_PASS` (historical ruin 10–100%, worst periods/equity proxy, daily/weekly return histogram, duration-vs-dollar/pips scatters, legacy Monte Carlo, Weekly toggle active), exit 0, `qa_risk_regression_vet.log`.
- Ad hoc Playwright Overview smoke at 5173 winner URL → `OVERVIEW_SMOKE_PASS tabs=7 overview_metrics=ok vetting_tab_switch=ok mc_return_basis_visible=ok`, exit 0. Confirmed tab order Overview/Analysis/Stats/Risk/Vetting/Widgets/Excel, Overview has 870,323/4.29 metrics, clicking the Vetting tab loads 7 gates with the return-compounded basis visible, and no page/console errors.
- The long 90-chart `qa_expanded.py` / legacy `qa_dashboard.py` were not re-run for v0.3.0 (as agreed); Risk and Overview were smoke-checked instead.

### Live winner default result (report ID above)

| # | Gate | Status | Headline evidence |
|---|---|---|---|
| 1 | Baseline profitability | PASS | 1,101 closed trades, reported net **$870,322.98**, PF **4.29** (minimum 30 trades / 1.20 PF) |
| 2 | Chronological holdout | PASS | retrospective last 220 trades: 2025-12-31 → 2026-11-27, net **$705,240.00**, PF **10.42**; train 881 trades net $165,082.98 |
| 3 | Price-shock histories | PASS | **100/100** profitable paths, worst net **$493,379.03**, median $507,795.20; sensitivity coverage 100% |
| 4 | Direction-randomised null | PASS | actual **$870,322.98** > null p95 **$160,277.79**, percentile rank **100.00%** |
| 5 | Late-fill cost stress | **FAIL** | worst net **−$215,980.88** at **3 bars**; 1 bar +$508,221.69 and 2 bars +$146,120.41 still positive, but every tested horizon must be > 0 |
| 6 | Monte Carlo: skip + resample | PASS | `risk_basis="return_compounded"`; **1000/1000** profitable paths; p5 **$223,077.19**, median **$932,785.10**, p95 **$3,909,021.75**, worst net **$22,428.20**, mean $1,304,493.13; ruin probability **0.00%**, worst max drawdown **51.03%** (per-trade returns compounded from $10,000) |
| 7 | Parameter neighbourhood | **NEED DATA** | **3/49** distinct stored settings, all 3 profitable: base + uniform 0.074 (net $753,073.44, PF 3.47, 1,297 trades) + uniform 0.075 (net $738,659.03, PF 3.45, 1,292 trades); no fabrication |

**Verdict: REJECT** (5 pass, 1 fail, 1 insufficient). This is a report-only screen: delay failure is the 3-bar adverse cost proxy, and the 49-neighbour gate is incomplete until 49 genuine same-strategy/full-period distinct-input reports are ingested. Not live approval.

### Known limitations / notes for review

- Holdout is retrospective (the report already includes it), not a locked untouched OOS period. Noise/delay are trade-level P&L-sensitivity proxies; random is a direction-sign null, not a random-entry simulation with matched holding times; Monte Carlo is closed-trade bootstrap+skip, not tick/intratrade equity. It resamples per-trade percentage returns (`net_profit / (balance_after - net_profit)`) and compounds from the initial deposit when the balance basis is valid for every trade; missing/invalid balance data explicitly falls back to additive fixed-dollar sampling with `risk_basis="fixed_dollar_fallback"` and disclosed method/limitation/disclaimer.
- Missing/invalid price or side sensitivity returns unit value 0, is disclosed as degraded coverage, and cannot pass the noise/delay gate (a strict fail on modelled paths still reports fail). Fewer than 2 trades guards the stochastic gates; zero trades returns all 7 gates as insufficient → HOLD.
- Parameter gate counts only exact same strategy/symbol/timeframe/from_date/to_date stored runs, dedupes canonical `metadata.inputs` JSON (sorted compact keys), skips the target and target-settings duplicates; base counts as setting #1. It cannot be completed by synthetic or partially matching reports.
- Default API vetting GET took ~4.8 s locally (stdlib-only default simulations over 1,101 trades); the UI shows a loading state. No DB writes occur.
- Build note: on this host esbuild needs `TEMP`/`TMP` pointed at the project `.tmp` directory for a clean production build; README already documents this workaround.

### Alfred review fixes (2026-12-24)

1. **Monte Carlo risk basis:** valid per-trade returns on the `balance_after` basis (`net_profit / (balance_after - net_profit)`) are now dropped/bootstrapped as before, then compounded from `initial_deposit`; terminal net, profit probability, percentiles, worst net, max drawdown and ruin come from compounded equity. The live winner now uses `risk_basis="return_compounded"` and reports **100.00% profit probability (1000/1000), p5 $223,077.19, median $932,785.10, p95 $3,909,021.75, worst net $22,428.20, worst max DD 51.03%, ruin 0.00%** (mean $1,304,493.13; status remains PASS). This replaces the misleading raw-dollar figures (p5 $707,457.51, p95 $1,050,085.27, worst DD 109.26%, ruin 4.50%). If `balance_after`, the pre-trade balance, or a positive initial deposit is missing/invalid for any trade, the gate sets `risk_basis="fixed_dollar_fallback"` and discloses additive dollar sampling in subtitle, limitation, method, metric and top-level disclaimer; unit tests cover missing/partial/non-positive/non-finite balances.
2. **Holdout minimum-one rule:** for n ≥ 2, `holdout_count = max(1, round(n × holdout_pct / 100))`, capped at n − 1 so train is non-empty. New test `n=2` with default 20% yields 1 train trade / 1 holdout trade and PASS; method states the rule.
3. **Noise summary wording:** the pass summary is now neutral (`X of Y price-shock paths stay profitable (Z%)`) and never says "All" for a sub-100% threshold with losing paths. New mixed-outcome test with `required_profitable_pct=1` asserts the neutral wording.

Re-run evidence after these fixes: `npm run types` exit 0; final build 2,201 modules, JS 1,165.07 kB (321.82 kB gzip), CSS 46.34 kB (10.34 kB gzip); `python tests/test_vetting.py -v` → **24 tests, OK (2.059s)**; `python tests/qa_vetting.py` → **11 checks, exit 0**; `python tests/qa_risk_final.py` → `RISK_FINAL_PASS`, exit 0; Overview smoke → `OVERVIEW_SMOKE_PASS ... mc_return_basis_visible=ok`, exit 0. Live verdict remains **REJECT (5 pass / 1 fail / 1 insufficient)** — no gate status changed from the Monte Carlo fix.

---

## GitHub Pages static edition — local verification (v0.3.0, 2026-12-24)

Hosted deployment was **not** run by Vision; this record covers the local static build and local-mode regression only. Nothing here claims the public Pages URL is live.

### Snapshot (`python build_pages_data.py` → `public/static/`, 75.3 s)

- Printed summary: `19 runs, 19 vetting files, 95 export files, 134 files total, 25,416,418 bytes`.
- `runs.json`: 7,012 bytes; `runs/*.json`: 19 files, 22,117,233 bytes; `vet/*.json`: 19 files, 960,707 bytes; `exports/*`: 19 dirs × 5 files (`workbook.xlsx`, `trades.csv`, `summary.csv`, `monthly.csv`, `symbols.csv`), 2,331,466 bytes. No other artifact kinds exist under `public/static` (test asserts exact file set).
- Each run payload is the stored payload minus top-level `source_file` (and no `source_path` anywhere); `source_name` retained. JSON is strict (`allow_nan=False`; the test parser rejects NaN/Infinity). Payload/vet/CSV/workbook scans found no Windows/POSIX absolute paths, UNC paths, file URIs, email-like strings, or email/login/account/password/secret/token/api-key/cookie/credential/authorization fields. Raw HTML, SQLite, logs, backups and screenshots are not in the snapshot.
- Winner (`tn-master-rebuild-v1-11-sample-mt5-report-5e4449`): verdict **REJECT**, 5 pass / 1 fail / 1 insufficient; Monte Carlo gate `risk_basis="return_compounded"`, 1,000 samples, profit probability 100.0%, ruin 0.00%, worst max drawdown 51.03%. Winner downloads: `workbook.xlsx` 163,453 B; `trades.csv` 204,055 B; `summary.csv` 1,346 B; `monthly.csv` 2,542 B; `symbols.csv` 184 B.
- `python tests/test_pages_static.py -v` → **Ran 10 tests in 82.184 s, OK**. Includes one full `--out <tempdir>` rebuild (stale files removed, winner vetting JSON equivalent ignoring `generated_at`), strict JSON scans, exact 134-file coverage, export headers/row counts/PK magic, and generator-safety unit tests.

### Static build / browser QA (dist-only server at `/piplens/`, no FastAPI/Vite)

- `TEMP=TMP=<project>/.tmp VITE_STATIC=1 VITE_BASE=./ npm run build:pages` → exit 0; Vite 6.4.6, 2,201 modules, 13.02 s. `dist/index.html` references `./assets/index-BckleHte.js` + `./assets/index-D57HdoPH.css` (relative); `dist/static` copies all 134 static files (19 run JSONs, 19 vet JSONs, 95 export files).
- `python tests/qa_static_pages.py` → **exit 0, 22 PASS checks**; log `qa_static_pages.log`. It recorded 27 requests (desktop 21 + mobile 6): all GET to `127.0.0.1:<ephemeral>/piplens/`, **0 `/api/`, 0 POST, 0 requests to :8000 or :5173**, no page/console errors.
- QA evidence: winner page REJECT 5/1/1 with all seven gate pills; return-compounded MC labels/values (Worst path +$22,428, ruin 0.0%, 1,000 paths, 51.03% worst DD); both Recharts histograms; caveats/peer table; Download JSON (76,189 B); static vetting notice with no form/inputs/Run vetting; `runs.json` fetched once (still once after 6.8 s, so no polling) and Refresh re-fetches it; all 7 tabs render; `workbook.xlsx` (163,453 B, PK zip valid) + `trades.csv` (204,055 B, full 25-column header) downloaded in-browser; all 5 export targets return HTTP 200; selector switches to the gold-liquidity winner (heading + its run/vet JSON load); default selection picks the named winner; standalone widget renders; mobile 390 px Vetting and Overview have scrollWidth 390 = innerWidth 390. Screenshots: `screenshots/vetting_static.png`, `pages_static.png`, `pages_static_widget.png`, `vetting_static_mobile.png`.

### Local-mode regression after restoring dist

- `python -m py_compile server.py vetting.py build_pages_data.py tests/test_pages_static.py tests/qa_static_pages.py` → exit 0; `npm run types` → exit 0.
- Normal build (VITE_STATIC/VITE_BASE unset, TEMP/TMP=.tmp): `npm run build` → exit 0; 2,201 modules, JS 1,164.91 kB / CSS 46.36 kB; `dist/index.html` uses `/assets/index-D498xSRx.js` and `/assets/index-D57HdoPH.css` (root base restored).
- Health: `GET http://127.0.0.1:8000/api/health` → `{"ok":true,"service":"PipLens","version":"0.3.0","mode":"local-first","runs":19}`; production `/` serves the new local bundle. Vite dev on 5173 was found down and was restarted detached; it returns HTTP 200 and serves the local app.
- `PYTHONPATH=<app> python tests/test_vetting.py -v` → **Ran 24 tests in 2.992 s, OK**; `python tests/qa_vetting.py` → **exit 0, 11 checks**, log `qa_vetting_local.log` (local form labels present; Holdout 25 POSTs `/vet` and updates to 275 holdout trades; Reset defaults; dev + production + mobile contexts; no console errors).
- `.github/workflows/pages.yml` parsed with PyYAML: triggers `push[main]` + `workflow_dispatch`; permissions `contents:read`, `pages:write`, `id-token:write`; concurrency group `pages`; `build` → `deploy` (`github-pages` environment); only official actions `actions/checkout@v4`, `actions/setup-node@v4` (node 22 + npm cache), `actions/configure-pages@v5`, `actions/upload-pages-artifact@v3` (`dist`), `actions/deploy-pages@v4`.
- `.gitignore` read-only check (`git check-ignore --no-index -v` using an existing repo's `--git-dir` and this app as `--work-tree`; no repository was initialized here): `public/static/runs.json`, `public/static/runs/<winner>.json`, `public/static/vet/<winner>.json`, `public/static/exports/<winner>/{workbook.xlsx,trades.csv}` are **not ignored** (exit 1, no output). `node_modules dist .tmp data/backtests.sqlite exports backups screenshots mt5_reports api.log .env .env.local foo.sqlite __pycache__/… *.pyc .DS_Store .vscode .idea` all match (exit 0). Root-anchored patterns such as `/exports/` were needed: an unanchored `exports/` wrongly matched `public/static/exports/...`; it was fixed and re-tested.
- Limits: GitHub repo creation, Pages enablement, commit/push and live public URL verification were not performed by Vision (root/Alfred owns those). The hosted edition has no import, drop-folder ingestion or custom vetting reruns; it is a frozen read-only snapshot of the local store with no bars/ticks.

---

## GitHub Pages deployment (2026-12-24)

- **Repository:** <https://github.com/oyemahjohn5826-afk/piplens> (public; GitHub Pages for this account rejected a private repo, so Pages required public visibility). **Live site:** <https://oyemahjohn5826-afk.github.io/piplens/>.
- **Initial commit:** `850022831cfb4cf0fa6d51d63b9bc473d242d0f2` — "Add static GitHub Pages edition with report-only strategy vetting" (188 files). Raw MT5 HTML, SQLite, logs, backups, screenshots and the local `exports/` directory were gitignored and not pushed. `public/static/` contains the scrubbed 19-run snapshot (22.1 MB of run JSON, 0.96 MB vetting JSON, 2.33 MB exports).
- **Deployment:** GitHub Actions workflow `Deploy PipLens to GitHub Pages` ran on push. Initial run `51480080984` completed with both `build` and `deploy` jobs successful (`build: completed success`, `deploy: completed success`). Pages is configured with `build_type: workflow`.
- **Live browser QA (direct against the public Pages URL, no local servers used):** `_tmp/qa_public_pages.py` → **10/10 checks passed**, 9 network requests, all GET to `oyemahjohn5826-afk.github.io/piplens/`, zero `/api/` requests, zero requests to `:8000` or `:5173`, zero page/console errors. Verified public Vetting REJECT 5/1/1 and all seven gates from static JSON, return-compounded Monte Carlo, static read-only notice with no policy form, public `workbook.xlsx` download (163,453 bytes, valid PK zip), Overview winner metrics, 19-run selector switch, Vetting after run switch, and 390px mobile view with no horizontal overflow.
- **Hosted limits:** read-only frozen snapshot; importing reports, drop-folder ingestion and custom Vetting threshold reruns remain local-edition features. Refresh the snapshot by re-running `python build_pages_data.py` and pushing `public/static/`; the workflow rebuilds and redeploys automatically.

---

## On-the-go browser edition — full upload, vetting and exports (v0.3.0, 2026-12-24, Vision)

This section supersedes the earlier "read-only" hosted-edition statements above. Deployment of this
build (commit/push, Pages run, live public URL QA) was **not** performed by Vision — root owns it.
Everything below ran locally on the built `dist` only.

### What changed (integration)

- New `src/engine/uploadStore.ts`: tiny IndexedDB wrapper (DB `piplens-browser-edition` v1, store
  `runs`, keyPath `id`). Saves the full JSON-safe `RunPayload`; `getUploadedRun`,
  `listUploadedRunSummaries` (Python `list_runs()` shape + `source: 'uploaded'`),
  `deleteUploadedRun`; clear error when IndexedDB is unavailable/quota-blocked.
- New `src/engine/importFlow.ts`: `importReportFile(file)` validates extension/100 MB limit, reads
  bytes, calls the verified `buildRunFromFile`, saves to IndexedDB, returns the run; errors are
  wrapped with the file name and a readable cause.
- New `src/engine/browserVetting.ts`: `evaluateInBrowser(runId, overrides?)` loads the run and
  only same strategy/symbol/timeframe/from_date/to_date peers (filtered from `/api/runs` summaries
  before fetching payloads) then calls `evaluateVetting`.
- `src/lib.ts` static `apiGet`: `/api/runs` = uploaded summaries (newest first) + snapshot list
  (deduped by id); `/api/runs/<id>` = snapshot JSON unless `web-*` (then IndexedDB, with upload
  fallback for other ids); `/api/runs/<id>/vet` = precomputed snapshot JSON when present, else
  browser evaluation. Local mode still uses plain `fetch`/the FastAPI endpoints unchanged.
- `App.tsx`: Import report + hidden file input now render in both modes. Static import uses
  `importReportFile`, refreshes the selector, selects the new run, switches to Overview and shows a
  success status; errors are a visible dismissible alert. Static copy is online/browser-edition
  (badge `Online edition · saved on this device`, footer `browser edition · uploads saved on this
  device · no server required`), selector shows `19 snapshot + N uploaded`, uploaded runs are
  labelled `Uploaded on this device`, loading/failure/empty-state copy no longer says read-only.
  No static polling, no `/api/info`.
- `ExcelTab.tsx`: static mode shows an honest on-device note plus the browser-upload card (shared
  import helper, then `onUploaded(id)`); the drop-folder/watcher panel is local-only. Static hero
  and card buttons (same visual classes) call `downloadExport(run, kind)` lazily for all five
  files on both snapshot and uploaded runs; local mode keeps its `/api/runs/<id>/export...` links.
- `Vetting.tsx`: static mode renders the full 11-field stress form and **Run vetting**; submit
  lazily loads `evaluateInBrowser(run.id, payload)` (after yielding so the busy state paints);
  uploaded runs compute their initial report on load (via `apiGet`), snapshot runs keep their
  precomputed default report until re-run; JSON download unchanged. Added the browser-PRNG note
  and "Uploaded on this device" chip; removed the read-only notice/no-form branch.
- `Widgets.tsx`: browser-edition wording; snapshot wording removed for static. Standalone widget
  URLs already load via `apiGet`, so uploaded `web-*` ids now work from IndexedDB.
- `public/static/**` untouched (19-run snapshot, precomputed vetting and exports still present
  for compatibility). No server/Python/API changes. No new dependencies. Version stays 0.3.0.

### Engine tests (unchanged engines, rerun)

- `node --test tests/engine/mt5.node.test.ts` → **16 pass, 0 fail**.
- `node --test tests/engine/vetting.node.test.ts` → **21 pass, 0 fail**.
- `python tests/engine/crosscheck_synthetic.py` → 4/4 MATCH cases, `SYNTHETIC_CROSSCHECK PASS`, exit 0.
- `python tests/engine/run_engine_tests.py` → **passed=85 failed=0** (harness 4,796 ms); HTML/CSV/XML
  = 1,101 trades, net 870,322.98, PF 4.29; exports byte-identical to the Python oracle after BOM;
  browser workbook 957,100 B with the four reference sheets/rows. Known single metadata diff in
  each format: `metadata.modeling_quality` comes from the HTML as "Not specified in HTML report"
  versus a stored "Every tick based on real ticks" reference value (also noted in the harness as a
  known snapshot difference). No gate/analytics numbers differ.
- `npm run types` (`tsc --noEmit`) → exit 0.

### Static build + full browser QA (`tests/qa_onthego_full.py`, log `qa_onthego_full.log`)

- `VITE_STATIC=1 VITE_BASE=./ npm run build:pages` (TEMP/TMP=`.tmp`) → exit 0, Vite 6.4.6,
  2,209 modules, 13.40 s. `dist/index.html` uses relative `./assets/index-cFwYSEOG.js`; CSS
  46.47 kB. Main JS 1,174.48 kB (324.65 kB gzip) plus lazy chunks `importFlow-*.js` 35.59 kB,
  `browserVetting-*.js` 28.86 kB, `exports-*.js` 290.37 kB (xlsx loads only on a download click).
- `python tests/qa_onthego_full.py` → **exit 0, 29 PASS checks**, dist-only static server at
  `http://127.0.0.1:<ephemeral>/piplens/`, Chrome headless 1600×1100 desktop + 390×844 mobile,
  fresh contexts. **38 requests total (desktop 32 + mobile 6): all GET on that host/prefix,
  0 `/api/`, 0 POST, 0 `:8000`/`:5173`, 0 external hosts, 0 `/static/exports/` fetches,
  0 page/console errors.** Browser vetting fetched exactly the two matching snapshot peer
  payloads (`...uniform074-full-4d7ec5`, `...uniform075-full-6bdbcf`). The old
  `tests/qa_static_pages.py` is now a thin compatibility entry that runs this suite (its old
  read-only expectations were stale and replaced).
- Snapshot winner: 7 gates, REJECT 5/1/1, expected statuses; precomputed headline still shows the
  Python values (+$493,379 worst noise, 10.42× holdout PF, Worst path +$22,428, 3/49 grid), both
  Recharts histograms render, caveats present. Static form has all 11 inputs + Run vetting; the
  read-only notice is gone; browser note text verified. Holdout % → 25 + Run vetting recomputed in
  **0.7–0.9 s**: holdout **275 trades** / train 826, last 25%, statuses still REJECT 5/1/1;
  downloaded JSON 75,934 B, strict JSON, holdout_pct 25, holdout trades 275.
- Header upload of `mt5_reports/sample_mt5_report.html` (5,190,984 B) → **2.3–2.7 s**, selected
  `web-tn-master-rebuild-v1-11-sample-mt5-report-5e4449b3`, Overview shows **1,101** trades,
  **$870,322.98** net, **PF 4.29**; success status "…1,101 closed trades saved in this browser";
  selector 20 options / `19 snapshot + 1 uploaded`; header label. IndexedDB (`piplens-browser-edition`
  → `runs`) holds the full payload: keys analytics, deals, id, ingested_at, metadata, name, orders,
  sha256, source_format, source_name, trades; 1,101 trades, net 870,322.98, PF 4.29, 47 months,
  1 symbol.
- Uploaded run Vetting computed in-browser in **0.7–0.9 s**: REJECT 5/1/1, all 7 gates; parameter
  grid **3 distinct settings / 49 required → NEED DATA**, 2 distinct peer rows (snapshot peers
  counted), 3/3 profitable (100.00%), uploaded chip + browser note + form present. Holdout % 25 →
  **275 trades**, verdict/statuses unchanged; JSON download 75,980 B with run id `web-…`, strategy
  `TN_Master_Rebuild_v1_11`, holdout_pct 25, holdout trades 275, grid 3/49, evidence `report-only`.
  (TS PRNG sample values differ from Python as designed: e.g. uploaded worst noise +$489,432 and
  MC worst path +$49,147 versus Python's +$493,379 / +$22,428; statuses and gate counts match.)
- Static Excel for uploaded run: browser note (parsed + saved only in this browser, nothing
  uploaded to a server), upload card, uploaded label, no drop-folder/watcher panel, no `/api/`
  anchors. All five downloads built in the page: **workbook 957,100 B** (PK zip, openpyxl sheets
  `Summary Metrics / Monthly Returns / Symbol Breakdown / Full Cleaned Trade List`, rows
  **60 / 48 / 2 / 1,102** with data), trades CSV **204,055 B** (25-column header, 1,101 rows),
  summary CSV 51 lines (Total net profit 870322.98), monthly CSV 48 lines, symbols CSV 2 lines;
  filenames `<run id>.xlsx` / `_trades.csv` / `_summary.csv` / `_monthly_returns.csv` /
  `_symbol_breakdown.csv`. Excel-tab re-upload of the same sample shows the Imported message,
  selects the same run and overwrites the same ID (still 1 stored run, 20 selector options).
- Snapshot run Excel (selector → winner): all five browser-built downloads also work — workbook
  957,102 B, same four sheets/rows, trades CSV 204,055 B / 1,101 rows, summary/monthly/symbols
  CSVs valid; no uploaded label. All upload buttons remain available.
- Reload in the same context: uploaded run id stays selected, loads again from IndexedDB, still
  `19 snapshot + 1 uploaded`; localStorage `piplens.run` is the uploaded id; success notice does
  not reappear. Unsupported `.txt` upload → visible dismissible alert "Unsupported file type
  \".txt\". Choose an MT5 Strategy Tester report…" with run list/selection unchanged. Uploaded-run
  standalone `?run=web-…&widget=equity` renders the browser widget from IndexedDB (no static
  `runs/web-*.json` or `vet/web-*.json` request).
- Mobile 390×844 fresh context: Overview, Vetting (form + Run vetting + verdict) and Excel
  (browser note + upload card) all render with `scrollWidth = body.scrollWidth = innerWidth = 390`
  (no horizontal overflow); Import report is visible; mobile made 6 static GETs, 0 `/api/`.
- Screenshots (gitignored): `screenshots/onthego/{vetting_uploaded,mobile_overview,mobile_vetting,
  mobile_excel,widget_uploaded}.png`.

### Local-mode regression

- Normal build after the static run: `npm run build` (TEMP/TMP=`.tmp`) → exit 0, 2,209 modules,
  12.61 s; `dist/index.html` root-base `/assets/index-D0PoZ_yV.js`; JS 1,166.85 kB (322.19 kB
  gzip), CSS 46.47 kB. No exports lazy chunk is emitted for the local build (local links use the
  API). Final `dist/` is the normal local build; root should rebuild before publishing.
- `python tests/qa_vetting.py` against local API `127.0.0.1:8000` (version 0.3.0, 20 runs) and a
  **temporary** Vite on 5173 started by Vision only for this run → **11 PASS checks**
  (`qa_vetting_local.log`, `QA_VETTING_RESULT {"passed": 11, …}`); POST `/vet` payload holdout_pct=25, UI 275 holdout trades, JSON
  76,187 B, Reset defaults, mobile 390 no overflow, production `:8000` serves the built Vetting
  SPA, no page/console errors. The temporary Vite was stopped afterwards; port 5173 is down again.
  The pre-existing API process on 8000 was not restarted or killed.
- Not rerun: `tests/test_pages_static.py` (snapshot data untouched) and the full Python
  `tests/test_vetting.py` (server/Python vetting untouched). `tests/qa_risk_final.py` was optional
  and not run in this pass.
- Final `git status` was not committed/pushed by Vision. Untracked/generated artifacts root should
  avoid committing: `qa_onthego_full.log`, `qa_vetting_local.log`, `vetting_ts_qa.json`,
  `vetting_ts_winner_report.json` (engine QA outputs from the earlier engine work), `.tmp/`,
  `screenshots/`, `backups/`, `tests/engine/artifacts/*` (engine QA outputs; keep only if
  intentionally tracked), `dist/` (ignored). Changed tracked docs/code: see the final handoff.

### Known limits

- Uploads live only in this browser profile's IndexedDB: not synced across devices/browsers; private
  windows/clearing site data loses them; quota errors surface as readable alerts. No server upload.
- Browser Vetting uses the TS PRNG (same gates/statuses, slightly different seeded sample values);
  the Python-precomputed snapshot JSON is used for the initial view of built-in runs only.
- Browser-built workbook has the same four sheets/rows/data but is unstyled by SheetJS; the local
  Python exporter still produces the styled workbook. CSV bytes match.
- Browser metadata for `modeling_quality` can differ from the stored snapshot value in the known
  single-field HTML discrepancy above; no trade/metric values differ.
- Hosted URL/deployment verification is pending root's push + Pages run; nothing here claims the
  public URL already serves this build.

## Real-execution proof UI (v0.3.0, 2026-12-26, Vision) — verified

### What changed

- `src/proofModel.ts` (new, pure TS, no React/network): worker-manifest validation, per-run
  localStorage load/save/remove, proof gate derivation and display-report application.
- `src/components/ProofEvidence.tsx` (new): **Real-execution proof** panel with attach/remove,
  validated evidence summary, holdout verdict/proves-does-not-prove prose and the scrollable
  49-row base + neighbour table (config id, changed inputs + delta, status, net, PF, trades,
  elapsed, short report SHA-256, failed error text). All manifest strings render as React text.
- `src/components/Vetting.tsx`: loads stored proof per run, renders the panel after the verdict
  banner, and uses `applyProofGate` for the rendered report (parameter_grid only; verdict counts
  and headline recomputed; the stale "ingest 49 stored neighbours" next step is replaced with the
  proof-aware step). Proof stays attached when **Run vetting** re-runs in the browser.
- `src/styles.css`: proof panel, stat tiles, table scroll/sticky header and warning styles.
- `tests/proof_model.test.mjs` (new, `node --test`): 17 tests — real manifest parse, pass/fail/
  incomplete gate branches, window mismatch, verdict recompute, holdout assessment, malformed/
  inconsistent rejection, storage round-trip + quota, untrusted HTML strings/prototype-safe lookup.
- `tests/qa_proof_ui.py` (new): dist-only static Playwright QA at `/piplens/` (log
  `qa_proof_ui.log`, screenshots `screenshots/proof_ui.png` and `screenshots/proof_ui_mobile.png`).
- `README.md`: browser-edition proof paragraph and corrected persistence wording.
- Backups of every changed existing file are under `backups/v0.3.0-pre-proof-ui/`
  (`README.md`, `VERIFICATION.md`, `src/styles.css`, `src/components/Vetting.tsx`).
  No server/engine/manifest/worker files were changed; no commit or push by Vision.

### Gate logic (parameter_grid only, attached proof)

- Counts come from the manifest `summary` after parsing recomputes them from the IS run records and
  rejects any mismatch (`valid + failed + pending == planned_is`, profitable count/pct, config ids,
  one IS run per config, run/config hash, unknown configs, duplicate configs).
- `pass` iff `valid == planned_is` and `valid >= required_grid_size` (validated report config,
  default 49) and `failed == 0` and `profitable_pct >= required_profitable_pct` (default 100%).
- `fail` if any run failed, or enough valid runs exist (`valid >= required_grid_size`) and
  `profitable_pct < required_profitable_pct`. `pending` runs otherwise stay `insufficient`
  (NEED DATA). The worker's integrity-only `gate_status` is displayed as such and never decides
  the trading gate; the synthetic branch with worker `gate_status: pass` but 48/49 profitable
  correctly produced gate `fail`.
- The derived gate replaces summary, subtitle, method, limitation, metrics (Available settings
  `valid / planned`, profitable `profitable / valid`, profitable %, required %, failed, pending),
  rows and the old stored-peer table. Its limitation says real MT5 reruns replaced stored-report
  counting, scope is only tested IS parameter variability (no tunability/plateau proof), no
  untouched OOS is established, and bar/tick/random-entry/late-fill/forward limits remain.
- A proof/report window mismatch is shown in the panel, inside the gate card and in the gate
  summary and limitation. It does not hide or silently drop the derived status. Other gates are
  passed through untouched; only verdict counts/word are recomputed from the seven gate statuses.
- `holdout` is treated as attested only when status is `executed_once`, `reused` or
  `attested_untouched` AND attestation is `attested_untouched`; the copy calls that a user
  assertion, not independently verified and not a 1:1 untouched-holdout guarantee.

### Checks actually run

- `npm run types` → exit 0 (tsc --noEmit, no output).
- `node --test tests/proof_model.test.mjs` → **17 tests, 17 pass, 0 fail** (Node v26.13.1;
  native TS type stripping).
- Static build (`TEMP/TMP=.tmp`, `VITE_STATIC=1`, `VITE_BASE=./`, `npm run build:pages`) → exit 0,
  2211 modules, built in 15.79 s; `dist/assets/index-B38zs-fx.css` 49.66 kB and
  `dist/assets/index-D6eRZSh0.js` 1,202.07 kB. `dist/index.html` used `./assets/...`.
- `python tests/qa_proof_ui.py` (dist-only server at `/piplens/`, Chrome headless) → exit 0,
  **15 PASS checks**, `QA_PROOF_RESULT {"passed": 15, ...}`, log `qa_proof_ui.log`.
  Real manifest snapshot at QA time: `proof/results/smoke-2025-05-01_2025-05-08/manifest.json`
  **208,477 bytes**, `valid=49/49`, `failed=0`, `pending=0`, `profitable=49/49` (100.0%),
  worker `gate_status=pass`, window `2025-05-01→2025-05-08`. Attached from a byte-identical `.tmp`
  snapshot to avoid racing the background proof worker. Observed: parameter_grid `pass` with
  summary/metrics/rows, headline `49 / 49` + "real MT5 proof attached", 49 table rows matching
  manifest per-run data, HYDRA window warning
  `Proof window 2025-05-01→2025-05-08 differs from this run’s report period 2023-11-01→2026-12-01;
  evidence is not for the full report period.`, other six gate cards DOM-identical, verdict
  REJECT `5 / 1 / 1 / 7` (delay fail + noise need data remain), no filesystem paths rendered.
  Also verified: 390px no horizontal overflow; reload persists; switching to winner run shows no
  proof/derived gate; switching back restores proof; Remove clears localStorage and restores
  original parameter_grid + verdict; malformed JSON and count-inconsistent manifest show readable
  inline `role="alert"` errors and attach nothing; browser **Run vetting** keeps proof attached
  and the derived gate applied; the stale "ingest 49 stored-neighbour" next step is replaced by a
  proof-aware step while attached; 25 requests all GET to `127.0.0.1:<port>/piplens/`, zero `/api/`,
  zero console/page errors.
- Synthetic fixtures (clearly labelled in QA as not real evidence, written under `.tmp/`) covered
  the gate branches not present in the 49/49 real manifest: all-valid/all-profitable → pass;
  48/49 profitable with worker gate_status=pass → fail; one failed run with remaining 48/48
  profitable → fail. Unit tests cover incomplete/pending/short-count/zero-valid/holdout/window
  mismatch and rejections (malformed JSON, schema, duplicate/unknown config ids, hash mismatch,
  summary inconsistency, oversized, bad status, missing provenance).
- `python tests/qa_onthego_full.py` (unchanged, same static dist) → exit 0, **29 PASS checks**
  (`qa_onthego_full.log`, `QA_ONTHEGO_RESULT {"passed": 29, ...}`): full existing browser flow
  (snapshot vetting, export downloads, upload → IndexedDB, reload, mobile, 38 static requests,
  zero `/api/`) still passes.
- Final normal local build: `npm run build` → exit 0, **2211 modules**, built in 15.93 s,
  root-base `dist/index.html` → `/assets/index-m6K8AQgw.js` (1,194.43 kB) and
  `index-B38zs-fx.css` (49.66 kB). `public/static/` untouched. Dist is now the normal local
  build — root must rebuild the static edition before publishing/deploying.

### Known limits / notes

- localStorage is per origin, browser profile and run id (`piplens.proof.<runId>`): not synced,
  cleared with site data; a complete real manifest is ~208 KB here, so the parser allows up to
  2 MB per file and quota/unavailable-storage errors show a readable alert (nothing attaches if
  the save fails). Manifests attach manually to whatever run is selected — no provenance binding
  beyond the run id; the window mismatch warning is the only mismatch guard. Re-attach a newer
  manifest after the worker resumes; the stored copy is a snapshot.
- Hashes and execution claims are what the worker manifest records, not independently reverified
  by PipLens (no report files are available in the browser). Worker `gate_status` is
  execution-integrity only. Historical holdout remains `not_certified` in the current manifest.
- Existing report-only gates/caveats are unchanged; the proof override is rendered output only —
  no engine/server changes, and the **Download JSON** button still exports the engine report.
- Not run: the full Python engine test suite and local API mode browser QA (server/Python engine
  untouched; this is a pure browser feature and static QA is the primary coverage). The global
  `tests/qa_onthego_full.py` regression is green.

## Bar-history random-entry benchmark UI (v0.3.0, 2026-12-26, Vision) — verified

### What changed

- `src/proofModel.ts`: added the bar-benchmark model and pure functions only (existing proof-manifest
  logic untouched): `BAR_BENCHMARK_SCHEMA`, `MAX_BAR_PROOF_CHARS`, `parseBarBenchmark`,
  `deriveBarGate`, `applyBarGate`, and per-run storage `barProofStorageKey` /
  `loadStoredBarProof` / `storeBarProofText` / `removeStoredBarProof` under
  `piplens.barproof.<runId>`.
- `src/components/BarProofEvidence.tsx` (new): **Bar-history random-entry null** panel with
  **Attach bar benchmark (.json)**, inline `role="alert"` validation errors, **Remove bar evidence**,
  window-mismatch warning, evidence card (dataset window + run symbol/period, actual normalized total,
  random p50/p95/p99, percentile rank, PASS/FAIL, trades used, M1 bars in window, valid/requested paths,
  seed, spread assumption, runtime, source basenames + short SHA-256, cost assumptions), what the
  benchmark is, and all evidence limitations rendered as plain React text. The explanation reads
  exactly: "Produced by the Python bar benchmark from real M1 bars. Attaches only to this run on this
  device." Local source paths are normalized to basenames; full local paths are never rendered.
- `src/components/Vetting.tsx`: loads bar evidence per run independently of the proof manifest,
  renders the bar panel after the proof panel, and when attached derives
  `withProof = proof ? applyProofGate(report, proof) : report` then
  `displayReport = barEvidence ? applyBarGate(withProof, barEvidence) : withProof`.
  The **random** gate only gets the bar title/summary/subtitle/method/limitation/metrics and a
  "Bar benchmark applied" chip; its gate card gets the bar-level-only note and any window warning.
  The random percentile headline and the second histogram use the bar evidence (path totals,
  normalized-return axis, p95 marker, "Bar benchmark evidence" chip). The "What this does not prove"
  list swaps only the "No true random-entry benchmark" bullet for the evidence-backed pass/fail bullet
  while attached; the original bullet returns on Remove. Other gates and the proof-manifest
  `parameter_grid` override are untouched. With no bar evidence, the rendered random gate, caveat,
  headline and chart are byte-for-byte identical to before (QA compares outerHTML/innerText).
- `tests/bar_proof_model.test.mjs` (new, `node --test`): **12 tests** covering the real evidence parse,
  pass/fail gate views, window mismatch, only-random override + verdict recompute, combined
  manifest + bar evidence, tampered pass/verdict/percentile/distribution rejection, wrong schema,
  malformed/oversized/typed fields, path_totals/paths_valid/requested/count consistency, missing
  structures, plain-data HTML strings, per-run storage/corrupt/quota errors.
- `tests/qa_bar_proof_ui.py` (new): dist-only static Playwright QA at `/piplens/` (log
  `qa_bar_proof_ui.log`; screenshots `screenshots/bar_proof_ui.png`,
  `screenshots/bar_proof_ui_mobile.png`, `screenshots/bar_proof_ui_gate.png`).
- `README.md`: browser-edition persistence wording and a new bar-history benchmark paragraph; the
  default-proxy/limits wording now says the random gate is report-only unless validated bar evidence is
  attached (and remains bar-level, not an EA/tick replay).
- `VERIFICATION.md`: this section. Backups of every changed existing file are under
  `backups/v0.3.0-pre-bar-ui/` (`README.md`, `VERIFICATION.md`, `src/styles.css`,
  `src/components/Vetting.tsx`, `src/proofModel.ts`). No new dependencies. Proof modules, worker,
  server and snapshots were not modified; no git commit/push by Vision.

### Validation and gate logic (random only, when bar evidence is attached)

- `parseBarBenchmark` requires the exact schema `piplens.proof.bar_benchmark/1` (missing/wrong/other
  schemas rejected), finite numbers and whole non-negative counts, required `window`, `sources`,
  `bars`, `trades`, `parameters`, `costs`, `actual`, `random`, `comparison`, `methodology`,
  `limitations`, `generated_at` and `elapsed_seconds` structures. Max input 500,000 characters
  (real evidence 35,223 bytes).
- Consistency checked: `sources` run-report/bar SHA-256 are 64 hex; `used + excluded = in_window`;
  `long + short = used`; `total_in_report` sums before/after/unknown/in-window; excluded reasons sum to
  excluded; `entry_bar_matched = used`; `actual.n = trades.used`; `actual.avg_return =
  total_return / n`; `paths_requested = paths_valid + paths_invalid = parameters.paths`;
  `path_totals.length = paths_valid`; every path total is finite.
- The comparison is **recomputed from `random.path_totals`** (sorted linear-interpolation
  p05/p50/p95/p99, mean, population std, min/max; percentile rank `100*(below + 0.5*equal)/paths_valid`).
  Stated distribution fields, p95, percentile rank, pass and verdict must agree with that
  recomputation. Pass is `actual.total_return > p95`; verdict must be `"pass"` iff pass is true.
  A hand-edited pass flag/verdict/percentile/p95/path total is rejected before storage or display.
  `deriveBarGate` status is pass iff the validated comparison passed; otherwise fail.
- `applyBarGate` sets only gate `id === 'random'`: status, title ("Bar-history random-entry null"),
  subtitle/summary/method/limitation/metrics, `samples = path_totals`, `paths`, `actual`, `p95`,
  `percentile_rank`, `above_threshold`, `beat_pct: 95`, `bar_proof_mode` and mismatch fields. It does not
  mutate the input report. It recomputes passed/failed/insufficient and the verdict
  (REJECT if any fail, HOLD if any insufficient, else ADVANCE) from the final seven gates.
- Combined attach order in Vetting: `applyProofGate` first (parameter_grid only), then `applyBarGate`
  (random only). QA with the real 49/49 manifest + real bar evidence: grid `pass` with 49 proof rows and
  "MT5 proof applied", random `pass` with "Bar benchmark applied", final counts `5 / 1 / 1 / 7`, verdict
  `REJECT` (delay fail + noise insufficient remain); proof window mismatch warning appears in the proof
  panel and inside the grid card; bar window matches HYDRA so no bar warning. Removing bar evidence
  while the manifest stays attached restores the original random card/caveat while the grid proof
  override remains; removing the manifest restores the original grid card.
- Window mismatch (bar window vs run report period) is labelled in the bar panel warning, the random
  gate card warning, the gate summary and limitation, without hiding the derived status. On HYDRA
  (2023-11-01→2026-12-01) the real evidence window matches; attaching the same evidence to the
  TN_Master run (2023-01-01→2026-12-01) showed
  `Bar-benchmark window 2023-11-01→2026-12-01 differs from this run’s report period
  2023-01-01→2026-12-01; the bar evidence does not cover the full report period.` in both places.
- Caveat swap: while attached, the "No true random-entry benchmark. The null flips realised direction
  signs; it does not recreate random entries with the same holding times." bullet becomes
  "Bar-level random-entry null passed/failed on supplied M1 bars." plus actual vs p95/percentile/counts
  and "This is a bar-based null, not EA/tick replay." The bullets "Retrospective holdout...", "No
  bar/tick replay...", "Late-fill is a proxy..." and "No live approval..." remain. Remove restores the
  original caveat, headline, chart and random gate exactly (QA compares DOM/text snapshots).
- The bar panel shows every evidence limitation (8 from the real file), including the bar-level-only
  scope, M1 bar-open/exit approximation vs mid-bar actual entries, flat assumed spread + mean
  commission/swap rate, possible bar-feed/report mismatch, independent direction/duration permutations,
  equal-weight non-compounded sums, Monte Carlo sampling error, and one-run/one-seed/one-window scope.
  It explicitly says the benchmark uses bar-based random entries with the same trade count, long/short
  mix and holding-time multiset — **not an EA/tick replay**.

### Checks actually run

- `npm run types` → exit 0 (`tsc --noEmit`, no output).
- `node --test tests/proof_model.test.mjs tests/bar_proof_model.test.mjs` → **29 tests, 29 pass, 0 fail**
  (Node v26.13.1; 17 existing proof-manifest tests + 12 new bar-evidence tests).
- `python -m unittest discover -s tests/proof -p "test_*.py"` → **Ran 48 tests in 2.123s — OK**
  (existing proof module tests, unchanged; progress lines go to stderr).
- Static build (TEMP/TMP=`.tmp`, `VITE_STATIC=1`, `VITE_BASE=./`, `npm run build:pages`) → exit 0,
  2212 modules, built in 16.63 s; `dist/index.html` used relative `./assets/index-DSo-_AE8.js`
  (1,227.66 kB, gzip 338.47 kB) and `index-B38zs-fx.css` (49.66 kB, gzip 10.97 kB).
- `python tests/qa_bar_proof_ui.py` (dist-only server at `/piplens/`, Chrome headless) → exit 0,
  **13 PASS checks**, `QA_BAR_PROOF_RESULT {"passed": 13, ...}`, log `qa_bar_proof_ui.log`.
  Real bar evidence at QA time: 35,223 bytes, schema `piplens.proof.bar_benchmark/1`,
  actual normalized total `0.9824063347462827`, p50 `-0.7395138836432584`, p95
  `-0.5926909087837741`, p99 `-0.5397531780463908`, percentile rank `100.0`, pass `true`,
  verdict `pass`, 1000/1000 valid paths, 4541 trades used, 1,087,135 M1 bars in window,
  seed 20261226, spread USD 0.50/oz round trip, runtime 14.595 s; run source
  `hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter.json · 22cd148a6528`,
  bar feed `xauusd_m1.npy · f3a32a20738f`; no local paths rendered.
  HYDRA before: `baseline pass, holdout pass, noise insufficient, random pass, delay fail,
  monte_carlo pass, parameter_grid insufficient` → `REJECT`, counts `4 / 1 / 2 / 7`.
  After attaching bar evidence only: random stays `PASS` (status derived from evidence) with bar
  title/summary/8 metrics/limitation; other six gate cards DOM-identical; headline and bar histogram
  updated; caveat swapped; counts still `4 / 1 / 2 / 7`. `piplens.barproof.<runId>` set while
  `piplens.proof.<runId>` is still absent. Reload persists; switching to the winner shows no bar
  evidence and original gates/caveat/chart; switching back reloads it. Remove clears the key and
  restores original random outerHTML, caveat, headline, chart and verdict; absent after reload.
  Mismatch on the TN_Master run displayed the warning in panel + gate and preserved derived status;
  Remove there restored that run's original DOM/text while keeping HYDRA's stored evidence.
  Malformed JSON, wrong schema (`piplens.proof.manifest/1`), tampered pass flag
  (`pass flag is inconsistent with actual > p95 (actual 0.982406, p95 -0.592691)`) and
  path_totals length mismatch (`999 totals but random.paths_valid is 1000`) each showed a readable
  inline `role="alert"` and attached/changed nothing. Both-attached and independent-remove checks
  are described above. Mobile 390×844 with the full bar panel: `scrollWidth == innerWidth ==
  body.scrollWidth == 390` (no horizontal overflow). Network: 22 requests, all GET to
  `127.0.0.1:<port>/piplens/`, zero `/api/`, no external hosts; zero page/console errors.
- `python tests/qa_proof_ui.py` (existing proof-manifest regression on the same static dist) →
  exit 0, **15 PASS checks**, `QA_PROOF_RESULT {"passed": 15, ...}`, log `qa_proof_ui.log`:
  real 49/49 manifest still yields parameter_grid pass, 49 rows, window warning, REJECT
  `5 / 1 / 1 / 7`, other gates unchanged, reload/run-switch/remove/synthetic fail branches and
  browser re-run all pass; 25 requests all static GET under `/piplens/`, zero `/api/`, zero console errors.
- Final normal local build (after QA): `npm run build` → exit 0, 2212 modules, built in 14.85 s;
  root-base `dist/index.html` → `/assets/index-Cyr_aLkG.js` (1,220.05 kB, gzip 336.18 kB) and
  `index-B38zs-fx.css` (49.66 kB, gzip 10.97 kB). `public/static/` untouched. Dist is now the normal
  local build — root must rebuild the static edition (`VITE_STATIC=1 VITE_BASE=./ npm run build:pages`)
  before publishing/deploying. Nothing here claims a push, deploy or changed public URL.

### Known limits / notes

- Validation proves the attached file is internally consistent (including the pass rule from its own
  path totals), not that the Python benchmark actually ran on those M1 bars: hashes are displayed/
  checked for shape but not recomputed in the browser, and there is no cryptographic binding to the
  selected run beyond the manual attach and the window-mismatch warning. Attaching a same-window bar
  file to the wrong run would not be detected. Re-attach a newer evidence file after re-running the
  benchmark; storage holds a snapshot of the validated raw input (localStorage is per origin/profile/
  run, not synced; the UI renders only basenames/short hashes).
- Raw validated JSON is stored locally (including its original source path strings) so it can be
  re-validated on reload; no absolute paths are rendered. Storage size cap is 500,000 characters
  (real file 35,223 bytes); quota/unavailable-storage errors show readable alerts and attach nothing.
- A pass upgrades **only** the random gate and only while attached. It is still a bar-level entry-timing
  null with fixed/assumed spread and mean commission/swap rate, M1 bar-open/exit approximations,
  independent direction/duration permutations, equal-weight sums and no multiple-testing adjustment.
  It is not an EA replay, tick simulation, altered-history test, late-fill simulation, independent
  holdout or forward validation; other gates remain report-only except parameter_grid when a proof
  manifest is attached. The "Read this as research triage..." integrity note and default report-only
  chips/wording are intentionally unchanged.
- Not run: local API mode browser QA or a full Python vetting-engine test suite (server/engine
  untouched; the existing Python proof suite's 48 tests were rerun and pass). Static Chromium QA is
  the primary coverage.

## Full proof UI — altered-history + late-fill replay evidence (v0.3.0, 2026-12-26, Vision) — verified

Adds two more real-evidence attachment panels to Vetting so the `noise` and `delay` gates can be
driven by attached evidence, with honest caveats and combined operation alongside the existing
proof manifest (`parameter_grid`) and bar benchmark (`random`).

- `src/proofModel.ts` (appended; existing proof/bar functions untouched):
  - **Altered history:** `ALTERED_HISTORY_SCHEMA = 'piplens.proof.altered_history/1'`,
    `MAX_ALTERED_PROOF_CHARS = 2_000_000`, `parseAlteredHistory`, `deriveAlteredGate`,
    `applyAlteredGate`, `alteredProofStorageKey` / `loadStoredAlteredProof` /
    `storeAlteredProofText` / `removeStoredAlteredProof` under `piplens.alteredproof.<runId>`.
  - **Late fill:** `LATE_FILL_SCHEMA = 'piplens.proof.late_fill/1'`,
    `MAX_LATE_FILL_PROOF_CHARS = 500_000`, `parseLateFillEvidence`, `deriveLateFillGate`,
    `applyLateFillGate`, `lateFillProofStorageKey` / `loadStoredLateFillProof` /
    `storeLateFillProofText` / `removeStoredLateFillProof` under
    `piplens.latefillproof.<runId>`.
  - **Keyed caveats:** `deriveVettingCaveats({ barGate, alteredGate, lateFillGate })` returns the
    5-item list with ids/testIds in a fixed order; attached evidence swaps only its own bullet.
    The original wording for the five caveats is reproduced exactly when nothing is attached.
- `src/components/AlteredHistoryEvidence.tsx` (new): **Altered-history replay** panel with
  **Attach altered-history evidence (.json)**, **Remove altered evidence**, inline `role="alert"`
  errors, window/seed/paths/engine facts, six stat tiles (profitable histories, profitable %,
  required %, worst/median/best net), base metrics when present, method summary, all evidence
  scope limitations, and a linear "what this evidence is" paragraph that says synthetic replay,
  not OOS, only M1 altered and higher-TF pivots original. Local bar-dir/absolute paths are never
  part of the normalised model or the rendered panel.
- `src/components/LateFillEvidence.tsx` (new): **Late-fill replay** panel with **Attach late-fill
  evidence (.json)**, **Remove late-fill evidence**, inline alerts, PASS/FAIL, window, delays,
  engine, matched base reference, base (0 delay) metrics line, the delays table (delay, trades,
  net, PF, win rate, max DD, gap fills, trigger-price fills), the order-accounting counters table
  (pending placed, filled, missed before eligible, canceled after eligible, unfilled at end,
  rejected at placement, triggered while ineligible), limitation block, method and all evidence
  limitations.
- `src/components/Vetting.tsx`: per-run state + loading of both new stored evidences; both panels
  rendered once each after the proof and bar panels (keys per run); chain `report →
  applyProofGate(parameter_grid) → applyBarGate(random) → applyAlteredGate(noise) →
  applyLateFillGate(delay)`; chips `Altered-history evidence applied` / `Late-fill replay applied`
  on the two gates; `GateExtra` renders a compact real-row delay table for `late_fill_mode` and a
  scope note for `altered_proof_mode`; `noise`/`delay` headline uses the altered evidence worst net
  when attached ("Worst altered-history net"); caveats are now rendered from `deriveVettingCaveats`
  instead of inline string replacements. No CSS added (reuses `proof-facts`, `proof-stats`,
  `vet-mini-table-wrap` with horizontal scroll); `noise`/`delay` legacy gate cards are unchanged
  when their evidence is not attached.
- `tests/altered_late_proof_model.test.mjs` (new, `node --test`): **12 tests** — real altered and
  late evidence parse (real numbers, no local path leaks, base metrics/reference/counters);
  tamper rejection (wrong schema, malformed JSON, non-object, non-finite `1e999`, wrong
  `profitable_count`/`profitable_pct`/worst/median/best, lied pass flags both directions, bad
  required %, truncated/out-of-order path list, string net); late tamper rejection (missing delay
  2, truncated result list, wrong pass/criteria flags, bad `delays_all_net_positive` /
  `per_delay_net_positive`, non-finite net, filled/pending/gap counter mismatches, base-row /
  oracle-expected / diffs tampering, `per_delay` divergence); size caps; pass/fail branch
  derivations; gate overrides touching only their gate; the full chain on the four real HYDRA
  files (statuses 6 pass / 1 fail, REJECT); per-run storage round-trip/isolation/corrupt/quota
  errors; and keyed caveat composition (all evidence on, without altered, without late, none).
- `tests/qa_full_proof_ui.py` (new): dist-only static Playwright QA at `/piplens/` covering
  attach altered only → attach late → attach proof → attach bar, all combined assertions, mobile
  390, reload, run switch away/back, removing each of the four evidence items individually (and
  re-attaching), malformed/tampered inline errors, network and console/page errors.
  Log `qa_full_proof_ui.log`; screenshots `screenshots/full_proof_ui_altered.png`,
  `full_proof_ui_latefill.png`, `full_proof_ui_noise_gate.png`, `full_proof_ui_delay_gate.png`,
  `full_proof_ui_top.png`, `full_proof_ui_mobile.png`.
- `README.md`: browser-edition persistence keys updated; added altered-history, late-fill and
  all-four-compose descriptions (real values, validation, gate overrides, caveats, limitations,
  chain order).
- Backups of every changed existing file: `README.md`, `VERIFICATION.md`, `src/proofModel.ts`,
  `src/components/Vetting.tsx` under `backups/v0.3.0-pre-proof-ui2/`. No new dependencies; no
  changes to `proof/` modules, server/API, `public/static/`, or git. Root owns push/deploy.

### Validation and gate logic (attached evidence)

- **Altered history** (`piplens.proof.altered_history/1`): exact schema; every number in the JSON
  must be finite (`1e999` becomes Infinity after `JSON.parse` and is rejected); window dates valid;
  seed integer; `paths >= 1` (max 5,000 rows) equals `path_results.length`; each row's `path` is
  its index (complete + ordered); each `net_profit` finite; from the path nets recompute
  `profitable_count` (net > 0), `profitable_pct` (`100*profitable/paths`, compared within 0.011),
  `worst_net`/`median_net`/`best_net` (within 0.011) and `pass = raw_pct >= required_profitable_pct`
  (required 0 < x <= 100). Stated `pass` must match or is rejected as inconsistent. `alteration.method`
  and `description` must be non-empty; `scope` must be a non-empty string list; timeframes default
  to M1 / M15,H1,H4,D1 when `bars.*_timeframes` are absent. No absolute/bar-dir path fields are
  copied into the normalised model (only engine version/sha, method text, timeframes, numbers).
- **Late fill** (`piplens.proof.late_fill/1`): exact schema; all numbers finite; unique positive
  `delays` that must include 1, 2 and 3; `results` has one row per delay in delay order with
  `delay_bars` matching; required row fields are finite; integer counters are whole ≥ 0;
  `filled_orders == trades + open_positions`; `pending_orders_placed == filled_orders +
  missed_before_eligible + canceled_after_eligible_unfilled + unfilled_at_end`;
  `gap_through_fills + trigger_price_fills == filled_orders`; `net_profit ≈ gross_profit +
  gross_loss`; `base.delay_bars == 0` and base metrics present; `per_delay` keys match delays and
  each row equals `results`; `criteria.delays_all_net_positive` and
  `criteria.per_delay_net_positive` must agree with the rows; base reference must be the MT5
  oracle (95 trades, net 69.37, gross 286.77/−217.4, PF 1.32, win 49.47%, final 569.37, 0 open)
  with `actual` equal to the base row, `diffs` equal to the computed difference list and `ok`
  consistent; `criteria.base_reference` must equal the top-level one; top-level `pass` and
  `criteria.pass` must equal `base_reference.ok && all delayed nets > 0`. `methods`, `limitations`,
  `latency_model` required text fields are validated. The fixed oracle is the same constant used
  by `proof/late_fill.py`.
- **Gates:** `applyAlteredGate` replaces only `id === 'noise'` with status `pass`/`fail` from the
  evidence (never `insufficient`), title `Altered-history replay`, summary (real:
  `93/100 altered M1 histories profitable (93.00%); required 100% → FAIL; worst −$129.61.`),
  7 metrics (profitable histories 93/100, profitable % 93.00%, required 100.00%, worst −$129.61,
  median +$145.49, best +$922.23, paths 100), limitation (parity-tested HYDRA engine, only M1
  altered, M15/H1/H4/D1 original, one week, one preset/engine slice, one alteration model, not
  out-of-sample), method and caveat. `applyLateFillGate` replaces only `id === 'delay'` with
  status from evidence, title `Late-fill replay`, summary listing each delay's actual net/PF plus
  base reference, 9 metrics (base net/PF, delay 1/2/3 nets/PFs, profitable horizons 3/3), rows
  derived from real evidence (bars/net/profitable + all raw counters) and a limitation covering
  entry-fills-only, exits/cancels not delayed, M1 OHLC deterministic N-bar model, no order queue /
  partial fills / live broker, one week/one HF slice, not OOS. Both re-count `pass/fail/
  insufficient` from the seven rendered gates and set verdict (`REJECT` if any fail, else
  `HOLD` if any insufficient, else `ADVANCE`); input reports are not mutated and other gates are
  untouched. Real chain from HYDRA's base `4 pass / 1 fail (delay) / 2 insufficient`:
  altered only `4/2/1`; + late `5/1/1`; + proof `6/1/0 REJECT`; + bar stays `6/1/0 REJECT`.
  Removing altered (others attached) → `6/0/1 HOLD`; removing late → `5/2/0 REJECT`; removing
  proof → `5/1/1 REJECT`; removing bar → statuses stay `6/1/0 REJECT` (random pass either way,
  card/caveat/headline/chart revert). Baseline, holdout and Monte Carlo gate cards are
  outerHTML-identical to the pre-attach state in the combined QA.
- **Caveats:** `deriveVettingCaveats` order/ids when all four attached:
  `caveat-retrospective-holdout` (always), `altered-history-caveat`, `bar-random-caveat`,
  `late-fill-caveat`, `caveat-no-live-approval` (always). Altered title `Altered M1 history replay
  FAIL:` / text `93/100 altered M1 histories profitable (93.00%); required 100% → FAIL; worst
  −$129.61. Only M1 was altered and higher-timeframe pivot bars stayed original — this is not
  full tick replay; synthetic replay, not out-of-sample.` Late title `Late-fill replay PASS:` /
  text `net +$43.42 / +$46.02 / +$41.47 and PF 1.19 / 1.22 / 1.18 at 1 / 2 / 3 bars; entry fills
  delayed 1–3 M1 bars; exits/cancels were not delayed; no order queue/partial fills/live-broker
  simulation; M1 OHLC bar model, not live broker.` Original bullets remain unchanged/un-replaced
  when their evidence is absent; "Retrospective holdout" and "No live approval" always stay
  (forward validation is not attached).

### Real evidence snapshot (2026-12-26, local gitignored proof results)

- Altered history: `proof/results/hydra-altered-history/altered_evidence.json` 56,009 bytes,
  schema `piplens.proof.altered_history/1`; window 2025-05-01→2025-05-08; seed 20261226; 100
  paths; 93 profitable (93.00%); required 100%; **pass false (FAIL)**; worst −129.61 / median
  +145.49 / best +922.23; runtime 310.923 s; base (untouched) 95 trades, +$69.37, PF 1.32, win
  49.47%, max DD $98.18; method day-anchored stationary block bootstrap of M1 log returns,
  geometric mean block 30 bars, day-anchored opens; altered timeframes M1; original M15/H1/H4/D1;
  4 scope lines. Scope/method of `proof/altered_history.py` and its README were read; no proof
  module changed.
- Late fill: `proof/results/hydra-late-fill/late_fill_evidence.json` 13,683 bytes, schema
  `piplens.proof.late_fill/1`; delays 1/2/3; **pass true**; results:
  | delay | trades | net | PF | win% | max DD $ (%) | gap/trigger fills |
  |---:|---:|---:|---:|---:|---:|---:|
  | 1 | 96 | +43.42 | 1.19 | 47.92 | 104.80 (17.45) | 12 / 84 |
  | 2 | 95 | +46.02 | 1.22 | 49.47 | 82.64 (14.13) | 9 / 86 |
  | 3 | 91 | +41.47 | 1.18 | 53.85 | 106.74 (17.36) | 7 / 84 |
  base 0 delay: 95 trades, +69.37, PF 1.32, win 49.47%, max DD $98.18 (16.00%), final $569.37,
  0 open; `base_reference.ok` true. Counters (delay 1/2/3): pending placed 213/212/208; filled
  96/95/91; missed before eligible 0/0/0; canceled after eligible 97/97/97; unfilled at end
  20/20/20; rejected at placement 1363/1364/1364; triggered while ineligible 4/11/16. Runtime
  18.365 s. `proof/late_fill.py` (validate_evidence/evaluate_gate) and its README were read; no
  proof module changed.
- Proof manifest (unchanged real file): 49/49 valid & profitable, window 2025-05-01→2025-05-08
  (differs from HYDRA report period 2023-11-01→2026-12-01, warning shown). Bar benchmark
  (unchanged real file): actual normalized total 0.9824, p95 −0.5927, percentile 100.0, pass.
  HYDRA base report statuses before attachments: baseline pass, holdout pass, noise
  insufficient, random pass, delay fail, monte_carlo pass, parameter_grid insufficient (4 pass /
  1 fail / 2 need-data, REJECT).

### Checks run (fresh evidence)

- `npm run types` → exit 0 (no diagnostics); log `types_proof_ui2.log`.
- `node --test tests/proof_model.test.mjs tests/bar_proof_model.test.mjs
  tests/altered_late_proof_model.test.mjs` → **41 tests, 41 pass, 0 fail** (Node v26.13.1;
  17 existing proof + 12 existing bar + **12 new**), log `unit_proof_ui2.log`.
- Static build (PowerShell env `VITE_STATIC=1`, `VITE_BASE=./`, `TEMP=TMP=.tmp`):
  `npm run build:pages` → exit 0, 2214 modules transformed, built in 17.22 s, relative-base dist
  `./assets/index-C52Pn00p.js` 1,269.83 kB (gzip 347.31 kB), `./assets/index-B38zs-fx.css` 49.66
  kB; log `build_static_proof_ui2.log`.
- `python tests/qa_full_proof_ui.py` (dist-only server at `/piplens/`, Chrome headless) → exit 0,
  **17 PASS checks**, `QA_FULL_PROOF_RESULT {"passed": 17, "requests": 16, ...}`, log
  `qa_full_proof_ui.log`. Observed: pre-attach 4 panels / 0 summaries / 5 original caveats; after
  altered only noise FAIL card & gate, other 6 gate outerHTML identical, counts 4/2/1/7; after
  late (altered kept) delay PASS card/table/gate, other 6 identical, counts 5/1/1/7; after proof
  parameter_grid 49/49 PASS + window warnings, counts 6/1/0/7; after bar random PASS (bar
  actual/p95 text), all four attached counts **6 pass / 1 fail / 0 need-data / 7 = REJECT**,
  baseline/holdout/MC outerHTML identical to pre-attach, caveats replaced for altered/bar/late
  while holdout + no-live-approval remain, 4 localStorage schema keys. Mobile 390×844 with all
  four attached: scrollWidth 390 == innerWidth 390 == body 390. Reload and switch away/back
  restore the same gate outerHTML/caveats/headline. Removed each of altered, late, proof, bar
  individually and re-attached: only that gate/caveat/headline/key changed, counts tracked
  (remove altered 6/0/1 HOLD; remove late 5/2/0 REJECT; remove proof 5/1/1 REJECT; remove bar
  statuses stay 6/1/0 REJECT). Malformed JSON, tampered altered `pass=true`, and late evidence
  missing delay 2 each showed an inline `role="alert"` and left existing evidence, gates, verdict
  and stored JSON unchanged; re-attaching real files cleared the alerts. 16 requests all GET to
  `127.0.0.1:<port>/piplens/`, zero `/api/`, no external hosts, no console/page errors.
- `python tests/qa_proof_ui.py` (existing proof-manifest regression on the same static dist) →
  exit 0, **15 PASS checks**, 25 static requests, log `qa_proof_ui.log`. All previous behaviour
  including synthetic pass/fail branches and browser re-run still passes.
- `python tests/qa_bar_proof_ui.py` (existing bar benchmark regression on the same static dist) →
  exit 0, **13 PASS checks**, 22 static requests, log `qa_bar_proof_ui.log`. Both-attached state,
  mismatch, remove-independence and malformed rejection still pass.
- Final normal local build (after QA), with `TEMP=TMP=.tmp` set:
  `npm run build` → exit 0, 2214 modules, built in 14.71 s; root-base `dist/index.html` →
  `/assets/index-dXV59ppN.js` (1,262.20 kB, gzip 344.89 kB), `/assets/index-B38zs-fx.css` 49.66
  kB; log `build_final_proof_ui2.log`. **Note:** a first attempt at this normal build with the
  inherited system `TEMP` failed during esbuild temp-file cleanup (`remove …esbuild-…: Access is
  denied`, exit 1); rerunning the same command with `TEMP=TMP=.tmp` succeeded. `dist` is now the
  normal local build — root must rebuild the static edition (`VITE_STATIC=1 VITE_BASE=./` with
  local TEMP/TMP) before publishing/deploying. Nothing here claims a push, deploy or changed
  public URL.

### Known limits / notes

- Browser validation only proves the attached file is internally consistent and follows the
  documented gate rule. It cannot detect a consistently forged file or prove the Python replay
  actually ran; there is no cryptographic binding to the selected run, no signature check, and
  attaching same-schema evidence from another run is not detected. `altered_history` evidence
  uses its own `required_profitable_pct`; the run's `report.config` thresholds are not re-applied
  to it. The late-fill validator pins the fixed HYDRA MT5 oracle base (as
  `proof/late_fill.py:validate_evidence` does) and requires delays 1, 2, 3, so evidence from a
  different preset/window/engine would be rejected as inconsistent.
- Unlike proof/bar evidence, no run-window-mismatch warning is shown for altered-history or
  late-fill; their evidence window is displayed in the card facts, panel summary, gate subtitle
  and limitation (real window 2025-05-01→2025-05-08 vs the HYDRA report period). The evidence's
  own limitations state one-week / one-preset / one-engine-slice scope.
- The browser does not replay altered histories or late fills; it only validates and displays
  the attached Python-produced evidence. Proof modules, `server.py`, `public/static/` and the
  replay engines were not modified. No local API-mode browser QA was run this round (static
  Chromium QA is the primary coverage; existing API/server code untouched).
- Both new evidence files are stored as the validated raw JSON in localStorage per origin,
  profile and run id (`piplens.alteredproof.<runId>`, `piplens.latefillproof.<runId>`); the raw
  JSON still contains original path strings but only the normalised safe model (no
  `bars.dir`/absolute paths) is rendered. Caps: 2,000,000 chars altered (real 56,009 chars),
  500,000 chars late-fill (real 13,683 chars). Quota/unavailable storage shows inline alerts and
  attaches nothing. Storage is not synced across devices/browsers.
- `delay` evidence PASS does not mean late fills are harmless: every delayed net (+43.42/+46.02/
  +41.47) is below base (+69.37) and PF falls (1.19/1.22/1.18 vs 1.32); this is a bar-level
  entry-fill latency replay with deterministic N-bar eligibility, not live-broker execution.
  Altered-history FAIL (93/100 vs required 100%) is not OOS evidence and does not imply anything
  about untouched future bars. No caveat claims full bar/tick replay is solved.
- All four attached on HYDRA still yields **REJECT** (noise/altered-history fails). The closing
  "No live approval" caveat and forward-test requirement remain because forward validation is
  not attached this round.

---

## Forward-validation plan/result UI (2026-12-26, v0.3.0 forward UI)

Scope: forward-validation evidence in Vetting. Changed `src/proofModel.ts`,
`src/components/Vetting.tsx`, `README.md`, `VERIFICATION.md`; added
`src/components/ForwardEvidence.tsx`, `tests/forward_proof_model.test.mjs`,
`tests/qa_forward_proof_ui.py`. Pre-change copies of the four existing files are in
`backups/v0.3.0-pre-forward-ui/`. No proof module, `server.py`, `public/static/` or git state was
changed here; no dependency was added. `dist/` was built static for QA, then rebuilt normally for
hand-off (final `dist` is the local-edition build).

### Unit and type checks (fresh runs)

- `npm run types` -> exit 0; log `types_forward_ui.log`.
- `node --test tests/forward_proof_model.test.mjs` -> **13 tests, 13 pass, 0 fail**; log
  `unit_forward_ui.log`. This file was first run before implementation and failed with missing
  exports (TDD red), then passed after implementation (green).
- `node --test tests/proof_model.test.mjs tests/bar_proof_model.test.mjs
  tests/altered_late_proof_model.test.mjs tests/forward_proof_model.test.mjs` -> **54 tests, 54 pass,
  0 fail**; log `unit_all_proof_ui.log`.

Forward model coverage in `tests/forward_proof_model.test.mjs`:
- parses the real registered HYDRA plan and checks candidate/baseline/thresholds/registered_at/
  forward_start/provenance/limits; its plan_id is
  `1fe6942487810d475ad8f0ffac1c0271952f48ff042efd4b592d1ce10800e7a9`;
- recomputes the Python-compatible canonical JSON SHA-256 (sorted keys, compact separators,
  `ensure_ascii=False`, Python float repr for integral floats / exponent thresholds) with Web Crypto
  and matches the real plan_id; a Node crypto SHA-256 of the canonical text also matches;
- rejects tampered thresholds (min_days / min_trades / min_profit_factor), forward_start,
  registered_at, candidate fields and plan_id; rejects schema/status/types/date/UTC-offset/
  non-finite (including `1e999` overflow)/duplicate-shape/unknown-field/oversize inputs; a plan with
  any other status is invalid even if its plan_id is recomputed consistently;
- accepts pending (provisional stats, stats null), passed and failed results and derives the
  matching PENDING/PASSED/FAILED status; rejects a different plan_id; rejects forged pass/fail/
  pending statuses, wrong reason counts and reason arrays, mismatched thresholds/forward_start/
  candidate/label/provenance/limits, wrong criteria actuals or met flags, wrong elapsed_days/as_of,
  inconsistent stats (wins/losses/trades, net=gross profit+gross loss, PF, win rate), accounting
  counts, `null` PF treated as not met, wrong stats/provisional slots and non-finite stats;
- the real five keyed caveats are byte-identical with no forward input; forward evidence appends a
  sixth `forward-validation-caveat` bullet (title `Forward validation <STATUS>:`, text starts
  `plan <short id> registered 2026-12-26;`, ends with the required submitted-data / no-guarantee
  sentence) while `no-live-approval` and `retrospective-holdout` remain;
- per-run storage round-trip of `{plan, result?}` under `piplens.forwardproof.<runId>`, same-plan
  re-attach keeps the result, a different valid plan drops it, a mismatched result is rejected and
  writes nothing, failed attach leaves the prior stored evidence byte-identical, remove-result keeps
  the plan, remove-plan clears the key; corrupt/tampered stored evidence and quota/unavailable
  storage are reported (never trusted), and storage is isolated per run.

### Static browser QA (Playwright + installed Chrome, dist served at `/piplens/` only)

- `python tests/qa_forward_proof_ui.py` -> **exit 0, 18 PASS**; log `qa_forward_proof_ui.log`;
  screenshots `screenshots/forward_proof_ui.png` (element, passed state),
  `forward_proof_ui_viewport.png`, `forward_proof_ui_pending.png`, `forward_proof_ui_mobile.png`.
  It verified: pre-attach panel/controls/no storage/five original caveats; attaching the real
  `forward_plan.json` shows **PENDING** with candidate run/strategy/XAUUSD/M30, short + full
  plan_id, forward_start 2026-12-26, registered_at, frozen 30 days / 30 trades / PF >= 1.20,
  baseline 4,541 / +$2,518,885.04 / 4.01x, provenance "not supplied" + source hashes, limits, no
  absolute paths, header chip `Forward validation PENDING`, keyed forward caveat appended while
  the original five caveats stay; all seven gate cards' outerHTML, verdict counts, headline and
  charts unchanged; storage `{plan}` only. Reload re-verifies the plan from localStorage; run switch
  away/back isolates keys and restores PENDING; removing the plan clears the key and returns the
  original five caveats exactly. Synthetic pending result stays **PENDING** with provisional stats
  labelled NOT validation evidence, evaluated_at/as_of/elapsed 10 days/source hash/accounting,
  five criteria rows and both pending reasons; synthetic failed result shows **FAILED** with failure
  reasons and unmet net/PF criteria; synthetic passed result shows **PASSED** with evaluated stats
  (35 trades, +$275.00, PF 3.75, 71.43% win rate, gross +$375 / −$100, max DD $100.00 (26.67%)),
  all five criteria Met and no reasons; caveat/chip follow PENDING/FAILED/PASSED. Remove result ->
  PENDING with plan kept; reload with a passed result persists PASSED; a different valid plan
  (recomputed plan_id, min_days 20) replaces the plan, drops the old result and returns PENDING;
  attaching the original-plan passed result to that alt plan is rejected (`plan_id does not match
  the attached forward plan`) with evidence/storage unchanged; tampered threshold plan, tampered
  forward_start plan and malformed plan JSON are rejected inline (`integrity` / `not valid JSON`)
  leaving the attached plan untouched; a forged passed result inconsistent with its failed
  criteria, malformed result JSON and a tampered plan while PASSED is attached are rejected with
  prior PASSED evidence, storage and gates unchanged; re-attaching the real plan clears the alert
  and keeps PASSED. Mobile 390x844 had no horizontal overflow (scrollWidth 390, innerWidth 390);
  criteria table sits in an `overflow-x:auto` wrapper. All 22 requests were GET to
  `127.0.0.1:<port>/piplens/`, zero `/api/`, no external hosts; zero console/page errors.
- `python tests/qa_full_proof_ui.py` -> **exit 0, 17 PASS**; log `qa_full_proof_ui.log` (existing
  four-evidence + gate/caveat composition flows still pass with the new forward panel present).
- `python tests/qa_proof_ui.py` -> **exit 0, 15 PASS**; log `qa_proof_ui.log`.
- `python tests/qa_bar_proof_ui.py` -> **exit 0, 13 PASS**; log `qa_bar_proof_ui.log`.

**Synthetic QA data (test temp only, not committed evidence):** `.tmp/forward_qa_<suffix>/` holds
RunPayload JSONs and the result JSONs produced by
`python -X utf8 -m proof.forward_validation evaluate --plan proof/results/forward-validation/hydra/forward_plan.json ...`:
pending as_of 2027-01-05 (5 trades, +$20.00, PF 3.00, 2 pending reasons), failed as_of 2027-01-26
(35 trades, −$90.00, PF 0.625, 2 failure reasons) and passed as_of 2027-01-26 (35 trades, +$275.00,
PF 3.75, all criteria met). All three carry the real plan's `plan_id`, candidate and thresholds.
They were generated only to exercise UI states, live under gitignored `.tmp/`, and are **NOT
evidence that HYDRA (or any strategy) passed forward validation**. The real registered plan remains
`status: pending`; no real evaluation result is attached or claimed by this work.

### Builds

- Static QA build: `VITE_STATIC=1 VITE_BASE=./ npm run build:pages` with `TEMP`/`TMP` set to `.tmp`
  -> exit 0; `dist/index.html` referenced `./assets/index-BNafHwBo.js` and
  `./assets/index-cQvUnCus.css` (relative base); log `build_static_forward_ui.log`. All four QA runs
  above used this static dist.
- Final normal build: `npm run build` with `TEMP`/`TMP` set to `.tmp` -> exit 0; log
  `build_final_forward_ui.log`; `dist/index.html` now references `/assets/index-BizKTZCs.js` and
  `/assets/index-cQvUnCus.css` — normal local-edition build restored for hand-off. No commit, push
  or deploy was performed by this task.

### Limits / honest notes

- Browser validation proves only that the attached files are internally consistent and that the
  plan's `plan_id` matches its canonical content. It cannot verify that the registered EA/config
  actually ran, that the statement came from a broker account, or detect a consistently forged
  result. `plan_id` is an edit-detection hash, not an external timestamp/notarisation.
- Forward validation is separate evidence, never an eighth automatic gate. In every QA state the
  seven gate cards' outerHTML, pass/fail/insufficient counts, verdict word, headline and charts
  stayed identical. HYDRA's report stayed **REJECT** with 4 pass / 1 fail / 2 need data / 7 gates
  both with the real plan attached and with the synthetic result states; no gate, count or verdict
  was changed by forward evidence.
- The forward bullet is appended (not substituted) only while forward evidence is attached; the
  original five bullets, including "No live approval." and the retrospective-holdout bullet, stay
  unchanged and return to exactly five when forward evidence is removed.
- Evidence lives in this origin's localStorage per run, key `piplens.forwardproof.<runId>`, stored
  as one JSON object `{plan, result?}`. Caps: 500,000 chars per attached input, 1,000,000 chars
  stored object. Quota/unavailable errors are inline and attach nothing; stored evidence is
  re-validated (including the canonical plan_id) on reload, so tampered storage is reported and not
  shown. Browser validation does not bind `candidate.run_id` to the currently selected run (the
  candidate is displayed; the storage key is per run).
- Canonical plan_id hashing mirrors Python `json.dumps` for the plan's known numeric float fields
  (`thresholds.min_profit_factor`, `candidate.baseline.net_profit`,
  `candidate.baseline.profit_factor`) including Python float repr; integers beyond JS safe-integer
  range would not be represented exactly (outside realistic plan values).
- No local API-mode browser QA was rerun (server/proof code untouched); static Chromium QA is the
  evidence. No new dependencies. No git operations.

Vision handoff — forward UI
