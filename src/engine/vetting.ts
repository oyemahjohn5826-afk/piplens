/**
 * Report-only strategy vetting for PipLens, ported from vetting.py.
 *
 * Pure TypeScript: no Node built-ins, no DOM, no dependencies. Evaluation is synchronous
 * and deterministic per seed. Each randomised gate hashes `seed:salt` into its own
 * mulberry32 stream, so gates are independent and repeatable. The JS streams are NOT
 * expected to reproduce Python's Mersenne Twister samples bit-for-bit.
 *
 * Everything here is an approximation from closed-trade report data: no bars, ticks or
 * EA decision logic are replayed. The report is never a live approval.
 */
import type { RunPayload } from '../lib'

export const VERSION = '0.3.0'
export const EVIDENCE_LEVEL = 'report-only'

export type VettingConfig = {
  holdout_pct: number
  min_profit_factor: number
  min_trades: number
  noise_paths: number
  noise_bps: number
  random_paths: number
  random_beat_pct: number
  delay_bars: number
  delay_bps_per_bar: number
  monte_carlo_paths: number
  monte_carlo_drop_pct: number
  required_grid_size: number
  required_profitable_pct: number
  seed: number
}

/** Identical keys and defaults to vetting.DEFAULT_CONFIG. Frozen so callers cannot mutate policy. */
export const DEFAULT_CONFIG: Readonly<VettingConfig> = Object.freeze({
  holdout_pct: 20,
  min_profit_factor: 1.20,
  min_trades: 30,
  noise_paths: 100,
  noise_bps: 2.0,
  random_paths: 1000,
  random_beat_pct: 95,
  delay_bars: 3,
  delay_bps_per_bar: 2.0,
  monte_carlo_paths: 1000,
  monte_carlo_drop_pct: 10,
  required_grid_size: 49,
  required_profitable_pct: 100,
  seed: 20261223,
})

/** field -> [minimum, maximum, is_count] */
const SPECS: Record<keyof VettingConfig, readonly [number, number, boolean]> = {
  holdout_pct: [5.0, 50.0, false],
  min_profit_factor: [0.0, 100.0, false],
  min_trades: [1, 100000, true],
  noise_paths: [50, 5000, true],
  noise_bps: [0.0, 100.0, false],
  random_paths: [100, 10000, true],
  random_beat_pct: [50.0, 100.0, false],
  delay_bars: [1, 50, true],
  delay_bps_per_bar: [0.0, 100.0, false],
  monte_carlo_paths: [100, 10000, true],
  monte_carlo_drop_pct: [0.0, 50.0, false],
  required_grid_size: [1, 1000, true],
  required_profitable_pct: [0.0, 100.0, false],
  seed: [0, 4294967295, true],
}
const MATCH_KEYS = ['strategy', 'symbol', 'timeframe', 'from_date', 'to_date'] as const

export const GATE_IDS = ['baseline', 'holdout', 'noise', 'random', 'delay', 'monte_carlo', 'parameter_grid'] as const
export type GateId = typeof GATE_IDS[number]
export type GateStatus = 'pass' | 'fail' | 'insufficient'
export type GateFormat = 'money' | 'percent' | 'ratio' | 'integer' | 'number' | 'text' | 'date'
export type GateMetric = { label: string; value: number | string | null; unit: string; format: GateFormat }
export type VettingVerdict = 'ADVANCE' | 'HOLD' | 'REJECT'
export type RiskBasis = 'return_compounded' | 'fixed_dollar_fallback'

export type VettingSplit = {
  from_date: string | null
  to_date: string | null
  net: number
  profit_factor: number | null
  trades: number
}
export type VettingBase = { id: string; name: string; net: number; profit_factor: number | null; trades: number }
export type VettingHoldoutRow = VettingSplit & { split: 'Train' | 'Holdout' }
export type VettingDelayRow = { bars: number; net: number; cost: number; profitable: boolean }
export type VettingGridRow = VettingBase
export type VettingGateRow = VettingHoldoutRow | VettingDelayRow | VettingGridRow

export type VettingGate = {
  id: GateId
  number: number
  title: string
  subtitle: string
  status: GateStatus
  summary: string
  limitation: string
  method: string
  metrics: GateMetric[]
  samples?: number[]
  rows?: VettingGateRow[]
  train?: VettingSplit | null
  holdout?: VettingSplit | null
  base?: VettingBase
  paths?: number
  net?: number
  profit_factor?: number | null
  trades?: number
  worst?: number | null
  worst_net?: number | null
  median?: number | null
  min?: number | null
  mean?: number | null
  best?: number | null
  p5?: number | null
  p50?: number | null
  p95?: number | null
  max?: number | null
  profitable_count?: number
  profitable_pct?: number | null
  required_profitable_pct?: number | null
  degraded_trades?: number
  sensitivity_coverage_pct?: number | null
  actual?: number
  beat_pct?: number
  percentile_rank?: number | null
  above_threshold?: boolean
  drop_count?: number
  risk_basis?: RiskBasis
  worst_max_drawdown_pct?: number | null
  ruin_probability_pct?: number | null
  initial_deposit?: number | null
  bars_tested?: number
  available_count?: number
  required_grid_size?: number
}

export type VettingRunInfo = {
  id: string
  name: string
  strategy: string | null
  symbol: string | null
  timeframe: string | null
  from_date: string | null
  to_date: string | null
}

export type VettingReport = {
  version: string
  generated_at: string
  run: VettingRunInfo
  config: VettingConfig
  verdict: VettingVerdict
  passed: number
  failed: number
  insufficient: number
  total: number
  gates: VettingGate[]
  evidence_level: string
  disclaimer: string
  next_steps: string[]
}

// ---------------------------------------------------------------------------
// Small numeric / text helpers (Python-compatible formatting where it matters)
// ---------------------------------------------------------------------------

type AnyRec = Record<string, any>

const isRecord = (value: unknown): value is AnyRec =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const asRecord = (value: unknown): AnyRec => (isRecord(value) ? value : {})

/** Python's _finite: only real, finite numbers survive (booleans/strings/null do not). */
function finite(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function sumNumbers(values: number[]): number {
  let total = 0
  for (const value of values) total += value
  return total
}

/** Python round(): nearest integer, ties to even (Math.round is ties toward +Infinity). */
function pyRound(value: number): number {
  const floor = Math.floor(value)
  const diff = value - floor
  if (diff > 0.5) return floor + 1
  if (diff < 0.5) return floor
  return floor % 2 === 0 ? floor : floor + 1
}

/** Python format(value, 'g') with its default precision of 6 significant digits. */
function formatG(value: number): string {
  if (value === 0) return '0'
  const negative = value < 0
  const abs = Math.abs(value)
  const [mantissa, expText] = abs.toExponential(5).split('e')
  const exp = parseInt(expText, 10)
  let body: string
  if (exp >= -4 && exp < 6) {
    body = abs.toFixed(Math.max(0, 5 - exp))
    if (body.includes('.')) body = body.replace(/0+$/, '').replace(/\.$/, '')
  } else {
    const m = mantissa.replace(/0+$/, '').replace(/\.$/, '')
    body = `${m}e${exp < 0 ? '-' : '+'}${String(Math.abs(exp)).padStart(2, '0')}`
  }
  return negative ? `-${body}` : body
}

/** Python-ish repr for validation error text (JS cannot tell 51 from 51.0). */
function pyRepr(value: unknown): string {
  if (typeof value === 'number') {
    if (Number.isNaN(value)) return 'nan'
    if (value === Infinity) return 'inf'
    if (value === -Infinity) return '-inf'
    return String(value)
  }
  if (typeof value === 'string') return `'${value.replace(/\\/g, '\\\\').replace(/'/g, "\\'")}'`
  if (typeof value === 'boolean') return value ? 'True' : 'False'
  if (value === null || value === undefined) return 'None'
  return String(value)
}

function pyStr(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  if (typeof value === 'number') {
    return Number.isNaN(value) ? 'nan' : value === Infinity ? 'inf' : value === -Infinity ? '-inf' : String(value)
  }
  if (typeof value === 'boolean') return value ? 'True' : 'False'
  return String(value)
}

/** Python `str(value or fallback)` for the scalar metadata values vetting reads. */
function strOr(value: unknown, fallback: string): string {
  if (value === null || value === undefined || value === '' || value === 0 || value === false) return fallback
  if (Array.isArray(value) && value.length === 0) return fallback
  if (isRecord(value) && Object.keys(value).length === 0) return fallback
  return pyStr(value)
}

const MONEY_FORMAT = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function moneyText(value: number | null, currency: unknown): string {
  if (value === null) return 'n/a'
  const code = strOr(currency, 'USD')
  const symbol = code.toUpperCase() === 'USD' ? '$' : `${code} `
  const sign = value < 0 ? '-' : ''
  return `${sign}${symbol}${MONEY_FORMAT.format(Math.abs(value))}`
}

function pfText(value: number | null): string {
  return value === null ? '∞ (no losing trades)' : value.toFixed(2)
}

function metric(label: string, value: GateMetric['value'], unit = '', format: GateFormat = 'number'): GateMetric {
  return { label, value, unit, format }
}

function makeGate(
  number: number, id: GateId, title: string, subtitle: string, status: GateStatus, summary: string,
  limitation: string, method: string, metrics: GateMetric[], extra: Partial<VettingGate> = {},
): VettingGate {
  return { id, number, title, subtitle, status, summary, limitation, method, metrics, ...extra } as VettingGate
}

function percentile(values: number[], pct: number): number | null {
  if (!values.length) return null
  const ordered = values.slice().sort((a, b) => a - b)
  const rank = (ordered.length - 1) * pct / 100.0
  const lo = Math.floor(rank)
  const hi = Math.ceil(rank)
  return ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo)
}

function median(values: number[]): number {
  const ordered = values.slice().sort((a, b) => a - b)
  const mid = Math.floor(ordered.length / 2)
  return ordered.length % 2 ? ordered[mid] : (ordered[mid - 1] + ordered[mid]) / 2
}

function profitFactor(nets: number[]): number | null {
  let grossProfit = 0
  let grossLoss = 0
  for (const net of nets) {
    if (net > 0) grossProfit += net
    else if (net < 0) grossLoss += -net
  }
  if (grossLoss > 0) return grossProfit / grossLoss
  return grossProfit > 0 ? null : 0.0
}

function tradeNet(trade: AnyRec): number {
  return finite(trade.net_profit) ?? finite(trade.profit) ?? 0.0
}

function metricValues(run: AnyRec, trades: AnyRec[]): [number, number | null, number] {
  const analytics = asRecord(run.analytics)
  const metrics = asRecord(analytics.metrics)
  const nets = trades.map(tradeNet)
  let net = finite(metrics.net_profit)
  if (net === null) net = sumNumbers(nets)
  let pf: number | null
  if (!('profit_factor' in metrics)) {
    pf = profitFactor(nets)
  } else {
    const raw = metrics.profit_factor
    if (raw === null || raw === undefined) pf = null
    else {
      pf = finite(raw)
      if (pf === null) pf = profitFactor(nets)
    }
  }
  const reportedTrades = finite(metrics.total_trades)
  const count = reportedTrades !== null && reportedTrades >= 0 ? pyRound(reportedTrades) : trades.length
  return [net, pf, count]
}

function dateOnly(trade: AnyRec): string | null {
  const stamp = trade.close_time
  if (stamp === null || stamp === undefined || stamp === '') return null
  return pyStr(stamp).slice(0, 10)
}

function seqKey(value: unknown): [number, number | string] {
  const number = finite(value)
  if (number !== null) return [0, number]
  if (value === null || value === undefined) return [2, '']
  return [1, pyStr(value)]
}

function compareSeq(a: [number, number | string], b: [number, number | string]): number {
  if (a[0] !== b[0]) return a[0] - b[0]
  if (a[0] === 0) {
    const x = a[1] as number
    const y = b[1] as number
    return x < y ? -1 : x > y ? 1 : 0
  }
  const x = a[1] as string
  const y = b[1] as string
  return x < y ? -1 : x > y ? 1 : 0
}

/** Sort by (str(close_time or ""), seq key, original index) — stable and explicit. */
function orderedTrades(trades: AnyRec[]): AnyRec[] {
  return trades
    .map((trade, index) => ({ trade, index, time: strOr(trade.close_time, ''), seq: seqKey(trade.seq) }))
    .sort((a, b) => {
      const timeCmp = a.time < b.time ? -1 : a.time > b.time ? 1 : 0
      if (timeCmp !== 0) return timeCmp
      const seqCmp = compareSeq(a.seq, b.seq)
      if (seqCmp !== 0) return seqCmp
      return a.index - b.index
    })
    .map(entry => entry.trade)
}

function splitSummary(trades: AnyRec[]): VettingSplit {
  const nets = trades.map(tradeNet)
  return {
    from_date: trades.length ? dateOnly(trades[0]) : null,
    to_date: trades.length ? dateOnly(trades[trades.length - 1]) : null,
    net: sumNumbers(nets),
    profit_factor: trades.length ? profitFactor(nets) : null,
    trades: trades.length,
  }
}

/** (cash value of a 1.0 price-unit move, usable). Missing/invalid sensitivity falls back to (0, false). */
function sensitivity(trade: AnyRec): [number, boolean] {
  const sideText = strOr(trade.side, '') || strOr(trade.type, '')
  const side = sideText.trim().toLowerCase()
  const direction = side === 'buy' ? 1.0 : side === 'sell' ? -1.0 : 0.0
  const openPrice = finite(trade.open_price)
  const closePrice = finite(trade.close_price)
  if (direction === 0.0 || openPrice === null || closePrice === null || openPrice <= 0 || closePrice <= 0) {
    return [0.0, false]
  }
  const rawMove = (closePrice - openPrice) * direction
  if (rawMove === 0 || !Number.isFinite(rawMove)) return [0.0, false]
  let pnl = finite(trade.profit)
  if (pnl === null || pnl === 0) pnl = finite(trade.net_profit)
  if (pnl === null) return [0.0, false]
  const unitValue = Math.abs(pnl / rawMove)
  if (!Number.isFinite(unitValue) || unitValue <= 0) return [0.0, false]
  return [unitValue, true]
}

// ---------------------------------------------------------------------------
// Seeded PRNG: xmur3 string hash -> mulberry32; one independent stream per gate
// ---------------------------------------------------------------------------

function xmur3(text: string): () => number {
  let h = 1779033703 ^ text.length
  for (let i = 0; i < text.length; i++) {
    h = Math.imul(h ^ text.charCodeAt(i), 3432918353)
    h = (h << 13) | (h >>> 19)
  }
  return () => {
    h = Math.imul(h ^ (h >>> 16), 2246822507)
    h = Math.imul(h ^ (h >>> 13), 3266489909)
    h ^= h >>> 16
    return h >>> 0
  }
}

function mulberry32(seed: number): () => number {
  let a = seed | 0
  return () => {
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function makeRng(seed: number, salt: string): () => number {
  return mulberry32(xmur3(`${seed}:${salt}`)())
}

/** Partial Fisher–Yates: first k of a uniform permutation (unbiased sample without replacement). */
function sampleWithoutReplacement<T>(rng: () => number, items: T[], k: number): T[] {
  const pool = items.slice()
  const n = pool.length
  const out: T[] = []
  for (let i = 0; i < k; i++) {
    const j = i + Math.floor(rng() * (n - i))
    const tmp = pool[i]
    pool[i] = pool[j]
    pool[j] = tmp
    out.push(pool[i])
  }
  return out
}

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------

/**
 * Merge overrides over defaults, round counts (half-to-even), and enforce finite ranges.
 * Mirrors vetting.validate_config; throws Error with the Python messages.
 */
export function validateConfig(overrides?: Partial<VettingConfig> | null): VettingConfig {
  const raw: unknown = overrides === undefined || overrides === null ? {} : overrides
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new Error('config must be a JSON object')
  }
  const ov = raw as Record<string, unknown>
  const unknown = Object.keys(ov).filter(key => !Object.prototype.hasOwnProperty.call(DEFAULT_CONFIG, key)).sort()
  if (unknown.length) throw new Error(`Unknown config field(s): ${unknown.join(', ')}`)
  const config = {} as VettingConfig
  for (const key of Object.keys(DEFAULT_CONFIG) as (keyof VettingConfig)[]) {
    const [lo, hi, isCount] = SPECS[key]
    const hasOverride = Object.prototype.hasOwnProperty.call(ov, key) && ov[key] !== undefined
    const value: unknown = hasOverride ? ov[key] : DEFAULT_CONFIG[key]
    if (typeof value !== 'number') throw new Error(`${key} must be a finite number`)
    if (!Number.isFinite(value)) throw new Error(`${key} must be finite`)
    const rounded: number = isCount ? pyRound(value) : value
    if (!(rounded >= lo && rounded <= hi)) {
      throw new Error(`${key} must be between ${formatG(lo)}–${formatG(hi)} (got ${pyRepr(value)})`)
    }
    config[key] = rounded
  }
  return config
}

// ---------------------------------------------------------------------------
// Gates
// ---------------------------------------------------------------------------

function baselineGate(
  number: number, trades: AnyRec[], config: VettingConfig, metrics: [number, number | null, number], currency: string,
): VettingGate {
  const net = metrics[0]
  const pf = metrics[1]
  const n = trades.length
  const minTrades = config.min_trades
  const minPf = config.min_profit_factor
  const title = 'Baseline profitability'
  const subtitle = 'Minimum sample, positive reported net, and reported profit factor'
  const limitation = (
    'Checks reported closed-trade metrics only; it does not establish robustness. ' +
    'A positive net with PF None means no losing trades in the reported results. ' +
    'Passing the baseline is not a forward test or live approval.'
  )
  const method = (
    `Require closed trades ≥ min_trades (${minTrades}), reported net profit > 0, and reported ` +
    `profit factor ≥ min_profit_factor (${formatG(minPf)}); when net is positive and PF is None ` +
    '(no losing trades), the PF condition passes.'
  )
  const gateMetrics = [
    metric('Net profit', net, currency, 'money'),
    metric('Profit factor', pf, '×', 'ratio'),
    metric('Closed trades', n, 'trades', 'integer'),
    metric('Minimum trades', minTrades, 'trades', 'integer'),
    metric('Minimum profit factor', minPf, '×', 'ratio'),
  ]
  let status: GateStatus
  let summary: string
  if (n === 0) {
    status = 'insufficient'
    summary = 'No closed trades in this run; baseline cannot be evaluated.'
  } else if (n < minTrades) {
    status = 'fail'
    summary = (
      `Only ${n} closed trades; at least ${minTrades} required. ` +
      `Reported net ${moneyText(net, currency)} and PF ${pfText(pf)}.`
    )
  } else if (net <= 0) {
    status = 'fail'
    summary = `Reported net profit is ${moneyText(net, currency)}, not positive; PF is ${pfText(pf)}.`
  } else if (pf !== null && pf < minPf) {
    status = 'fail'
    summary = `Reported PF ${pfText(pf)} is below the minimum ${formatG(minPf)}; net is ${moneyText(net, currency)}.`
  } else {
    status = 'pass'
    summary = (
      `Baseline met: ${n} closed trades, reported net ${moneyText(net, currency)}, ` +
      `PF ${pfText(pf)} (minimum ${formatG(minPf)}, ${minTrades} trades).`
    )
  }
  return makeGate(number, 'baseline', title, subtitle, status, summary, limitation, method, gateMetrics, {
    trades: n, net, profit_factor: pf,
  })
}

function holdoutGate(number: number, trades: AnyRec[], config: VettingConfig, currency: string): VettingGate {
  const pct = config.holdout_pct
  const minPf = config.min_profit_factor
  const title = 'Chronological holdout'
  const subtitle = `Retrospective split of the last ${formatG(pct)}% of closed trades — not an untouched out-of-sample period.`
  const method = (
    'Sort closed trades by close_time and then seq. For n ≥ 2, holdout_count = max(1, round(n × ' +
    'holdout_pct / 100)), capped at n − 1 so train stays non-empty (minimum-one rule); the last ' +
    'holdout_count trades are the holdout and earlier trades are train. The report already includes the ' +
    'holdout, so this is a retrospective trade split, not a genuinely untouched out-of-sample period. ' +
    'Pass when the holdout net is positive and holdout PF ≥ min_profit_factor (PF None = no losing trades is allowed).'
  )
  const limitation = (
    'The report already includes the holdout, so a strong holdout is not proof the period was untouched ' +
    'during optimisation. Retrospective splits cannot undo tuning leakage or selection bias.'
  )
  const ordered = orderedTrades(trades)
  const n = ordered.length
  const holdoutCount = n >= 2 ? Math.min(n - 1, Math.max(1, pyRound(n * pct / 100.0))) : 0
  const trainTrades = holdoutCount > 0 ? ordered.slice(0, n - holdoutCount) : []
  const holdoutTrades = holdoutCount > 0 ? ordered.slice(n - holdoutCount) : []
  const gateMetrics: GateMetric[] = [metric('Holdout share', pct, '%', 'percent')]
  let trainSummary: VettingSplit | null = null
  let holdoutSummary: VettingSplit | null = null
  let rows: VettingHoldoutRow[] = []
  let status: GateStatus
  let summary: string
  if (n < 2 || !trainTrades.length || !holdoutTrades.length) {
    status = 'insufficient'
    summary = (
      `Cannot form a non-empty chronological train/holdout split from ${n} closed trades ` +
      `at ${formatG(pct)}% holdout; at least two trades are required.`
    )
  } else {
    trainSummary = splitSummary(trainTrades)
    holdoutSummary = splitSummary(holdoutTrades)
    rows = [{ split: 'Train', ...trainSummary }, { split: 'Holdout', ...holdoutSummary }]
    const holdoutPf = holdoutSummary.profit_factor
    const holdoutNet = holdoutSummary.net
    const passed = holdoutNet > 0 && (holdoutPf === null || holdoutPf >= minPf)
    status = passed ? 'pass' : 'fail'
    summary = (
      `Retrospective holdout (${holdoutSummary.from_date} → ${holdoutSummary.to_date}): ` +
      `${holdoutSummary.trades} trades, net ${moneyText(holdoutNet, currency)}, PF ${pfText(holdoutPf)}. ` +
      `Train (${trainSummary.from_date} → ${trainSummary.to_date}): ${trainSummary.trades} trades, ` +
      `net ${moneyText(trainSummary.net, currency)}. Requires holdout net > 0 and PF ≥ ${formatG(minPf)}.`
    )
    gateMetrics.push(
      metric('Train net', trainSummary.net, currency, 'money'),
      metric('Train PF', trainSummary.profit_factor, '×', 'ratio'),
      metric('Train trades', trainSummary.trades, 'trades', 'integer'),
      metric('Holdout net', holdoutNet, currency, 'money'),
      metric('Holdout PF', holdoutPf, '×', 'ratio'),
      metric('Holdout trades', holdoutSummary.trades, 'trades', 'integer'),
    )
  }
  return makeGate(number, 'holdout', title, subtitle, status, summary, limitation, method, gateMetrics, {
    train: trainSummary, holdout: holdoutSummary, rows,
  })
}

function noiseGate(number: number, trades: AnyRec[], config: VettingConfig, actualNet: number, currency: string): VettingGate {
  const paths = config.noise_paths
  const bps = config.noise_bps
  const requiredPct = config.required_profitable_pct
  const title = 'Price-shock histories'
  const subtitle = 'Trade-level price-shock proxy — not replayed bar history'
  const limitation = (
    'A report-only trade-level price-shock proxy: entry and exit cash cost is inferred from each ' +
    "realised trade's P&L sensitivity. It does not replay bars/ticks, stop or target paths, spread " +
    'regimes, slippage dynamics or missed trades, and is not a bar-history simulation.'
  )
  const method = (
    `For each of ${paths} seeded paths, draw independent adverse entry and exit shocks per trade, ` +
    `each uniform in [0, ${formatG(bps)} bps/10000] × the respective price. Convert price shift to cash with ` +
    'unit_value = abs(profit / raw_move), where raw_move = (close_price − open_price) × (+1 buy / −1 sell); ' +
    'fall back to abs(net_profit / raw_move), then 0. Path net = actual net − sum of entry and exit shock ' +
    'costs. Pass when profitable_pct ≥ required_profitable_pct. A missing/invalid price or side is treated ' +
    'as a zero-cost trade but disclosed as degraded data; a gate cannot pass while material sensitivity is missing.'
  )
  const n = trades.length
  if (n < 2) {
    const gateMetrics = [
      metric('Worst net', null, currency, 'money'),
      metric('Profitable paths', 0, 'paths', 'integer'),
      metric('Profitable %', null, '%', 'percent'),
      metric('Required profitable %', requiredPct, '%', 'percent'),
      metric('Shock size', bps, 'bps per side', 'number'),
      metric('Paths simulated', paths, 'paths', 'integer'),
      metric('Sensitivity coverage', 0.0, '%', 'percent'),
    ]
    return makeGate(
      number, 'noise', title, subtitle, 'insufficient',
      `At least two closed trades are required for price-shock histories; only ${n} available.`,
      limitation, method, gateMetrics, {
        samples: [], min: null, median: null, worst: null, mean: null, best: null, paths: 0,
        profitable_count: 0, profitable_pct: null, required_profitable_pct: requiredPct,
        degraded_trades: n, sensitivity_coverage_pct: 0.0,
      },
    )
  }
  const sensitivityList = trades.map(sensitivity)
  const okCount = sensitivityList.reduce((count, [, ok]) => count + (ok ? 1 : 0), 0)
  const degraded = n - okCount
  const coverage = 100.0 * okCount / n
  const rate = bps / 10000.0
  const rng = makeRng(config.seed, 'noise')
  const samples: number[] = []
  for (let path = 0; path < paths; path++) {
    let cost = 0.0
    for (let i = 0; i < n; i++) {
      const [unitValue, usable] = sensitivityList[i]
      if (!usable) continue
      const openPrice = trades[i].open_price as number
      const closePrice = trades[i].close_price as number
      cost += rng() * rate * openPrice * unitValue
      cost += rng() * rate * closePrice * unitValue
    }
    samples.push(actualNet - cost)
  }
  const profitableCount = samples.reduce((count, sample) => count + (sample > 0 ? 1 : 0), 0)
  const profitablePct = 100.0 * profitableCount / paths
  let minNet = Infinity
  let maxNet = -Infinity
  for (const sample of samples) {
    if (sample < minNet) minNet = sample
    if (sample > maxNet) maxNet = sample
  }
  const medianNet = median(samples)
  const worstNet = minNet
  const meanNet = sumNumbers(samples) / paths
  const bestNet = maxNet
  let status: GateStatus
  let summary: string
  if (profitablePct < requiredPct) {
    status = 'fail'
    summary = (
      `${profitableCount} of ${paths} price-shock paths stay profitable (${profitablePct.toFixed(2)}%); ` +
      `required ${formatG(requiredPct)}%. Worst net ${moneyText(worstNet, currency)}.`
    )
  } else if (degraded) {
    status = 'insufficient'
    summary = (
      `Degraded data: price/side sensitivity is unavailable for ${degraded} of ${n} trades ` +
      `(sensitivity coverage ${coverage.toFixed(2)}%); their shock cost is treated as zero, so this gate ` +
      `cannot pass. Modelled paths: ${profitableCount}/${paths} profitable, worst net ${moneyText(worstNet, currency)}.`
    )
  } else {
    status = 'pass'
    summary = (
      `${profitableCount} of ${paths} price-shock paths stay profitable (${profitablePct.toFixed(2)}%); ` +
      `worst net ${moneyText(worstNet, currency)}, median ${moneyText(medianNet, currency)}. ` +
      'Trade-level proxy only.'
    )
  }
  const gateMetrics = [
    metric('Worst net', worstNet, currency, 'money'),
    metric('Median net', medianNet, currency, 'money'),
    metric('Best net', bestNet, currency, 'money'),
    metric('Profitable paths', profitableCount, 'paths', 'integer'),
    metric('Profitable %', profitablePct, '%', 'percent'),
    metric('Required profitable %', requiredPct, '%', 'percent'),
    metric('Shock size', bps, 'bps per side', 'number'),
    metric('Paths simulated', paths, 'paths', 'integer'),
    metric('Sensitivity coverage', coverage, '%', 'percent'),
  ]
  return makeGate(number, 'noise', title, subtitle, status, summary, limitation, method, gateMetrics, {
    samples, paths, min: minNet, median: medianNet, worst: worstNet, mean: meanNet, best: bestNet,
    profitable_count: profitableCount, profitable_pct: profitablePct, required_profitable_pct: requiredPct,
    degraded_trades: degraded, sensitivity_coverage_pct: coverage,
  })
}

function randomGate(number: number, trades: AnyRec[], config: VettingConfig, actualNet: number, currency: string): VettingGate {
  const paths = config.random_paths
  const beatPct = config.random_beat_pct
  const title = 'Direction-randomised null'
  const subtitle = 'Direction-randomised null (report-only proxy) — not a random-entry backtest'
  const limitation = (
    'This direction-randomised null (report-only proxy) does NOT recreate random entries with same ' +
    'holding times because bar/tick data is missing. It only tests whether the realised direction signs ' +
    'carry the result; it is not a random-strategy or random-entry simulation.'
  )
  const method = (
    `For each of ${paths} seeded null paths, independently keep or negate every realised trade's net ` +
    `P&L with probability 0.5, preserving trade count and realised magnitudes. The actual net must be ` +
    `strictly greater than the ${formatG(beatPct)}th percentile of null path nets (linear interpolation). ` +
    'Percentile rank is the share of null paths with net strictly below actual.'
  )
  const n = trades.length
  if (n < 2) {
    const gateMetrics = [
      metric('Actual net', actualNet, currency, 'money'),
      metric('Null p95 threshold', null, currency, 'money'),
      metric('Actual above threshold', 'n/a', '', 'text'),
      metric('Null percentile rank', null, '%', 'percent'),
      metric('Null paths', paths, 'paths', 'integer'),
    ]
    return makeGate(
      number, 'random', title, subtitle, 'insufficient',
      `At least two closed trades are required for the direction-randomised null; only ${n} available.`,
      limitation, method, gateMetrics, {
        samples: [], paths: 0, actual: actualNet, p95: null, beat_pct: beatPct,
        percentile_rank: null, above_threshold: false,
      },
    )
  }
  const nets = trades.map(tradeNet)
  const rng = makeRng(config.seed, 'random')
  const samples: number[] = []
  for (let path = 0; path < paths; path++) {
    let total = 0.0
    for (const net of nets) total += rng() < 0.5 ? -net : net
    samples.push(total)
  }
  const threshold = percentile(samples, beatPct)
  const above = threshold !== null && actualNet > threshold
  const percentileRank = 100.0 * samples.reduce((count, sample) => count + (sample < actualNet ? 1 : 0), 0) / paths
  const status: GateStatus = above ? 'pass' : 'fail'
  const summary = above
    ? (
      `Actual net ${moneyText(actualNet, currency)} beats the null p${formatG(beatPct)} threshold ` +
      `${moneyText(threshold, currency)}; percentile rank ${percentileRank.toFixed(2)}%. ` +
      'Direction-randomised report-only proxy.'
    )
    : (
      `Actual net ${moneyText(actualNet, currency)} is not strictly above the null p${formatG(beatPct)} ` +
      `threshold ${moneyText(threshold, currency)} (percentile rank ${percentileRank.toFixed(2)}%).`
    )
  const gateMetrics = [
    metric('Actual net', actualNet, currency, 'money'),
    metric(`Null p${formatG(beatPct)} threshold`, threshold, currency, 'money'),
    metric('Actual above threshold', above ? 'yes' : 'no', '', 'text'),
    metric('Null percentile rank', percentileRank, '%', 'percent'),
    metric('Required beat percentile', beatPct, '%', 'percent'),
    metric('Null paths', paths, 'paths', 'integer'),
  ]
  return makeGate(number, 'random', title, subtitle, status, summary, limitation, method, gateMetrics, {
    samples, paths, actual: actualNet, p95: threshold, beat_pct: beatPct,
    percentile_rank: percentileRank, above_threshold: above,
  })
}

function delayGate(number: number, trades: AnyRec[], config: VettingConfig, actualNet: number, currency: string): VettingGate {
  const barsTested = config.delay_bars
  const bpsPerBar = config.delay_bps_per_bar
  const title = 'Late-fill cost stress'
  const subtitle = 'Adverse late-fill cost proxy — not a bar-by-bar fill simulation'
  const limitation = (
    'Adverse late-fill cost proxy only. This is not actual bar-by-bar fill simulation: it applies a ' +
    'deterministic cost per delayed bar to realised trades and does not model future bars, missed fills, ' +
    'spread shocks or order rejection.'
  )
  const method = (
    'For each delay horizon b = 1..delay_bars, apply an adverse entry cost of ' +
    'b × delay_bps_per_bar/10000 × open_price × unit_value per trade, using the same realised-P&L ' +
    'sensitivity helper as the price-shock gate. Net(b) = actual net − total cost(b). Pass when every ' +
    'tested horizon stays strictly above zero. Missing/invalid sensitivity falls back to zero cost, is ' +
    'disclosed as degraded data, and prevents a pass.'
  )
  const n = trades.length
  if (n < 2) {
    const gateMetrics = [
      metric('Worst delayed net', null, currency, 'money'),
      metric('Delay bars tested', barsTested, 'bars', 'integer'),
      metric('Cost per bar', bpsPerBar, 'bps/bar', 'number'),
      metric('Sensitivity coverage', 0.0, '%', 'percent'),
    ]
    return makeGate(
      number, 'delay', title, subtitle, 'insufficient',
      `At least two closed trades are required for late-fill cost stress; only ${n} available.`,
      limitation, method, gateMetrics, {
        rows: [], worst_net: null, bars_tested: barsTested, degraded_trades: n, sensitivity_coverage_pct: 0.0,
      },
    )
  }
  const sensitivityList = trades.map(sensitivity)
  const okCount = sensitivityList.reduce((count, [, ok]) => count + (ok ? 1 : 0), 0)
  const degraded = n - okCount
  const coverage = 100.0 * okCount / n
  const rows: VettingDelayRow[] = []
  const rate = bpsPerBar / 10000.0
  for (let bars = 1; bars <= barsTested; bars++) {
    let cost = 0.0
    for (let i = 0; i < n; i++) {
      const [unitValue, usable] = sensitivityList[i]
      if (usable) cost += bars * rate * (trades[i].open_price as number) * unitValue
    }
    const net = actualNet - cost
    rows.push({ bars, net, cost, profitable: net > 0 })
  }
  let worstNet = rows[0].net
  for (const row of rows) if (row.net < worstNet) worstNet = row.net
  const worstRow = rows.find(row => row.net === worstNet) as VettingDelayRow
  const allProfitable = rows.every(row => row.net > 0)
  let status: GateStatus
  let summary: string
  if (!allProfitable) {
    status = 'fail'
    summary = (
      `Adverse late-fill cost turns at least one horizon non-profitable; worst net ` +
      `${moneyText(worstNet, currency)} at ${worstRow.bars} bar(s). Every tested delay must stay above zero.`
    )
  } else if (degraded) {
    status = 'insufficient'
    summary = (
      `Degraded data: late-fill cost could not be priced for ${degraded} of ${n} trades ` +
      `(sensitivity coverage ${coverage.toFixed(2)}%); their cost is treated as zero, so this gate cannot pass. ` +
      `Worst modelled net ${moneyText(worstNet, currency)} at ${worstRow.bars} bar(s).`
    )
  } else {
    status = 'pass'
    summary = (
      `Every tested late-fill horizon stays profitable; worst net ${moneyText(worstNet, currency)} ` +
      `at ${worstRow.bars} of ${barsTested} bar(s). Adverse cost proxy only.`
    )
  }
  const gateMetrics = [
    metric('Worst delayed net', worstNet, currency, 'money'),
    metric('Delay bars tested', barsTested, 'bars', 'integer'),
    metric('Cost per bar', bpsPerBar, 'bps/bar', 'number'),
    metric('Profitable horizons', rows.reduce((count, row) => count + (row.profitable ? 1 : 0), 0), 'horizons', 'integer'),
    metric('Sensitivity coverage', coverage, '%', 'percent'),
  ]
  return makeGate(number, 'delay', title, subtitle, status, summary, limitation, method, gateMetrics, {
    rows, worst_net: worstNet, bars_tested: barsTested, degraded_trades: degraded, sensitivity_coverage_pct: coverage,
  })
}

/** Per-trade percentage returns on the balance_after basis, or null when unusable. */
function mcReturns(trades: AnyRec[], initialDeposit: number | null): number[] | null {
  if (initialDeposit === null || !trades.length) return null
  const returns: number[] = []
  for (const trade of trades) {
    const balanceAfter = finite(trade.balance_after)
    const net = finite(trade.net_profit)
    if (balanceAfter === null || net === null || balanceAfter < 0) return null
    const before = balanceAfter - net
    if (!Number.isFinite(before) || before <= 0) return null
    const value = net / before
    if (!Number.isFinite(value) || value < -1.0) return null
    returns.push(value)
  }
  return returns
}

function mcBasisLabel(riskBasis: RiskBasis): string {
  return riskBasis === 'return_compounded'
    ? 'Return-compounded from initial deposit'
    : 'Fixed-dollar fallback (not return-compounded)'
}

function mcBasisPhrase(riskBasis: RiskBasis): string {
  if (riskBasis === 'return_compounded') {
    return (
      'Monte Carlo resamples per-trade percentage returns (net_profit / (balance_after - net_profit)) ' +
      'and compounds each path from the initial deposit; it remains a bootstrap + skip approximation, not tick-level.'
    )
  }
  return (
    'Monte Carlo uses an explicit fixed-dollar fallback, not return-compounded sampling, because the ' +
    'balance_after return basis or a positive initial deposit is unavailable for at least one trade; ' +
    'it remains a bootstrap + skip approximation, not tick-level.'
  )
}

function monteCarloGate(
  number: number, trades: AnyRec[], config: VettingConfig, currency: string, initialDeposit: number | null,
): VettingGate {
  const paths = config.monte_carlo_paths
  const dropPct = config.monte_carlo_drop_pct
  const requiredPct = config.required_profitable_pct
  const returns = mcReturns(trades, initialDeposit)
  const returnsBasis = returns !== null
  const riskBasis: RiskBasis = returnsBasis ? 'return_compounded' : 'fixed_dollar_fallback'
  const basisLabel = mcBasisLabel(riskBasis)
  const title = 'Monte Carlo: skip + resample'
  let subtitle: string
  let limitation: string
  let method: string
  if (returnsBasis) {
    subtitle = 'Return-compounded bootstrap + skip approximation, not tick-level simulation'
    limitation = (
      'Bootstrap + skip approximation from realised closed-trade percentage returns ' +
      '(net_profit / (balance_after − net_profit)), compounded from the initial deposit. It is not tick-level, ' +
      'cannot reconstruct intratrade equity or floating drawdown, and ignores spread regimes and execution effects. ' +
      'Ruin means compounded closed-trade equity falls to ≤ 50% of the initial deposit at some sampled step; ' +
      'it is not a broker liquidation model.'
    )
    method = (
      `For each of ${paths} seeded paths, randomly drop round(n × ${formatG(dropPct)}%) trades without replacement, ` +
      'then bootstrap-sample back to n trades with replacement from the survivors. Each resampled payload is ' +
      'the realised per-trade percentage return net_profit / (balance_after - net_profit); the basis is valid ' +
      'only when balance_after and every pre-trade balance are positive and finite (net_profit must be finite). ' +
      'Compound each path from the initial deposit (equity *= 1 + return) to get terminal net profit = final ' +
      'equity − initial deposit. Derive samples, profit probability (net > 0), linear-interpolated p5/p50/p95, ' +
      'min/mean/max, worst closed-trade max drawdown % and ruin probability (compounded equity ≤ 50% of the ' +
      'initial deposit at any sampled step) from those compounded paths. Pass when profitable_pct ≥ required_profitable_pct.'
    )
  } else {
    subtitle = 'Fixed-dollar fallback (not return-compounded); bootstrap + skip, not tick-level'
    limitation = (
      'Fixed-dollar bootstrap + skip fallback (NOT return-compounded): the balance_after return basis or a ' +
      'positive initial deposit was unavailable for at least one trade, so raw net_profit dollars are resampled ' +
      'additively. It is not tick-level, cannot reconstruct intratrade equity or floating drawdown, and ignores ' +
      'spread regimes and execution effects. Ruin, when initial deposit is known, means additive closed-trade ' +
      'equity falls to ≤ 50% of the initial deposit at some sampled step; it is not a broker liquidation model.'
    )
    method = (
      `For each of ${paths} seeded paths, randomly drop round(n × ${formatG(dropPct)}%) trades without replacement, ` +
      'then bootstrap-sample back to n trades with replacement from the survivors. Fixed-dollar fallback: because ' +
      'a valid balance_after return basis (and initial_deposit) was unavailable for at least one trade, resample ' +
      'raw net_profit dollars additively from initial_deposit. Report the net distribution, profit probability ' +
      '(net > 0), linear-interpolated p5/p50/p95, min/mean/max and worst closed-trade max drawdown % at the known ' +
      'initial deposit; pass when profitable_pct ≥ required_profitable_pct.'
    )
  }
  const n = trades.length
  const basisMetric = metric('Risk basis', basisLabel, '', 'text')
  if (n < 2) {
    const gateMetrics = [
      metric('Profit probability', null, '%', 'percent'),
      metric('Required profit probability', requiredPct, '%', 'percent'),
      basisMetric,
      metric('p5 net', null, currency, 'money'),
      metric('Median net', null, currency, 'money'),
      metric('p95 net', null, currency, 'money'),
      metric('Worst max drawdown', null, '%', 'percent'),
      metric('Ruin probability', null, '%', 'percent'),
      metric('Paths simulated', paths, 'paths', 'integer'),
    ]
    return makeGate(
      number, 'monte_carlo', title, subtitle, 'insufficient',
      `At least two closed trades are required for Monte Carlo resampling; only ${n} available.`,
      limitation, method, gateMetrics, {
        samples: [], paths: 0, drop_count: 0, p5: null, p50: null, p95: null, min: null, mean: null, max: null,
        profitable_count: 0, profitable_pct: null, required_profitable_pct: requiredPct,
        worst_max_drawdown_pct: null, ruin_probability_pct: null, initial_deposit: initialDeposit, risk_basis: riskBasis,
      },
    )
  }
  const nets = trades.map(tradeNet)
  const payloads = returns !== null ? returns : nets
  const dropCount = pyRound(n * dropPct / 100.0)
  const survivorsCount = n - dropCount
  const rng = makeRng(config.seed, 'monte_carlo')
  const samples: number[] = []
  let worstDd: number | null = returnsBasis || initialDeposit !== null ? 0.0 : null
  let ruinCount = 0
  for (let path = 0; path < paths; path++) {
    const survivors = sampleWithoutReplacement(rng, payloads, survivorsCount)
    const draws: number[] = []
    for (let i = 0; i < n; i++) draws.push(survivors[Math.floor(rng() * survivorsCount)])
    if (returns !== null) {
      const deposit = initialDeposit as number
      let equity = deposit
      let peak = deposit
      let maxDd = 0.0
      let ruined = false
      for (const ret of draws) {
        equity *= 1.0 + ret
        if (equity > peak) peak = equity
        if (peak > 0) {
          const drawdown = (peak - equity) / peak * 100.0
          if (drawdown > maxDd) maxDd = drawdown
        }
        if (equity <= deposit * 0.5) ruined = true
      }
      samples.push(equity - deposit)
      if (worstDd === null || maxDd > worstDd) worstDd = maxDd
      if (ruined) ruinCount += 1
    } else {
      let net = 0.0
      for (const pnl of draws) net += pnl
      samples.push(net)
      if (initialDeposit !== null) {
        let equity = initialDeposit
        let peak = initialDeposit
        let maxDd = 0.0
        let ruined = false
        for (const pnl of draws) {
          equity += pnl
          if (equity > peak) peak = equity
          if (peak > 0) {
            const drawdown = (peak - equity) / peak * 100.0
            if (drawdown > maxDd) maxDd = drawdown
          }
          if (equity <= initialDeposit * 0.5) ruined = true
        }
        if (worstDd === null || maxDd > worstDd) worstDd = maxDd
        if (ruined) ruinCount += 1
      }
    }
  }
  const profitableCount = samples.reduce((count, sample) => count + (sample > 0 ? 1 : 0), 0)
  const profitablePct = 100.0 * profitableCount / paths
  const p5 = percentile(samples, 5)
  const p50 = percentile(samples, 50)
  const p95 = percentile(samples, 95)
  let minNet = Infinity
  let maxNet = -Infinity
  for (const sample of samples) {
    if (sample < minNet) minNet = sample
    if (sample > maxNet) maxNet = sample
  }
  const meanNet = sumNumbers(samples) / paths
  const ruinPct = returnsBasis || initialDeposit !== null ? 100.0 * ruinCount / paths : null
  const status: GateStatus = profitablePct >= requiredPct ? 'pass' : 'fail'
  let summary = (
    `${profitableCount} of ${paths} bootstrap+skip paths end profitable (${profitablePct.toFixed(2)}%); ` +
    `required ${formatG(requiredPct)}%. Net p5 ${moneyText(p5, currency)}, median ${moneyText(p50, currency)}, ` +
    `p95 ${moneyText(p95, currency)}; worst net ${moneyText(minNet, currency)}.`
  )
  if (initialDeposit !== null && ruinPct !== null && worstDd !== null) {
    summary += ` Ruin probability ${ruinPct.toFixed(2)}%; worst max drawdown ${worstDd.toFixed(2)}%.`
  }
  const gateMetrics = [
    metric('Profit probability', profitablePct, '%', 'percent'),
    metric('Required profit probability', requiredPct, '%', 'percent'),
    basisMetric,
    metric('p5 net', p5, currency, 'money'),
    metric('Median net', p50, currency, 'money'),
    metric('p95 net', p95, currency, 'money'),
    metric('Mean net', meanNet, currency, 'money'),
    metric('Worst path net', minNet, currency, 'money'),
    metric('Worst max drawdown', worstDd, '%', 'percent'),
    metric('Ruin probability', ruinPct, '%', 'percent'),
    metric('Trades skipped per path', dropCount, 'trades', 'integer'),
    metric('Paths simulated', paths, 'paths', 'integer'),
  ]
  return makeGate(number, 'monte_carlo', title, subtitle, status, summary, limitation, method, gateMetrics, {
    samples, paths, drop_count: dropCount, p5, p50, p95, min: minNet, mean: meanNet, max: maxNet,
    profitable_count: profitableCount, profitable_pct: profitablePct, required_profitable_pct: requiredPct,
    worst_max_drawdown_pct: worstDd, ruin_probability_pct: ruinPct, initial_deposit: initialDeposit, risk_basis: riskBasis,
  })
}

// ---------------------------------------------------------------------------
// Parameter grid
// ---------------------------------------------------------------------------

/** Canonical JSON: sorted object keys, compact separators, array order preserved (json.dumps sort_keys). */
function canonicalJson(value: unknown): string {
  if (value === null || value === undefined) return 'null'
  if (typeof value === 'number') return Number.isFinite(value) ? JSON.stringify(value) : String(value)
  if (typeof value === 'string' || typeof value === 'boolean') return JSON.stringify(value)
  if (Array.isArray(value)) {
    return `[${value.map(item => canonicalJson(item === undefined ? null : item)).join(',')}]`
  }
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>
    const parts: string[] = []
    for (const key of Object.keys(record).sort()) {
      const item = record[key]
      if (item === undefined) continue
      parts.push(`${JSON.stringify(key)}:${canonicalJson(item)}`)
    }
    return `{${parts.join(',')}}`
  }
  return JSON.stringify(String(value))
}

function inputsKey(metadata: AnyRec): string {
  let inputs: unknown = metadata.inputs
  if (inputs === null || inputs === undefined) inputs = {}
  try {
    return canonicalJson(inputs)
  } catch {
    return String(inputs)
  }
}

function gridRow(run: AnyRec): VettingGridRow {
  const rawTrades = Array.isArray(run.trades) ? run.trades : []
  const trades = rawTrades.filter(isRecord)
  const [net, pf, count] = metricValues(run, trades)
  return {
    id: strOr(run.id, ''),
    name: strOr(run.name, '') || strOr(run.id, ''),
    net,
    profit_factor: pf,
    trades: count,
  }
}

function parameterGridGate(
  number: number, run: AnyRec, peerRuns: AnyRec[], config: VettingConfig, currency: string,
): VettingGate {
  const requiredCount = config.required_grid_size
  const requiredPct = config.required_profitable_pct
  const title = 'Parameter neighbourhood'
  const subtitle = `Same-version, full-period stored settings — ${requiredCount} distinct required`
  const limitation = (
    "This gate is the honest replacement for the video's 49-neighbour parameter sweep: only " +
    'same strategy/version, symbol, timeframe and full-period stored runs count, and 49 distinct ' +
    "parameter sets are required by default. It never fabricates or fills missing neighbours. " +
    "Duplicates and the target's own settings are dropped; same-period runs can still differ for " +
    'reasons other than inputs, so this is not proof of a profitable parameter plateau.'
  )
  const method = (
    'Match metadata.strategy, symbol, timeframe, from_date and to_date exactly. Exclude the target run ' +
    'by id, drop duplicates by normalized metadata.inputs JSON (sorted keys, compact separators), and ' +
    "drop peers with the target's own settings. The base counts as setting #1. Count distinct settings " +
    'and those with net > 0. Pass iff available_count ≥ required_grid_size and profitable_pct ≥ ' +
    'required_profitable_pct; a short count is insufficient even if every available setting is profitable.'
  )
  const meta = asRecord(run.metadata)
  const base = gridRow(run)
  const baseId = run.id
  const seen = new Set<string>([inputsKey(meta)])
  const candidates: AnyRec[] = []
  for (const peer of peerRuns) {
    if (!isRecord(peer) || peer === run) continue
    if (baseId && peer.id === baseId) continue
    const pmeta = asRecord(peer.metadata)
    let matches = true
    for (const key of MATCH_KEYS) {
      if ((pmeta[key] ?? null) !== (meta[key] ?? null)) {
        matches = false
        break
      }
    }
    if (!matches) continue
    candidates.push(peer)
  }
  candidates.sort((a, b) => {
    const aId = strOr(a.id, '')
    const bId = strOr(b.id, '')
    if (aId < bId) return -1
    if (aId > bId) return 1
    const aName = strOr(a.name, '')
    const bName = strOr(b.name, '')
    return aName < bName ? -1 : aName > bName ? 1 : 0
  })
  const rows: VettingGridRow[] = []
  for (const peer of candidates) {
    const pmeta = asRecord(peer.metadata)
    const key = inputsKey(pmeta)
    if (seen.has(key)) continue
    seen.add(key)
    rows.push(gridRow(peer))
  }
  const availableCount = 1 + rows.length
  const profitableCount = (base.net > 0 ? 1 : 0) + rows.reduce((count, row) => count + (row.net > 0 ? 1 : 0), 0)
  const profitablePct = 100.0 * profitableCount / availableCount
  let status: GateStatus
  let summary: string
  if (availableCount < requiredCount) {
    status = 'insufficient'
    summary = (
      `Only ${availableCount} distinct stored setting(s) match this strategy/version, symbol, ` +
      `timeframe and full period; ${requiredCount} are required, so this gate is NEED DATA. ` +
      `${profitableCount}/${availableCount} available settings are profitable (${profitablePct.toFixed(2)}%). ` +
      'No peers were fabricated.'
    )
  } else if (profitablePct < requiredPct) {
    status = 'fail'
    summary = (
      `${availableCount} distinct settings found, but only ${profitableCount} are profitable ` +
      `(${profitablePct.toFixed(2)}%), below the required ${formatG(requiredPct)}%.`
    )
  } else {
    status = 'pass'
    summary = (
      `${availableCount} distinct stored settings found (requirement ${requiredCount}); ` +
      `${profitableCount}/${availableCount} are profitable (${profitablePct.toFixed(2)}%). ` +
      'This is a stored-report parameter plateau check, not a fabricated sweep.'
    )
  }
  const gateMetrics = [
    metric('Available settings', availableCount, 'settings', 'integer'),
    metric('Required settings', requiredCount, 'settings', 'integer'),
    metric('Profitable settings', profitableCount, 'settings', 'integer'),
    metric('Profitable %', profitablePct, '%', 'percent'),
    metric('Required profitable %', requiredPct, '%', 'percent'),
  ]
  return makeGate(number, 'parameter_grid', title, subtitle, status, summary, limitation, method, gateMetrics, {
    available_count: availableCount, required_grid_size: requiredCount, profitable_count: profitableCount,
    profitable_pct: profitablePct, required_profitable_pct: requiredPct, rows, base,
  })
}

// ---------------------------------------------------------------------------
// Evaluation
// ---------------------------------------------------------------------------

/** Final guard: JSON must never contain NaN or Infinity; undefined becomes null. */
function jsonSafe(value: unknown): any {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'string' || typeof value === 'boolean') return value
  if (value === null || value === undefined) return null
  if (Array.isArray(value)) return value.map(item => jsonSafe(item))
  if (typeof value === 'object') {
    const out: Record<string, unknown> = {}
    for (const [key, item] of Object.entries(value as Record<string, unknown>)) out[String(key)] = jsonSafe(item)
    return out
  }
  return String(value)
}

function isoUtcSeconds(): string {
  return new Date().toISOString().replace(/\.\d{3}Z$/, '+00:00')
}

/**
 * Evaluate all seven report-only gates from a run and stored same-period peers.
 * `config` may be a full config or partial overrides. Synchronous, deterministic per seed,
 * and side-effect free (inputs are never mutated).
 */
export function evaluateVetting(
  run: RunPayload, peerRuns: RunPayload[], config?: Partial<VettingConfig> | null,
): VettingReport {
  const cfg = validateConfig(config ?? {})
  const safeRun: AnyRec = isRecord(run) ? (run as unknown as AnyRec) : {}
  const meta = asRecord(safeRun.metadata)
  const rawTrades: unknown[] = Array.isArray(safeRun.trades) ? safeRun.trades : []
  const trades = rawTrades.filter(isRecord)
  const currency = strOr(meta.currency, 'USD')
  const actualNet = sumNumbers(trades.map(tradeNet))
  const reportedMetrics = metricValues(safeRun, trades)
  let initialDeposit = finite(meta.initial_deposit)
  if (initialDeposit === null) {
    const analytics = asRecord(safeRun.analytics)
    const metrics = asRecord(analytics.metrics)
    initialDeposit = finite(metrics.initial_deposit)
  }
  if (initialDeposit !== null && initialDeposit <= 0) initialDeposit = null
  const peers: AnyRec[] = (Array.isArray(peerRuns) ? peerRuns : []).filter(isRecord)

  const gates: VettingGate[] = [
    baselineGate(1, trades, cfg, reportedMetrics, currency),
    holdoutGate(2, trades, cfg, currency),
    noiseGate(3, trades, cfg, actualNet, currency),
    randomGate(4, trades, cfg, actualNet, currency),
    delayGate(5, trades, cfg, actualNet, currency),
    monteCarloGate(6, trades, cfg, currency, initialDeposit),
    parameterGridGate(7, safeRun, peers, cfg, currency),
  ]
  const passed = gates.filter(g => g.status === 'pass').length
  const failed = gates.filter(g => g.status === 'fail').length
  const insufficient = gates.filter(g => g.status === 'insufficient').length
  const verdict: VettingVerdict = failed ? 'REJECT' : insufficient ? 'HOLD' : 'ADVANCE'
  const grid = gates[6]
  const requiredGrid = grid.required_grid_size as number
  const availableCount = grid.available_count as number
  const riskBasis: RiskBasis = gates[5].risk_basis ?? 'fixed_dollar_fallback'
  const disclaimer = (
    'Report-only research triage from an already-completed MT5 Strategy Tester report. The holdout is ' +
    'retrospective, not an untouched out-of-sample period; noise, random and delay gates are trade-level ' +
    'proxies, not bar/tick replays or a true random-entry benchmark. ' + mcBasisPhrase(riskBasis) + ' ADVANCE means only a ' +
    'candidate for independent forward/demo testing — not live approval, investment advice, or a promise ' +
    'of future profit.'
  )
  const nextSteps = [
    (
      `Ingest at least ${requiredGrid} distinct same-strategy, full-period neighbour reports ` +
      `with genuinely different inputs into the local store (currently ${availableCount} counted, ` +
      'including the base). Never fabricate or copy peers to fill the gap.'
    ),
    (
      'Run an independent forward/demo test on data the strategy was not tuned on, with realistic ' +
      'execution costs, before considering any capital.'
    ),
    (
      'Treat ADVANCE only as a candidate for forward testing — not live approval. Reject or revise any ' +
      'failed gate and gather missing evidence for any insufficient gate.'
    ),
  ]
  const report: VettingReport = {
    version: VERSION,
    generated_at: isoUtcSeconds(),
    run: {
      id: strOr(safeRun.id, ''),
      name: strOr(safeRun.name, ''),
      strategy: (meta.strategy ?? null) as string | null,
      symbol: (meta.symbol ?? null) as string | null,
      timeframe: (meta.timeframe ?? null) as string | null,
      from_date: (meta.from_date ?? null) as string | null,
      to_date: (meta.to_date ?? null) as string | null,
    },
    config: cfg,
    verdict,
    passed, failed, insufficient,
    total: gates.length,
    gates,
    evidence_level: EVIDENCE_LEVEL,
    disclaimer,
    next_steps: nextSteps,
  }
  return jsonSafe(report) as VettingReport
}
