// Node-native contract tests for the browser vetting engine (port of vetting.py).
// Run: node --test tests/engine/vetting.node.test.ts
import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  DEFAULT_CONFIG, validateConfig, evaluateVetting, GATE_IDS, VERSION, EVIDENCE_LEVEL,
} from '../../src/engine/vetting.ts'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const FAST = { noise_paths: 50, random_paths: 100, monte_carlo_paths: 100 }
const ALL_PASS = { ...FAST, required_grid_size: 49, required_profitable_pct: 100, seed: 1234 }
const AUTO = Symbol('auto')

const num = (v: any): number => (typeof v === 'number' && Number.isFinite(v) ? v : 0)
const sum = (xs: number[]): number => xs.reduce((a, b) => a + b, 0)
const close = (got: number, want: number, eps = 1e-9) =>
  assert.ok(Math.abs(got - want) <= eps, `expected ${want}, got ${got}`)
const stamp = (ms: number): string => new Date(ms).toISOString().slice(0, 19).replace('T', ' ')
const DAY = 86400000

const percentile = (values: number[], pct: number): number => {
  const ordered = [...values].sort((a, b) => a - b)
  const rank = (ordered.length - 1) * pct / 100
  const lo = Math.floor(rank)
  const hi = Math.ceil(rank)
  return ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo)
}

function trade(net: any, opts: any = {}) {
  const {
    close_time = '2024-01-01 00:00:00', seq = 1, open_price = 100.0, close_price = 101.0, side = 'buy',
  } = opts
  return {
    net_profit: net,
    profit: 'profit' in opts ? opts.profit : net,
    open_price, close_price, side, close_time, seq, open_time: close_time,
  }
}

function winningTrades(n = 40, pnl = 10.0) {
  const start = Date.UTC(2024, 0, 1)
  return Array.from({ length: n }, (_, i) => trade(pnl, { close_time: stamp(start + i * DAY), seq: i + 1 }))
}

function makeRun(trades: any[] = winningTrades(), opts: any = {}): any {
  const o = {
    id: 'base-run', name: null, strategy: 'TN_Test_v1', symbol: 'XAUUSD', timeframe: 'M1',
    from_date: '2023-01-01', to_date: '2026-12-01', inputs: AUTO, initial_deposit: 10000.0,
    net: AUTO, pf: AUTO, metrics_overrides: {}, ...opts,
  }
  const nets = trades.map(t => num(t?.net_profit))
  const actual = sum(nets)
  const grossProfit = sum(nets.filter(n => n > 0))
  const grossLoss = -sum(nets.filter(n => n < 0))
  const autoPf = grossLoss > 0 ? grossProfit / grossLoss : null
  const meta: any = {
    strategy: o.strategy, symbol: o.symbol, timeframe: o.timeframe,
    from_date: o.from_date, to_date: o.to_date, initial_deposit: o.initial_deposit,
    currency: 'USD', inputs: o.inputs === AUTO ? { A: '1', B: '2' } : o.inputs,
  }
  const metrics: any = {
    net_profit: o.net === AUTO ? actual : o.net,
    profit_factor: o.pf === AUTO ? autoPf : o.pf,
    total_trades: trades.length,
    initial_deposit: o.initial_deposit,
    final_balance: o.initial_deposit + actual,
    ...o.metrics_overrides,
  }
  return { id: o.id, name: o.name ?? o.id, metadata: meta, trades, analytics: { metrics } }
}

function distinctPeers(n: number, opts: any = {}) {
  const { profitable = true, base_id_prefix = 'grid-peer' } = opts
  const out: any[] = []
  for (let i = 0; i < n; i++) {
    const net = profitable || i ? (i + 1) * 100.0 : -100.0
    out.push(makeRun([], {
      id: `${base_id_prefix}-${String(i).padStart(2, '0')}`, name: `Grid peer ${i}`,
      inputs: { A: String(i + 10), B: '2' }, net, pf: 2.0, metrics_overrides: { total_trades: 50 },
    }))
  }
  return out
}

const gate = (report: any, id: string): any => report.gates.find((g: any) => g.id === id)

function finiteNumbers(value: any, where = 'report'): void {
  if (typeof value === 'number') {
    assert.ok(Number.isFinite(value), `${where} is not finite: ${value}`)
  } else if (Array.isArray(value)) {
    value.forEach((v, i) => finiteNumbers(v, `${where}[${i}]`))
  } else if (value && typeof value === 'object') {
    for (const [k, v] of Object.entries(value)) finiteNumbers(v, `${where}.${k}`)
  }
}

function closeDeep(got: any, want: any, where: string, relEps = 1e-9): void {
  if (typeof want === 'number') {
    assert.equal(typeof got, 'number', `${where} type`)
    assert.ok(Math.abs(got - want) <= relEps * Math.max(1, Math.abs(want)), `${where}: ${got} != ${want}`)
    return
  }
  if (Array.isArray(want)) {
    assert.ok(Array.isArray(got), `${where} should be an array`)
    assert.equal(got.length, want.length, `${where}.length`)
    want.forEach((item, i) => closeDeep(got[i], item, `${where}[${i}]`, relEps))
    return
  }
  if (want && typeof want === 'object') {
    assert.ok(got && typeof got === 'object', `${where} should be an object`)
    assert.deepEqual(Object.keys(got).sort(), Object.keys(want).sort(), `${where} keys`)
    for (const key of Object.keys(want)) closeDeep(got[key], want[key], `${where}.${key}`, relEps)
    return
  }
  assert.deepEqual(got, want, where)
}

// ---------------------------------------------------------------------------
// Config & report shape
// ---------------------------------------------------------------------------

test('DEFAULT_CONFIG matches vetting.py keys and defaults and validateConfig rounds like Python', () => {
  assert.deepEqual({ ...DEFAULT_CONFIG }, {
    holdout_pct: 20, min_profit_factor: 1.20, min_trades: 30, noise_paths: 100, noise_bps: 2.0,
    random_paths: 1000, random_beat_pct: 95, delay_bars: 3, delay_bps_per_bar: 2.0,
    monte_carlo_paths: 1000, monte_carlo_drop_pct: 10, required_grid_size: 49,
    required_profitable_pct: 100, seed: 20261223,
  })
  assert.deepEqual(validateConfig({}), { ...DEFAULT_CONFIG })
  assert.deepEqual(Object.keys(validateConfig({})), Object.keys(DEFAULT_CONFIG))
  const rounded: any = validateConfig({
    noise_paths: 50.4, random_paths: 100.6, min_trades: 30.7, monte_carlo_paths: 200.6,
    delay_bars: 3.2, required_grid_size: 49.4, seed: 42.4, holdout_pct: 25,
  })
  assert.equal(rounded.noise_paths, 50)
  assert.equal(rounded.random_paths, 101)
  assert.equal(rounded.min_trades, 31)
  assert.equal(rounded.monte_carlo_paths, 201)
  assert.equal(rounded.delay_bars, 3)
  assert.equal(rounded.required_grid_size, 49)
  assert.equal(rounded.seed, 42)
  assert.equal(rounded.holdout_pct, 25)
  assert.equal(rounded.profit_factor, undefined)
  // Python round() is half-to-even, not Math.round's half-up.
  assert.equal(validateConfig({ min_trades: 30.5 }).min_trades, 30)
  assert.equal(validateConfig({ min_trades: 31.5 }).min_trades, 32)
  assert.equal(validateConfig({ noise_paths: 50.5 }).noise_paths, 50)
  assert.equal(validateConfig({ random_paths: 101.5 }).random_paths, 102)
  assert.equal(validateConfig({ seed: 42.5 }).seed, 42)
})

test('validateConfig rejects bad field types, unknown keys, and out-of-range values with Python-style errors', () => {
  const bad: any[] = [
    { unknown_key: 1 }, { holdout_pct: 4.99 }, { holdout_pct: 50.01 },
    { min_profit_factor: -0.01 }, { min_profit_factor: 100.01 }, { min_trades: 0 },
    { noise_paths: 49 }, { noise_paths: 5001 }, { noise_bps: -0.01 }, { noise_bps: 100.01 },
    { random_paths: 99 }, { random_paths: 10001 }, { random_beat_pct: 49.9 },
    { random_beat_pct: 100.1 }, { delay_bars: 0 }, { delay_bars: 51 },
    { delay_bps_per_bar: -0.1 }, { delay_bps_per_bar: 100.1 },
    { monte_carlo_paths: 99 }, { monte_carlo_paths: 10001 },
    { monte_carlo_drop_pct: -0.1 }, { monte_carlo_drop_pct: 50.1 },
    { required_grid_size: 0 }, { required_grid_size: 1001 },
    { required_profitable_pct: -0.1 }, { required_profitable_pct: 100.1 },
    { seed: -1 }, { seed: 4294967296 }, { holdout_pct: '20' },
    { holdout_pct: true }, { holdout_pct: null }, { holdout_pct: Number.NaN }, { holdout_pct: Infinity },
  ]
  for (const overrides of bad) {
    assert.throws(() => validateConfig(overrides), Error, JSON.stringify(overrides))
  }
  for (const overrides of [null, [], 'x', 42]) {
    if (overrides === null) continue
    assert.throws(() => validateConfig(overrides as any), /config must be a JSON object/, String(overrides))
  }
  assert.throws(() => validateConfig({ zzz: 1, aaa: 2 } as any), /Unknown config field\(s\): aaa, zzz/)
  assert.throws(() => validateConfig({ holdout_pct: 51 }), /holdout_pct must be between 5–50 \(got 51\)/)
  assert.throws(() => validateConfig({ noise_paths: 49 }), /noise_paths must be between 50–5000 \(got 49\)/)
  assert.throws(() => validateConfig({ seed: 4294967296 }), /seed must be between 0–4\.29497e\+09 \(got 4294967296\)/)
  assert.throws(() => validateConfig({ holdout_pct: '20' } as any), /holdout_pct must be a finite number/)
  assert.throws(() => validateConfig({ holdout_pct: true } as any), /holdout_pct must be a finite number/)
  assert.throws(() => validateConfig({ holdout_pct: Number.NaN }), /holdout_pct must be finite/)
  assert.throws(() => validateConfig({ holdout_pct: Infinity }), /holdout_pct must be finite/)
  // null override is not a number in Python, unlike a missing key.
  assert.throws(() => validateConfig({ holdout_pct: null } as any), /holdout_pct must be a finite number/)
  assert.deepEqual(validateConfig(undefined), { ...DEFAULT_CONFIG })
  assert.deepEqual(validateConfig(null), { ...DEFAULT_CONFIG })
})

test('report shape, prose, gate order and seeded sample counts match the UI/Python contract', () => {
  const before = JSON.stringify(DEFAULT_CONFIG)
  const run = makeRun(winningTrades(6))
  const report: any = evaluateVetting(run, [], {})
  assert.equal(JSON.stringify(DEFAULT_CONFIG), before, 'evaluate must not mutate DEFAULT_CONFIG')
  for (const key of ['version', 'generated_at', 'run', 'config', 'verdict', 'passed', 'failed',
    'insufficient', 'total', 'gates', 'evidence_level', 'disclaimer', 'next_steps']) {
    assert.ok(key in report, key)
  }
  for (const key of ['id', 'name', 'strategy', 'symbol', 'timeframe', 'from_date', 'to_date']) {
    assert.ok(key in report.run, key)
  }
  assert.equal(report.version, VERSION)
  assert.equal(report.version, '0.3.0')
  assert.equal(report.evidence_level, EVIDENCE_LEVEL)
  assert.equal(report.evidence_level, 'report-only')
  assert.equal(report.total, 7)
  assert.deepEqual(report.gates.map((g: any) => g.id), [...GATE_IDS])
  assert.deepEqual([...GATE_IDS], ['baseline', 'holdout', 'noise', 'random', 'delay', 'monte_carlo', 'parameter_grid'])
  assert.deepEqual(report.gates.map((g: any) => g.number), [1, 2, 3, 4, 5, 6, 7])
  assert.deepEqual(report.config, { ...DEFAULT_CONFIG })
  assert.equal(report.config.noise_paths, 100)
  assert.equal(report.config.random_paths, 1000)
  assert.equal(report.config.monte_carlo_paths, 1000)
  assert.equal(gate(report, 'noise').samples.length, 100)
  assert.equal(gate(report, 'random').samples.length, 1000)
  assert.equal(gate(report, 'monte_carlo').samples.length, 1000)
  assert.match(report.generated_at, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$/)
  for (const g of report.gates) {
    assert.ok(['pass', 'fail', 'insufficient'].includes(g.status))
    for (const key of ['title', 'subtitle', 'summary', 'limitation', 'method', 'metrics']) {
      assert.ok(g[key], `${g.id}.${key}`)
    }
    for (const m of g.metrics) {
      assert.deepEqual(Object.keys(m).sort(), ['format', 'label', 'unit', 'value'])
      assert.ok(typeof m.label === 'string' && m.label.length > 0)
      assert.ok(['money', 'percent', 'ratio', 'integer', 'number', 'text', 'date'].includes(m.format))
      assert.ok(m.value === null || typeof m.value === 'number' || typeof m.value === 'string')
    }
  }
  const steps = report.next_steps.join(' ').toLowerCase()
  assert.ok(steps.includes('forward'))
  assert.ok(steps.includes('49'))
  assert.ok(report.disclaimer.toLowerCase().includes('not live approval'))
  assert.ok(report.disclaimer.toLowerCase().includes('report-only'))
  assert.equal(report.passed + report.failed + report.insufficient, 7)
  assert.equal(report.passed, report.gates.filter((g: any) => g.status === 'pass').length)
  assert.equal(report.failed, report.gates.filter((g: any) => g.status === 'fail').length)
  assert.equal(report.insufficient, report.gates.filter((g: any) => g.status === 'insufficient').length)
  const payload = JSON.stringify(report)
  assert.ok(!payload.includes('NaN'))
  assert.ok(!payload.includes('Infinity'))
  finiteNumbers(report)
  assert.deepEqual(JSON.parse(payload).gates.map((g: any) => g.id), [...GATE_IDS])
})

test('NaN/Infinity/bad trade inputs never crash or serialise as non-finite JSON', () => {
  const trades = [
    trade(Number.NaN, { seq: 1, close_time: '2024-01-01', open_price: Number.NaN }),
    trade('not-a-number', { seq: 2, close_time: '2024-01-02', side: null, profit: Infinity }),
    trade(10, { seq: 3, close_time: '2024-01-03', close_price: null }),
    trade(-5, { seq: 4, close_time: '2024-01-04', open_price: null, side: 'sell' }),
  ]
  const run = makeRun(trades, {
    net: Number.NaN, pf: Infinity, metrics_overrides: { initial_deposit: Number.NaN },
  })
  const report: any = evaluateVetting(run, [makeRun([], { id: 'bad-peer', net: Number.NaN, pf: null })], FAST)
  const payload = JSON.stringify(report)
  assert.ok(!payload.includes('NaN'))
  assert.ok(!payload.includes('Infinity'))
  finiteNumbers(report)
  assert.equal(report.gates.length, 7)
  assert.equal(report.total, 7)
  assert.ok(JSON.parse(payload))
})

// ---------------------------------------------------------------------------
// Baseline & holdout
// ---------------------------------------------------------------------------

test('baseline requires minimum trades, positive reported net, and reported PF (PF null passes)', () => {
  let b = gate(evaluateVetting(makeRun(winningTrades(40), { net: 100, pf: null }), [], FAST), 'baseline')
  assert.equal(b.status, 'pass')
  assert.equal(b.profit_factor, null)
  assert.equal(b.trades, 40)
  assert.equal(gate(evaluateVetting(makeRun(winningTrades(10)), [], FAST), 'baseline').status, 'fail')
  assert.equal(gate(evaluateVetting(makeRun(winningTrades(40), { net: 100, pf: 1.0 }), [], FAST), 'baseline').status, 'fail')
  assert.equal(gate(evaluateVetting(makeRun(winningTrades(40), { net: 0, pf: 2.0 }), [], FAST), 'baseline').status, 'fail')
  assert.equal(gate(evaluateVetting(makeRun(winningTrades(40), { net: 100, pf: 1.2 }), [], FAST), 'baseline').status, 'pass')
  b = gate(evaluateVetting(makeRun(winningTrades(40), { net: 100, pf: null }), [], FAST), 'baseline')
  assert.match(b.summary, /Baseline met: 40 closed trades/)
  assert.match(b.summary, /PF ∞ \(no losing trades\)/)
})

test('holdout sorts by close_time then seq, splits chronologically, and rejects a losing holdout', () => {
  const trades: any[] = []
  for (let seq = 10; seq >= 1; seq--) {
    const ts = seq <= 2 ? '2024-01-01 00:00:00' : stamp(Date.UTC(2024, 0, 1) + (seq - 2) * DAY)
    trades.push(trade(seq * 10.0, { close_time: ts, seq }))
  }
  const h = gate(evaluateVetting(makeRun(trades), [], FAST), 'holdout')
  assert.equal(h.status, 'pass')
  assert.equal(h.train.trades, 8)
  assert.equal(h.train.net, 360.0)
  assert.equal(h.train.from_date, '2024-01-01')
  assert.equal(h.train.to_date, '2024-01-07')
  assert.equal(h.holdout.trades, 2)
  assert.equal(h.holdout.net, 190.0)
  assert.equal(h.holdout.from_date, '2024-01-08')
  assert.equal(h.holdout.to_date, '2024-01-09')
  assert.equal(h.holdout.profit_factor, null)
  assert.deepEqual(h.rows.map((r: any) => r.split), ['Train', 'Holdout'])
  assert.ok(h.subtitle.toLowerCase().includes('retrospective'))
  assert.ok(h.subtitle.toLowerCase().includes('not an untouched out-of-sample'))
  assert.ok(h.method.toLowerCase().includes('already includes'))
  assert.ok(h.limitation.toLowerCase().includes('already includes'))

  const losingTrades: any[] = []
  for (let i = 0; i < 8; i++) losingTrades.push(trade(100.0, { close_time: stamp(Date.UTC(2024, 0, 1) + i * DAY), seq: i + 1 }))
  losingTrades.push(trade(-200.0, { close_time: '2024-01-09 00:00:00', seq: 9 }))
  losingTrades.push(trade(-200.0, { close_time: '2024-01-10 00:00:00', seq: 10 }))
  const losing = evaluateVetting(makeRun(losingTrades), [], { ...FAST, min_trades: 5 })
  assert.equal(gate(losing, 'baseline').status, 'pass')
  assert.equal(gate(losing, 'holdout').status, 'fail')
  assert.equal(gate(losing, 'holdout').holdout.net, -400.0)
})

test('holdout uses the minimum-one rule for two trades and stays insufficient below two', () => {
  const trades = [
    trade(10.0, { seq: 1, close_time: '2024-01-01 00:00:00' }),
    trade(20.0, { seq: 2, close_time: '2024-01-02 00:00:00' }),
  ]
  const h = gate(evaluateVetting(makeRun(trades), [], FAST), 'holdout')
  assert.equal(h.status, 'pass')
  assert.equal(h.train.trades, 1)
  assert.equal(h.train.net, 10.0)
  assert.equal(h.holdout.trades, 1)
  assert.equal(h.holdout.net, 20.0)
  assert.ok(h.method.toLowerCase().includes('minimum-one rule'))
  assert.ok(h.method.includes('capped at n − 1'))
  // 2 trades at 50% still leaves one training trade; tiny percentages still hold out at least one.
  for (const pct of [5, 50]) {
    const hh = gate(evaluateVetting(makeRun(trades), [], { ...FAST, holdout_pct: pct }), 'holdout')
    assert.equal(hh.train.trades, 1)
    assert.equal(hh.holdout.trades, 1)
  }
  const one = gate(evaluateVetting(makeRun([trade(10)]), [], FAST), 'holdout')
  assert.equal(one.status, 'insufficient')
  assert.equal(one.train, null)
  assert.equal(one.holdout, null)
  assert.deepEqual(one.rows, [])
  const none = gate(evaluateVetting(makeRun([]), [], FAST), 'holdout')
  assert.equal(none.status, 'insufficient')
  assert.equal(none.train, null)
  assert.equal(none.holdout, null)
})

// ---------------------------------------------------------------------------
// Noise, random, delay
// ---------------------------------------------------------------------------

test('noise: seeded adverse entry/exit shocks, summary counts, and seed sensitivity', () => {
  const cfg = { ...FAST, noise_bps: 100.0, seed: 4242 }
  const trades = [
    trade(10.0, { seq: 1, close_time: '2024-01-01', profit: 10.0, open_price: 100.0, close_price: 110.0 }),
    trade(20.0, { seq: 2, close_time: '2024-01-02', profit: null, open_price: 100.0, close_price: 110.0 }),
  ]
  const run = makeRun(trades)
  const report = evaluateVetting(run, [], cfg)
  const noise: any = gate(report, 'noise')
  assert.equal(noise.samples.length, 50)
  assert.equal(noise.status, 'pass')
  assert.equal(report.config.noise_bps, 100.0)
  assert.equal(noise.paths, 50)
  assert.equal(noise.profitable_count, 50)
  assert.equal(noise.profitable_pct, 100.0)
  assert.equal(noise.degraded_trades, 0)
  assert.equal(noise.sensitivity_coverage_pct, 100.0)
  // Every path is actual net (30) minus non-negative entry+exit shock costs bounded by 6.3.
  for (const s of noise.samples) assert.ok(s <= 30 && s >= 30 - 6.3 - 1e-9, String(s))
  close(noise.min, Math.min(...noise.samples))
  close(noise.worst, Math.min(...noise.samples))
  close(noise.best, Math.max(...noise.samples))
  close(noise.median, percentile(noise.samples, 50))
  close(noise.mean, sum(noise.samples) / 50)
  assert.ok(noise.summary.includes('50 of 50 price-shock paths stay profitable (100.00%)'))
  assert.ok(noise.summary.includes('Trade-level proxy only.'))
  assert.ok(noise.subtitle.toLowerCase().includes('proxy'))
  assert.ok(noise.limitation.toLowerCase().includes('bar'))
  assert.ok(noise.limitation.includes('does not replay bars/ticks'))
  assert.ok(noise.method.includes('profit / raw_move'))
  assert.ok(noise.method.includes('net_profit / raw_move'))
  const again: any = gate(evaluateVetting(run, [], cfg), 'noise')
  assert.deepEqual(noise.samples, again.samples)
  const differentSeed: any = gate(evaluateVetting(run, [], { ...cfg, seed: 4243 }), 'noise')
  assert.notDeepEqual(noise.samples, differentSeed.samples)
  const zeroTrades: any = gate(evaluateVetting(makeRun([trade(5)]), [], FAST), 'noise')
  assert.equal(zeroTrades.status, 'insufficient')
  assert.deepEqual(zeroTrades.samples, [])
  assert.equal(zeroTrades.min, null)
  assert.equal(zeroTrades.median, null)
  assert.equal(zeroTrades.worst, null)
  assert.equal(zeroTrades.mean, null)
  assert.equal(zeroTrades.best, null)
  assert.equal(zeroTrades.paths, 0)
  assert.equal(zeroTrades.profitable_count, 0)
  assert.equal(zeroTrades.profitable_pct, null)
  assert.equal(zeroTrades.degraded_trades, 1)
})

test('missing or invalid price sensitivity is degraded and cannot pass noise or delay', () => {
  const trades = winningTrades(40)
  trades[5].side = null
  const report = evaluateVetting(makeRun(trades), [], FAST)
  const noise: any = gate(report, 'noise')
  const delay: any = gate(report, 'delay')
  assert.equal(noise.status, 'insufficient')
  assert.equal(delay.status, 'insufficient')
  assert.ok(noise.degraded_trades >= 1)
  assert.ok(noise.sensitivity_coverage_pct < 100.0)
  assert.ok(noise.summary.toLowerCase().includes('degraded'))
  assert.equal(noise.samples.length, 50)
  assert.ok(delay.summary.toLowerCase().includes('degraded'))
  const allBad = winningTrades(40)
  for (const t of allBad) t.open_price = null
  const badReport = evaluateVetting(makeRun(allBad), [], FAST)
  assert.equal(gate(badReport, 'noise').status, 'insufficient')
  assert.equal(gate(badReport, 'delay').status, 'insufficient')
  assert.equal(gate(badReport, 'noise').sensitivity_coverage_pct, 0.0)
  assert.equal(gate(badReport, 'delay').sensitivity_coverage_pct, 0.0)
  assert.equal(gate(badReport, 'noise').degraded_trades, 40)
  // A missing/zero profit falls back to net_profit for unit_value; a zero raw move is unusable.
  const fallbackTrades = [
    trade(7, { side: 'buy', open_price: 100, close_price: 110, profit: null }),
    trade(8, { side: 'buy', open_price: 100, close_price: 110, profit: 0 }),
    trade(9, { side: 'buy', open_price: 100, close_price: 100 }),
  ]
  const fb: any = gate(evaluateVetting(makeRun(fallbackTrades), [], FAST), 'noise')
  assert.equal(fb.degraded_trades, 1)
  assert.equal(fb.sensitivity_coverage_pct, 100 * 2 / 3)
})

test('random: sign-flip null, strict percentile threshold, rank, and configured beat percentile', () => {
  const run = makeRun(winningTrades(40))
  const cfg: any = { ...FAST, random_paths: 200, seed: 777 }
  const r: any = gate(evaluateVetting(run, [], cfg), 'random')
  assert.equal(r.samples.length, 200)
  assert.equal(r.actual, 400.0)
  close(r.p95, percentile(r.samples, 95))
  assert.equal(r.above_threshold, r.actual > r.p95)
  assert.equal(r.status, r.above_threshold ? 'pass' : 'fail')
  close(r.percentile_rank, 100.0 * r.samples.filter((s: number) => s < r.actual).length / 200)
  assert.ok(r.samples.every((s: number) => Math.abs(s / 10 - Math.round(s / 10)) < 1e-9))
  const again: any = gate(evaluateVetting(run, [], cfg), 'random')
  assert.deepEqual(r.samples, again.samples)
  const other: any = gate(evaluateVetting(run, [], { ...cfg, seed: 778 }), 'random')
  assert.notDeepEqual(r.samples, other.samples)
  const r90: any = gate(evaluateVetting(run, [], { ...cfg, random_beat_pct: 90 }), 'random')
  assert.equal(r90.beat_pct, 90)
  assert.deepEqual(r90.samples, r.samples)
  close(r90.p95, percentile(r90.samples, 90))
  assert.ok(r90.p95 <= r.p95)
  assert.ok(r.subtitle.toLowerCase().includes('direction-randomised null'))
  assert.ok(r.limitation.toLowerCase().includes('does not recreate random entries'))
  assert.ok(r.limitation.toLowerCase().includes('holding times'))
  assert.ok(r.metrics.some((m: any) => m.label === 'Null p95 threshold'))
  const zeroRun = makeRun([trade(0.0, { seq: 1 }), trade(0.0, { seq: 2, close_time: '2024-01-02' })], { net: 0, pf: 0 })
  const zero: any = gate(evaluateVetting(zeroRun, [], FAST), 'random')
  assert.equal(zero.actual, 0.0)
  assert.equal(zero.p95, 0.0)
  assert.equal(zero.above_threshold, false)
  assert.equal(zero.status, 'fail')
  assert.equal(zero.percentile_rank, 0.0)
  const one: any = gate(evaluateVetting(makeRun([trade(5)]), [], FAST), 'random')
  assert.equal(one.status, 'insufficient')
  assert.deepEqual(one.samples, [])
  assert.equal(one.p95, null)
  assert.equal(one.percentile_rank, null)
  assert.equal(one.above_threshold, false)
  assert.deepEqual(one.metrics.find((m: any) => m.label === 'Actual above threshold'), {
    label: 'Actual above threshold', value: 'n/a', unit: '', format: 'text',
  })
})

test('delay: deterministic adverse entry cost per tested horizon; all-profitable rule and degraded data', () => {
  const cfg = { ...FAST, delay_bars: 3, delay_bps_per_bar: 2.0 }
  const trades = [
    trade(10.0, { seq: 1, close_time: '2024-01-01', profit: 10.0, open_price: 100.0, close_price: 101.0 }),
    trade(30.0, { seq: 2, close_time: '2024-01-02', profit: 20.0, open_price: 200.0, close_price: 202.0 }),
  ]
  const d: any = gate(evaluateVetting(makeRun(trades), [], cfg), 'delay')
  assert.equal(d.status, 'pass')
  assert.deepEqual(d.rows.map((r: any) => r.bars), [1, 2, 3])
  const expected = [39.4, 38.8, 38.2]
  for (let i = 0; i < expected.length; i++) {
    close(d.rows[i].net, expected[i])
    assert.equal(d.rows[i].profitable, true)
    assert.equal(d.rows[i].bars, i + 1)
  }
  close(d.worst_net, 38.2)
  assert.equal(d.bars_tested, 3)
  assert.equal(d.degraded_trades, 0)
  assert.equal(d.sensitivity_coverage_pct, 100.0)
  assert.match(d.summary, /worst net \$38\.20 at 3 of 3 bar\(s\)/)
  assert.ok(d.metrics.some((m: any) => m.label === 'Profitable horizons' && m.value === 3))
  const failingCfg = { ...FAST, delay_bars: 3, delay_bps_per_bar: 100.0 }
  const tiny = [trade(0.1, { seq: 1 }), trade(0.1, { seq: 2, close_time: '2024-01-02' })]
  const failing: any = gate(evaluateVetting(makeRun(tiny), [], failingCfg), 'delay')
  assert.equal(failing.status, 'fail')
  assert.ok(failing.rows.length === 3 && failing.rows.every((r: any) => r.net <= 0))
  assert.ok(failing.rows.every((r: any) => r.profitable === false))
  assert.ok(failing.subtitle.toLowerCase().includes('proxy'))
  assert.ok(failing.limitation.toLowerCase().includes('not actual bar-by-bar fill simulation'))
  const one: any = gate(evaluateVetting(makeRun([trade(5)]), [], FAST), 'delay')
  assert.equal(one.status, 'insufficient')
  assert.deepEqual(one.rows, [])
  assert.equal(one.worst_net, null)
  assert.equal(one.degraded_trades, 1)
  assert.equal(one.sensitivity_coverage_pct, 0.0)
})

// ---------------------------------------------------------------------------
// Monte Carlo
// ---------------------------------------------------------------------------

test('Monte Carlo falls back to fixed-dollar bootstrap+skip with drop stats and deterministic samples', () => {
  const trades = [10, -5, 20, -15, 30, -10].map((v, i) =>
    trade(v, { seq: i + 1, close_time: `2024-01-0${i + 1}` }))
  const cfg: any = { ...FAST, monte_carlo_paths: 200, monte_carlo_drop_pct: 20, seed: 99 }
  const run = makeRun(trades)
  const mc: any = gate(evaluateVetting(run, [], cfg), 'monte_carlo')
  assert.equal(mc.risk_basis, 'fixed_dollar_fallback')
  assert.equal(mc.samples.length, 200)
  assert.equal(mc.paths, 200)
  assert.equal(mc.drop_count, 1)
  assert.equal(mc.status, mc.profitable_pct >= 100.0 ? 'pass' : 'fail')
  close(mc.profitable_pct, 100.0 * mc.samples.filter((s: number) => s > 0).length / 200)
  assert.equal(mc.profitable_count, mc.samples.filter((s: number) => s > 0).length)
  close(mc.p5, percentile(mc.samples, 5))
  close(mc.p50, percentile(mc.samples, 50))
  close(mc.p95, percentile(mc.samples, 95))
  close(mc.min, Math.min(...mc.samples))
  close(mc.max, Math.max(...mc.samples))
  close(mc.mean, sum(mc.samples) / 200)
  assert.ok(mc.p5 <= mc.p50 && mc.p50 <= mc.p95)
  assert.ok(mc.worst_max_drawdown_pct >= 0.0)
  assert.ok(mc.ruin_probability_pct >= 0.0 && mc.ruin_probability_pct <= 100.0)
  assert.ok(new Set(mc.samples).size > 1)
  assert.equal(mc.initial_deposit, 10000)
  assert.ok(mc.limitation.toLowerCase().includes('fixed-dollar'))
  assert.ok(mc.limitation.toLowerCase().includes('not return-compounded'))
  assert.ok(mc.subtitle.toLowerCase().includes('fixed-dollar'))
  assert.ok(mc.limitation.toLowerCase().includes('not tick-level'))
  assert.ok(mc.subtitle.toLowerCase().includes('bootstrap'))
  assert.ok(mc.subtitle.toLowerCase().includes('skip'))
  const basisMetric = mc.metrics.filter((m: any) => m.label === 'Risk basis')
  assert.equal(basisMetric.length, 1)
  assert.equal(basisMetric[0].format, 'text')
  assert.equal(basisMetric[0].value, 'Fixed-dollar fallback (not return-compounded)')
  assert.ok(evaluateVetting(run, [], cfg).disclaimer.toLowerCase().includes('fixed-dollar fallback'))
  const again: any = gate(evaluateVetting(run, [], cfg), 'monte_carlo')
  assert.deepEqual(mc.samples, again.samples)
  const noDrop: any = gate(evaluateVetting(run, [], { ...cfg, monte_carlo_drop_pct: 0 }), 'monte_carlo')
  assert.equal(noDrop.drop_count, 0)
  assert.notDeepEqual(noDrop.samples, mc.samples)
  // required_profitable_pct drives pass/fail, and 100% requires every path profitable.
  const strict: any = gate(evaluateVetting(run, [], { ...cfg, required_profitable_pct: 100 }), 'monte_carlo')
  assert.equal(strict.status, strict.profitable_pct >= 100 ? 'pass' : 'fail')
  const loose: any = gate(evaluateVetting(run, [], { ...cfg, required_profitable_pct: 0 }), 'monte_carlo')
  assert.equal(loose.status, 'pass')
})

test('Monte Carlo detects ruin/max drawdown in the additive fallback and fixed required_pct failure', () => {
  const run = makeRun([
    trade(-50.0, { seq: 1 }), trade(-50.0, { seq: 2, close_time: '2024-01-02' }),
  ], { net: -100.0, pf: 0.0, initial_deposit: 100.0 })
  const cfg: any = { ...FAST, monte_carlo_paths: 100, monte_carlo_drop_pct: 0 }
  const mc: any = gate(evaluateVetting(run, [], cfg), 'monte_carlo')
  assert.equal(mc.status, 'fail')
  assert.equal(mc.risk_basis, 'fixed_dollar_fallback')
  assert.equal(mc.profitable_pct, 0.0)
  assert.equal(mc.ruin_probability_pct, 100.0)
  close(mc.worst_max_drawdown_pct, 100.0)
  assert.equal(mc.min, -100.0)
  assert.equal(mc.p50, -100.0)
  // Mixed sign fallback with no drop: some bootstrapped paths lose, so a 100% requirement fails.
  const mixed = makeRun([trade(1.0, { seq: 1 }), trade(-10.0, { seq: 2, close_time: '2024-01-02' })], {
    net: -9.0, pf: 0.1, initial_deposit: 100.0,
  })
  const mm: any = gate(evaluateVetting(mixed, [], { ...cfg, monte_carlo_paths: 200 }), 'monte_carlo')
  assert.ok(mm.profitable_count < 200)
  assert.equal(mm.status, 'fail')
  assert.ok(mm.samples.some((s: number) => s > 0) && mm.samples.some((s: number) => s <= 0))
})

test('Monte Carlo return basis compounds per-trade percentage returns and reports drawdown/ruin', () => {
  const trades: any[] = [
    trade(100.0, { seq: 1, close_time: '2024-01-01' }),
    trade(-110.0, { seq: 2, close_time: '2024-01-02' }),
  ]
  trades[0].balance_after = 1100.0
  trades[1].balance_after = 990.0
  const run = makeRun(trades, { net: 0.0, pf: 0.0, initial_deposit: 1000.0 })
  const cfg: any = { ...FAST, monte_carlo_paths: 200, monte_carlo_drop_pct: 0, seed: 99 }
  const report: any = evaluateVetting(run, [], cfg)
  const mc: any = gate(report, 'monte_carlo')
  assert.equal(mc.risk_basis, 'return_compounded')
  assert.equal(mc.samples.length, 200)
  const rounded = [...new Set(mc.samples.map((s: number) => Math.round(s * 1e6) / 1e6))].sort((a, b) => a - b)
  assert.deepEqual(rounded, [-190, -10, 210])
  for (const sample of mc.samples) {
    assert.ok([210.0, -10.0, -190.0].some(e => Math.abs(sample - e) < 1e-6), String(sample))
  }
  assert.equal(mc.profitable_count, mc.samples.filter((s: number) => s > 0).length)
  close(mc.profitable_pct, 100.0 * mc.profitable_count / 200)
  close(mc.p5, percentile(mc.samples, 5))
  close(mc.p50, percentile(mc.samples, 50))
  close(mc.p95, percentile(mc.samples, 95))
  close(mc.min, Math.min(...mc.samples))
  close(mc.mean, sum(mc.samples) / 200)
  close(mc.worst_max_drawdown_pct, 19.0)
  assert.equal(mc.ruin_probability_pct, 0.0)
  assert.ok(mc.subtitle.toLowerCase().includes('return-compounded'))
  assert.ok(mc.method.includes('balance_after'))
  assert.ok(mc.method.includes('Compound each path from the initial deposit'))
  assert.ok(mc.limitation.toLowerCase().includes('compounded'))
  assert.ok(mc.limitation.toLowerCase().includes('percentage returns'))
  assert.ok(report.disclaimer.toLowerCase().includes('percentage returns'))
  const basisMetrics = mc.metrics.filter((m: any) => m.label === 'Risk basis')
  assert.equal(basisMetrics.length, 1)
  assert.equal(basisMetrics[0].format, 'text')
  assert.ok(basisMetrics[0].value.toLowerCase().includes('return-compounded'))
  const again: any = gate(evaluateVetting(run, [], cfg), 'monte_carlo')
  assert.deepEqual(mc.samples, again.samples)
  const other: any = gate(evaluateVetting(run, [], { ...cfg, seed: 100 }), 'monte_carlo')
  assert.notDeepEqual(mc.samples, other.samples)
})

test('Monte Carlo falls back to fixed dollars when any pre-trade balance/return basis is invalid', () => {
  const baseTrades = () => [
    trade(1000.0, { seq: 1, close_time: '2024-01-01' }),
    trade(-500.0, { seq: 2, close_time: '2024-01-02' }),
  ]
  const partial = baseTrades() as any[]
  partial[0].balance_after = 11000.0
  const invalid = baseTrades() as any[]
  invalid[0].balance_after = 100.0
  invalid[1].balance_after = 9500.0
  const nonfinite = baseTrades() as any[]
  nonfinite[0].balance_after = Number.NaN
  nonfinite[1].balance_after = 9500.0
  const cases: [string, any[]][] = [
    ['missing', baseTrades()], ['partial', partial], ['nonpositive-pretrade', invalid], ['nonfinite', nonfinite],
  ]
  const cfg: any = { ...FAST, monte_carlo_paths: 200, monte_carlo_drop_pct: 0, seed: 99 }
  for (const [label, trades] of cases) {
    const run = makeRun(trades, { net: 500.0, pf: 2.0, initial_deposit: 10000.0 })
    const report: any = evaluateVetting(run, [], cfg)
    const mc: any = gate(report, 'monte_carlo')
    assert.equal(mc.risk_basis, 'fixed_dollar_fallback', label)
    assert.equal(new Set(mc.samples).size, 3, label)
    for (const sample of mc.samples) {
      assert.ok([2000.0, 500.0, -1000.0].some(e => Math.abs(sample - e) < 1e-6), `${label}: ${sample}`)
    }
    assert.ok(mc.subtitle.toLowerCase().includes('fixed-dollar'), label)
    assert.ok(mc.limitation.toLowerCase().includes('not return-compounded'), label)
    assert.ok(report.disclaimer.toLowerCase().includes('fixed-dollar fallback'), label)
    const basisMetrics = mc.metrics.filter((m: any) => m.label === 'Risk basis')
    assert.equal(basisMetrics.length, 1, label)
    assert.ok(basisMetrics[0].value.toLowerCase().includes('fixed-dollar'), label)
    // risk_basis is also fixed for tiny runs even when a balance basis exists.
    const one: any = gate(evaluateVetting(makeRun([trade(5)]), [], cfg), 'monte_carlo')
    assert.equal(one.risk_basis, 'fixed_dollar_fallback')
    assert.equal(one.status, 'insufficient')
    assert.deepEqual(one.samples, [])
    assert.equal(one.p5, null)
  }
})

// ---------------------------------------------------------------------------
// Parameter grid
// ---------------------------------------------------------------------------

test('parameter grid matches metadata, drops target id / own settings / duplicates, and honours thresholds', () => {
  const base = makeRun(winningTrades(2), { id: 'base-run', name: 'Base', inputs: { A: '1', B: '2' } })
  const peers: any[] = [
    makeRun([], { id: 'p1-base-settings', inputs: { B: '2', A: '1' }, net: 999, pf: 9.0 }),
    makeRun([], { id: 'p2', inputs: { A: '3', B: '2' }, net: 500, pf: 2.0, metrics_overrides: { total_trades: 80 } }),
    makeRun([], { id: 'p3-dup-of-p2', inputs: { B: '2', A: '3' }, net: -100, pf: 0.5, metrics_overrides: { total_trades: 12 } }),
    makeRun([], { id: 'p6', inputs: { A: '4', B: '2' }, net: -100, pf: 0.5 }),
    makeRun([], { id: 'p7-no-inputs', inputs: null, net: 50, pf: 1.5 }),
    makeRun([], { id: 'p4-other-period', inputs: { A: '8', B: '2' }, from_date: '2022-01-01', net: 500, pf: 2.0 }),
    makeRun([], { id: 'p5-other-strategy', inputs: { A: '9', B: '2' }, strategy: 'Other', net: 500, pf: 2.0 }),
    makeRun([], { id: 'base-run', inputs: { A: '999', B: '2' }, net: 500, pf: 2.0 }),
    base,
  ]
  const cfg: any = { ...FAST, required_grid_size: 4, required_profitable_pct: 75 }
  const report: any = evaluateVetting(base, peers, cfg)
  const grid: any = gate(report, 'parameter_grid')
  assert.equal(grid.available_count, 4)
  assert.equal(grid.required_grid_size, 4)
  assert.equal(grid.profitable_count, 3)
  assert.equal(grid.profitable_pct, 75.0)
  assert.deepEqual(grid.rows.map((r: any) => r.id), ['p2', 'p6', 'p7-no-inputs'])
  assert.deepEqual(grid.rows[0], { id: 'p2', name: 'p2', net: 500.0, profit_factor: 2.0, trades: 80 })
  assert.deepEqual(grid.base, { id: 'base-run', name: 'Base', net: 20.0, profit_factor: null, trades: 2 })
  assert.equal(grid.status, 'pass')
  assert.equal(gate(evaluateVetting(base, peers, { ...cfg, required_profitable_pct: 100 }), 'parameter_grid').status, 'fail')
  assert.equal(gate(evaluateVetting(base, peers, { ...cfg, required_grid_size: 5 }), 'parameter_grid').status, 'insufficient')
  assert.ok(grid.method.toLowerCase().includes('distinct'))
  assert.ok(grid.limitation.toLowerCase().includes('same strategy'))
  assert.ok(grid.limitation.toLowerCase().includes('duplicates'))
  assert.ok(grid.limitation.includes('49'))
  assert.ok(grid.summary.includes('not a fabricated sweep'))
  assert.ok(gate(evaluateVetting(base, peers, { ...cfg, required_grid_size: 5 }), 'parameter_grid').summary.includes('No peers were fabricated.'))
  // Metadata array order must not matter for the duplicate key.
  assert.deepEqual(grid.metrics.map((m: any) => m.label), [
    'Available settings', 'Required settings', 'Profitable settings', 'Profitable %', 'Required profitable %',
  ])
})

test('parameter grid requires 49 distinct settings by default and passes only when all are profitable', () => {
  const base = makeRun(winningTrades(2), { id: 'base-run' })
  const cfg: any = { ...FAST, required_grid_size: 49, required_profitable_pct: 100 }
  const below: any = gate(evaluateVetting(base, distinctPeers(47), cfg), 'parameter_grid')
  assert.equal(below.available_count, 48)
  assert.equal(below.status, 'insufficient')
  assert.ok(below.summary.includes('NEED DATA'))
  assert.ok(below.summary.includes('48 are required') === false)
  assert.ok(below.summary.includes('49 are required'))
  const exactly: any = gate(evaluateVetting(base, distinctPeers(48), cfg), 'parameter_grid')
  assert.equal(exactly.available_count, 49)
  assert.equal(exactly.profitable_count, 49)
  assert.equal(exactly.profitable_pct, 100.0)
  assert.equal(exactly.status, 'pass')
  const withExtra: any = gate(evaluateVetting(base, distinctPeers(49), cfg), 'parameter_grid')
  assert.equal(withExtra.available_count, 50)
  assert.equal(withExtra.status, 'pass')
  const oneLoser = distinctPeers(48)
  const last = oneLoser[oneLoser.length - 1]
  oneLoser[oneLoser.length - 1] = makeRun([], {
    id: last.id, inputs: { A: 'loser', B: '2' }, net: -100, pf: 0.5, metrics_overrides: { total_trades: 50 },
  })
  const counted: any = gate(evaluateVetting(base, oneLoser, cfg), 'parameter_grid')
  assert.equal(counted.available_count, 49)
  assert.equal(counted.profitable_count, 48)
  assert.equal(counted.status, 'fail')
  // Peer run order must not change the dedupe-by-first-id outcome: candidates are sorted by id.
  const shuffled = [...distinctPeers(48)].reverse()
  const reordered: any = gate(evaluateVetting(base, shuffled, cfg), 'parameter_grid')
  assert.deepEqual(reordered.rows.map((r: any) => r.id), exactly.rows.map((r: any) => r.id))
})

// ---------------------------------------------------------------------------
// Edge cases, verdict precedence, determinism
// ---------------------------------------------------------------------------

test('zero trades are all insufficient (HOLD); one trade fails only baseline (REJECT)', () => {
  const zero: any = evaluateVetting(makeRun([], { net: 0, pf: null }), [], FAST)
  assert.equal(zero.verdict, 'HOLD')
  assert.equal(zero.total, 7)
  assert.equal(zero.passed, 0)
  assert.equal(zero.failed, 0)
  assert.equal(zero.insufficient, 7)
  assert.ok(zero.gates.every((g: any) => g.status === 'insufficient'))
  for (const id of ['holdout', 'noise', 'random', 'delay', 'monte_carlo']) {
    const g = gate(zero, id)
    assert.ok(!g.samples || g.samples.length === 0, id)
  }
  assert.equal(gate(zero, 'monte_carlo').risk_basis, 'fixed_dollar_fallback')
  JSON.stringify(zero)
  const one: any = evaluateVetting(makeRun([trade(100.0)], { net: 100.0, pf: null }), [], FAST)
  assert.equal(gate(one, 'baseline').status, 'fail')
  for (const id of ['holdout', 'noise', 'random', 'delay', 'monte_carlo']) {
    assert.equal(gate(one, id).status, 'insufficient', id)
  }
  assert.equal(gate(one, 'parameter_grid').status, 'insufficient')
  assert.equal(one.verdict, 'REJECT')
  assert.equal(one.failed, 1)
  assert.equal(one.passed, 0)
})

test('verdict precedence is fail -> REJECT, else insufficient -> HOLD, else ADVANCE', () => {
  const winning = makeRun(winningTrades(40))
  const advance: any = evaluateVetting(winning, distinctPeers(48), ALL_PASS)
  assert.equal(advance.verdict, 'ADVANCE')
  assert.deepEqual([advance.passed, advance.failed, advance.insufficient], [7, 0, 0])
  assert.deepEqual(advance.gates.map((g: any) => g.status), Array(7).fill('pass'))
  assert.ok((advance.gates[0].limitation + ' ' + advance.disclaimer).toLowerCase().includes('forward test'))
  assert.ok(advance.disclaimer.toLowerCase().includes('not live approval'))
  const hold: any = evaluateVetting(winning, distinctPeers(47), ALL_PASS)
  assert.equal(hold.verdict, 'HOLD')
  assert.deepEqual([hold.passed, hold.failed, hold.insufficient], [6, 0, 1])
  assert.equal(gate(hold, 'parameter_grid').status, 'insufficient')
  const losingTrades: any[] = []
  for (let i = 0; i < 32; i++) losingTrades.push(trade(20.0, { close_time: stamp(Date.UTC(2024, 0, 1) + i * DAY), seq: i + 1 }))
  for (let i = 0; i < 8; i++) losingTrades.push(trade(-30.0, { close_time: stamp(Date.UTC(2024, 1, 2) + i * DAY), seq: 33 + i }))
  const losing: any = evaluateVetting(makeRun(losingTrades), [], FAST)
  assert.equal(gate(losing, 'baseline').status, 'pass')
  assert.equal(gate(losing, 'holdout').status, 'fail')
  assert.equal(losing.verdict, 'REJECT')
  assert.ok(losing.failed >= 1 && losing.insufficient >= 1)
  assert.equal(losing.passed + losing.failed + losing.insufficient, 7)
})

test('evaluation is deterministic per seed, gates are independent, and inputs are not mutated', () => {
  const run = makeRun(winningTrades(40))
  const peers = distinctPeers(3)
  const snapshot = JSON.stringify({ run, peers })
  const a: any = evaluateVetting(run, peers, ALL_PASS)
  const b: any = evaluateVetting(run, peers, ALL_PASS)
  assert.equal(JSON.stringify({ run, peers }), snapshot, 'inputs must not be mutated')
  assert.deepEqual(a.gates, b.gates)
  assert.equal(a.generated_at, b.generated_at)
  // Changing unrelated noise/delay settings must not perturb the random or Monte Carlo seeds.
  const c: any = evaluateVetting(run, peers, { ...ALL_PASS, noise_paths: 51, delay_bars: 5 })
  assert.deepEqual(gate(c, 'random').samples, gate(a, 'random').samples)
  assert.equal(gate(c, 'random').status, gate(a, 'random').status)
  // Same for MC when noise/delay config changes; MC depends only on its own config and the trades.
  assert.deepEqual(gate(c, 'monte_carlo').samples, gate(a, 'monte_carlo').samples)
  // Default config is unchanged and a full custom config is accepted as well as partial overrides.
  assert.deepEqual(validateConfig({}), { ...DEFAULT_CONFIG })
  const d: any = evaluateVetting(run, peers, a.config)
  assert.deepEqual([d.verdict, d.passed, d.failed, d.insufficient], [a.verdict, a.passed, a.failed, a.insufficient])
  // JSON round-trip is stable.
  assert.deepEqual(JSON.parse(JSON.stringify(a)).gates, a.gates)
  // Changing the seed changes simulated samples (delay/holdout/grid remain unchanged).
  const e: any = evaluateVetting(run, peers, { ...ALL_PASS, seed: 4321 })
  assert.deepEqual(gate(e, 'delay').rows, gate(a, 'delay').rows)
  assert.deepEqual(gate(e, 'holdout').holdout, gate(a, 'holdout').holdout)
  assert.notDeepEqual(gate(e, 'random').samples, gate(a, 'random').samples)
  assert.notDeepEqual(gate(e, 'noise').samples, gate(a, 'noise').samples)
  // All-winning trades make every bootstrap draw +400, so MC samples are degenerate here; the
  // mixed-trade and return-basis tests above cover MC seed variation.
})

// ---------------------------------------------------------------------------
// Stored winner snapshot regression + performance smoke
// ---------------------------------------------------------------------------

test('winner snapshot: default vetting stays REJECT 5/1/1 with the same gate verdicts and honest MC basis', () => {
  const runsDir = path.join(ROOT, 'public/static/runs')
  const winName = 'tn-master-rebuild-v1-11-sample-mt5-report-5e4449.json'
  const winner: any = JSON.parse(fs.readFileSync(path.join(runsDir, winName), 'utf8'))
  const all: any[] = fs.readdirSync(runsDir).filter(f => f.endsWith('.json'))
    .map(f => JSON.parse(fs.readFileSync(path.join(runsDir, f), 'utf8')))
  const staticReport: any = JSON.parse(fs.readFileSync(
    path.join(ROOT, 'public/static/vet/tn-master-rebuild-v1-11-sample-mt5-report-5e4449.json'), 'utf8'))
  const started = performance.now()
  const report: any = evaluateVetting(winner, all, {})
  const elapsed = performance.now() - started
  assert.ok(elapsed < 2000, `default vetting took ${elapsed.toFixed(0)}ms (aim < 2000ms)`)
  assert.equal(report.verdict, 'REJECT')
  assert.deepEqual([report.passed, report.failed, report.insufficient, report.total], [5, 1, 1, 7])
  assert.deepEqual(report.gates.map((g: any) => g.status),
    ['pass', 'pass', 'pass', 'pass', 'fail', 'pass', 'insufficient'])
  assert.deepEqual(report.gates.map((g: any) => g.id), staticReport.gates.map((g: any) => g.id))
  assert.deepEqual(report.config, staticReport.config)
  assert.equal(report.evidence_level, 'report-only')
  assert.deepEqual(report.run, staticReport.run)
  // Deterministic gates should be numerically identical to the stored Python report.
  for (const id of ['baseline', 'holdout', 'delay', 'parameter_grid']) {
    const got = gate(report, id)
    const want = gate(staticReport, id)
    assert.equal(got.status, want.status, id)
    for (const key of ['net', 'profit_factor', 'trades', 'train', 'holdout', 'rows', 'base',
      'available_count', 'required_grid_size', 'profitable_count', 'profitable_pct', 'worst_net', 'bars_tested']) {
      if (!(key in want)) continue
      closeDeep(got[key], want[key], `${id}.${key}`)
    }
  }
  const baseline: any = gate(report, 'baseline')
  assert.equal(baseline.trades, 1101)
  assert.equal(baseline.net, 870322.98)
  assert.equal(baseline.profit_factor, 4.29)
  const holdout: any = gate(report, 'holdout')
  assert.equal(holdout.holdout.trades, 220)
  assert.equal(holdout.train.trades, 881)
  close(holdout.holdout.net, 705240.0)
  close(holdout.train.net, 165082.98, 1e-6)
  close(holdout.holdout.profit_factor, 10.422044088176353, 1e-9)
  const noise: any = gate(report, 'noise')
  assert.equal(noise.status, 'pass')
  assert.equal(noise.samples.length, 100)
  assert.equal(noise.profitable_count, 100)
  assert.equal(noise.profitable_pct, 100.0)
  assert.equal(noise.degraded_trades, 0)
  assert.equal(noise.sensitivity_coverage_pct, 100.0)
  assert.ok(noise.worst > 0 && noise.worst < baseline.net)
  assert.ok(noise.samples.every((s: number) => Number.isFinite(s) && s < baseline.net))
  assert.ok(noise.min <= noise.median && noise.median <= noise.best)
  const random: any = gate(report, 'random')
  assert.equal(random.status, 'pass')
  assert.equal(random.actual, 870322.98)
  assert.equal(random.samples.length, 1000)
  assert.equal(random.percentile_rank, 100.0)
  assert.equal(random.above_threshold, true)
  assert.ok(random.actual > random.p95)
  assert.ok(random.p95 > 0)
  close(random.p95, percentile(random.samples, 95))
  const delay: any = gate(report, 'delay')
  assert.equal(delay.status, 'fail')
  assert.equal(delay.bars_tested, 3)
  assert.equal(delay.sensitivity_coverage_pct, 100.0)
  assert.equal(delay.degraded_trades, 0)
  assert.deepEqual(delay.rows.map((r: any) => r.bars), [1, 2, 3])
  assert.deepEqual(delay.rows.map((r: any) => r.profitable), [true, true, false])
  close(delay.worst_net, staticReport.gates[4].worst_net, 1e-6)
  assert.ok(delay.worst_net < 0)
  assert.ok(delay.summary.includes('at 3 bar(s)'))
  for (let i = 0; i < 3; i++) {
    close(delay.rows[i].net, staticReport.gates[4].rows[i].net, 1e-6)
    close(delay.rows[i].cost, staticReport.gates[4].rows[i].cost, 1e-6)
  }
  const mc: any = gate(report, 'monte_carlo')
  assert.equal(mc.status, 'pass')
  assert.equal(mc.risk_basis, 'return_compounded')
  assert.equal(mc.initial_deposit, 10000)
  assert.equal(mc.drop_count, 110)
  assert.equal(mc.paths, 1000)
  assert.equal(mc.samples.length, 1000)
  assert.equal(mc.profitable_count, 1000)
  assert.equal(mc.profitable_pct, 100.0)
  assert.equal(mc.ruin_probability_pct, 0.0)
  assert.ok(mc.worst_max_drawdown_pct >= 0 && mc.worst_max_drawdown_pct <= 100)
  assert.ok(mc.p5 <= mc.p50 && mc.p50 <= mc.p95)
  assert.ok(mc.p5 > 0)
  assert.ok(mc.samples.every((s: number) => Number.isFinite(s)))
  close(mc.p5, percentile(mc.samples, 5))
  close(mc.p50, percentile(mc.samples, 50))
  close(mc.p95, percentile(mc.samples, 95))
  assert.ok(mc.min <= mc.p5 && mc.p95 <= mc.max)
  assert.ok(mc.metrics.some((m: any) => m.label === 'Risk basis' && m.format === 'text' &&
    m.value === 'Return-compounded from initial deposit'))
  assert.ok(report.disclaimer.toLowerCase().includes('percentage returns'))
  const grid: any = gate(report, 'parameter_grid')
  assert.equal(grid.status, 'insufficient')
  assert.equal(grid.available_count, 3)
  assert.equal(grid.required_grid_size, 49)
  assert.equal(grid.profitable_count, 3)
  assert.equal(grid.profitable_pct, 100.0)
  assert.deepEqual(grid.rows.map((r: any) => r.id),
    ['tn-master-rebuild-v1-11-tn-v111-uniform074-full-4d7ec5', 'tn-master-rebuild-v1-11-tn-v111-uniform075-full-6bdbcf'])
  assert.deepEqual(grid.base, staticReport.gates[6].base)
  assert.ok(grid.summary.includes('Only 3 distinct stored setting(s)'))
  assert.ok(grid.summary.includes('49 are required'))
  finiteNumbers(report)
  const payload = JSON.stringify(report)
  assert.ok(!payload.includes('NaN') && !payload.includes('Infinity'))
  // Holdout parameter 25 on the real winner must hold out 275 of 1101 trades.
  const h25: any = gate(evaluateVetting(winner, all, { holdout_pct: 25 }), 'holdout')
  assert.equal(h25.holdout.trades, 275)
  assert.equal(h25.train.trades, 826)
  console.log(`winner default evaluation: ${elapsed.toFixed(1)}ms; verdict ${report.verdict} ${report.passed}/${report.failed}/${report.insufficient}`)
})
