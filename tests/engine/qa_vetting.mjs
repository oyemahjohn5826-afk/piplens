// QA for the browser-native vetting engine against the stored Python winner snapshot.
// Run from the app root:  node tests/engine/qa_vetting.mjs
// Writes evidence to vetting_ts_qa.json + vetting_ts_winner_report.json and exits non-zero on failure.
import fs from 'node:fs'
import path from 'node:path'
import { performance } from 'node:perf_hooks'
import { fileURLToPath } from 'node:url'
import assert from 'node:assert/strict'
import {
  DEFAULT_CONFIG, EVIDENCE_LEVEL, GATE_IDS, VERSION, evaluateVetting,
} from '../../src/engine/vetting.ts'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const ID = 'tn-master-rebuild-v1-11-sample-mt5-report-5e4449'
const RUNS_DIR = path.join(ROOT, 'public/static/runs')
const PY_VET = path.join(ROOT, 'public/static/vet', `${ID}.json`)

const load = (file) => JSON.parse(fs.readFileSync(file, 'utf8'))
const winner = load(path.join(RUNS_DIR, `${ID}.json`))
const runFiles = fs.readdirSync(RUNS_DIR).filter(f => f.endsWith('.json')).sort()
const allRuns = runFiles.map(f => load(path.join(RUNS_DIR, f)))
const py = load(PY_VET)
const gate = (report, id) => report.gates.find(g => g.id === id)

const checks = []
function check(name, fn) {
  try {
    const detail = fn()
    checks.push({ name, ok: true, detail: detail ?? '' })
    console.log(`PASS  ${name}${detail ? ` — ${detail}` : ''}`)
  } catch (error) {
    const message = String(error?.message ?? error).split('\n')[0]
    checks.push({ name, ok: false, detail: message })
    console.log(`FAIL  ${name} — ${message}`)
  }
}

function close(got, want, relEps = 1e-9) {
  assert.equal(typeof got, 'number', `expected number, got ${typeof got}`)
  assert.ok(Number.isFinite(got), `non-finite ${got}`)
  assert.ok(Math.abs(got - want) <= relEps * Math.max(1, Math.abs(want)), `${got} != ${want}`)
}

/** Compare JSON-like values, allowing relative tolerance only for numbers (Python sum() ulps). */
function closeDeep(got, want, where, relEps = 1e-9) {
  if (typeof want === 'number') {
    close(got, want, relEps)
    return
  }
  if (Array.isArray(want)) {
    assert.ok(Array.isArray(got), `${where}: expected array`)
    assert.equal(got.length, want.length, `${where}.length`)
    want.forEach((item, i) => closeDeep(got[i], item, `${where}[${i}]`, relEps))
    return
  }
  if (want && typeof want === 'object') {
    assert.ok(got && typeof got === 'object', `${where}: expected object`)
    assert.deepEqual(Object.keys(got).sort(), Object.keys(want).sort(), `${where}: keys`)
    for (const key of Object.keys(want)) closeDeep(got[key], want[key], `${where}.${key}`, relEps)
    return
  }
  assert.deepEqual(got, want, where)
}

function percentile(values, pct) {
  const ordered = values.slice().sort((a, b) => a - b)
  const rank = (ordered.length - 1) * pct / 100
  const lo = Math.floor(rank)
  const hi = Math.ceil(rank)
  return ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo)
}

function allFinite(value, where = 'report') {
  if (typeof value === 'number') assert.ok(Number.isFinite(value), `${where}: ${value}`)
  else if (Array.isArray(value)) value.forEach((v, i) => allFinite(v, `${where}[${i}]`))
  else if (value && typeof value === 'object') for (const [k, v] of Object.entries(value)) allFinite(v, `${where}.${k}`)
}

// --- run default evaluation three times (determinism + timing) -------------------------------
const reports = []
const times = []
for (let i = 0; i < 3; i++) {
  const started = performance.now()
  reports.push(evaluateVetting(winner, allRuns, {}))
  times.push(performance.now() - started)
}
const report = reports[0]
const sortedTimes = times.slice().sort((a, b) => a - b)
const timing = {
  iterations_ms: times.map(t => Number(t.toFixed(2))),
  min_ms: Number(sortedTimes[0].toFixed(2)),
  median_ms: Number(sortedTimes[1].toFixed(2)),
  max_ms: Number(sortedTimes[2].toFixed(2)),
  note: 'Node v26 native TS; 1,101 trades; default 100 noise / 1,000 random / 1,000 MC paths; 3 cold-ish calls in one process.',
}
console.log(`timing: ${timing.iterations_ms.join(', ')} ms (median ${timing.median_ms} ms)`)

// --- verdict, counts, statuses, shape --------------------------------------------------------
check('stored winner verdict is REJECT with 5 pass / 1 fail / 1 insufficient / 7 total', () => {
  assert.equal(report.verdict, 'REJECT')
  assert.deepEqual([report.passed, report.failed, report.insufficient, report.total], [5, 1, 1, 7])
  assert.equal(report.verdict, py.verdict)
  assert.deepEqual([report.passed, report.failed, report.insufficient, report.total],
    [py.passed, py.failed, py.insufficient, py.total])
  return `${report.passed}/${report.failed}/${report.insufficient}`
})
check('gate ids/statuses match Python exactly (delay FAIL at 3 bars, grid NEED DATA 3/49, MC PASS return-compounded)', () => {
  assert.deepEqual(report.gates.map(g => g.id), [...GATE_IDS])
  assert.deepEqual(report.gates.map(g => g.id), py.gates.map(g => g.id))
  assert.deepEqual(report.gates.map(g => g.status), ['pass', 'pass', 'pass', 'pass', 'fail', 'pass', 'insufficient'])
  assert.deepEqual(report.gates.map(g => g.status), py.gates.map(g => g.status))
  assert.equal(gate(report, 'delay').bars_tested, 3)
  assert.equal(gate(report, 'delay').rows[2].profitable, false)
  const grid = gate(report, 'parameter_grid')
  assert.equal(grid.status, 'insufficient')
  assert.equal(grid.available_count, 3)
  assert.equal(grid.required_grid_size, 49)
  const mc = gate(report, 'monte_carlo')
  assert.equal(mc.status, 'pass')
  assert.equal(mc.risk_basis, 'return_compounded')
  return report.gates.map(g => `${g.id}:${g.status}`).join(' ')
})
check('report shape/config/run/evidence follow the Python snapshot and the UI contract', () => {
  assert.deepEqual(Object.keys(report), Object.keys(py))
  assert.equal(report.version, VERSION)
  assert.equal(report.version, py.version)
  assert.equal(report.version, '0.3.0')
  assert.equal(report.evidence_level, EVIDENCE_LEVEL)
  assert.equal(report.evidence_level, 'report-only')
  assert.equal(report.evidence_level, py.evidence_level)
  assert.deepEqual(report.config, { ...DEFAULT_CONFIG })
  assert.deepEqual(report.config, py.config)
  assert.deepEqual(report.run, py.run)
  assert.match(report.generated_at, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$/)
  assert.equal(report.gates.length, 7)
  for (const g of report.gates) {
    for (const key of ['number', 'title', 'subtitle', 'status', 'summary', 'limitation', 'method', 'metrics', 'id']) {
      assert.ok(g[key] !== undefined && g[key] !== null && g[key] !== '', `${g.id}.${key} missing`)
    }
    for (const m of g.metrics) {
      assert.deepEqual(Object.keys(m).sort(), ['format', 'label', 'unit', 'value'])
      assert.ok(m.value === null || typeof m.value === 'number' || typeof m.value === 'string')
    }
  }
})
check('next_steps and disclaimer are textually identical to the Python report', () => {
  assert.deepEqual(report.next_steps, py.next_steps)
  assert.equal(report.disclaimer, py.disclaimer)
  assert.ok(report.disclaimer.toLowerCase().includes('not live approval'))
  assert.ok(JSON.stringify(report.next_steps).includes('49'))
  return 'disclaimer + 3 next steps identical'
})
check('deterministic gates (baseline, holdout, delay, parameter_grid) match Python within 1e-9 relative', () => {
  for (const id of ['baseline', 'holdout', 'delay', 'parameter_grid']) {
    closeDeep(gate(report, id), gate(py, id), id)
  }
  const b = gate(report, 'baseline')
  assert.equal(b.trades, 1101)
  assert.equal(b.net, 870322.98)
  assert.equal(b.profit_factor, 4.29)
  const h = gate(report, 'holdout')
  assert.equal(h.holdout.trades, 220)
  assert.equal(h.train.trades, 881)
  assert.equal(h.holdout.net, 705240)
  assert.equal(h.train.net, 165082.98)
  close(h.holdout.profit_factor, 10.422044088176353)
  const d = gate(report, 'delay')
  close(d.worst_net, -215980.87573199393, 1e-9)
  assert.equal(d.rows[0].profitable, true)
  assert.equal(d.rows[1].profitable, true)
  assert.equal(d.rows[2].profitable, false)
  const g = gate(report, 'parameter_grid')
  assert.deepEqual(g.rows.map(r => r.id), py.gates[6].rows.map(r => r.id))
  assert.deepEqual(g.base, py.gates[6].base)
  return 'baseline + holdout + delay rows + grid rows/base identical'
})
check('prose and metric metadata match Python for all seven gates', () => {
  for (const g of report.gates) {
    const p = gate(py, g.id)
    for (const key of ['number', 'title', 'subtitle', 'limitation', 'method']) assert.equal(g[key], p[key], `${g.id}.${key}`)
    assert.deepEqual(g.metrics.map(m => [m.label, m.unit, m.format]), p.metrics.map(m => [m.label, m.unit, m.format]), `${g.id}.metrics meta`)
    assert.deepEqual(Object.keys(g).sort(), Object.keys(p).sort(), `${g.id}.keys`)
    if (['baseline', 'holdout', 'delay', 'parameter_grid'].includes(g.id)) {
      assert.equal(g.summary, p.summary, `${g.id}.summary`)
    }
  }
  return 'summaries identical for deterministic gates; titles/methods/limitations/metric labels for all 7'
})
check('repeated evaluations are seed-deterministic and inputs are not mutated', () => {
  assert.equal(JSON.stringify(winner), JSON.stringify(load(path.join(RUNS_DIR, `${ID}.json`))))
  for (let i = 1; i < reports.length; i++) {
    assert.deepEqual(reports[i].gates, reports[0].gates)
    assert.equal(reports[i].verdict, reports[0].verdict)
  }
  for (const id of ['noise', 'random', 'monte_carlo']) {
    assert.deepEqual(gate(reports[1], id).samples, gate(reports[0], id).samples, id)
  }
})

// --- PRNG-gate invariants -------------------------------------------------------------------
check('noise PASS: 100/100 profitable paths, degraded 0, 100% sensitivity coverage, finite samples', () => {
  const n = gate(report, 'noise')
  const actual = 870322.98
  assert.equal(n.status, 'pass')
  assert.equal(n.samples.length, 100)
  assert.equal(n.paths, 100)
  assert.equal(n.profitable_count, 100)
  assert.equal(n.profitable_pct, 100)
  assert.equal(n.degraded_trades, 0)
  assert.equal(n.sensitivity_coverage_pct, 100)
  assert.equal(n.min, n.worst)
  assert.ok(n.samples.every(s => Number.isFinite(s) && s <= actual && s > 0))
  assert.ok(n.min < n.median && n.median < n.best)
  close(n.median, percentile(n.samples, 50))
  close(n.mean, n.samples.reduce((a, b) => a + b, 0) / 100)
  assert.ok(n.worst > 0)
  return `worst ${n.worst.toFixed(2)} / median ${n.median.toFixed(2)} / best ${n.best.toFixed(2)}`
})
check('random PASS: actual 870322.98 strictly beats p95, rank 100%, 1000 finite null samples', () => {
  const r = gate(report, 'random')
  assert.equal(r.status, 'pass')
  assert.equal(r.samples.length, 1000)
  assert.equal(r.paths, 1000)
  assert.equal(r.actual, 870322.98)
  assert.equal(r.above_threshold, true)
  assert.equal(r.percentile_rank, 100)
  assert.ok(r.samples.every(Number.isFinite))
  assert.ok(r.actual > r.p95)
  assert.ok(r.p95 > 0)
  close(r.p95, percentile(r.samples, 95))
  close(r.percentile_rank, 100 * r.samples.filter(s => s < r.actual).length / 1000)
  return `p95 ${r.p95.toFixed(2)} vs Python ${py.gates[3].p95.toFixed(2)}`
})
check('Monte Carlo PASS on return_compounded basis: probability 100%, 1000 paths, drop 110, ruin 0%, finite ordered percentiles', () => {
  const m = gate(report, 'monte_carlo')
  assert.equal(m.status, 'pass')
  assert.equal(m.risk_basis, 'return_compounded')
  assert.equal(m.initial_deposit, 10000)
  assert.equal(m.paths, 1000)
  assert.equal(m.samples.length, 1000)
  assert.equal(m.drop_count, 110)
  assert.equal(m.profitable_count, 1000)
  assert.equal(m.profitable_pct, 100)
  assert.equal(m.ruin_probability_pct, 0)
  assert.ok(m.samples.every(s => Number.isFinite(s) && s > 0))
  assert.ok(m.p5 > 0 && m.p5 <= m.p50 && m.p50 <= m.p95 && m.p95 <= m.max)
  assert.ok(m.min <= m.p5 && m.min === Math.min(...m.samples) && m.max === Math.max(...m.samples))
  assert.ok(m.mean === null || Math.abs(m.mean - m.samples.reduce((a, b) => a + b, 0) / 1000) < 1e-6)
  assert.ok(m.worst_max_drawdown_pct >= 0 && m.worst_max_drawdown_pct <= 100)
  close(m.p5, percentile(m.samples, 5))
  close(m.p50, percentile(m.samples, 50))
  close(m.p95, percentile(m.samples, 95))
  assert.ok(m.metrics.some(x => x.label === 'Risk basis' && x.format === 'text' && x.value === 'Return-compounded from initial deposit'))
  assert.ok(m.limitation.toLowerCase().includes('compounded'))
  assert.ok(report.disclaimer.toLowerCase().includes('percentage returns'))
  return `p5 ${m.p5.toFixed(0)} / p50 ${m.p50.toFixed(0)} / p95 ${m.p95.toFixed(0)} / min ${m.min.toFixed(0)} / worst DD ${m.worst_max_drawdown_pct.toFixed(2)}%`
})
check('no NaN/Infinity anywhere in the report JSON, and every numeric leaf is finite', () => {
  const payload = JSON.stringify(report)
  assert.ok(!payload.includes('NaN') && !payload.includes('Infinity'))
  allFinite(report)
  assert.deepEqual(JSON.parse(payload).gates, report.gates)
  assert.ok(payload.length > 10000)
  return `${payload.length} bytes JSON`
})
check('holdout_pct=25 on the real winner holds out 275 trades and keeps 826 in train', () => {
  const h = evaluateVetting(winner, allRuns, { holdout_pct: 25 })
  const hold = gate(h, 'holdout')
  assert.equal(hold.status, 'pass')
  assert.equal(hold.holdout.trades, 275)
  assert.equal(hold.train.trades, 826)
  assert.equal(h.config.holdout_pct, 25)
  assert.equal(h.config.noise_paths, DEFAULT_CONFIG.noise_paths)
  return '275 holdout / 826 train'
})

// --- headline comparison against the Python snapshot (PRNG differences are expected) --------
const tsNoise = gate(report, 'noise')
const pyNoise = gate(py, 'noise')
const tsRandom = gate(report, 'random')
const pyRandom = gate(py, 'random')
const tsMc = gate(report, 'monte_carlo')
const pyMc = gate(py, 'monte_carlo')
const simulatedPairs = [
  ['noise.worst_net', tsNoise.worst, pyNoise.worst],
  ['noise.median_net', tsNoise.median, pyNoise.median],
  ['noise.best_net', tsNoise.best, pyNoise.best],
  ['random.p95_threshold', tsRandom.p95, pyRandom.p95],
  ['monte_carlo.p5', tsMc.p5, pyMc.p5],
  ['monte_carlo.p50', tsMc.p50, pyMc.p50],
  ['monte_carlo.p95', tsMc.p95, pyMc.p95],
  ['monte_carlo.mean', tsMc.mean, pyMc.mean],
  ['monte_carlo.max', tsMc.max, pyMc.max],
  ['monte_carlo.worst_max_drawdown_pct', tsMc.worst_max_drawdown_pct, pyMc.worst_max_drawdown_pct],
]
const simulation_comparison = simulatedPairs.map(([name, ts, python]) => ({
  metric: name,
  ts: Number(ts.toFixed(6)),
  python: Number(python.toFixed(6)),
  ratio_ts_over_python: Number((ts / python).toFixed(4)),
}))
simulation_comparison.push({
  metric: 'monte_carlo.min', ts: Number(tsMc.min.toFixed(6)), python: Number(pyMc.min.toFixed(6)),
  ratio_ts_over_python: Number((tsMc.min / pyMc.min).toFixed(4)),
})
simulation_comparison.push({
  metric: 'monte_carlo.profitable_pct', ts: tsMc.profitable_pct, python: pyMc.profitable_pct,
  ratio_ts_over_python: Number((tsMc.profitable_pct / pyMc.profitable_pct).toFixed(4)),
})
simulation_comparison.push({
  metric: 'monte_carlo.ruin_probability_pct', ts: tsMc.ruin_probability_pct, python: pyMc.ruin_probability_pct,
  ratio_ts_over_python: null,
})
check('simulated headline magnitudes stay in a plausible PRNG band (statuses equal, central stats within 35%, MC min within 0.2x-5x)', () => {
  for (const row of simulation_comparison) {
    if (row.metric === 'monte_carlo.min') {
      assert.ok(row.ratio_ts_over_python >= 0.2 && row.ratio_ts_over_python <= 5, `MC min ratio ${row.ratio_ts_over_python}`)
    } else if (row.metric === 'monte_carlo.ruin_probability_pct') {
      assert.equal(row.ts, row.python)
    } else if (row.metric === 'monte_carlo.profitable_pct') {
      assert.equal(row.ts, 100)
      assert.equal(row.python, 100)
    } else {
      assert.ok(Math.abs(row.ratio_ts_over_python - 1) <= 0.35, `${row.metric} ratio ${row.ratio_ts_over_python}`)
    }
  }
  return 'not bit parity: TS uses mulberry32(xmur3(seed:salt)); Python uses Mersenne Twister'
})
check('median default evaluation is fast enough for the browser main thread (< 2000 ms)', () => {
  assert.ok(timing.median_ms < 2000, `median ${timing.median_ms} ms`)
  return `median ${timing.median_ms} ms (runs ${timing.iterations_ms.join(', ')} ms)`
})

// --- write evidence -------------------------------------------------------------------------
const failed = checks.filter(c => !c.ok)
const qa = {
  ok: failed.length === 0,
  generated_at: new Date().toISOString(),
  dataset: ID,
  engine: { version: report.version, evidence_level: report.evidence_level },
  timing,
  verdict: report.verdict,
  counts: { passed: report.passed, failed: report.failed, insufficient: report.insufficient, total: report.total },
  gate_statuses: Object.fromEntries(report.gates.map(g => [g.id, g.status])),
  checks: checks.map(c => ({ name: c.name, ok: c.ok, detail: c.detail })),
  deterministic_gates: {
    compared: ['baseline', 'holdout', 'delay', 'parameter_grid'],
    tolerance: '1e-9 relative (absolute floor 1e-9)',
    note: 'Only observed deterministic difference: holdout train profit_factor 1.8713275444688093 vs 1.8713275444688087 (~3e-16 relative); Python 3.12+ compensated float sum() vs JS naive summation. No decision changes.',
  },
  simulation_comparison,
  simulation_note: 'TS and Python samples differ by design (different seeded PRNG families). The QA band is a sanity check of headline magnitudes, not bit-for-bit parity.',
  artifacts: {
    ts_report: 'vetting_ts_winner_report.json',
    ts_qa: 'vetting_ts_qa.json',
    unit_log: 'vetting_ts_unit.log',
    qa_log: 'vetting_ts_qa.log',
    types_log: 'types_vet_ts.log',
  },
}
fs.writeFileSync(path.join(ROOT, 'vetting_ts_winner_report.json'), JSON.stringify(report, null, 2) + '\n', 'utf8')
fs.writeFileSync(path.join(ROOT, 'vetting_ts_qa.json'), JSON.stringify(qa, null, 2) + '\n', 'utf8')

console.log('\nSimulation headline comparison (TS vs stored Python snapshot):')
for (const row of simulation_comparison) {
  console.log(`  ${row.metric.padEnd(32)} TS ${String(row.ts).padStart(14)}  PY ${String(row.python).padStart(14)}  ratio ${row.ratio_ts_over_python ?? '-'}`)
}
console.log(`\nQA RESULT: ${failed.length ? 'FAIL' : 'PASS'} — ${checks.length - failed.length}/${checks.length} checks; verdict ${report.verdict} (${report.passed} pass / ${report.failed} fail / ${report.insufficient} insufficient)`)
if (failed.length) {
  for (const f of failed) console.log(`FAILED: ${f.name} — ${f.detail}`)
  process.exitCode = 1
}
