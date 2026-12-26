import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  AlertTriangle, BarChart3, CheckCircle2, CircleHelp, Download, Info, Layers, Play, RefreshCw, RotateCcw,
  ShieldCheck, SlidersHorizontal, XCircle,
} from 'lucide-react'
import {
  Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { RunPayload, compactMoney, fmt, money, apiGet, STATIC_MODE } from '../lib'
import { isUploadedId } from '../engine/uploadStore'
import { Metric } from './ui'
import ProofEvidence, { ProofRowsTable } from './ProofEvidence'
import BarProofEvidence from './BarProofEvidence'
import AlteredHistoryEvidence from './AlteredHistoryEvidence'
import LateFillEvidence from './LateFillEvidence'
import ForwardEvidence from './ForwardEvidence'
import {
  applyAlteredGate, applyBarGate, applyLateFillGate, applyProofGate, deriveAlteredGate, deriveBarGate,
  deriveForwardCaveat, deriveForwardStatus, deriveLateFillGate, deriveProofGate, deriveVettingCaveats,
  loadStoredAlteredProof, loadStoredBarProof, loadStoredForwardProof, loadStoredLateFillProof, loadStoredProof,
  type AlteredHistoryEvidence as AlteredHistoryEvidenceModel, type BarBenchmark, type LateFillEvidence as LateFillEvidenceModel,
  type ForwardEvidence as ForwardEvidenceModel, type ProofManifest, type ProofRow,
} from '../proofModel'

type GateStatus = 'pass' | 'fail' | 'insufficient'
type GateFormat = 'money' | 'percent' | 'ratio' | 'integer' | 'number' | 'text' | 'date'
type GateMetric = { label: string; value: number | string | null; unit: string; format: GateFormat }
type GateSplit = { from_date: string | null; to_date: string | null; net: number; profit_factor: number | null; trades: number }
type GateBase = { id: string; name: string; net: number; profit_factor: number | null; trades: number }
type VettingGate = {
  id: string
  number: number
  title: string
  subtitle: string
  status: GateStatus
  summary: string
  limitation: string
  method: string
  metrics: GateMetric[]
  samples?: number[]
  rows?: any[]
  train?: GateSplit | null
  holdout?: GateSplit | null
  paths?: number
  net?: number
  worst?: number | null
  worst_net?: number | null
  median?: number | null
  min?: number | null
  mean?: number | null
  p5?: number | null
  p50?: number | null
  p95?: number | null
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
  risk_basis?: 'return_compounded' | 'fixed_dollar_fallback'
  worst_max_drawdown_pct?: number | null
  ruin_probability_pct?: number | null
  available_count?: number
  required_grid_size?: number
  base?: GateBase
  proof_mode?: boolean
  proof_rows?: ProofRow[]
  proof_window_mismatch?: boolean
  proof_mismatch_message?: string
  bar_proof_mode?: boolean
  bar_proof_window_mismatch?: boolean
  bar_proof_mismatch_message?: string
  altered_proof_mode?: boolean
  late_fill_mode?: boolean
}
type VettingReport = {
  version: string
  generated_at: string
  run: {
    id: string
    name: string
    strategy: string | null
    symbol: string | null
    timeframe: string | null
    from_date: string | null
    to_date: string | null
  }
  config: Record<string, number>
  verdict: 'ADVANCE' | 'HOLD' | 'REJECT'
  passed: number
  failed: number
  insufficient: number
  total: number
  gates: VettingGate[]
  evidence_level: string
  disclaimer: string
  next_steps: string[]
}

const STATUS_LABEL: Record<GateStatus, string> = { pass: 'PASS', fail: 'FAIL', insufficient: 'NEED DATA' }
const STATUS_ICON: Record<GateStatus, typeof CheckCircle2> = { pass: CheckCircle2, fail: XCircle, insufficient: CircleHelp }

const PARAM_FIELDS = [
  { key: 'holdout_pct', label: 'Holdout %', min: 5, max: 50, step: 1, hint: '5–50' },
  { key: 'min_profit_factor', label: 'Min profit factor', min: 0, max: 100, step: 0.05, hint: '0–100' },
  { key: 'noise_paths', label: 'Noise paths', min: 50, max: 5000, step: 1, hint: '50–5000' },
  { key: 'noise_bps', label: 'Noise bps', min: 0, max: 100, step: 0.1, hint: '0–100' },
  { key: 'random_paths', label: 'Random paths', min: 100, max: 10000, step: 1, hint: '100–10000' },
  { key: 'random_beat_pct', label: 'Beat percentile %', min: 50, max: 100, step: 1, hint: '50–100' },
  { key: 'delay_bars', label: 'Delay bars', min: 1, max: 50, step: 1, hint: '1–50' },
  { key: 'delay_bps_per_bar', label: 'Delay bps/bar', min: 0, max: 100, step: 0.1, hint: '0–100' },
  { key: 'monte_carlo_paths', label: 'MC paths', min: 100, max: 10000, step: 1, hint: '100–10000' },
  { key: 'monte_carlo_drop_pct', label: 'MC drop %', min: 0, max: 50, step: 1, hint: '0–50' },
  { key: 'required_grid_size', label: 'Required grid size', min: 1, max: 1000, step: 1, hint: '1–1000' },
] as const
type ParamKey = typeof PARAM_FIELDS[number]['key']
type ParamForm = Record<ParamKey, string>

const DEFAULT_PARAMS: Record<ParamKey, number> = {
  holdout_pct: 20, min_profit_factor: 1.2, noise_paths: 100, noise_bps: 2,
  random_paths: 1000, random_beat_pct: 95, delay_bars: 3, delay_bps_per_bar: 2,
  monte_carlo_paths: 1000, monte_carlo_drop_pct: 10, required_grid_size: 49,
}
const DEFAULT_FORM = Object.fromEntries(Object.entries(DEFAULT_PARAMS).map(([k, v]) => [k, String(v)])) as ParamForm

function formFromConfig(config: Record<string, number>): ParamForm {
  return Object.fromEntries(PARAM_FIELDS.map(f => [f.key, String(config[f.key] ?? DEFAULT_PARAMS[f.key])])) as ParamForm
}

function reportGate(report: VettingReport, id: string): VettingGate | undefined {
  return report.gates.find(g => g.id === id)
}

function formatMetric(metric: GateMetric): string {
  const v = metric.value
  if (v === null || v === undefined) return metric.format === 'ratio' ? '∞*' : '—'
  if (typeof v === 'string') return v
  if (!Number.isFinite(v)) return '—'
  if (metric.format === 'money') return money(v, 0, true)
  if (metric.format === 'percent') return `${fmt(v, 2)}%`
  if (metric.format === 'ratio') return `${fmt(v, 2)}×`
  if (metric.format === 'integer') return fmt(v, 0)
  if (metric.format === 'number') return `${fmt(v, 2)}${metric.unit ? ` ${metric.unit}` : ''}`
  return String(v)
}

type HistBin = { bin: string; count: number; lo: number; hi: number; mid: number }

function binSamples(samples: number[], binCount = 20): HistBin[] {
  const finite = samples.filter(Number.isFinite)
  if (!finite.length) return []
  const min = Math.min(...finite)
  const max = Math.max(...finite)
  if (min === max) return [{ bin: '0', count: finite.length, lo: min, hi: max, mid: min }]
  const span = max - min
  const bins: HistBin[] = Array.from({ length: binCount }, (_, i) => ({
    bin: String(i), count: 0,
    lo: min + span * i / binCount, hi: min + span * (i + 1) / binCount,
    mid: min + span * (i + 0.5) / binCount,
  }))
  for (const value of finite) {
    let idx = Math.floor((value - min) / span * binCount)
    if (idx >= binCount) idx = binCount - 1
    if (idx < 0) idx = 0
    bins[idx].count += 1
  }
  return bins
}

function markerBin(bins: HistBin[], value: number | null | undefined): string | null {
  if (!bins.length || value === null || value === undefined || !Number.isFinite(value)) return null
  if (value <= bins[0].lo) return bins[0].bin
  const last = bins[bins.length - 1]
  if (value >= last.hi) return last.bin
  const hit = bins.find(b => value >= b.lo && value <= b.hi)
  return hit?.bin ?? null
}

function SampleHistogram({ title, subtitle, samples, marker, markerLabel, footer, valueKind = 'money', chip = 'Report-only sample' }: {
  title: string; subtitle: string; samples: number[]; marker?: number | null; markerLabel: string; footer: string
  valueKind?: 'money' | 'return'; chip?: string
}) {
  const bins = useMemo(() => binSamples(samples), [samples])
  const marked = markerBin(bins, marker)
  const valueFormatter = valueKind === 'return' ? (v: number) => fmt(v, 3) : compactMoney
  const valueNoun = valueKind === 'return' ? 'Return' : 'Net'
  return <div className="card vet-chart">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <div className="font-bold text-[13px] text-slate-800">{title}</div>
        <div className="text-[10px] text-slate-500 mt-0.5 leading-snug">{subtitle}</div>
      </div>
      <span className="tag-chip">{chip}</span>
    </div>
    {bins.length ? <div className="vet-chart-canvas" role="img" aria-label={`${title}: histogram of ${samples.length} simulated report-only paths; ${subtitle}`}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={bins} margin={{ top: 20, right: 8, left: 0, bottom: 3 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2ebf1" />
          <XAxis
            dataKey="bin" tickLine={false} axisLine={{ stroke: '#dce5ee' }} minTickGap={16}
            tick={{ fontSize: 10, fill: '#70859a' }}
            tickFormatter={(label: any) => valueFormatter(bins[Number(label)]?.mid ?? 0)}
          />
          <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={34}
            tick={{ fontSize: 10, fill: '#70859a' }} />
          <Tooltip
            formatter={(value: any) => [`${value} simulated paths`, 'Count']}
            labelFormatter={(label: any) => {
              const b = bins[Number(label)]
              return b ? `${valueNoun} ${valueFormatter(b.lo)} – ${valueFormatter(b.hi)}` : valueNoun
            }}
          />
          <Bar dataKey="count" fill="#188a9c" radius={[2, 2, 0, 0]} />
          {marked !== null && <ReferenceLine x={marked} stroke="#c1362b" strokeDasharray="4 4"
            label={{ value: markerLabel, position: 'insideTopRight', fill: '#a52e25', fontSize: 10 }} />}
        </BarChart>
      </ResponsiveContainer>
    </div> : <div className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-4 text-[11px] text-slate-500">
      No simulated paths to chart yet — this gate needs at least two closed trades. No placeholder distribution is shown.
    </div>}
    <div className="text-[10px] text-slate-500 mt-1 leading-relaxed">{footer}</div>
  </div>
}

function VerdictBanner({ report }: { report: VettingReport }) {
  const verdict = report.verdict
  const line = verdict === 'ADVANCE'
    ? 'All seven gates passed. Candidate for independent forward/demo testing only.'
    : verdict === 'HOLD'
      ? 'No gate failed, but at least one gate lacks sufficient evidence. Gather the missing data before advancing.'
      : 'At least one gate failed. Do not advance this configuration as-is; review the failed gate(s).'
  return <section className={`vet-verdict vet-verdict-${verdict.toLowerCase()}`} data-testid="vet-verdict" data-verdict={verdict} aria-label="Pipeline verdict">
    <div className="min-w-0">
      <div className="text-[9.5px] font-extrabold tracking-[.17em] uppercase text-slate-500">Pipeline verdict</div>
      <div className="vet-verdict-word mt-1">{verdict}</div>
      <div className="text-[12px] leading-relaxed text-slate-600 mt-1.5 max-w-2xl">{line}</div>
      <div className="mt-2 inline-flex items-start gap-1.5 text-[10.5px] font-semibold text-[#8c4a22]">
        <Info size={12} className="mt-[1px] shrink-0" aria-hidden="true" />
        Not live approval — a passing screen only earns a forward test.
      </div>
    </div>
    <div className="vet-verdict-counts" aria-label="Gate counts">
      <div className="vet-count-box"><b className="text-[#0f7654]">{report.passed}</b><span>Passed</span></div>
      <div className="vet-count-box"><b className="text-[#b7352b]">{report.failed}</b><span>Failed</span></div>
      <div className="vet-count-box"><b className="text-[#8a5b05]">{report.insufficient}</b><span>Need data</span></div>
      <div className="vet-count-box"><b className="text-[#123d62]">{report.total}</b><span>Total gates</span></div>
    </div>
  </section>
}

function GateExtra({ gate }: { gate: VettingGate }) {
  if (gate.id === 'holdout' && gate.rows?.length) {
    return <div className="vet-split-grid">
      {gate.rows.map((row: any) => <div className="vet-split" key={row.split}>
        <div className="eyebrow">{row.split} slice</div>
        <div className="text-[11px] text-slate-600 mt-1">{row.from_date} → {row.to_date}</div>
        <div className="text-[11px] text-slate-700 mt-1 font-semibold">
          {money(row.net, 0, true)} net · PF {row.profit_factor === null || row.profit_factor === undefined ? '∞*' : `${fmt(row.profit_factor, 2)}×`} · {fmt(row.trades, 0)} trades
        </div>
      </div>)}
    </div>
  }
  if (gate.id === 'delay' && gate.rows?.length) {
    if (gate.late_fill_mode) {
      return <>
        <div className="vet-mini-table-wrap">
          <table className="vet-mini-table" data-testid="delay-proof-table">
            <thead><tr>
              <th>Entry delay</th><th>Trades</th><th>Net</th><th>PF</th>
              <th>Win rate</th><th>Max DD</th><th>Gap / trigger fills</th>
            </tr></thead>
            <tbody>{gate.rows.map((row: any) => <tr key={row.bars}>
              <td>{row.bars} bar{row.bars === 1 ? '' : 's'}</td>
              <td>{fmt(row.trades, 0)}</td>
              <td>{money(row.net, 2, true)}</td>
              <td>{row.profit_factor === null || row.profit_factor === undefined ? '∞*' : fmt(row.profit_factor, 2)}</td>
              <td>{fmt(row.win_rate_pct, 2)}%</td>
              <td>{money(row.max_drawdown, 2)} ({fmt(row.max_drawdown_pct, 2)}%)</td>
              <td>{fmt(row.gap_through_fills, 0)} / {fmt(row.trigger_price_fills, 0)}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <div className="text-[10.5px] text-slate-500 leading-relaxed mt-2">Derived from the attached late-fill evidence — it replaces the adverse-cost proxy for this gate only. Entry fills only; exits/cancels not delayed; M1 OHLC model, not live broker.</div>
      </>
    }
    return <div className="vet-mini-table-wrap">
      <table className="vet-mini-table">
        <thead><tr><th>Entry delay</th><th>Net after adverse cost</th><th>Status</th></tr></thead>
        <tbody>{gate.rows.map((row: any) => <tr key={row.bars}>
          <td>{row.bars} bar{row.bars === 1 ? '' : 's'}</td>
          <td>{money(row.net, 0, true)}</td>
          <td className={row.profitable ? 'positive font-semibold' : 'negative font-semibold'}>{row.profitable ? 'Profitable' : 'Loss'}</td>
        </tr>)}</tbody>
      </table>
    </div>
  }
  if (gate.id === 'noise' && gate.altered_proof_mode) {
    return <div className="mt-3">
      <div className="text-[10.5px] text-slate-500 leading-relaxed">Derived from the attached altered-history evidence — it replaces the price-shock proxy for this gate only. Synthetic replay on altered M1 histories; higher-timeframe pivot bars stayed original, so this is not full tick replay.</div>
    </div>
  }
  if (gate.id === 'random' && gate.bar_proof_mode) {
    return <div className="mt-3">
      {gate.bar_proof_window_mismatch && gate.bar_proof_mismatch_message && <div className="proof-warn" data-testid="barproof-gate-warning" role="status">
        <AlertTriangle size={14} aria-hidden="true" /><span>{gate.bar_proof_mismatch_message}</span>
      </div>}
      <div className="text-[10.5px] text-slate-500 leading-relaxed">Derived from the attached bar-history random-entry benchmark — it replaces the direction-randomised null for this gate only. Bar-level null, not an EA/tick replay.</div>
    </div>
  }
  if (gate.id === 'parameter_grid') {
    if (gate.proof_mode && Array.isArray(gate.proof_rows)) {
      return <div className="mt-3">
        {gate.proof_window_mismatch && gate.proof_mismatch_message && <div className="proof-warn" data-testid="proof-gate-warning" role="status">
          <AlertTriangle size={14} aria-hidden="true" /><span>{gate.proof_mismatch_message}</span>
        </div>}
        <div className="text-[10.5px] text-slate-500 leading-relaxed">Derived from the attached real-execution proof — this replaces the stored-report neighbourhood count. Same rows as the proof panel above.</div>
        <ProofRowsTable rows={gate.proof_rows} compactRows testId="proof-gate-table" />
      </div>
    }
    return <div className="mt-3">
      {gate.base && <div className="text-[10.5px] text-slate-500 leading-relaxed">
        Base setting #1: <b className="text-slate-700">{gate.base.name}</b> · net {money(gate.base.net, 0, true)} · PF {gate.base.profit_factor === null ? '∞*' : `${fmt(gate.base.profit_factor, 2)}×`} · {fmt(gate.base.trades, 0)} trades
      </div>}
      {gate.rows?.length ? <div className="vet-mini-table-wrap">
        <table className="vet-mini-table">
          <thead><tr><th>Stored peer setting</th><th>Net</th><th>PF</th><th>Trades</th></tr></thead>
          <tbody>{gate.rows.map((row: any) => <tr key={row.id}>
            <td className="wrap"><div className="font-semibold text-slate-700">{row.name}</div><div className="text-[9px] text-slate-400 mono">{row.id}</div></td>
            <td>{money(row.net, 0, true)}</td>
            <td>{row.profit_factor === null || row.profit_factor === undefined ? '∞*' : fmt(row.profit_factor, 2)}</td>
            <td>{fmt(row.trades, 0)}</td>
          </tr>)}</tbody>
        </table>
      </div> : <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-[11px] text-slate-500 mt-2">
        No distinct stored peer settings yet. Ingest genuine same-strategy, full-period neighbour reports with different inputs — fabricated peers are never counted.
      </div>}
    </div>
  }
  return null
}

function GateCard({ gate }: { gate: VettingGate }) {
  const Icon = STATUS_ICON[gate.status]
  return <article className="card vet-gate" data-gate-id={gate.id} data-gate-status={gate.status}>
    <div className="vet-gate-top">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="vet-gate-num" aria-hidden="true">{gate.number}</div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="font-bold text-[14px] text-slate-800 leading-snug">{gate.title}</h4>
            <span className={`vet-status vet-status-${gate.status}`}>
              <Icon size={11} aria-hidden="true" />{STATUS_LABEL[gate.status]}
            </span>
            {gate.proof_mode && <span className="tag-chip" data-testid="gate-proof-chip">MT5 proof applied</span>}
            {gate.bar_proof_mode && <span className="tag-chip" data-testid="gate-barproof-chip">Bar benchmark applied</span>}
            {gate.altered_proof_mode && <span className="tag-chip" data-testid="gate-alteredproof-chip">Altered-history evidence applied</span>}
            {gate.late_fill_mode && <span className="tag-chip" data-testid="gate-latefillproof-chip">Late-fill replay applied</span>}
          </div>
          <p className="text-[10.5px] text-slate-500 mt-0.5 leading-snug">{gate.subtitle}</p>
        </div>
      </div>
      <span className="eyebrow whitespace-nowrap">Step {gate.number} of 7</span>
    </div>
    <p className="vet-gate-summary">{gate.summary}</p>
    <dl className="vet-gate-metrics">
      {gate.metrics.map(metric => <div className="vet-gate-metric" key={metric.label}>
        <dt>{metric.label}</dt>
        <dd title={metric.format === 'ratio' && metric.value === null ? 'No losing trades in this sample (PF is undefined and may pass when net is positive).' : undefined}>{formatMetric(metric)}</dd>
      </div>)}
    </dl>
    <GateExtra gate={gate} />
    <details className="vet-details">
      <summary>Method &amp; limitation</summary>
      <p><b className="text-slate-600">Method.</b> {gate.method}</p>
      <p><b className="text-slate-600">Limitation.</b> {gate.limitation}</p>
    </details>
  </article>
}

export default function Vetting({ run }: { run: RunPayload }) {
  const [report, setReport] = useState<VettingReport | null>(null)
  const [form, setForm] = useState<ParamForm>(DEFAULT_FORM)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)
  const [proof, setProof] = useState<ProofManifest | null>(null)
  const [proofStoredError, setProofStoredError] = useState('')
  const [barEvidence, setBarEvidence] = useState<BarBenchmark | null>(null)
  const [barStoredError, setBarStoredError] = useState('')
  const [alteredEvidence, setAlteredEvidence] = useState<AlteredHistoryEvidenceModel | null>(null)
  const [alteredStoredError, setAlteredStoredError] = useState('')
  const [lateFillEvidence, setLateFillEvidence] = useState<LateFillEvidenceModel | null>(null)
  const [lateFillStoredError, setLateFillStoredError] = useState('')
  const [forwardEvidence, setForwardEvidence] = useState<ForwardEvidenceModel | null>(null)
  const [forwardStoredError, setForwardStoredError] = useState('')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    setReport(null)
    const stored = loadStoredProof(run.id)
    setProof(stored.manifest)
    setProofStoredError(stored.error)
    const storedBar = loadStoredBarProof(run.id)
    setBarEvidence(storedBar.evidence)
    setBarStoredError(storedBar.error)
    const storedAltered = loadStoredAlteredProof(run.id)
    setAlteredEvidence(storedAltered.evidence)
    setAlteredStoredError(storedAltered.error)
    const storedLateFill = loadStoredLateFillProof(run.id)
    setLateFillEvidence(storedLateFill.evidence)
    setLateFillStoredError(storedLateFill.error)
    setForwardEvidence(null)
    setForwardStoredError('')
    void loadStoredForwardProof(run.id).then(storedForward => {
      if (cancelled) return
      setForwardEvidence(storedForward.evidence)
      setForwardStoredError(storedForward.error)
    })
    apiGet<VettingReport>(`/api/runs/${encodeURIComponent(run.id)}/vet`)
      .then(data => {
        if (cancelled) return
        setReport(data)
        setForm(formFromConfig(data.config))
      })
      .catch(err => { if (!cancelled) setError(String(err?.message || err)) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [run.id, reloadKey])

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const payload: Record<string, number> = {}
      for (const field of PARAM_FIELDS) {
        const value = Number(form[field.key])
        if (!Number.isFinite(value)) throw new Error(`${field.label} must be a number`)
        payload[field.key] = value
      }
      let data: any
      if (STATIC_MODE) {
        // Let the busy state paint before the synchronous in-page engine runs.
        await new Promise(resolve => setTimeout(resolve, 0))
        const { evaluateInBrowser } = await import('../engine/browserVetting')
        data = await evaluateInBrowser(run.id, payload)
      } else {
        const response = await fetch(`/api/runs/${encodeURIComponent(run.id)}/vet`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        })
        const text = await response.text()
        try { data = JSON.parse(text) } catch { throw new Error(`Vetting API returned invalid JSON (${response.status})`) }
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Vetting API error ${response.status}`)
      }
      setReport(data as VettingReport)
      setForm(formFromConfig((data as VettingReport).config))
    } catch (err: any) {
      setError(String(err?.message || err))
    } finally {
      setBusy(false)
    }
  }

  function resetDefaults() {
    setForm(DEFAULT_FORM)
    setError('')
  }

  function downloadJson() {
    if (!report) return
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `piplens-vetting-${report.run.id}.json`
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  const header = <div className="flex flex-wrap items-start justify-between gap-3">
    <div className="min-w-0">
      <div className="section-kicker flex items-center gap-1.5"><ShieldCheck size={13} aria-hidden="true" /> Report-only robustness screen</div>
      <h2 className="section-title text-[24px] mt-1">Vetting pipeline</h2>
      <p className="section-sub mt-1 max-w-3xl">A seven-gate, report-only robustness screen for deciding which backtest configurations earn a forward test.</p>
    </div>
    <div className="flex flex-wrap items-center gap-2">
      <span className="tag-chip">Evidence: report-only</span>
      {proof&&<span className="tag-chip" data-testid="proof-attached-chip">Real-execution proof attached</span>}
      {barEvidence&&<span className="tag-chip" data-testid="barproof-attached-chip">Bar benchmark attached</span>}
      {alteredEvidence&&<span className="tag-chip" data-testid="alteredproof-attached-chip">Altered-history evidence attached</span>}
      {lateFillEvidence&&<span className="tag-chip" data-testid="latefillproof-attached-chip">Late-fill evidence attached</span>}
      {forwardEvidence&&<span className="tag-chip" data-testid="forwardproof-attached-chip">Forward validation {deriveForwardStatus(forwardEvidence.plan, forwardEvidence.result)}</span>}
      {STATIC_MODE&&isUploadedId(run.id)&&<span className="tag-chip" data-testid="vet-uploaded-label">Uploaded on this device</span>}
      <button type="button" className="vet-btn-secondary" onClick={downloadJson} disabled={!report}>
        <Download size={13} aria-hidden="true" /> Download JSON
      </button>
    </div>
  </div>

  if (!report) {
    return <div className="vet-page tab-enter" data-testid="vetting-page">
      {header}
      {error && <div className="vet-alert" role="alert">{error}</div>}
      <div className="card p-6 text-center">
        {loading
          ? <div className="inline-flex items-center gap-2 text-sm font-semibold text-slate-600"><RefreshCw size={15} className="spin" aria-hidden="true" />{STATIC_MODE?'Loading vetting report…':'Running report-only vetting gates…'}</div>
          : <div className="text-sm font-semibold text-slate-600">No vetting report available.</div>}
        <div className="text-[11px] text-slate-400 mt-2">{STATIC_MODE?'All evidence comes from the stored closed-trade report; no bars or ticks are fetched. Uploaded runs are evaluated in your browser.':'The local API evaluates seven gates from the stored closed-trade report; no bars or ticks are fetched.'}</div>
        {!loading && <button type="button" className="vet-btn-secondary mt-3" onClick={() => setReloadKey(k => k + 1)}><RefreshCw size={13} aria-hidden="true" /> Try again</button>}
      </div>
    </div>
  }

  const withProof = proof ? applyProofGate(report, proof) : report
  const withBar = barEvidence ? applyBarGate(withProof, barEvidence) : withProof
  const withAltered = alteredEvidence ? applyAlteredGate(withBar, alteredEvidence) : withBar
  const displayReport = lateFillEvidence ? applyLateFillGate(withAltered, lateFillEvidence) : withAltered
  const proofGate = proof ? deriveProofGate(proof, report.config, report.run) : null
  const barGate = barEvidence ? deriveBarGate(barEvidence, report.run) : null
  const alteredGate = alteredEvidence ? deriveAlteredGate(alteredEvidence) : null
  const lateFillGate = lateFillEvidence ? deriveLateFillGate(lateFillEvidence) : null
  const forwardStatus = forwardEvidence ? deriveForwardStatus(forwardEvidence.plan, forwardEvidence.result) : null
  const forwardCaveat = forwardEvidence ? deriveForwardCaveat(forwardEvidence.plan, forwardEvidence.result) : null
  const caveats = deriveVettingCaveats({
    barGate, alteredGate, lateFillGate,
    forward: forwardStatus && forwardCaveat ? { status: forwardStatus, caveat: forwardCaveat } : null,
  })
  const baseline = reportGate(displayReport, 'baseline')
  const holdout = reportGate(displayReport, 'holdout')
  const noise = reportGate(displayReport, 'noise')
  const random = reportGate(displayReport, 'random')
  const monteCarlo = reportGate(displayReport, 'monte_carlo')
  const grid = reportGate(displayReport, 'parameter_grid')
  const mcBasisShort = monteCarlo?.risk_basis === 'return_compounded'
    ? 'return-compounded from initial deposit'
    : monteCarlo?.risk_basis === 'fixed_dollar_fallback'
      ? 'fixed-dollar fallback (not return-compounded)'
      : 'risk basis unavailable'
  const holdoutPf = holdout?.holdout?.profit_factor
  const holdoutPfText = holdoutPf === null || holdoutPf === undefined
    ? (holdout?.holdout ? '∞' : '—') : `${fmt(holdoutPf, 2)}×`
  const noiseWorst = noise?.worst
  const randomBeat = random?.beat_pct ?? 95
  const gridValue = proofGate
    ? `${proofGate.counts.valid} / ${proofGate.counts.planned}`
    : grid?.available_count !== undefined && grid?.required_grid_size !== undefined
      ? `${grid.available_count} / ${grid.required_grid_size}` : '—'
  const headline = [
    alteredGate
      ? {
        label: 'Worst altered-history net', value: money(alteredGate.worstNet, 2, true),
        sub: `${fmt(alteredGate.profitable, 0)} / ${fmt(alteredGate.paths, 0)} histories profitable · required ${Number.isInteger(alteredGate.requiredPct) ? fmt(alteredGate.requiredPct, 0) : fmt(alteredGate.requiredPct, 2)}% · synthetic M1 replay, not OOS`,
      }
      : {
        label: 'Worst noise net', value: noiseWorst !== null && noiseWorst !== undefined ? money(noiseWorst, 0, true) : '—',
        sub: noiseWorst !== null && noiseWorst !== undefined ? `${fmt(noise?.sensitivity_coverage_pct, 0)}% priced sensitivity · ${fmt(noise?.paths, 0)} paths` : 'Needs price-sensitive closed trades',
      },
    {
      label: 'Holdout PF', value: holdoutPfText,
      sub: holdout?.holdout ? `${fmt(holdout.holdout.trades, 0)} trades · retrospective last ${fmt(report.config.holdout_pct, 0)}%` : 'No non-empty holdout split',
    },
    {
      label: 'Random percentile', value: random?.percentile_rank !== null && random?.percentile_rank !== undefined ? `${fmt(random.percentile_rank, 1)}%` : '—',
      sub: barGate
        ? `Bar-history p95 ${fmt(barGate.p95, 4)} · ${fmt(barGate.pathsValid, 0)} paths`
        : `Null p${fmt(randomBeat, 0)} threshold ${money(random?.p95, 0)}`,
    },
    {
      label: 'MC profit probability', value: monteCarlo?.profitable_pct !== null && monteCarlo?.profitable_pct !== undefined ? `${fmt(monteCarlo.profitable_pct, 1)}%` : '—',
      sub: monteCarlo?.min !== null && monteCarlo?.min !== undefined
        ? `${mcBasisShort} · worst path ${money(monteCarlo.min, 0, true)} · ruin ${fmt(monteCarlo?.ruin_probability_pct, 1)}%`
        : `No resampled paths yet · ${mcBasisShort}`,
    },
    {
      label: 'Parameter settings', value: gridValue,
      sub: proofGate
        ? (proofGate.counts.valid > 0
          ? `${proofGate.counts.profitable}/${proofGate.counts.valid} profitable · real MT5 proof attached`
          : 'No valid real MT5 runs yet · real MT5 proof attached')
        : grid?.profitable_pct !== null && grid?.profitable_pct !== undefined ? `${fmt(grid.profitable_pct, 1)}% profitable · stored runs only` : 'Stored peers only',
    },
  ]
  const nextSteps = proof && proofGate
    ? report.next_steps.map(step => /^Ingest at least\b/i.test(step)
      ? `Parameter-neighbourhood gate now uses the attached real-execution proof (${proofGate.counts.valid}/${proofGate.counts.planned} valid IS runs, gate ${proofGate.status === 'insufficient' ? 'NEED DATA' : proofGate.status.toUpperCase()}) for ${proof.from_date}→${proof.to_date}. This replaces the stored-neighbour ingestion step for that gate only; still run an independent forward/demo test on data the strategy was not tuned on.`
      : step)
    : report.next_steps

  return <div className="vet-page tab-enter" data-testid="vetting-page">
    {header}
    {error && <div className="vet-alert" role="alert">{error}</div>}
    <VerdictBanner report={displayReport} />

    <ProofEvidence
      key={`proof-${run.id}`}
      runId={run.id}
      report={report}
      proof={proof}
      storedError={proofStoredError}
      onProofChange={manifest => { setProof(manifest); setProofStoredError('') }}
    />
    <BarProofEvidence
      key={`bar-${run.id}`}
      runId={run.id}
      report={report}
      evidence={barEvidence}
      storedError={barStoredError}
      onEvidenceChange={evidence => { setBarEvidence(evidence); setBarStoredError('') }}
    />
    <AlteredHistoryEvidence
      key={`altered-${run.id}`}
      runId={run.id}
      evidence={alteredEvidence}
      storedError={alteredStoredError}
      onEvidenceChange={evidence => { setAlteredEvidence(evidence); setAlteredStoredError('') }}
    />
    <LateFillEvidence
      key={`latefill-${run.id}`}
      runId={run.id}
      evidence={lateFillEvidence}
      storedError={lateFillStoredError}
      onEvidenceChange={evidence => { setLateFillEvidence(evidence); setLateFillStoredError('') }}
    />
    <ForwardEvidence
      key={`forward-${run.id}`}
      runId={run.id}
      evidence={forwardEvidence}
      storedError={forwardStoredError}
      onEvidenceChange={evidence => { setForwardEvidence(evidence); setForwardStoredError('') }}
    />

    {STATIC_MODE&&<section className="card p-4 md:p-5" aria-labelledby="vet-browser-title" data-testid="vet-browser-note">
      <div className="flex items-start gap-2.5">
        <div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5"><SlidersHorizontal size={15} aria-hidden="true" /></div>
        <div>
          <h3 id="vet-browser-title" className="font-bold text-[14px] text-slate-800">Vetting runs in your browser</h3>
          <div className="text-[11px] text-slate-600 mt-1 leading-relaxed">Simulations use the browser&apos;s deterministic seed and may differ slightly from the Python local edition; gates and report-only limits are the same. Uploaded runs stay on this device.</div>
        </div>
      </div>
    </section>}

    <section className="vet-integrity" aria-labelledby="vet-integrity-title">
      <Info size={18} aria-hidden="true" />
      <div className="min-w-0">
        <h3 id="vet-integrity-title" className="font-bold text-[13px] text-slate-800">Read this as research triage, not a live green light</h3>
        <p className="text-[11.5px] leading-relaxed text-slate-600 mt-1">{report.disclaimer}</p>
        <div className="flex flex-wrap gap-1.5 mt-2">
          <span className="tag-chip">Retrospective holdout — report already includes it</span>
          <span className="tag-chip">No bars or ticks stored</span>
          <span className="tag-chip">Trade-level proxies</span>
          <span className="tag-chip">Independent forward test still required</span>
        </div>
      </div>
    </section>

    <div className="vet-metrics" aria-label="Vetting headline metrics">
      {headline.map(item => <Metric key={item.label} label={item.label} value={item.value} sub={item.sub} />)}
    </div>

    <section className="card p-4 md:p-5" aria-labelledby="vet-params-title" data-testid="vet-params">
      <div className="flex items-start gap-2.5 mb-3">
        <div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5"><SlidersHorizontal size={15} aria-hidden="true" /></div>
        <div>
          <h3 id="vet-params-title" className="font-bold text-[14px] text-slate-800">Stress parameters</h3>
          <div className="text-[10.5px] text-slate-500 mt-0.5">{STATIC_MODE?'Edit thresholds and simulation sizes, then run the same vetting engine in your browser. Uploaded runs stay on this device; report data is never modified.':'Edit thresholds and simulation sizes, then run the same stdlib engine through the local API. Report data in SQLite is never modified.'}</div>
        </div>
      </div>
      <form onSubmit={onSubmit} aria-label="Vetting parameters form">
        <div className="vet-form-grid">
          {PARAM_FIELDS.map(field => <div className="vet-field" key={field.key}>
            <label htmlFor={`vet-param-${field.key}`}>{field.label}<span>{field.hint}</span></label>
            <input
              id={`vet-param-${field.key}`} name={field.key} type="number"
              value={form[field.key]}
              onChange={event => setForm(prev => ({ ...prev, [field.key]: event.target.value }))}
              min={field.min} max={field.max} step={field.step} inputMode="decimal"
            />
          </div>)}
        </div>
        <div className="vet-actions">
          <button type="submit" className="vet-btn-primary" disabled={busy}>
            {busy ? <RefreshCw size={13} className="spin" aria-hidden="true" /> : <Play size={13} aria-hidden="true" />}
            {busy ? 'Running gates…' : 'Run vetting'}
          </button>
          <button type="button" className="vet-btn-secondary" onClick={resetDefaults} disabled={busy}>
            <RotateCcw size={13} aria-hidden="true" /> Reset defaults
          </button>
          <span className="text-[10px] text-slate-400" aria-live="polite">
            {busy ? 'Computing validation and simulations…' : `Last run ${report.generated_at.replace('T', ' ').replace('+00:00', ' UTC')}`}
          </span>
        </div>
      </form>
    </section>

    <section aria-labelledby="vet-distribution-title">
      <div className="flex flex-wrap items-end justify-between gap-2 mb-2">
        <div>
          <div className="section-kicker">Simulated distributions</div>
          <h3 id="vet-distribution-title" className="section-title text-[18px]">Tail evidence from seeded paths</h3>
        </div>
        <span className="text-[10px] text-slate-400">Real samples from this run · not placeholders</span>
      </div>
      <div className="vet-charts">
        <SampleHistogram
          title="Monte Carlo net distribution"
          subtitle={`${fmt(monteCarlo?.paths, 0)} bootstrap + skip paths · ${mcBasisShort} · dashed line marks actual net`}
          samples={monteCarlo?.samples ?? []}
          marker={baseline?.net}
          markerLabel="Actual"
          footer={`Actual net ${money(baseline?.net, 0)} · p5 ${money(monteCarlo?.p5, 0)} · median ${money(monteCarlo?.p50, 0)} · p95 ${money(monteCarlo?.p95, 0)} · ${mcBasisShort}`}
        />
        {barEvidence && barGate ? <SampleHistogram
          title="Bar-history random-entry null"
          subtitle={`${fmt(barGate.pathsValid, 0)} random-entry path totals · dashed line marks p95 threshold`}
          samples={barEvidence.random.path_totals}
          marker={barGate.p95}
          markerLabel="p95"
          footer={`Actual normalized total ${fmt(barGate.actual, 4)} · p50 ${fmt(barGate.p50, 4)} · p95 ${fmt(barGate.p95, 4)} · p99 ${fmt(barGate.p99, 4)} · bar-level only, not EA/tick replay`}
          valueKind="return"
          chip="Bar benchmark evidence"
        /> : <SampleHistogram
          title="Direction-randomised null"
          subtitle={`${fmt(random?.paths, 0)} sign-flipped null paths · dashed line marks p${fmt(randomBeat, 0)} threshold`}
          samples={random?.samples ?? []}
          marker={random?.p95}
          markerLabel={`p${fmt(randomBeat, 0)}`}
          footer={`Actual net ${money(random?.actual, 0)} · percentile rank ${fmt(random?.percentile_rank, 1)}% · p${fmt(randomBeat, 0)} threshold ${money(random?.p95, 0)}`}
        />}
      </div>
    </section>

    <section aria-labelledby="vet-gates-title">
      <div className="flex flex-wrap items-end justify-between gap-2 mb-2">
        <div>
          <div className="section-kicker">Seven checks · no blended score</div>
          <h3 id="vet-gates-title" className="section-title text-[18px]">Gate-by-gate evidence</h3>
        </div>
        <div className="flex items-center gap-1.5 text-[10px] text-slate-500"><Layers size={12} aria-hidden="true" />Any fail rejects · missing evidence holds</div>
      </div>
      <ol className="vet-gates">
        {[...displayReport.gates].sort((a, b) => a.number - b.number).map(gate => <li key={gate.id}><GateCard gate={gate} /></li>)}
      </ol>
    </section>

    <section className="vet-caveat-grid" aria-labelledby="vet-caveats-title">
      <div className="card vet-caveat-card">
        <div className="flex items-center gap-2"><Info size={15} className="text-[#147497]" aria-hidden="true" /><h3 id="vet-caveats-title" className="font-bold text-[14px] text-slate-800">What this does not prove</h3></div>
        <ul className="vet-caveat-list">
          {caveats.map(caveat => <li key={caveat.id} data-testid={caveat.testId}><b>{caveat.title}</b> {caveat.text}</li>)}
        </ul>
      </div>
      <div className="card vet-caveat-card">
        <div className="flex items-center gap-2"><ShieldCheck size={15} className="text-[#147497]" aria-hidden="true" /><h3 className="font-bold text-[14px] text-slate-800">Next steps</h3></div>
        <ol className="vet-caveat-list">
          {nextSteps.map((step, index) => <li key={index}>{step}</li>)}
        </ol>
        <div className="mt-3 pt-2 border-t border-slate-100 text-[10px] text-slate-400">
          Engine v{report.version} · generated {report.generated_at.replace('T', ' ').replace('+00:00', ' UTC')} · evidence level {report.evidence_level}
        </div>
      </div>
    </section>

    <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
      <BarChart3 size={12} aria-hidden="true" />
      Report-only proxies from stored MT5 closed-trade reports · no bars or ticks available · not investment advice
    </div>
  </div>
}
