// Unit tests for bar-history random-entry evidence: strict validation, storage and the random gate override.
// Run: node --test tests/bar_proof_model.test.mjs   (Node 26 strips the TypeScript types natively)
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  BAR_BENCHMARK_SCHEMA, MAX_BAR_PROOF_CHARS, applyBarGate, barProofStorageKey, deriveBarGate,
  loadStoredBarProof, parseBarBenchmark, removeStoredBarProof, storeBarProofText,
} from '../src/proofModel.ts'
import { applyProofGate, parseProofManifest } from '../src/proofModel.ts'

const BAR_PATH = new URL('../proof/results/hydra-bar-benchmark/bar_evidence.json', import.meta.url)
const MANIFEST_PATH = new URL('../proof/results/smoke-2025-05-01_2025-05-08/manifest.json', import.meta.url)
const REAL_TEXT = readFileSync(BAR_PATH, 'utf8')
const HYDRA_RUN = { from_date: '2023-11-01', to_date: '2026-12-01', symbol: 'XAUUSD', timeframe: 'M30' }
const OTHER_WINDOW = { from_date: '2023-01-01', to_date: '2026-12-01' }
const realRaw = () => JSON.parse(REAL_TEXT)
const textOf = (raw) => JSON.stringify(raw)

function sortedTotals(raw) {
  return [...raw.random.path_totals].sort((a, b) => a - b)
}
function percentile(sorted, q) {
  const pos = (sorted.length - 1) * q
  const lo = Math.floor(pos)
  const hi = Math.ceil(pos)
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo)
}
/** Make a fixture internally consistent with its path totals (used to build a legitimate fail case). */
function recomputeComparison(raw) {
  const sorted = sortedTotals(raw)
  const mean = sorted.reduce((a, b) => a + b, 0) / sorted.length
  const distribution = {
    mean,
    std: Math.sqrt(sorted.reduce((a, b) => a + (b - mean) ** 2, 0) / sorted.length),
    min: sorted[0], p05: percentile(sorted, 0.05), p50: percentile(sorted, 0.5),
    p95: percentile(sorted, 0.95), p99: percentile(sorted, 0.99), max: sorted[sorted.length - 1],
  }
  const actual = raw.actual.total_return
  const below = sorted.filter(v => v < actual).length
  const equal = sorted.filter(v => v === actual).length
  raw.random.distribution = { ...distribution }
  raw.comparison.distribution = { ...distribution }
  raw.comparison.p95 = distribution.p95
  raw.comparison.percentile_rank = 100 * (below + 0.5 * equal) / sorted.length
  raw.comparison.pass = actual > distribution.p95
  raw.comparison.verdict = raw.comparison.pass ? 'pass' : 'fail'
  raw.actual.avg_return = actual / raw.actual.n
  return raw
}
function validFailRaw() {
  const raw = realRaw()
  raw.actual.total_return = -0.6927 // below p95 (-0.5927) but above p50
  recomputeComparison(raw)
  assert.equal(raw.comparison.pass, false)
  assert.equal(raw.comparison.verdict, 'fail')
  return raw
}

const GATE_IDS = ['baseline', 'holdout', 'noise', 'random', 'delay', 'monte_carlo', 'parameter_grid']
function withCounts(report) {
  const copy = structuredClone(report)
  copy.passed = copy.gates.filter(g => g.status === 'pass').length
  copy.failed = copy.gates.filter(g => g.status === 'fail').length
  copy.insufficient = copy.gates.filter(g => g.status === 'insufficient').length
  copy.verdict = copy.failed > 0 ? 'REJECT' : copy.insufficient > 0 ? 'HOLD' : 'ADVANCE'
  return copy
}
function buildReport({ random = 'insufficient', parameter_grid = 'pass', ...overrides } = {}) {
  const statuses = { baseline: 'pass', holdout: 'pass', noise: 'pass', random, delay: 'pass', monte_carlo: 'pass', parameter_grid, ...overrides }
  const report = {
    version: 'test', generated_at: '2026-12-26T00:00:00+00:00', verdict: 'HOLD', passed: 0, failed: 0, insufficient: 0, total: 7,
    config: { required_grid_size: 49, required_profitable_pct: 100 },
    run: { id: 'hydra-run', name: 'Hydra', strategy: 'HydraBreakoutScalperRebuild', symbol: 'XAUUSD', timeframe: 'M30', from_date: '2023-11-01', to_date: '2026-12-01' },
    gates: GATE_IDS.map((id, i) => ({
      id, number: i + 1, title: `old ${id}`, subtitle: `old subtitle ${id}`, status: statuses[id],
      summary: `old summary ${id}`, limitation: `old limitation ${id}`, method: `old method ${id}`,
      metrics: [{ label: 'Old metric', value: 1, unit: '', format: 'integer' }],
      samples: [1, 2, 3], paths: 3, actual: 5, p95: 2, percentile_rank: 50, beat_pct: 95,
    })),
    evidence_level: 'report-only', disclaimer: 'old', next_steps: [],
  }
  return withCounts(report)
}

test('real bar evidence parses, keeps only safe names/hashes, and carries the real numbers', () => {
  const raw = realRaw()
  const m = parseBarBenchmark(REAL_TEXT)
  assert.equal(m.schema, BAR_BENCHMARK_SCHEMA)
  assert.equal(m.actual.total_return, raw.actual.total_return)
  assert.equal(m.comparison.pass, true)
  assert.equal(m.comparison.verdict, 'pass')
  assert.equal(m.comparison.percentile_rank, 100)
  assert.equal(m.random.path_totals.length, raw.random.paths_valid)
  assert.equal(m.random.path_totals.length, 1000)
  assert.equal(m.trades.used, raw.trades.used)
  assert.equal(m.bars.count_in_window, raw.bars.count_in_window)
  assert.equal(m.parameters.seed, raw.parameters.seed)
  assert.equal(m.limitations.length, raw.limitations.length)
  assert.equal(m.sources.run_report.basename, 'hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter.json')
  assert.equal(m.sources.bars.basename, 'xauusd_m1.npy')
  assert.ok(m.sources.bars.sha256.startsWith(raw.sources.bars.sha256.slice(0, 12)))
  const serialized = JSON.stringify(m)
  assert.ok(!serialized.includes('C:\\\\') && !serialized.includes('Users\\\\'), 'normalised model must not carry local filesystem paths')
  assert.equal('path' in m.sources.run_report, false)
  assert.equal('path' in m.sources.bars, false)
})

test('pass view derives status, summary, metrics, limitation and caveat from the evidence', () => {
  const m = parseBarBenchmark(REAL_TEXT)
  const view = deriveBarGate(m, HYDRA_RUN)
  assert.equal(view.status, 'pass')
  assert.equal(view.windowMismatch, false)
  assert.equal(view.mismatchMessage, '')
  assert.equal(view.title, 'Bar-history random-entry null')
  assert.match(view.summary, /PASSED/i)
  assert.ok(view.summary.includes('actual normalized total 0.9824'))
  assert.ok(view.summary.includes('above the random-entry p95 threshold -0.5927'))
  assert.ok(view.summary.includes('percentile rank 100.00%'))
  assert.ok(view.summary.includes('1,000 valid paths'))
  assert.ok(view.summary.includes('4,541 trades'))
  assert.ok(view.summary.includes('1,087,135 M1 bars'))
  assert.match(view.summary, /not an EA\/tick replay/i)
  assert.match(view.limitation, /bar-level/i)
  assert.match(view.limitation, /not an EA\/tick replay/i)
  assert.match(view.limitation, /bar feed may differ/i)
  assert.match(view.limitation, /cost assumptions/i)
  assert.match(view.method, /uniformly with replacement/i)
  assert.match(view.method, /pass rule/i)
  assert.match(view.subtitle, /1,000 valid paths/)
  const metrics = Object.fromEntries(view.metrics.map(x => [x.label, x.value]))
  assert.equal(metrics['Actual normalized total'], '0.9824')
  assert.equal(metrics['Random p95'], '-0.5927')
  assert.equal(metrics['Random p50'], '-0.7395')
  assert.equal(metrics['Random p99'], '-0.5398')
  assert.equal(metrics['Percentile rank'], 100)
  assert.equal(metrics['Valid random paths'], 1000)
  assert.equal(metrics['Trades used'], 4541)
  assert.equal(metrics['M1 bars in window'], 1087135)
  assert.match(view.caveat, /is above the p95 threshold -0\.5927/)
  assert.match(view.caveat, /bar-based null, not EA\/tick replay/i)
  assert.equal(view.actual, m.actual.total_return)
  assert.equal(view.percentileRank, 100)
  assert.equal(view.pathsValid, 1000)
  assert.equal(view.seed, 20261226)
  assert.equal(view.spreadUsd, 0.5)
  assert.equal(view.elapsedSeconds, 14.595)
})

test('a legitimate fail derives FAIL, never passes, and explains actual is not above p95', () => {
  const raw = validFailRaw()
  const m = parseBarBenchmark(textOf(raw))
  assert.equal(m.comparison.pass, false)
  assert.equal(m.comparison.verdict, 'fail')
  const view = deriveBarGate(m, HYDRA_RUN)
  assert.equal(view.status, 'fail')
  assert.match(view.summary, /FAILED/i)
  assert.ok(view.summary.includes('actual normalized total -0.6927'))
  assert.ok(view.summary.includes('is not above the random-entry p95 threshold -0.5927'))
  assert.match(view.caveat, /is not above the p95 threshold/)
  assert.equal(view.status === 'pass', false)
})

test('window mismatch is labelled in view summary/message/limitation without hiding derived status', () => {
  const m = parseBarBenchmark(REAL_TEXT)
  const view = deriveBarGate(m, OTHER_WINDOW)
  assert.equal(view.status, 'pass')
  assert.equal(view.windowMismatch, true)
  const expected = 'Bar-benchmark window 2023-11-01→2026-12-01 differs from this run’s report period 2023-01-01→2026-12-01; the bar evidence does not cover the full report period.'
  assert.equal(view.mismatchMessage, expected)
  assert.ok(view.summary.includes(expected))
  assert.ok(view.limitation.includes('does not cover the full report period'))
  assert.equal(deriveBarGate(m, { from_date: null, to_date: null }).windowMismatch, false)
  assert.equal(deriveBarGate(m).windowMismatch, false)
})

test('applyBarGate replaces only the random gate and recomputes counts and verdict', () => {
  const pass = parseBarBenchmark(REAL_TEXT)
  const fail = parseBarBenchmark(textOf(validFailRaw()))
  const original = buildReport({ random: 'insufficient' })
  assert.equal(original.verdict, 'HOLD')
  const originalCopy = structuredClone(original)

  const advanced = applyBarGate(original, pass)
  assert.notEqual(advanced, original)
  assert.deepEqual(original, originalCopy, 'input report must not be mutated')
  assert.equal(advanced.gates.length, 7)
  assert.deepEqual(advanced.gates.filter(g => g.id !== 'random'), original.gates.filter(g => g.id !== 'random'))
  const gate = advanced.gates.find(g => g.id === 'random')
  assert.equal(gate.status, 'pass')
  assert.equal(gate.title, 'Bar-history random-entry null')
  assert.equal(gate.bar_proof_mode, true)
  assert.equal(gate.bar_proof_window_mismatch, false)
  assert.equal(gate.samples.length, 1000)
  assert.equal(gate.paths, 1000)
  assert.equal(gate.actual, pass.actual.total_return)
  assert.equal(gate.p95, pass.comparison.p95)
  assert.equal(gate.percentile_rank, 100)
  assert.match(gate.summary, /PASSED/i)
  assert.match(gate.limitation, /bar-level/i)
  assert.ok(!gate.summary.includes('Direction-randomised report-only proxy'))
  assert.equal(gate.title, 'Bar-history random-entry null')
  assert.equal(advanced.passed, 7)
  assert.equal(advanced.failed, 0)
  assert.equal(advanced.insufficient, 0)
  assert.equal(advanced.verdict, 'ADVANCE')

  const rejected = applyBarGate(original, fail)
  assert.equal(rejected.gates.find(g => g.id === 'random').status, 'fail')
  assert.equal(rejected.failed, 1)
  assert.equal(rejected.passed, 6)
  assert.equal(rejected.verdict, 'REJECT')
  assert.deepEqual(rejected.gates.filter(g => g.id !== 'random'), original.gates.filter(g => g.id !== 'random'))
})

test('combined manifest + bar evidence: each overrides only its own gate; final verdict comes from final gates', () => {
  const manifest = parseProofManifest(readFileSync(MANIFEST_PATH, 'utf8'))
  const barPass = parseBarBenchmark(REAL_TEXT)
  const barFail = parseBarBenchmark(textOf(validFailRaw()))
  const original = buildReport({ random: 'insufficient', parameter_grid: 'insufficient' })
  assert.equal(original.verdict, 'HOLD')

  const withManifest = applyProofGate(original, manifest)
  assert.equal(withManifest.gates.find(g => g.id === 'parameter_grid').status, 'pass')
  assert.equal(withManifest.gates.find(g => g.id === 'random').status, 'insufficient')
  assert.equal(withManifest.verdict, 'HOLD')

  const combined = applyBarGate(withManifest, barPass)
  assert.equal(combined.gates.find(g => g.id === 'parameter_grid').status, 'pass')
  assert.deepEqual(
    combined.gates.find(g => g.id === 'parameter_grid'),
    withManifest.gates.find(g => g.id === 'parameter_grid'),
    'bar evidence must not touch the proof-overridden parameter_grid gate')
  assert.equal(combined.gates.find(g => g.id === 'random').status, 'pass')
  assert.equal(combined.passed, 7)
  assert.equal(combined.failed, 0)
  assert.equal(combined.insufficient, 0)
  assert.equal(combined.verdict, 'ADVANCE')
  assert.deepEqual(
    combined.gates.filter(g => !['random', 'parameter_grid'].includes(g.id)),
    original.gates.filter(g => !['random', 'parameter_grid'].includes(g.id)))

  const combinedFail = applyBarGate(applyProofGate(original, manifest), barFail)
  assert.equal(combinedFail.gates.find(g => g.id === 'parameter_grid').status, 'pass')
  assert.equal(combinedFail.gates.find(g => g.id === 'random').status, 'fail')
  assert.equal(combinedFail.failed, 1)
  assert.equal(combinedFail.insufficient, 0)
  assert.equal(combinedFail.verdict, 'REJECT')
})

test('pass flag, verdict, percentile and distribution are cross-checked against actual and path_totals', () => {
  const raw = realRaw()
  const flagOnly = structuredClone(raw); flagOnly.comparison.pass = false
  assert.throws(() => parseBarBenchmark(textOf(flagOnly)), /pass.*(inconsistent|verdict)|verdict/i)

  const failFlagged = validFailRaw(); failFlagged.comparison.pass = true; failFlagged.comparison.verdict = 'pass'
  assert.throws(() => parseBarBenchmark(textOf(failFlagged)), /pass flag.*(inconsistent|not agree|above p95)|pass.*actual/i)

  const rank = structuredClone(raw); rank.comparison.percentile_rank = 99
  assert.throws(() => parseBarBenchmark(textOf(rank)), /percentile/i)

  const p95 = structuredClone(raw); p95.comparison.p95 = -0.8
  assert.throws(() => parseBarBenchmark(textOf(p95)), /p95|distribution/i)

  const tamperedTotal = structuredClone(raw); tamperedTotal.random.path_totals[0] += 0.25
  assert.throws(() => parseBarBenchmark(textOf(tamperedTotal)), /distribution|p95|percentile|path_totals/i)

  const verdict = structuredClone(raw); verdict.comparison.verdict = 'maybe'
  assert.throws(() => parseBarBenchmark(textOf(verdict)), /verdict/i)
})

test('wrong schema, non-JSON, non-object, oversized and bad path/actual fields are rejected readably', () => {
  const raw = realRaw()
  for (const schema of ['piplens.proof.bar_benchmark/2', 'piplens.proof.manifest/1', '', null, undefined, 1]) {
    const bad = structuredClone(raw); bad.schema = schema
    assert.throws(() => parseBarBenchmark(textOf(bad)), /schema/i)
  }
  assert.throws(() => parseBarBenchmark('{not json'), /not valid JSON/i)
  assert.throws(() => parseBarBenchmark('[]'), /JSON object/i)
  assert.throws(() => parseBarBenchmark('null'), /JSON object/i)
  assert.throws(() => parseBarBenchmark('x'.repeat(MAX_BAR_PROOF_CHARS + 1)), /too large/i)
  assert.throws(() => parseBarBenchmark(42), /JSON text/i)

  const stringTotal = structuredClone(raw); stringTotal.random.path_totals[5] = '0.1'
  assert.throws(() => parseBarBenchmark(textOf(stringTotal)), /path_totals|number|finite/i)
  const badBool = structuredClone(raw); badBool.comparison.pass = 'true'
  assert.throws(() => parseBarBenchmark(textOf(badBool)), /pass/i)
  const badCount = structuredClone(raw); badCount.parameters.paths = 1000.5
  assert.throws(() => parseBarBenchmark(textOf(badCount)), /paths|integer|whole/i)
  const badLimits = structuredClone(raw); badLimits.limitations = '<script>alert(1)</script>'
  assert.throws(() => parseBarBenchmark(textOf(badLimits)), /limitations/i)
  assert.throws(() => parseBarBenchmark(textOf({ ...raw, schema: raw.schema, random: { ...raw.random, path_totals: null } })), /path_totals/i)
})

test('path_totals length, paths_requested sum, used trade counts and sources must be consistent', () => {
  const raw = realRaw()
  const missingTotal = structuredClone(raw); missingTotal.random.path_totals.pop()
  assert.throws(() => parseBarBenchmark(textOf(missingTotal)), /path_totals|paths_valid|length/i)

  const validCount = structuredClone(raw); validCount.random.paths_valid = 999; validCount.random.paths_invalid = 1; validCount.random.invalid_trade_count = 1
  assert.throws(() => parseBarBenchmark(textOf(validCount)), /path_totals|paths_valid/i)

  const requested = structuredClone(raw); requested.random.paths_requested = 1001
  assert.throws(() => parseBarBenchmark(textOf(requested)), /paths_requested|paths_valid|paths_invalid/i)

  const reqParams = structuredClone(raw); reqParams.parameters.paths = 999
  assert.throws(() => parseBarBenchmark(textOf(reqParams)), /paths|parameters/i)

  const trades = structuredClone(raw); trades.trades.used = 4540; trades.actual.n = 4540
  assert.throws(() => parseBarBenchmark(textOf(trades)), /used|in_window|excluded|long|short|actual/i)

  const avg = structuredClone(raw); avg.actual.avg_return = 1
  assert.throws(() => parseBarBenchmark(textOf(avg)), /avg_return|average/i)

  const src = structuredClone(raw); delete src.sources.bars
  assert.throws(() => parseBarBenchmark(textOf(src)), /source|bars/i)

  const sha = structuredClone(raw); sha.sources.bars.sha256 = 'not-a-sha'
  assert.throws(() => parseBarBenchmark(textOf(sha)), /sha256|hash/i)
})

test('missing required structures and numeric fields throw readable validation errors', () => {
  const raw = realRaw()
  const mutations = [
    ['comparison', r => { delete r.comparison }],
    ['random', r => { delete r.random }],
    ['actual', r => { delete r.actual }],
    ['trades', r => { delete r.trades }],
    ['bars', r => { delete r.bars }],
    ['parameters', r => { delete r.parameters }],
    ['costs', r => { delete r.costs }],
    ['window', r => { delete r.window }],
    ['limitations', r => { delete r.limitations }],
    ['methodology', r => { delete r.methodology }],
    ['generated_at', r => { delete r.generated_at }],
    ['elapsed_seconds', r => { delete r.elapsed_seconds }],
    ['comparison.p95', r => { delete r.comparison.p95 }],
    ['comparison.pass', r => { delete r.comparison.pass }],
    ['comparison.percentile_rank', r => { delete r.comparison.percentile_rank }],
    ['comparison.pass_rule', r => { delete r.comparison.pass_rule }],
    ['random.path_totals', r => { delete r.random.path_totals }],
    ['random.distribution.p50', r => { delete r.random.distribution.p50 }],
    ['actual.total_return', r => { delete r.actual.total_return }],
    ['actual.total_net_profit_usd', r => { delete r.actual.total_net_profit_usd }],
    ['trades.used', r => { delete r.trades.used }],
    ['trades.long', r => { delete r.trades.long }],
    ['bars.count_in_window', r => { delete r.bars.count_in_window }],
    ['parameters.seed', r => { delete r.parameters.seed }],
    ['parameters.spread_usd', r => { delete r.parameters.spread_usd }],
    ['costs.spread_usd_per_oz_round_trip', r => { delete r.costs.spread_usd_per_oz_round_trip }],
    ['costs.commission_swap_rate_mean', r => { delete r.costs.commission_swap_rate_mean }],
    ['window.from_date', r => { delete r.window.from_date }],
    ['sources.run_report', r => { delete r.sources.run_report }],
  ]
  for (const [label, mutate] of mutations) {
    const bad = realRaw(); mutate(bad)
    assert.throws(() => parseBarBenchmark(textOf(bad)), /bar benchmark/i, `expected readable rejection for missing ${label}`)
  }
})

test('untrusted strings stay plain data; HTML never becomes markup in the normalized evidence', () => {
  const raw = realRaw()
  raw.limitations[0] = '<img src=x onerror=alert(1)>'
  raw.methodology.sampling = '<script>alert(1)</script>'
  raw.sources.run_report.path = 'C:\\Users\\someone\\<img src=x>.json'
  const m = parseBarBenchmark(textOf(raw))
  assert.equal(m.limitations[0], '<img src=x onerror=alert(1)>')
  assert.equal(m.methodology.sampling, '<script>alert(1)</script>')
  assert.equal(m.sources.run_report.basename, '<img src=x>.json')
  assert.equal({}.polluted, undefined)
})

test('storage is per run, validates on load, reports corrupt data and quota errors readably', () => {
  const data = new Map()
  const storage = { getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: k => data.delete(k) }
  assert.equal(barProofStorageKey('hydra/run'), 'piplens.barproof.hydra/run')
  storeBarProofText('hydra-run', REAL_TEXT, storage)
  assert.equal(JSON.parse(data.get('piplens.barproof.hydra-run')).schema, BAR_BENCHMARK_SCHEMA)
  const loaded = loadStoredBarProof('hydra-run', storage)
  assert.equal(loaded.error, '')
  assert.equal(loaded.evidence.comparison.pass, true)
  assert.equal(loaded.evidence.random.path_totals.length, 1000)
  assert.equal(loadStoredBarProof('other-run', storage).evidence, null)
  assert.equal(loadStoredBarProof('other-run', storage).error, '')
  data.set('piplens.barproof.broken', '{oops')
  const broken = loadStoredBarProof('broken', storage)
  assert.equal(broken.evidence, null)
  assert.match(broken.error, /stored bar benchmark evidence/i)
  assert.throws(
    () => storeBarProofText('run', REAL_TEXT, { ...storage, setItem: () => { const e = new Error('quota'); e.name = 'QuotaExceededError'; throw e } }),
    /Could not save the bar benchmark evidence/i)
  assert.throws(() => storeBarProofText('run', '{oops', storage), /not valid JSON/i)
  removeStoredBarProof('hydra-run', storage)
  assert.equal(loadStoredBarProof('hydra-run', storage).evidence, null)
  assert.equal(loadStoredBarProof('hydra-run', storage).error, '')
})
