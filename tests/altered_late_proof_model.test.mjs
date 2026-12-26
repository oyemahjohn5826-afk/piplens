// Unit tests for altered-history and late-fill evidence: strict parsing, storage,
// gate overrides (noise / delay) and the keyed Vetting caveats.
// Run: node --test tests/altered_late_proof_model.test.mjs   (Node 26 strips TypeScript types)
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  ALTERED_HISTORY_SCHEMA, LATE_FILL_SCHEMA, MAX_ALTERED_PROOF_CHARS, MAX_LATE_FILL_PROOF_CHARS,
  alteredProofStorageKey, applyAlteredGate, applyBarGate, applyLateFillGate, applyProofGate,
  deriveAlteredGate, deriveBarGate, deriveLateFillGate, deriveVettingCaveats, lateFillProofStorageKey,
  loadStoredAlteredProof, loadStoredLateFillProof, parseAlteredHistory, parseBarBenchmark,
  parseLateFillEvidence, parseProofManifest, removeStoredAlteredProof, removeStoredLateFillProof,
  storeAlteredProofText, storeLateFillProofText,
} from '../src/proofModel.ts'

const ALTERED_PATH = new URL('../proof/results/hydra-altered-history/altered_evidence.json', import.meta.url)
const LATE_PATH = new URL('../proof/results/hydra-late-fill/late_fill_evidence.json', import.meta.url)
const BAR_PATH = new URL('../proof/results/hydra-bar-benchmark/bar_evidence.json', import.meta.url)
const MANIFEST_PATH = new URL('../proof/results/smoke-2025-05-01_2025-05-08/manifest.json', import.meta.url)
const ALTERED_TEXT = readFileSync(ALTERED_PATH, 'utf8')
const LATE_TEXT = readFileSync(LATE_PATH, 'utf8')
const realAlteredRaw = () => JSON.parse(ALTERED_TEXT)
const realLateRaw = () => JSON.parse(LATE_TEXT)
const textOf = (raw) => JSON.stringify(raw)

const GATE_IDS = ['baseline', 'holdout', 'noise', 'random', 'delay', 'monte_carlo', 'parameter_grid']
function withCounts(report) {
  const copy = structuredClone(report)
  copy.passed = copy.gates.filter(g => g.status === 'pass').length
  copy.failed = copy.gates.filter(g => g.status === 'fail').length
  copy.insufficient = copy.gates.filter(g => g.status === 'insufficient').length
  copy.verdict = copy.failed > 0 ? 'REJECT' : copy.insufficient > 0 ? 'HOLD' : 'ADVANCE'
  return copy
}
function buildReport({ noise = 'insufficient', random = 'pass', delay = 'fail', parameter_grid = 'insufficient', ...overrides } = {}) {
  const statuses = {
    baseline: 'pass', holdout: 'pass', noise, random, delay, monte_carlo: 'pass', parameter_grid, ...overrides,
  }
  const report = {
    version: 'test', generated_at: '2026-12-26T00:00:00+00:00', verdict: 'HOLD', passed: 0, failed: 0, insufficient: 0, total: 7,
    config: { required_grid_size: 49, required_profitable_pct: 100 },
    run: { id: 'hydra-run', name: 'Hydra', strategy: 'HydraBreakoutScalperRebuild', symbol: 'XAUUSD', timeframe: 'M30', from_date: '2023-11-01', to_date: '2026-12-01' },
    gates: GATE_IDS.map((id, i) => ({
      id, number: i + 1, title: `old ${id}`, subtitle: `old subtitle ${id}`, status: statuses[id],
      summary: `old summary ${id}`, limitation: `old limitation ${id}`, method: `old method ${id}`,
      metrics: [{ label: 'Old metric', value: 1, unit: '', format: 'integer' }],
      samples: [1, 2, 3], paths: 3, worst: 7, sensitivity_coverage_pct: 99.9,
      rows: id === 'delay' ? [{ bars: 1, net: 1, profitable: true }, { bars: 2, net: 2, profitable: true }, { bars: 3, net: -3, profitable: false }] : undefined,
      base: { id: 'base', name: 'base', net: 1, profit_factor: 1, trades: 1 },
      actual: 5, p95: 2, percentile_rank: 50, beat_pct: 95,
    })),
    evidence_level: 'report-only', disclaimer: 'old', next_steps: [],
  }
  return withCounts(report)
}
const metric = (view, label) => view.metrics.find(m => m.label === label)

/** Recompute the altered summary block from path_results so we can build a legitimate pass fixture. */
function recomputeAltered(raw) {
  const nets = raw.path_results.map(r => r.net_profit)
  const sorted = [...nets].sort((a, b) => a - b)
  const n = nets.length
  const median = n % 2 ? sorted[(n - 1) / 2] : (sorted[n / 2 - 1] + sorted[n / 2]) / 2
  const profitable = nets.filter(v => v > 0).length
  const pct = Math.round((100 * profitable / n) * 100) / 100
  raw.paths = n
  raw.profitable_count = profitable
  raw.profitable_pct = pct
  raw.worst_net = Math.round(sorted[0] * 100) / 100
  raw.median_net = Math.round(median * 100) / 100
  raw.best_net = Math.round(sorted[n - 1] * 100) / 100
  raw.pass = (100 * profitable / n) >= raw.required_profitable_pct
  return raw
}
function alteredPassRaw() {
  const raw = realAlteredRaw()
  raw.path_results.forEach((row, index) => { row.net_profit = Math.abs(row.net_profit) + 1 + index })
  return recomputeAltered(raw)
}
function lateFailRaw() {
  const raw = realLateRaw()
  const row = raw.results[2]
  row.net_profit = -5
  row.gross_loss = -5 - row.gross_profit
  raw.per_delay['3'] = { ...row }
  raw.criteria.per_delay_net_positive['3'] = false
  raw.criteria.delays_all_net_positive = false
  raw.criteria.pass = false
  raw.pass = false
  return raw
}
const memStorage = () => {
  const data = new Map()
  return {
    data,
    getItem: k => data.get(k) ?? null,
    setItem: (k, v) => data.set(k, v),
    removeItem: k => data.delete(k),
  }
}

test('real altered-history evidence parses, keeps only safe normalised values and carries the real numbers', () => {
  const raw = realAlteredRaw()
  const m = parseAlteredHistory(ALTERED_TEXT)
  assert.equal(m.schema, ALTERED_HISTORY_SCHEMA)
  assert.equal(m.paths, 100)
  assert.equal(m.profitable_count, 93)
  assert.equal(m.profitable_pct, 93)
  assert.equal(m.required_profitable_pct, 100)
  assert.equal(m.pass, false)
  assert.equal(m.worst_net, -129.61)
  assert.equal(m.median_net, 145.49)
  assert.equal(m.best_net, 922.23)
  assert.equal(m.seed, 20261226)
  assert.deepEqual(m.window, { from_date: '2025-05-01', to_date: '2025-05-08' })
  assert.equal(m.pathResults.length, 100)
  assert.equal(m.pathResults[0].net_profit, raw.path_results[0].net_profit)
  assert.equal(m.pathResults[0].path, 0)
  assert.match(m.alteration.method, /day-anchored stationary block bootstrap/i)
  assert.match(m.alteration.description, /log open->close return/i)
  assert.deepEqual(m.alteration.altered_timeframes, ['M1'])
  assert.deepEqual(m.alteration.unaltered_timeframes, ['M15', 'H1', 'H4', 'D1'])
  assert.equal(m.scope.length, raw.scope.length)
  assert.ok(m.base && m.base.net_profit === 69.37 && m.base.trades === 95 && m.base.profit_factor === 1.32)
  const serialized = JSON.stringify(m)
  assert.ok(!serialized.includes('C:\\\\') && !serialized.includes('Users\\\\'), 'normalised model must not carry local filesystem paths')
  assert.ok(!serialized.includes('hydra-breakout-scalper'), 'bars.dir must not leak into the normalised model')
  assert.ok(!('dir' in m) && !('path' in m.alteration), 'raw local path fields are not carried')
})

test('altered-history evidence rejects schema, count, statistic, pass-flag and truncated-path tampering', () => {
  const badSchema = realAlteredRaw(); badSchema.schema = 'piplens.proof.altered_history/2'
  assert.throws(() => parseAlteredHistory(textOf(badSchema)), /schema.*expected/i)
  assert.throws(() => parseAlteredHistory('{"schema":'), /not valid JSON/i)
  assert.throws(() => parseAlteredHistory('[]'), /must be a JSON object/i)

  const badCount = realAlteredRaw(); badCount.profitable_count = 94
  assert.throws(() => parseAlteredHistory(textOf(badCount)), /profitable_count.*inconsistent/i)
  const badPct = realAlteredRaw(); badPct.profitable_pct = 94
  assert.throws(() => parseAlteredHistory(textOf(badPct)), /profitable_pct.*inconsistent/i)
  const badWorst = realAlteredRaw(); badWorst.worst_net = -100
  assert.throws(() => parseAlteredHistory(textOf(badWorst)), /worst_net.*inconsistent/i)
  const badBest = realAlteredRaw(); badBest.best_net = 1
  assert.throws(() => parseAlteredHistory(textOf(badBest)), /best_net.*inconsistent/i)
  const badPass = realAlteredRaw(); badPass.pass = true
  assert.throws(() => parseAlteredHistory(textOf(badPass)), /pass flag is inconsistent/i)
  const badPassDown = alteredPassRaw(); badPassDown.pass = false
  assert.throws(() => parseAlteredHistory(textOf(badPassDown)), /pass flag is inconsistent/i)
  const badRequired = realAlteredRaw(); badRequired.required_profitable_pct = 0
  assert.throws(() => parseAlteredHistory(textOf(badRequired)), /required_profitable_pct/i)

  const truncated = realAlteredRaw(); truncated.path_results.pop()
  assert.throws(() => parseAlteredHistory(textOf(truncated)), /does not match its path_results|truncated/i)
  const wrongPath = realAlteredRaw(); wrongPath.path_results[3].path = 4
  assert.throws(() => parseAlteredHistory(textOf(wrongPath)), /path.*must be 3|complete and in order/i)
  const badNet = realAlteredRaw(); badNet.path_results[1].net_profit = 'lots'
  assert.throws(() => parseAlteredHistory(textOf(badNet)), /net_profit.*finite number/i)
})

test('altered-history evidence rejects non-finite numbers, oversized files and is strictly gated', () => {
  const nonFinite = ALTERED_TEXT.replace('"worst_net": -129.61', '"worst_net": 1e999')
  assert.notEqual(nonFinite, ALTERED_TEXT)
  assert.throws(() => parseAlteredHistory(nonFinite), /non-finite/i)
  assert.throws(() => parseAlteredHistory(' '.repeat(MAX_ALTERED_PROOF_CHARS + 1)), /too large/i)
  const passing = parseAlteredHistory(textOf(alteredPassRaw()))
  assert.equal(passing.pass, true)
  assert.equal(passing.profitable_count, 100)
})

test('deriveAlteredGate describes the real FAIL with exact counts, worst/median/best and honest limits', () => {
  const m = parseAlteredHistory(ALTERED_TEXT)
  const view = deriveAlteredGate(m)
  assert.equal(view.status, 'fail')
  assert.equal(view.pass, false)
  assert.equal(view.title, 'Altered-history replay')
  assert.equal(view.summary, '93/100 altered M1 histories profitable (93.00%); required 100% → FAIL; worst −$129.61.')
  assert.equal(metric(view, 'Profitable histories').value, '93 / 100')
  assert.equal(metric(view, 'Profitable %').value, 93)
  assert.equal(metric(view, 'Required profitable %').value, 100)
  assert.equal(metric(view, 'Worst net').value, '−$129.61')
  assert.equal(metric(view, 'Median net').value, '+$145.49')
  assert.equal(metric(view, 'Best net').value, '+$922.23')
  assert.equal(metric(view, 'Paths').value, 100)
  assert.match(view.limitation, /parity-tested HYDRA engine/i)
  assert.match(view.limitation, /only M1 was altered/i)
  assert.match(view.limitation, /M15\/H1\/H4\/D1 pivot bars stayed original/i)
  assert.match(view.limitation, /one week/i)
  assert.match(view.limitation, /not out-of-sample/i)
  assert.match(view.limitation, /one alteration model/i)
  assert.match(view.method, /day-anchored stationary block bootstrap/i)
  assert.match(view.caveat, /not full tick replay/i)
  assert.match(view.caveat, /higher-timeframe pivot bars stayed original/i)
  assert.match(view.caveat, /not out-of-sample/i)
  assert.ok(!view.caveat.toLowerCase().includes('bar/tick replay solved'))

  const passView = deriveAlteredGate(parseAlteredHistory(textOf(alteredPassRaw())))
  assert.equal(passView.status, 'pass')
  assert.match(passView.summary, /^100\/100 altered M1 histories profitable \(100\.00%\); required 100% → PASS;/)
})

test('applyAlteredGate overrides only noise and recomputes counts/verdict without mutating the input', () => {
  const report = buildReport()
  const snapshot = structuredClone(report)
  const m = parseAlteredHistory(ALTERED_TEXT)
  const out = applyAlteredGate(report, m)
  assert.deepEqual(report, snapshot, 'input report must not be mutated')
  assert.equal(out.gates.length, 7)
  const noise = out.gates.find(g => g.id === 'noise')
  assert.equal(noise.status, 'fail')
  assert.equal(noise.title, 'Altered-history replay')
  assert.equal(noise.subtitle.startsWith('Altered M1 history replay'), true)
  assert.equal(noise.summary, '93/100 altered M1 histories profitable (93.00%); required 100% → FAIL; worst −$129.61.')
  assert.equal(noise.altered_proof_mode, true)
  assert.equal(noise.worst, -129.61)
  assert.equal(noise.paths, 100)
  assert.equal(noise.profitable_count, 93)
  assert.equal(noise.samples.length, 100)
  assert.deepEqual(noise.metrics, deriveAlteredGate(m).metrics)
  for (const id of ['baseline', 'holdout', 'random', 'delay', 'monte_carlo', 'parameter_grid']) {
    assert.deepEqual(out.gates.find(g => g.id === id), snapshot.gates.find(g => g.id === id), `${id} must be untouched`)
  }
  assert.deepEqual({ passed: out.passed, failed: out.failed, insufficient: out.insufficient, verdict: out.verdict },
    { passed: 4, failed: 2, insufficient: 1, verdict: 'REJECT' })
  assert.equal(out.total, 7)
  assert.equal(out.evidence_level, report.evidence_level)
})

test('real late-fill evidence parses with delay rows, oracle base reference, criteria and counters; no local paths leak', () => {
  const raw = realLateRaw()
  const m = parseLateFillEvidence(LATE_TEXT)
  assert.equal(m.schema, LATE_FILL_SCHEMA)
  assert.deepEqual(m.delays, [1, 2, 3])
  assert.deepEqual(m.results.map(r => [r.delay_bars, r.trades, r.net_profit, r.profit_factor]), [
    [1, 96, 43.42, 1.19], [2, 95, 46.02, 1.22], [3, 91, 41.47, 1.18],
  ])
  assert.deepEqual(m.results.map(r => r.win_rate_pct), [47.92, 49.47, 53.85])
  assert.deepEqual(m.results.map(r => r.max_drawdown), [104.8, 82.64, 106.74])
  assert.deepEqual(m.results.map(r => [r.gap_through_fills, r.trigger_price_fills]), [[12, 84], [9, 86], [7, 84]])
  assert.deepEqual(m.results.map(r => r.missed_before_eligible), [0, 0, 0])
  assert.deepEqual(m.results.map(r => r.rejected_at_placement), [1363, 1364, 1364])
  assert.equal(m.base.trades, 95)
  assert.equal(m.base.net_profit, 69.37)
  assert.equal(m.base.profit_factor, 1.32)
  assert.equal(m.base_reference.ok, true)
  assert.deepEqual(m.base_reference.diffs, [])
  assert.equal(m.base_reference.expected.net_profit, 69.37)
  assert.equal(m.pass, true)
  assert.equal(m.methods.length, raw.methods.length)
  assert.equal(m.limitations.length, raw.limitations.length)
  assert.match(m.latency_model.entry_fill_rule, /first eligible check/i)
  assert.match(m.latency_model.exits, /NOT delayed/i)
  assert.deepEqual(m.window, { from_date: '2025-05-01', to_date: '2025-05-08' })
  const serialized = JSON.stringify(m)
  assert.ok(!serialized.includes('hydra-breakout-scalper') && !serialized.includes('C:\\\\'), 'no local filesystem path in the normalised late-fill model')
  assert.ok(!serialized.includes('_data'), 'bars.dir must not be carried')
})

test('late-fill evidence rejects wrong schema, missing delays, non-finite numbers, lied pass flags, counter and base-reference tampering', () => {
  const badSchema = realLateRaw(); badSchema.schema = 'piplens.proof.late_fill/2'
  assert.throws(() => parseLateFillEvidence(textOf(badSchema)), /schema.*expected/i)
  assert.throws(() => parseLateFillEvidence('{nope'), /not valid JSON/i)

  const missingDelay = realLateRaw()
  missingDelay.delays = [1, 3]
  missingDelay.results = missingDelay.results.filter(r => r.delay_bars !== 2)
  delete missingDelay.per_delay['2']
  missingDelay.criteria.per_delay_net_positive = { 1: true, 3: true }
  assert.throws(() => parseLateFillEvidence(textOf(missingDelay)), /delays must include 1, 2 and 3/i)

  const truncated = realLateRaw(); truncated.results.pop()
  assert.throws(() => parseLateFillEvidence(textOf(truncated)), /one row per delay|does not match/i)

  const badPass = realLateRaw(); badPass.pass = false
  assert.throws(() => parseLateFillEvidence(textOf(badPass)), /pass flag is inconsistent/i)
  const badCriteriaPass = realLateRaw(); badCriteriaPass.criteria.pass = false
  assert.throws(() => parseLateFillEvidence(textOf(badCriteriaPass)), /pass flag is inconsistent/i)
  const liedPass = lateFailRaw(); liedPass.pass = true; liedPass.criteria.pass = true
  assert.throws(() => parseLateFillEvidence(textOf(liedPass)), /pass flag is inconsistent/i)
  const badAllPos = realLateRaw(); badAllPos.criteria.delays_all_net_positive = false
  assert.throws(() => parseLateFillEvidence(textOf(badAllPos)), /delays_all_net_positive.*inconsistent/i)
  const badPerDelayPos = realLateRaw(); badPerDelayPos.criteria.per_delay_net_positive['2'] = false
  assert.throws(() => parseLateFillEvidence(textOf(badPerDelayPos)), /per_delay_net_positive.*inconsistent/i)

  const nonFinite = LATE_TEXT.replace('"net_profit": 43.42', '"net_profit": 1e999')
  assert.notEqual(nonFinite, LATE_TEXT)
  assert.throws(() => parseLateFillEvidence(nonFinite), /non-finite/i)
  assert.throws(() => parseLateFillEvidence(' '.repeat(MAX_LATE_FILL_PROOF_CHARS + 1)), /too large/i)

  const badCounter = realLateRaw(); badCounter.results[0].filled_orders = 95
  assert.throws(() => parseLateFillEvidence(textOf(badCounter)), /counter|inconsistent/i)
  const badAccounting = realLateRaw(); badAccounting.results[1].pending_orders_placed = 213
  assert.throws(() => parseLateFillEvidence(textOf(badAccounting)), /inconsistent/i)
  const badGap = realLateRaw(); badGap.results[0].gap_through_fills = 11
  assert.throws(() => parseLateFillEvidence(textOf(badGap)), /inconsistent/i)
  const badBase = realLateRaw(); badBase.base.trades = 90
  assert.throws(() => parseLateFillEvidence(textOf(badBase)), /base[ _]reference|oracle/i)
  const badExpected = realLateRaw(); badExpected.base_reference.expected.net_profit = 70
  assert.throws(() => parseLateFillEvidence(textOf(badExpected)), /oracle|base reference/i)
  const badDiffs = realLateRaw(); badDiffs.base_reference.diffs = ['net_profit']; badDiffs.base_reference.ok = false
  assert.throws(() => parseLateFillEvidence(textOf(badDiffs)), /base reference|diffs|matched/i)
  const badPerDelay = realLateRaw(); badPerDelay.per_delay['2'].net_profit = 46.03
  assert.throws(() => parseLateFillEvidence(textOf(badPerDelay)), /per_delay.*inconsistent|per_delay.*differs/i)
})

test('deriveLateFillGate reports the real PASS, actual delay nets/PF, rows, metrics and explicit limitations', () => {
  const m = parseLateFillEvidence(LATE_TEXT)
  const view = deriveLateFillGate(m)
  assert.equal(view.status, 'pass')
  assert.equal(view.pass, true)
  assert.equal(view.title, 'Late-fill replay')
  assert.match(view.summary, /^Late-fill replay PASS/)
  for (const needle of ['1 bar: net +$43.42, PF 1.19', '2 bars: net +$46.02, PF 1.22', '3 bars: net +$41.47, PF 1.18',
    'Base (0 delay) net +$69.37, PF 1.32 matches the MT5 oracle reference']) {
    assert.ok(view.summary.includes(needle), needle)
  }
  assert.equal(view.rows.length, 3)
  assert.deepEqual(view.rows.map(r => [r.bars, r.trades, r.net, r.profitable]), [[1, 96, 43.42, true], [2, 95, 46.02, true], [3, 91, 41.47, true]])
  for (const delay of [1, 2, 3]) {
    assert.ok(metric(view, `Delay ${delay} net`), `missing Delay ${delay} net`)
    assert.ok(metric(view, `Delay ${delay} PF`), `missing Delay ${delay} PF`)
  }
  assert.equal(metric(view, 'Delay 1 net').value, '+$43.42')
  assert.equal(metric(view, 'Delay 1 PF').value, 1.19)
  assert.equal(metric(view, 'Base net').value, '+$69.37')
  assert.equal(metric(view, 'Base PF').value, 1.32)
  assert.equal(metric(view, 'Profitable horizons').value, '3 / 3')
  assert.match(view.limitation, /Entry fills are delayed/i)
  assert.match(view.limitation, /exits/i)
  assert.match(view.limitation, /not delayed/i)
  assert.match(view.limitation, /M1 OHLC/i)
  assert.match(view.limitation, /deterministic/i)
  assert.match(view.limitation, /not live-broker/i)
  assert.match(view.limitation, /one week/i)
  assert.match(view.limitation, /in-sample replay, not out-of-sample/i)
  assert.match(view.caveat, /net \+\$43\.42 \/ \+\$46\.02 \/ \+\$41\.47 and PF 1\.19 \/ 1\.22 \/ 1\.18/)
  assert.match(view.caveat, /entry fills delayed 1–3 M1 bars; exits\/cancels were not delayed; no order queue\/partial fills\/live-broker simulation/i)
})

test('applyLateFillGate overrides only delay (fail -> pass with real evidence, pass -> fail with a legitimate loss)', () => {
  const report = buildReport()
  const snapshot = structuredClone(report)
  const m = parseLateFillEvidence(LATE_TEXT)
  const out = applyLateFillGate(report, m)
  assert.deepEqual(report, snapshot, 'input report must not be mutated')
  assert.equal(out.gates.length, 7)
  const delay = out.gates.find(g => g.id === 'delay')
  assert.equal(delay.status, 'pass')
  assert.equal(delay.title, 'Late-fill replay')
  assert.equal(delay.late_fill_mode, true)
  assert.deepEqual(delay.rows, deriveLateFillGate(m).rows)
  assert.equal(delay.rows[0].net, 43.42)
  assert.equal(delay.rows[0].bars, 1)
  assert.equal(delay.rows[0].trades, 96)
  for (const id of ['baseline', 'holdout', 'noise', 'random', 'monte_carlo', 'parameter_grid']) {
    assert.deepEqual(out.gates.find(g => g.id === id), snapshot.gates.find(g => g.id === id), `${id} must be untouched`)
  }
  // noise + parameter_grid insufficient; delay now passes -> 5 pass, 0 fail, 2 insufficient, HOLD
  assert.deepEqual({ passed: out.passed, failed: out.failed, insufficient: out.insufficient, verdict: out.verdict },
    { passed: 5, failed: 0, insufficient: 2, verdict: 'HOLD' })

  const failing = parseLateFillEvidence(textOf(lateFailRaw()))
  assert.equal(failing.pass, false)
  const failView = deriveLateFillGate(failing)
  assert.equal(failView.status, 'fail')
  assert.match(failView.summary, /^Late-fill replay FAIL/)
  assert.ok(failView.summary.includes('3 bars: net −$5.00, PF 1.18'), failView.summary)
  assert.equal(metric(failView, 'Delay 3 net').value, '−$5.00')
  assert.ok(failView.caveat.includes('net +$43.42 / +$46.02 / −$5.00'))
  const failingReport = buildReport({ delay: 'pass' })
  const failedOut = applyLateFillGate(failingReport, failing)
  assert.equal(failedOut.gates.find(g => g.id === 'delay').status, 'fail')
  assert.deepEqual({ passed: failedOut.passed, failed: failedOut.failed, insufficient: failedOut.insufficient, verdict: failedOut.verdict },
    { passed: 4, failed: 1, insufficient: 2, verdict: 'REJECT' })
})

test('full chain proof -> bar -> altered -> late-fill recomputes the final verdict from the last seven gates', () => {
  const report = buildReport() // original HYDRA-shaped shape: noise insufficient, delay fail, parameter_grid insufficient
  const manifest = parseProofManifest(readFileSync(MANIFEST_PATH, 'utf8'))
  const bar = parseBarBenchmark(readFileSync(BAR_PATH, 'utf8'))
  const altered = parseAlteredHistory(ALTERED_TEXT)
  const late = parseLateFillEvidence(LATE_TEXT)
  const afterProof = applyProofGate(report, manifest)
  const afterBar = applyBarGate(afterProof, bar)
  const afterAltered = applyAlteredGate(afterBar, altered)
  const final = applyLateFillGate(afterAltered, late)
  const statuses = Object.fromEntries(final.gates.map(g => [g.id, g.status]))
  assert.deepEqual(statuses, {
    baseline: 'pass', holdout: 'pass', noise: 'fail', random: 'pass', delay: 'pass', monte_carlo: 'pass', parameter_grid: 'pass',
  })
  assert.deepEqual({ passed: final.passed, failed: final.failed, insufficient: final.insufficient, verdict: final.verdict },
    { passed: 6, failed: 1, insufficient: 0, verdict: 'REJECT' })
  assert.equal(final.gates.find(g => g.id === 'parameter_grid').proof_mode, true)
  assert.equal(final.gates.find(g => g.id === 'random').title, 'Bar-history random-entry null')
  assert.equal(final.gates.find(g => g.id === 'noise').title, 'Altered-history replay')
  assert.equal(final.gates.find(g => g.id === 'delay').title, 'Late-fill replay')
  assert.equal(final.gates.find(g => g.id === 'delay').late_fill_mode, true)
  assert.equal(final.gates.find(g => g.id === 'noise').altered_proof_mode, true)
  for (const id of ['baseline', 'holdout', 'monte_carlo']) {
    assert.deepEqual(final.gates.find(g => g.id === id), report.gates.find(g => g.id === id), `${id} untouched by all overrides`)
  }
  assert.deepEqual(report.gates.find(g => g.id === 'noise').status, 'insufficient', 'build input was not mutated')
})

test('per-run storage for both new evidence kinds round-trips, isolates runs, survives bad stored data and reports quota errors', () => {
  const storage = memStorage()
  assert.equal(alteredProofStorageKey('hydra/run'), 'piplens.alteredproof.hydra/run')
  assert.equal(lateFillProofStorageKey('hydra/run'), 'piplens.latefillproof.hydra/run')
  storeAlteredProofText('hydra-run', ALTERED_TEXT, storage)
  storeLateFillProofText('hydra-run', LATE_TEXT, storage)
  assert.equal(JSON.parse(storage.data.get('piplens.alteredproof.hydra-run')).schema, ALTERED_HISTORY_SCHEMA)
  assert.equal(JSON.parse(storage.data.get('piplens.latefillproof.hydra-run')).schema, LATE_FILL_SCHEMA)
  const a = loadStoredAlteredProof('hydra-run', storage)
  const l = loadStoredLateFillProof('hydra-run', storage)
  assert.equal(a.error, ''); assert.equal(a.evidence.profitable_count, 93)
  assert.equal(l.error, ''); assert.equal(l.evidence.results[0].net_profit, 43.42)
  assert.equal(loadStoredAlteredProof('other-run', storage).evidence, null)
  assert.equal(loadStoredLateFillProof('other-run', storage).evidence, null)

  storage.data.set('piplens.alteredproof.broken', '{oops')
  storage.data.set('piplens.latefillproof.broken', '{"schema":"nope"}')
  const brokenA = loadStoredAlteredProof('broken', storage)
  const brokenL = loadStoredLateFillProof('broken', storage)
  assert.equal(brokenA.evidence, null); assert.match(brokenA.error, /stored altered-history evidence could not be loaded/i)
  assert.equal(brokenL.evidence, null); assert.match(brokenL.error, /stored late-fill evidence could not be loaded/i)

  const quota = { ...memStorage(), setItem: () => { const e = new Error('quota'); e.name = 'QuotaExceededError'; throw e } }
  assert.throws(() => storeAlteredProofText('hydra-run', ALTERED_TEXT, quota), /Could not save the altered-history evidence/i)
  assert.throws(() => storeLateFillProofText('hydra-run', LATE_TEXT, quota), /Could not save the late-fill evidence/i)
  assert.throws(() => storeAlteredProofText('hydra-run', '{"schema":"nope"}', storage), /schema/i, 'invalid evidence must never be stored')
  assert.throws(() => storeLateFillProofText('hydra-run', '{oops', storage), /not valid JSON/i, 'invalid evidence must never be stored')

  removeStoredAlteredProof('hydra-run', storage)
  removeStoredLateFillProof('hydra-run', storage)
  assert.equal(loadStoredAlteredProof('hydra-run', storage).evidence, null)
  assert.equal(loadStoredAlteredProof('hydra-run', storage).error, '')
  assert.equal(loadStoredLateFillProof('hydra-run', storage).evidence, null)
  assert.equal(loadStoredLateFillProof('hydra-run', storage).error, '')
})

test('keyed Vetting caveats compose: originals without evidence, evidence-backed replacements with evidence, holdout and live approval always remain', () => {
  const noEvidence = deriveVettingCaveats({})
  assert.deepEqual(noEvidence.map(c => c.id), [
    'retrospective-holdout', 'no-bar-tick-replay', 'no-true-random-benchmark', 'late-fill-proxy', 'no-live-approval',
  ])
  assert.equal(noEvidence[1].title, 'No bar/tick replay.')
  assert.match(noEvidence[1].text, /^PipLens stores closed round trips/)
  assert.equal(noEvidence[2].title, 'No true random-entry benchmark.')
  assert.equal(noEvidence[3].title, 'Late-fill is a proxy.')
  assert.equal(noEvidence[4].title, 'No live approval.')
  assert.equal(noEvidence.find(c => c.id === 'bar-random-caveat'), undefined)

  const barGate = deriveBarGate(parseBarBenchmark(readFileSync(BAR_PATH, 'utf8')))
  const alteredGate = deriveAlteredGate(parseAlteredHistory(ALTERED_TEXT))
  const lateFillGate = deriveLateFillGate(parseLateFillEvidence(LATE_TEXT))
  const full = deriveVettingCaveats({ barGate, alteredGate, lateFillGate })
  assert.deepEqual(full.map(c => c.id), [
    'retrospective-holdout', 'altered-history-caveat', 'bar-random-caveat', 'late-fill-caveat', 'no-live-approval',
  ])
  const altered = full.find(c => c.id === 'altered-history-caveat')
  assert.equal(altered.testId, 'altered-history-caveat')
  assert.equal(altered.title, 'Altered M1 history replay FAIL:')
  assert.match(altered.text, /93\/100 altered M1 histories profitable \(93\.00%\); required 100% → FAIL; worst −\$129\.61\./)
  assert.match(altered.text, /Only M1 was altered and higher-timeframe pivot bars stayed original — this is not full tick replay/)
  assert.match(altered.text, /not out-of-sample/)
  const bar = full.find(c => c.id === 'bar-random-caveat')
  assert.equal(bar.testId, 'bar-random-caveat')
  assert.equal(bar.title, 'Bar-level random-entry null passed on supplied M1 bars.')
  assert.match(bar.text, /^Actual normalized total 0\.9824 is above the p95 threshold/)
  const late = full.find(c => c.id === 'late-fill-caveat')
  assert.equal(late.testId, 'late-fill-caveat')
  assert.equal(late.title, 'Late-fill replay PASS:')
  assert.match(late.text, /entry fills delayed 1–3 M1 bars; exits\/cancels were not delayed; no order queue\/partial fills\/live-broker simulation/)
  assert.ok(late.text.includes('net +$43.42 / +$46.02 / +$41.47 and PF 1.19 / 1.22 / 1.18'))
  assert.equal(full.find(c => c.id === 'retrospective-holdout').title, 'Retrospective holdout, not untouched out-of-sample data.')
  assert.equal(full.find(c => c.id === 'no-live-approval').title, 'No live approval.')
  assert.ok(!full.some(c => c.title === 'No bar/tick replay.' || c.title === 'Late-fill is a proxy.' || c.title === 'No true random-entry benchmark.'))

  // Removing one evidence item restores only its original caveat.
  const withoutAltered = deriveVettingCaveats({ barGate, lateFillGate })
  assert.ok(withoutAltered.some(c => c.id === 'no-bar-tick-replay'))
  assert.ok(withoutAltered.some(c => c.id === 'bar-random-caveat'))
  assert.ok(withoutAltered.some(c => c.id === 'late-fill-caveat'))
  assert.ok(!withoutAltered.some(c => c.id === 'altered-history-caveat'))
  const withoutLate = deriveVettingCaveats({ alteredGate })
  assert.ok(withoutLate.some(c => c.id === 'no-true-random-benchmark'))
  assert.ok(withoutLate.some(c => c.id === 'altered-history-caveat'))
  assert.ok(withoutLate.some(c => c.id === 'late-fill-proxy'))
})
