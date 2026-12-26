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
