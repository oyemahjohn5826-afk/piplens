# PipLens — local-first MT5 backtest intelligence

An FX Blue Live–style Trading Performance & Backtest Analytics app rebuilt for
**local MetaTrader 5 Strategy Tester reports**. No login, no cloud dependency,
no telemetry, no runtime CDN. Version **0.3.0**.

The public [FX Blue Live example](https://www.fxblue.com/users/example) was
used as a product/IA reference for: the top summary strip, run selector,
**Overview · Analysis · Stats · Risk · Vetting · Widgets · Excel** tabs, cumulative
performance view, instrument/direction/time breakdowns, calendar return
matrix, risk ratios, embeddable widget cards and spreadsheet export. This is an
independent implementation and is not affiliated with or endorsed by FX Blue.

### GitHub Pages browser edition ("on the go")

The hosted browser edition is live at <https://oyemahjohn5826-afk.github.io/piplens/>. It needs
no FastAPI server, SQLite or Node at runtime: the SPA ships the MT5 parser, analytics, vetting
engine and Excel/CSV exporter to the page. The repository is public because GitHub Pages on
this account requires a public repository. The app is hosted on GitHub Pages.

- **Works in the hosted browser edition:** all 20 built-in snapshot runs plus your own MT5
  Strategy Tester reports (`.html` / `.htm` / `.xml` / `.csv`, up to 100 MB, parsed in the
  browser); every tab — **Overview · Analysis · Stats · Risk · Vetting · Widgets · Excel**;
  configurable seven-gate **Vetting** re-run in the browser; browser-built
  **Excel/CSV downloads** (`workbook.xlsx`, trades, summary, monthly, symbols) for both
  snapshot and uploaded runs; and standalone widget URLs for either kind of run.
- **Saved only on this device:** uploaded report payloads are stored in this browser's
  IndexedDB (`piplens-browser-edition` → `runs`); the selected run id lives in localStorage.
  Reports are parsed in your browser and never uploaded to a server or the public repo.
  Uploads are not synced across devices or browsers, and clearing site data loses them.
  Vetting form inputs and re-run results are kept in memory for the open tab only — they reset on
  reload — except an attached proof manifest (`piplens.proof.<runId>`), bar-history benchmark
  evidence (`piplens.barproof.<runId>`), altered-history replay evidence
  (`piplens.alteredproof.<runId>`), late-fill replay evidence (`piplens.latefillproof.<runId>`) and
  forward-validation evidence (`piplens.forwardproof.<runId>`, one JSON object `{plan, result?}`),
  which are saved per run in localStorage so the evidence panels and their derived gates return on reload.
  Only the uploaded report payload itself is persisted in IndexedDB. Exports are built on demand.
- **Real-execution proof in Vetting (browser and local):** use **Attach proof manifest (.json)** to
  load the `manifest.json` produced by the MT5 proof worker for the selected run. Attaching is
  manual — PipLens does not start the worker. The JSON is validated in the page (schema, config ids, run/config hashes and summary-vs-run counts) and stored
  only in this browser's localStorage for that run; it is never uploaded. The panel shows the EA
  basename + short hash, dataset window, seed, created/updated times, planned/valid/failed/pending/
  profitable counts, worker integrity gate and holdout status/attestation, what the evidence does
  and does not prove, and a scrollable base + neighbour table (changed inputs with delta, status,
  net, PF, trades, elapsed, short report SHA-256). **Remove proof** clears it. For the
  **parameter_grid** gate only, real IS runs replace the stored-report count: pass requires
  `valid == planned_is`, `valid >= required_grid_size` (report config, default 49), zero failed and
  `profitable_pct >= required_profitable_pct`; enough valid runs below the threshold or any failed
  run is a fail; pending/short evidence stays NEED DATA. The worker `gate_status` is
  execution-integrity only and is never used as the trading gate. A proof window that differs from
  the run's report period is always labelled. This manifest changes parameter_grid only — other
  gates stay report-only unless their own bar, altered-history or late-fill evidence is attached;
  a historical holdout is not certified untouched unless executed and marked `attested_untouched`
  (a user assertion, not a 1:1 guarantee). Unit check: `node --test tests/proof_model.test.mjs`.
  Static browser QA: `python tests/qa_proof_ui.py` (after the static build above).
- **Bar-history random-entry benchmark in Vetting (browser and local):** use **Attach bar benchmark
  (.json)** to load the `bar_evidence.json` produced by the Python bar benchmark
  (`proof/bar_tests.py`) from real M1 bars. The file is validated in the page: exact schema
  `piplens.proof.bar_benchmark/1`, required structures/numbers, `random.path_totals` length ==
  `random.paths_valid`, used/actual trade counts, and the comparison recomputed from
  `random.path_totals` (stated p50/p95/p99, percentile rank, pass and verdict must agree; a tampered
  pass flag is rejected). Local source paths are reduced to basenames + short SHA-256 hashes before
  display. Evidence is stored only in this browser's localStorage for that run
  (`piplens.barproof.<runId>`, independent of the proof manifest key; ~35 KB real file, 500 KB cap;
  quota errors are shown inline). **Remove bar evidence** clears it. The card shows dataset window,
  run symbol/period, trades used, M1 bars in window, seed, valid paths, spread/cost assumptions,
  actual normalized total, random p50/p95/p99, percentile rank, PASS/FAIL, runtime, source
  basenames/short hashes, what the bar-level benchmark is, and all evidence limitations.
  For the **random** gate only: valid evidence replaces the direction-randomised null title, summary,
  method, limitation and metrics with the bar-history result (pass iff the evidence pass is true,
  i.e. actual > p95), updates the random percentile headline and histogram, and replaces the
  "No true random-entry benchmark" caveat with the evidence-backed bar-level statement. A
  bar/report window mismatch is always labelled. With no evidence the original random gate and
  caveat remain unchanged. The proof manifest's `parameter_grid` override is independent; both may
  be attached and the verdict counts/word come from the final seven gates. This is a bar-level
  random-entry null (same trade count, independently permuted long/short and holding-time multisets,
  M1 bar opens/exits, flat assumed spread + mean commission/swap rate) — **not an EA replay, tick
  simulation, altered-history test, late-fill simulation or forward validation**. Unit check:
  `node --test tests/bar_proof_model.test.mjs`. Static QA: `python tests/qa_bar_proof_ui.py`
  (after the static build above).
- **Altered-history replay evidence in Vetting (browser and local):** use **Attach altered-history
  evidence (.json)** to load `altered_evidence.json` from `proof/altered_history.py` (schema
  `piplens.proof.altered_history/1`; the real file is ~56 KB with 100 synthetic altered M1 paths
  for the HYDRA HF week; 2 MB cap). The page strictly validates the exact schema, finite numbers,
  a complete ordered `path_results` list of `paths` rows, and recomputes from the path nets:
  `profitable_count`, `profitable_pct`, worst/median/best net, and the pass rule
  (`profitable_pct >= required_profitable_pct`; 100% here). An edited count, a lied `pass` flag,
  a non-finite number or a truncated path list is rejected inline and writes nothing. Local
  bar-dir paths are never carried into the normalised model or rendered. Evidence is stored per run
  in `piplens.alteredproof.<runId>`; **Remove altered evidence** clears it. The card shows window,
  seed, paths, profitable count/%, required threshold, PASS/FAIL, worst/median/best net, base
  metrics when present, method summary and the evidence's scope limitations. For the **noise**
  gate only, it replaces the "Price-shock histories" report-only proxy: status follows the evidence
  (`pass` iff it passed, else `fail`), title becomes "Altered-history replay", with real summary
  (e.g. `93/100 altered M1 histories profitable (93.00%); required 100% → FAIL; worst −$129.61.`),
  metrics, method/limitation and an "Altered-history evidence applied" chip; while attached it
  also replaces the "No bar/tick replay" caveat and the worst-noise headline ("Worst altered-history
  net"). Limitations stay explicit: synthetic replay on altered M1 history with higher-timeframe
  pivot bars unchanged, parity-tested HYDRA engine, one week / one preset / one alteration model —
  **not out-of-sample and not full tick replay**. With no altered evidence the original noise gate,
  caveat and headline are unchanged. Unit/QA: included in
  `node --test tests/altered_late_proof_model.test.mjs` and `python tests/qa_full_proof_ui.py`.
- **Late-fill replay evidence in Vetting (browser and local):** use **Attach late-fill evidence
  (.json)** to load `late_fill_evidence.json` from `proof/late_fill.py` (schema
  `piplens.proof.late_fill/1`; the real file is ~14 KB for delays 1–3; 500 KB cap). Validation
  requires delays 1, 2 and 3, finite values, one row per delay, `per_delay` identical to `results`,
  the MT5 oracle base reference matched (95 trades, net +$69.37, PF 1.32, 49.47% win, final
  $569.37, 0 open), consistent order-accounting counters (`filled_orders = trades + open_positions`;
  `pending_orders_placed = filled + missed + canceled + unfilled`; gap + trigger fills = filled;
  net = gross profit + gross loss) and a pass flag consistent with the criteria (base matched AND
  every delayed net > 0). Evidence is stored per run in `piplens.latefillproof.<runId>`;
  **Remove late-fill evidence** clears it. The card shows window, delays, the delays table
  (trades, net, PF, win rate, max drawdown, gap fills, trigger-price fills), an order-accounting
  counters table, the matched base reference, PASS/FAIL, method and the evidence's limitations.
  For the **delay** gate only, it replaces the adverse-cost proxy with title "Late-fill replay",
  the real evidence rows (delay 1/2/3 = 96 trades / +$43.42 / PF 1.19; 95 / +$46.02 / PF 1.22;
  91 / +$41.47 / PF 1.18; base 95 / +$69.37 / PF 1.32; PASS) and an explicit limitation: entry fills
  are delayed 1–3 M1 bars only; exits/cancels are NOT delayed; it is an M1 OHLC bar model with
  deterministic N-bar eligibility, no order queue, partial fills or live-broker simulation, one
  week / one HF engine slice — not out-of-sample. While attached it also replaces the "Late-fill is
  a proxy" caveat. With no late-fill evidence the original delay gate and caveat are unchanged.
  Unit check: `node --test tests/altered_late_proof_model.test.mjs`. Static QA: `python tests/qa_full_proof_ui.py`.
- **Forward-validation plan & result in Vetting (browser and local, separate from the seven gates):**
  use **Attach forward plan (.json)** to load the `forward_plan.json` written by
  `proof.forward_validation register` (schema `piplens.forward_validation.plan/1`). The real
  registered HYDRA plan at `proof/results/forward-validation/hydra/forward_plan.json` has `plan_id`
  `1fe6942487810d475ad8f0ffac1c0271952f48ff042efd4b592d1ce10800e7a9`, `forward_start` 2026-12-26 and
  frozen thresholds 30 days / 30 trades / PF ≥ 1.20 — it is **PENDING**, not a pass. The browser
  strictly validates the plan shape (schema, status `pending`, 64-hex `plan_id`, thresholds, window,
  ISO-UTC `registered_at`, candidate, baseline, provenance, limits; unknown fields/malformed shapes
  rejected) and recomputes the Python-compatible canonical-JSON SHA-256 over the plan content
  excluding `plan_id` (sorted keys, compact separators, `ensure_ascii=False`, Python float repr) via
  Web Crypto. Any edited threshold, forward start, registration time, candidate field or stale
  `plan_id` is rejected inline and nothing is attached. Then optionally use **Attach forward result
  (.json)** for the JSON written by `proof.forward_validation evaluate` (schema
  `piplens.forward_validation.result/1`). A result is accepted only against the attached plan:
  `plan_id`, thresholds, candidate, label, forward_start and plan provenance/limits must agree; the
  schema and status (`pending`/`passed`/`failed`), finite stats (wins+losses+zero = trades, PF and
  win rate recomputed from gross values, net = gross profit + gross loss), accounting counts
  (`included = input − pre-window leakage − post-window`), dates/`elapsed_days`, the five criteria
  actuals/flags and the pending/failure reason counts are checked; status is re-derived from the
  criteria and must match, so a forged `passed`/`failed` file or a `null` profit factor never passes.
  With no result (or a `pending` result) the badge is **PENDING** and provisional stats are labelled
  NOT validation evidence; **PASSED** only for a matching evaluated pass, **FAILED** for a matching
  evaluated failure. Evidence is stored per run as one JSON object `{plan, result?}` under
  `piplens.forwardproof.<runId>` (500,000-char cap per input, 1,000,000-char stored-object cap;
  quota/unavailable errors and corrupt/tampered stored evidence are reported inline and never
  trusted). **Remove forward result** keeps the plan and returns to PENDING; **Remove forward plan**
  clears everything. The card shows candidate run/strategy/symbol/timeframe, short + full plan_id,
  forward_start, registered_at, frozen thresholds, baseline trades/net/PF, candidate source +
  declared source hashes, EA/config/manifest provenance hashes (real plan: not supplied), limits,
  and when present evaluated_at, as_of, elapsed days, stats or provisional stats, the criteria table
  (required / actual / met), pending and failure reasons, source SHA-256/format and accounting.
  Local paths are never rendered. A small header chip shows `Forward validation PENDING|PASSED|FAILED`.
  When forward evidence is attached, the "What this does not prove" list **appends** a keyed
  `Forward validation PENDING|PASSED|FAILED:` bullet (plan short id, registered date, status detail,
  and "This is evidence from submitted forward data, not a guarantee or live-trading approval."); the
  original five bullets — including "No live approval." and the retrospective-holdout bullet — stay
  unchanged. With no forward evidence the original five-bullet list is unchanged. **Forward
  validation is not an eighth automated gate:** it never changes the seven gate cards, their
  pass/fail/insufficient counts, verdict word, headline or charts. Limits: the browser proves only
  that the attached files are internally consistent and that `plan_id` matches its content; it cannot
  independently verify the EA/config actually ran, that data came from a broker, or that a
  consistently forged result was not submitted; `plan_id` is an integrity hash, not an external
  timestamp/notarisation. Synthetic QA fixtures (statements evaluated in test temp via the CLI)
  exercise pending/failed/passed UI states only; they are **not committed evidence and do not mean
  the HYDRA strategy is forward validated**. Unit check: `node --test tests/forward_proof_model.test.mjs`.
  Static QA: `python tests/qa_forward_proof_ui.py` (after the static build above; log
  `qa_forward_proof_ui.log`, screenshot `screenshots/forward_proof_ui.png`).
- **The four gate-backed evidence files compose; forward validation is separate evidence:** proof manifest, bar benchmark, altered-history and late-fill
  may be attached simultaneously. The rendered chain is base report → proof (`parameter_grid`) →
  bar evidence (`random`) → altered-history (`noise`) → late-fill (`delay`); each step replaces only
  its own gate, then the passed/failed/insufficient counts and verdict are recomputed from the final
  seven rendered gates. The "What this does not prove" list is built from keyed caveats, so attached
  evidence replaces only its own bullet; "Retrospective holdout" and "No live approval" always remain
  and the forward-validation bullet is appended only when a forward plan is attached. With all four
  real HYDRA files attached the rendered verdict is **REJECT** with 6 pass / 1 fail / 0 need-data:
  noise/altered-history is the one FAIL (93/100, worst −$129.61), and baseline, holdout, Monte Carlo,
  random, delay and parameter_grid pass. Attaching forward-validation evidence does not alter that
  verdict or those counts.
- **The built-in snapshot is still static:** the 20 stored runs and their precomputed default
  vetting reports/exports under `public/static/` are generated at build time. Uploaded runs
  are layered on top in the selector (e.g. `20 snapshot + 1 uploaded`). The snapshot is frozen
  until rebuilt, and nothing shown is live trading data.
- **Shared gates, different PRNG:** Vetting uses the same gates and report-only limits in both
  editions, but browser simulations use a deterministic JS PRNG, so sample values (for example
  worst noise net or Monte Carlo worst path) may differ slightly from the Python local edition.
  Verdicts and gate statuses match on the verified sample. For a built-in snapshot run the tab
  opens the precomputed Python report; clicking **Run vetting** recomputes in the browser with
  the form values, exactly as it already does for uploaded runs.
- **Local edition only:** drop-folder ingestion/watcher, the loopback import server, SQLite
  store and `/api/*` endpoints. The browser edition makes no `/api/` or `/api/info` calls and
  does not poll.
- **Refresh the snapshot:** run `python build_pages_data.py` (reads the local SQLite store
  through the ingest/exporter/vetting modules and rebuilds `public/static/`), commit
  `public/static/`, and push to `main`. The `.github/workflows/pages.yml` workflow installs
  Node only and deploys `dist/` to Pages. The generator strips local path fields, refuses to
  publish local absolute paths / sensitive fields / non-strict JSON, and never copies raw
  HTML reports, the SQLite DB or logs. No Python runs in CI.
- **Browser QA:** `VITE_STATIC=1 VITE_BASE=./ npm run build:pages` then
  `python tests/qa_onthego_full.py` (or the compatibility entry
  `python tests/qa_static_pages.py`, which now delegates to it). It serves the built `dist` at
  `/piplens/` with a plain local HTTP server and checks upload → IndexedDB, reload persistence,
  browser vetting, all browser-built downloads, snapshot runs, mobile layout and zero `/api/`
  requests. In PowerShell set the env vars first:
  `$env:VITE_STATIC="1"; $env:VITE_BASE="./"; npm run build:pages`. Rebuild normally
  (`npm run build`) to restore the local edition in `dist/`.

### v0.3.0 — report-only Vetting pipeline

- New **Vetting** tab after **Risk** plus read-only `GET/POST /api/runs/{id}/vet`
  and a stdlib-only CLI. The engine (`vetting.py`) needs no new dependency and
  never mutates SQLite.
- **How it works:** `evaluate(run, peer_runs, config)` reads the stored closed
  trades, reported metrics, metadata inputs and stored peer runs. It returns a
  JSON-safe report with seven gates, per-gate metrics, methods and limitations,
  seeded simulation samples, counts and one verdict. Verdict precedence is
  explicit: any `fail` → **REJECT**; otherwise any `insufficient` → **HOLD**;
  only seven passes → **ADVANCE**. ADVANCE is only a candidate for independent
  forward/demo testing — never live approval.
- **Seven gates** (stable ids, baseline first): `baseline` — ≥ `min_trades`
  closed trades, positive reported net and reported PF ≥ `min_profit_factor`
  (positive net with PF `null` means no losing trades and passes the PF test);
  `holdout` — trades sorted by `close_time` then `seq`; for n ≥ 2,
  `holdout_count = max(1, round(n × holdout_pct / 100))`, capped at n − 1 so train
  stays non-empty (minimum-one rule), and the last `holdout_count` form holdout;
  pass if holdout net > 0 and holdout PF ≥ minimum; `noise` — adverse seeded entry/exit price shocks on
  realised trades with `unit_value = abs(profit / raw_move)` (fallback
  `abs(net_profit / raw_move)`, then 0), pass if profitable-path % meets the
  threshold; `random` — each trade's outcome randomly negated with p=0.5 for
  each path, pass only if actual net is strictly above the configured null
  percentile; `delay` — adverse bar-proportional late-fill cost for each
  horizon 1..`delay_bars`, pass if every horizon net > 0; `monte_carlo` — drop
  `round(n × drop_pct / 100)` trades without replacement, bootstrap back to n
  from survivors, pass if profit probability meets the threshold. When every
  trade has a valid `balance_after` and positive pre-trade balance (and a
  positive initial deposit), the resampled payload is the per-trade percentage
  return `net_profit / (balance_after - net_profit)` and each path compounds
  from `initial_deposit` (`equity *= 1 + return`); samples, net, profit
  probability, percentiles, max drawdown and ruin all come from those compounded
  paths. If `balance_after` or the pre-trade balance is missing/invalid for any
  trade, the report sets `risk_basis="fixed_dollar_fallback"`, resamples raw
  `net_profit` dollars additively, and discloses the fallback in the method,
  limitation, UI copy and top-level disclaimer. The normal basis is
  `risk_basis="return_compounded"`;
  `parameter_grid` — base plus distinct stored same-strategy/symbol/timeframe/
  full-date-range peers, deduplicated by canonical `metadata.inputs` JSON,
  excluding the target and target-settings duplicates; pass iff available
  count ≥ `required_grid_size` and profitable-settings % ≥ the threshold. A
  short count is **insufficient/NEED DATA**, never padded with fake peers.
- **Defaults:**
  `holdout_pct=20`, `min_profit_factor=1.20`, `min_trades=30`,
  `noise_paths=100`, `noise_bps=2.0`, `random_paths=1000`,
  `random_beat_pct=95`, `delay_bars=3`, `delay_bps_per_bar=2.0`,
  `monte_carlo_paths=1000`, `monte_carlo_drop_pct=10`,
  `required_grid_size=49`, `required_profitable_pct=100`, `seed=20261223`.
  POST overrides are range-validated (400/422 on bad input); count fields are
  rounded to integers.
- **Exact endpoints:** `GET /api/runs/{run_id}/vet` returns the default-config
  report (404 unknown run); `POST /api/runs/{run_id}/vet` accepts a JSON object
  of config overrides, validates via Pydantic plus the engine, evaluates in a
  threadpool and returns the report without DB mutation. `GET /api/health`
  reports version `0.3.0`.
- **CLI:**
  `python vetting.py <run_id>` prints the verdict and gate summaries;
  `python vetting.py <run_id> --json` emits the full JSON report (no
  NaN/Infinity). Unknown run ids exit 2.
- **Proxy vs missing evidence:** Holdout is a **retrospective trade split**,
  not a genuinely untouched out-of-sample period — the report already includes
  that period. Noise is a **trade-level price-shock proxy**, not a replay of
  bars/ticks, stops or spread regimes. By default Random is a **direction-randomised null
  (report-only proxy)** and does not recreate random entries with the same
  holding times because bars are missing; attaching validated bar-history evidence upgrades that
  gate only to a bar-level random-entry null (not an EA/tick replay). Delay is an **adverse late-fill cost
  proxy**, not actual bar-by-bar fill simulation. Monte Carlo is a
  **bootstrap + skip approximation** that resamples per-trade percentage returns
  and compounds from the initial deposit when the `balance_after` basis is valid
  for every trade; missing/invalid balance data explicitly falls back to fixed
  dollar sampling (`risk_basis="fixed_dollar_fallback"`). It is not tick-level
  and cannot reconstruct intratrade floating equity. Missing/invalid price or side sensitivity falls
  back to zero cost and is disclosed as degraded data; a shock gate cannot pass
  while material sensitivity is missing. Fewer than two trades makes stochastic
  gates insufficient; zero trades still returns seven gates without crashing.
- **How to complete the 49-neighbour gate:** run and ingest at least 49 genuine
  same-strategy/version, same-symbol/timeframe, same full `from_date`/`to_date`
  MT5 reports with distinct `metadata.inputs` (the base counts as setting #1,
  so 48 distinct peers are enough for 49 settings). Re-run vetting. The live
  winner currently has only **3 distinct settings** (base plus uniform 0.074
  and 0.075), all profitable — **3/49, NEED DATA**; nothing is fabricated.
- **Honest limits:** report-only proxies from already-completed backtests by default; no
  bars/ticks or EA logic stored, no true random-entry benchmark unless bar-history evidence is
  attached (and then bar-level only, never an EA/tick replay), no live
  approval. The default live winner **REJECTs**: baseline, holdout, noise,
  random and Monte Carlo pass; the 3-bar late-fill proxy turns negative
  (worst net −$215,980.88); the parameter grid is 3/49 NEED DATA. Passing all
  gates would only earn independent forward/demo testing.

### v0.2.0 — approved Analysis / Risk / Stats parity expansion

- **Analysis:** upgraded dashboard with KPI strip, balance curve, multi-dimensional
  chart wall and time-period scorecard; added **Calendar**, **Insights**, full
  order/trade **List**, and cash/order **Statement** sub-views. Shared date presets
  (Today/Week/Month/Year/All/Custom) and Close/Open-time attribution recalculate
  the panels from the selected trades.
- **Stats:** **Overview, Charts, Open/Closed, Symbol, Direction, Sym+dir, Month,
  Week, Day, Hour, DoW, Strategy** (12 tabs). A global filter (date, lots, symbols,
  side, weekday, magic/model, open hour, comment) feeds every tab and chart.
  Breakdown grids are sortable, CSV-downloadable, printable, and can hand a
  filtered series to the chart view. Strategy supports comment/reason/model tags.
  The **Charts** tab contains all **90** approved presets in 21 families.
- **Risk:** historical daily-return **risk-of-ruin projection** (loss thresholds
  10%–100%), worst day/week/month, deepest valley and loss from outset for
  balance and the closed-deal equity proxy, daily/weekly return histogram and
  loss-frequency tables, and duration-vs-dollar/pips scatters. The original
  Monte Carlo trade-reshuffle model remains available separately.
- **Honest limits:** closed-deal MT5 HTML cannot provide floating P/L, open-position
  size, hourly equity marks or leverage snapshots. Ten charts in the Equity and
  floating P/L family show that data requirement instead of inventing values;
  Open positions is marked unavailable; the equity-risk panel is labelled a
  close-marked proxy. The optional AI view and MAE/MFE were **not** built, as agreed.

The field-level approved scope is in [FEATURE_APPROVAL_SCOPE.md](FEATURE_APPROVAL_SCOPE.md);
verification evidence is recorded in [VERIFICATION.md](VERIFICATION.md).

## 1. Quick start

Open PowerShell in this folder:

```powershell
cd "C:\Users\HP\Documents\deepseek-harness\default-workspace\thai-ninja-master\fxblue-app"
python -m pip install -r requirements.txt
npm install

# terminal 1 — local API on http://127.0.0.1:8000
npm run api

# terminal 2 — Vite dev server on http://127.0.0.1:5173 (proxies /api)
npm run dev
```

Open **http://127.0.0.1:5173**. The store already contains the sample report
and several comparison runs.

Single-process production mode (after `npm run build`):

```powershell
npm run build
python server.py --port 8000
# open http://127.0.0.1:8000 — API + built SPA from the same local origin
```

If esbuild reports a temp-file permission issue on Windows, point `TEMP`/`TMP`
at a writable folder: `$env:TEMP="$PWD\.tmp"; $env:TMP=$env:TEMP`.

## 2. Full folder layout

```text
fxblue-app/
  ingest_mt5.py            parser + round-trip engine + SQLite/JSON store
  vetting.py               stdlib seven-gate report-only vetting engine + CLI
  exporter.py              styled four-sheet XLSX + CSV writers
  server.py                FastAPI local server (API + optional built UI)
  watch_reports.py         watchdog drop-folder watcher
  requirements.txt
  package.json / vite.config.ts / tailwind.config.js / tsconfig.json
  mt5_reports/             DROP FOLDER — put new MT5 reports here
    sample_mt5_report.html  (real winning MT5 Strategy Tester report, 5.2 MB)
    TN_v111_uniform075_full.html
    TN_v111_uniform074_full.html
    TN_v112_hourly_review_full.html
  src/
    App.tsx                 header, run selector, six-tab navigation, upload
    lib.ts                  types/formatting helpers
    components/Overview.tsx  performance chart, summary cards, trade ledger
    components/Analysis.tsx  symbol, direction, hour, weekday, duration
    components/Stats.tsx     monthly matrix, scorecards, distribution
    components/Risk.tsx      drawdowns, ratios, client Monte Carlo
    components/Vetting.tsx   report-only gates, parameter panel, histograms, peers
    components/Widgets.tsx   four shareable widgets + standalone mode
    components/ExcelTab.tsx  export buttons, drop-folder info, upload
  data/
    backtests.sqlite        canonical SQLite store
    backtests/*.json        structured mirror for each run
  exports/                  pre-generated XLSX and CSV files per run
  screenshots/              browser QA screenshots
  tests/
    make_fixtures.py        CSV/XML round-trip tests
    test_vetting.py         stdlib unittest engine + read-only API contract tests
    qa_vetting.py           Playwright desktop/mobile/production Vetting QA
    fixtures/*.csv|xml
```

The pre-generated exports for the sample winner are in `exports/`:
`tn-master-rebuild-v1-11-sample-mt5-report-5e4449.xlsx` and the companion CSVs.

## 3. MT5 report ingestion — exact commands

### Whenever I generate a new MT5 backtest for you

I will run at the end of every `tools/run_tester.py` backtest automatically:

```powershell
python "C:\Users\HP\Documents\deepseek-harness\default-workspace\thai-ninja-master\fxblue-app\ingest_mt5.py" "<absolute path to generated report.htm>"
```

`thai-ninja-master/tools/run_tester.py` now has that hook built in — after the
report file is written it calls `fxblue-app/ingest_mt5.py`; the app's 6-second
run-list poll picks the new run up and it appears in the **Backtest run
selector**.

With a friendly name:

```powershell
python ingest_mt5.py "C:\...\TN_v111_full.htm" --name "Thai Ninja v1.11 — winner" --force
```

Re-ingest the whole drop-folder: `python ingest_mt5.py --rescan --force`.
Same SHA-256 is skipped automatically unless `--force`.

### Automatic folder watcher

```powershell
cd "C:\Users\HP\Documents\deepseek-harness\default-workspace\thai-ninja-master\fxblue-app"
python watch_reports.py
```

Drop any supported report into:

**`C:\Users\HP\Documents\deepseek-harness\default-workspace\thai-ninja-master\fxblue-app\mt5_reports\`**

The watchdog handler debounces file-creation events, waits for the copy to
settle, then parses, calculates every metric, saves SQLite + JSON, writes
exports, and the browser run list refreshes within ~6 s. No restart needed.

### Supported formats

| Format | Support |
|---|---|
| `.html` / `.htm` | Native MT5 Strategy Tester HTML report (UTF-16/UTF-8). Reads Expert, Symbol, Period/dates, Broker server, Build, Initial Deposit, Currency, Leverage, History Quality, Modelling quality, all inputs, summary metrics, Orders and Deals tables. |
| `.xml` | Generic MT5-style order/deal XML: repeating `<order>` / `<deal>` elements with attributes or child fields; `position_id` supported. |
| `.csv` | MT5-style Orders + Deals sections, or a plain deal export with a header row. Delimiters `, ; tab |` auto-detected. |

Parser pipeline:
1. Read report (UTF-16/UTF-8 detection, BeautifulSoup/lxml for HTML; csv; ElementTree).
2. Normalise MT5 Orders (`pending ticket/type/lots/price/SL/TP/state`) and Deals
   (`deal id, time, direction in/out, type buy/sell, volume, price, commission,
   swap, profit, balance, comment, optional position_id`).
3. Pair opening and closing deals into closed round trips:
   - If `position_id` exists, group in/out deals by position id (handles hedging,
     scale-in/netting partial fills by volume-weighted entry and summed profit).
   - Native HTML hedging reports have no position id: match each `out` to the
     unmatched opposite `in` with same symbol/volume and the implied entry price
     from reported profit and contract size (XAUUSD=100 oz/lot). If one-to-one
     matching is impossible, FIFO lot consumption is used as netting fallback.
4. Emit trades with Ticket, Deal IDs, Open/Close time, Symbol, Buy/Sell,
   Volume/Lots, Open/Close price, SL/TP, Commission, Swap, Profit, Net profit,
   Pips/Points, duration (seconds/minutes), running balance, model, exit reason.
5. Compute summary metrics, calendar returns, breakdown arrays and chart series
   and persist.

**Validated round trips:** the sample HTML yields **1,101 closed trades** and
net profit **$870,322.98**. The regenerated CSV (profit-implied hedging match)
and position-id XML each reproduce the same 1,101 trades and net — run:
`python tests/make_fixtures.py`.

## 4. What each tab does

### Overview
- Top header: strategy name, initial deposit, balance, equity, net profit,
  total return %, profit factor, max equity DD %, win-rate/trades, run selector.
- 10 summary cards: total/monthly/weekly return, net profit, trades, win rate,
  PF, expectancy, max equity DD, max balance DD (with deepest relative note).
- Interactive main performance chart:
  - **Balance & Equity Curve**
  - **Floating Drawdown ($ on left axis, % on right)**
  - **Cumulative Pips / Return %** (dual axes)
  - X-axis switch: **Time** ↔ **Trade #**
  - Log/Linear Y toggle for the growth curve.
- Searchable/sortable/paginated closed-trade ledger with all paired MT5 deal
  fields and running balance. Search covers every field; sort by clicking any
  column; page size 10/25/50/100.

### Analysis
- Instrument breakdown (trades, long/short counts, win %, net profit, pips, PF).
- Execution model/setup split (Blade, Lotus, Storm, Shadow, Phantom).
- Direction cards: long vs short (trades, win rate, avg win, avg loss, PF, net).
- Entry-hour chart (P&L bars + win-rate line) and 24-hour net-P&L / win-rate
  heatmap.
- Weekday chart + table (Mon–Fri).
- Holding-time scatter (log duration vs net P&L) and duration buckets
  `<5m`, `5m–1h`, `1h–4h`, `4h–24h`, `>24h`.

### Stats
- FXBlue-style monthly × yearly return matrix (Jan–Dec + YTD) showing % and $
  per month; annual performance table.
- Granular scorecard: gross profit/loss, commissions, swaps, average win/loss
  $ and pips, payoff ratio, largest win/loss with timestamp and pips, max
  consecutive wins/losses and max $ streak, average trades/day/week/month,
  average lots, average duration.
- Trade P&L distribution histogram and exit/model footprint.

### Risk
- Max balance DD (amount + %), max equity DD (reported by MT5), average
  drawdown, longest drawdown recovery days/trades, deepest relative decline.
- Ratios: Sharpe (report figure), Sortino, Calmar/MAR, standard deviation of
  trade returns, recovery factor, Z-score of streaks, AHPR, GHPR, CAGR, payoff.
- Major peak→trough→recovery episode table.
- **Monte Carlo** — interactive in-browser remapping of the realised trade
  returns: 1,000 / 2,000 / 5,000 shuffled paths, 5th/50th/95th percentile
  intratrade equity curves, 5th/50th/95th terminal balances, and risk-of-ruin
  probability at 0.5 / 1 / 2 / 3 / 5% risk-per-trade (1,500 permutations per
  level; ruin = equity ≤50% of starting capital). Reshuffle button gives a new
  seeded permutation.

### Vetting
- Report-only seven-gate screen after Risk: baseline viability, retrospective
  chronological holdout, price-shock proxy, direction-randomised null,
  late-fill cost proxy, Monte Carlo skip+resample and the stored parameter
  neighbourhood. Shows verdict/counts, seed-sample distributions, gate methods
  and limits, peer settings, and explicit "What this does not prove" caveats.
  POST config edits/re-run and JSON download are in the tab. The local edition posts the
  form to the API; the hosted browser edition evaluates the same TS engine in the page
  (browser PRNG, same gates/statuses) and downloads JSON client-side. See the v0.3.0
  section above for formulas, defaults, endpoints and completion steps.

### Widgets
- Four standalone cards: **Mini Equity Curve**, **Key Stats Badge**,
  **Monthly Return Strip**, **Risk Gauge**.
- **Copy URL** — local standalone URL like
  `http://127.0.0.1:5173/?run=<id>&widget=equity` opens a clean card-only page.
- **Camera button** — html2canvas PNG snapshot download named
  `piplens-<kind>-<run>.png`.
- Open-in-new-tab button; all follow the selected run.

### Excel
- **Download Excel workbook (.xlsx)** — four styled sheets:
  1. `Summary Metrics` — metadata + 50 core/drawdown/risk metrics
  2. `Monthly Returns` — year/month/net/return%/trades/wins/win%/balances
  3. `Symbol Breakdown` — trades, long/short, wins/losses, net, pips, PF, gross
  4. `Full Cleaned Trade List` — all trades, all fields, running balance.
  The local Python exporter styles the workbook (frozen header, filters, number
  formats). The hosted browser edition builds the same four sheets, rows and data
  on-device with SheetJS (unstyled, larger file), and its CSV bytes match the
  Python exporter.
- **Download trades CSV**, plus Summary CSV / Monthly CSV / Symbol CSV links.
- Import-now upload button and drop-folder command reference (local edition only).
  Local mode posts the raw file to `/api/import`; in the hosted browser edition the
  same button parses in the page with the shared import flow and saves the payload to
  this browser's IndexedDB. The drop-folder/watcher panel is not shown there.

## 5. Local API

FastAPI at `http://127.0.0.1:8000`, docs at `/docs`:

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/health` | service/version/run count |
| GET | `/api/info` | report folder + ingest/watcher commands |
| GET | `/api/runs` | selector summaries |
| GET | `/api/runs/{id}` | full payload: metadata, metrics, trades, orders, deals, curves |
| GET | `/api/runs/{id}/vet` | read-only default-config seven-gate vetting report; 404 unknown run |
| POST | `/api/runs/{id}/vet` | read-only vetting report with validated JSON config overrides |
| GET | `/api/runs/{id}/export.xlsx` | workbook download |
| GET | `/api/runs/{id}/export.csv?view=trades|summary|monthly|symbols` | CSV download |
| POST | `/api/import?filename=report.html` | raw body save + ingest |

Storage: SQLite `data/backtests.sqlite` (`runs` payload JSON, `source_files`
SHA-256 index) and mirror JSON `data/backtests/<id>.json`. Switching runs is an
instant SQLite read; no re-parsing on selection.

## 6. Method notes / honest limits

- **Equity curve**: MT5 Strategy Tester HTML exposes only closed-deal balances,
  not tick-level floating equity. Both Balance and Equity lines are marked at
  closed-deal timestamps; equity is an opening/closing-balance proxy. Max
  floating equity drawdown is taken from MT5's report summary (e.g. 16.27% /
  $33,340 for the winner). This is stated directly under the chart.
- **Drawdown nuance**: MT5's "Balance Drawdown Maximal" selects the largest
  dollar peak-to-trough drop (winner $22,183.61 / 45.62%). The underwater
  curve additionally shows the deepest relative peak-to-trough percentage
  (64.45% in early 2023). Both are deliberately labelled.
- **Sharpe / recovery**: displayed from MT5's native report summary. Sortino,
  Calmar, Z-score, AHPR/GHPR, std-dev are derived from the closed-trade returns.
  Values are in-sample descriptive statistics.
- **Pips**: inferred from price decimals; gold (2-decimal price) uses 1 pip =
  0.1 price units = 10 points. Pips are informative, while dollar P&L is the
  authoritative realised result.
- **XML/CSV**: MT5 has no single universal XML export; parser accepts
  MT5-style `<order>`/`<deal>` elements and position ids. Fixture tests confirm
  exact 1,101-trade reconstruction from both generated formats.
- **Backtest vs live**: fees, slippage, swap/financing, order rejects and
  liquidity may differ live. This app is an analytics viewer, not a signal or
  execution system. The winner is in-sample tuned.

## 7. Reference notes

Public unauthenticated FXBlue example pages were read via the text mirror at
`https://r.jina.ai/https://www.fxblue.com/users/example` because direct fetch
returned HTTP 403. Observed public IA: top navigation Analytics with Overview,
Analysis, Stats, Risk, Widgets, Portfolio; Widgets page offers Dynamic Charts
(cumulative profit), Banners, RSS and JavaScript embeds. The local app adapts
the useful statement concepts to a local MT5 backtest workflow and adds the
requested backtest-only Analytics surfaces (Stats, Risk, Monte Carlo, Excel).
No FX Blue branding/assets/code are included.
