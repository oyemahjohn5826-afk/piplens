# PipLens v0.3.0 Vetting Pipeline Implementation Plan

> **For agentic workers:** execute inline, task by task. Steps use checkbox syntax. The design is the user-approved brief from the lead; do not substitute a different architecture.

**Goal:** Add a report-only, seven-gate robustness screen for a stored MT5 run, exposed through a pure-stdlib engine, FastAPI endpoints, and a responsive Vetting tab.

**Architecture:** `vetting.py` owns config validation, seeded report-only proxies, verdict aggregation and store loading. FastAPI wraps it read-only. `src/components/Vetting.tsx` renders the report with recharts histograms. Existing data and dependencies stay untouched; the 49-parameter gate never fabricates peers.

**Tech Stack:** Python 3.13 stdlib engine + `unittest`; FastAPI/Pydantic already installed; React 19 + TypeScript + recharts + lucide-react already installed; Playwright Python QA.

**Spec:** Lead's v0.3.0 agreed design (this plan's source); research note `docs/VETTING_VIDEO_IDEAS.md` is read-only.

## Global constraints

- No new dependency. Engine randomness is seeded and JSON contains no NaN/Infinity.
- Back up every pre-existing changed file under `backups/v0.2.0-pre-vetting/` first.
- Statuses are exactly `pass`, `fail`, `insufficient`; verdict is `ADVANCE` only when all seven pass, `HOLD` for any insufficient with no fail, otherwise `REJECT`.
- Never imply live approval or bar/tick simulation. Do not edit the video research note.

## Review focus

- Missing price/side sensitivity must never silently create a passing shock gate.
- Fewer than two trades must not crash stochastic gates; zero-trade runs must still return seven gates.
- Duplicate inputs, key-order-only differences, and the target's own settings must not inflate the parameter count.
- Holdout ties in close time must use `seq`; both splits must be nonempty.
- A configured random beat percentile other than 95 is the threshold used by both the random gate and its label.

### Task 1: Engine and unit/API contract tests

**Files:** create `vetting.py`, `tests/test_vetting.py`.

**Interfaces produced:** `DEFAULT_CONFIG`, `validate_config(overrides) -> dict`, `evaluate(run, peer_runs, config=None) -> dict`, `load_vetting_report(run_id, overrides=None) -> dict | None`, CLI `python vetting.py <run_id> [--json]`.

- [ ] Write synthetic report fixtures and failing tests for baseline/PF/min trades, sorted holdout, seeded noise/delay formulas, random p95 strictness, Monte Carlo determinism/drop/resample/tails, parameter dedupe and insufficient/fail/pass, zero/tiny runs, strict JSON and verdict precedence.
- [ ] Run `python -m unittest tests.test_vetting -v`; confirm failures are missing engine behavior.
- [ ] Implement the engine: canonical config, four-proxy gates with structured metrics, sanitised JSON, store helper and CLI.
- [ ] Add API tests using a temporary SQLite path (monkeypatch `ingest_mt5.DB_PATH`) for GET default, POST override/report-only, 4xx bad config, 404 unknown; run tests green.

### Task 2: API/version wiring

**Files:** modify `server.py`, `package.json`, `package-lock.json`.

- [ ] Add `GET/POST /api/runs/{run_id}/vet`; POST validates Pydantic overrides, calls the engine via threadpool, reports only. GET default config. Bump API/package/root lock version to `0.3.0`.
- [ ] Run `python -m py_compile vetting.py server.py` and API tests green.

### Task 3: Vetting UI

**Files:** create `src/components/Vetting.tsx`; modify `src/lib.ts`, `src/App.tsx`, `src/styles.css`.

- [ ] Extend `TabKey` with `vetting`, add Risk-adjacent tab with `ShieldCheck`, render component and bump footer to `0.3.0`.
- [ ] Build report loading, editable numeric parameter panel, POST apply, reset, JSON Blob download, verdict/integrity/metrics row, seven expandable gate cards, peer table and two real-sample recharts histograms, caveats and next steps. Responsive at 390px.
- [ ] Run `npm run types` and `npm run build`.

### Task 4: Browser QA and docs

**Files:** create `tests/qa_vetting.py`; modify `README.md`, `VERIFICATION.md`.

- [ ] Write Playwright QA: winner Vetting URL, seven gates/verdict/labels/metrics, holdout 25 POST changes report, valid JSON download, desktop + 390px screenshots, no overflow/console/page errors, production 8000 render.
- [ ] Build, run Python compile + unit/API suite, Vetting QA, `tests/qa_risk_final.py`, and Overview smoke. Restart only the API on 8000; do not stop Vite/watchdog.
- [ ] Record only fresh passing evidence in `VERIFICATION.md` and README v0.3.0 section; report winner gate results and limitations to the lead.
