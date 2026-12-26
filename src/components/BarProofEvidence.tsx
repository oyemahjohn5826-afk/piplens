import { useRef, useState, type ChangeEvent } from 'react'
import { AlertTriangle, BarChart3, Trash2, Upload } from 'lucide-react'
import { fmt } from '../lib'
import {
  MAX_BAR_PROOF_CHARS, deriveBarGate, parseBarBenchmark, removeStoredBarProof, storeBarProofText,
  type BarBenchmark,
} from '../proofModel'

type BarEvidenceReport = {
  run: { strategy: string | null; symbol: string | null; timeframe: string | null; from_date: string | null; to_date: string | null }
}

function errorMessage(error: unknown): string {
  return String((error as { message?: unknown } | null)?.message ?? error)
}
function shortHash(hash: string): string {
  return hash ? hash.slice(0, 12) : '—'
}

/**
 * Bar-history random-entry benchmark evidence for one run. The parsed model carries only
 * basenames/short hashes and validated plain values, so untrusted strings stay React text.
 */
export default function BarProofEvidence({ runId, report, evidence, storedError, onEvidenceChange }: {
  runId: string
  report: BarEvidenceReport
  evidence: BarBenchmark | null
  storedError: string
  onEvidenceChange: (evidence: BarBenchmark | null) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const message = error || storedError
  const view = evidence ? deriveBarGate(evidence, report.run) : null

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    setError('')
    setBusy(true)
    try {
      if (file.size > MAX_BAR_PROOF_CHARS) {
        throw new Error(`Bar benchmark file is too large (${Math.ceil(file.size / 1024)} KB). The limit is ${Math.round(MAX_BAR_PROOF_CHARS / 1024)} KB.`)
      }
      const text = await file.text()
      const parsed = parseBarBenchmark(text)
      // Throws a readable error on quota/unavailable storage; only then is the evidence attached in the UI.
      storeBarProofText(runId, text)
      onEvidenceChange(parsed)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  function onRemove() {
    setError('')
    try {
      removeStoredBarProof(runId)
      onEvidenceChange(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return <section className="card proof-panel p-4 md:p-5" data-testid="barproof-panel" aria-labelledby="barproof-title">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5"><BarChart3 size={15} aria-hidden="true" /></div>
        <div className="min-w-0">
          <div className="section-kicker">Real bar-history evidence</div>
          <h3 id="barproof-title" className="font-bold text-[14px] text-slate-800">Bar-history random-entry null</h3>
          <p className="text-[10.5px] text-slate-500 mt-0.5 leading-relaxed">Produced by the Python bar benchmark from real M1 bars. Attaches only to this run on this device.</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="vet-btn-secondary" onClick={() => inputRef.current?.click()} disabled={busy}>
          <Upload size={13} aria-hidden="true" />{busy ? 'Reading bar benchmark…' : 'Attach bar benchmark (.json)'}
        </button>
        <input
          ref={inputRef} type="file" accept=".json,application/json" className="sr-only"
          data-testid="barproof-file-input" aria-label="Attach bar benchmark (.json)" onChange={onFile}
        />
        {evidence && <button type="button" className="vet-btn-secondary" onClick={onRemove} disabled={busy}>
          <Trash2 size={13} aria-hidden="true" />Remove bar evidence
        </button>}
      </div>
    </div>

    {message && <div className="vet-alert mt-3" role="alert" data-testid="barproof-error">{message}</div>}

    {!evidence && <div className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-[10.5px] text-slate-500 leading-relaxed">
      Validated in this browser and kept in local storage for this run only. Nothing is uploaded and no server is contacted. Attach the <b>bar_evidence.json</b> produced by the Python bar benchmark; the random gate uses it only while it is attached.
    </div>}

    {evidence && view && <>
      {view.windowMismatch && <div className="proof-warn mt-3" data-testid="barproof-window-warning" role="status">
        <AlertTriangle size={14} aria-hidden="true" /><span>{view.mismatchMessage}</span>
      </div>}

      <div className="mt-3" data-testid="barproof-summary">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`vet-status vet-status-${view.status}`} data-testid="bar-status">{view.status === 'pass' ? 'PASS' : 'FAIL'}</span>
          <span className="text-[10.5px] text-slate-500">Seeded bar-history null · {fmt(view.elapsedSeconds, 3)} s runtime</span>
        </div>
        <div className="proof-facts mt-2">
          <div className="proof-fact"><span className="k">Dataset window</span><b className="v" data-testid="bar-window">
            {evidence.window.from_date}→{evidence.window.to_date} · {report.run.symbol || '—'} · {report.run.timeframe || '—'}
          </b></div>
          <div className="proof-fact"><span className="k">Actual normalized total</span><b className="v" data-testid="bar-actual">{fmt(view.actual, 4)}</b></div>
          <div className="proof-fact"><span className="k">Random p50</span><b className="v" data-testid="bar-p50">{fmt(view.p50, 4)}</b></div>
          <div className="proof-fact"><span className="k">Random p95 threshold</span><b className="v" data-testid="bar-p95">{fmt(view.p95, 4)}</b></div>
          <div className="proof-fact"><span className="k">Random p99</span><b className="v" data-testid="bar-p99">{fmt(view.p99, 4)}</b></div>
          <div className="proof-fact"><span className="k">Percentile rank</span><b className="v" data-testid="bar-percentile">{fmt(view.percentileRank, 2)}%</b></div>
          <div className="proof-fact"><span className="k">Trades used</span><b className="v" data-testid="bar-trades">{fmt(view.tradesUsed, 0)}</b></div>
          <div className="proof-fact"><span className="k">M1 bars in window</span><b className="v" data-testid="bar-bars">{fmt(view.barsUsed, 0)}</b></div>
          <div className="proof-fact"><span className="k">Paths (valid / requested)</span><b className="v" data-testid="bar-paths">{fmt(view.pathsValid, 0)} / {fmt(view.pathsRequested, 0)}</b></div>
          <div className="proof-fact"><span className="k">Seed</span><b className="v" data-testid="bar-seed">{view.seed}</b></div>
          <div className="proof-fact"><span className="k">Spread assumption</span><b className="v" data-testid="bar-spread">${fmt(view.spreadUsd, 2)}/oz round trip</b></div>
          <div className="proof-fact"><span className="k">Runtime</span><b className="v" data-testid="bar-runtime">{fmt(view.elapsedSeconds, 3)} s</b></div>
          <div className="proof-fact"><span className="k">Run report source</span><b className="v" data-testid="bar-source-run">{evidence.sources.run_report.basename} · {shortHash(evidence.sources.run_report.sha256)}</b></div>
          <div className="proof-fact"><span className="k">Bar feed source</span><b className="v" data-testid="bar-source-bars">{evidence.sources.bars.basename} · {shortHash(evidence.sources.bars.sha256)}</b></div>
        </div>

        <div className="proof-holdout" data-testid="bar-costs">
          <b>Cost assumptions.</b> Actual return and net profit already embed the report broker’s spread, commission and swap. Each random path pays an assumed flat spread of ${fmt(view.spreadUsd, 2)}/oz round trip plus the mean actual commission/swap rate ({fmt(evidence.costs.commission_swap_rate_mean, 8)}); the spread is an assumption, not a measurement.
        </div>

        <div className="proof-proves mt-3" data-testid="bar-prose">
          <div>
            <h4>What this bar evidence is</h4>
            <p><b>Bar-level random-entry null — not an EA/tick replay.</b> For each of {fmt(view.pathsValid, 0)} seeded paths the benchmark draws the same number of M1 entry bars as the {fmt(view.tradesUsed, 0)} used actual trades (uniformly, with replacement), independently permutes the actual long/short multiset and the holding-time multiset, enters at each sampled bar’s open and exits at the close of the first M1 bar opening at/after entry + holding time. Path totals are equal-weighted sums of per-trade simple returns; the actual total is the sum of net_profit / (volume × contract size × open price). Pass requires the actual total to be strictly greater than p95. Bar-based random entries with the same trade count, long/short mix and holding-time multiset — not an EA/tick replay.</p>
          </div>
          <div>
            <h4>What this bar evidence does not prove</h4>
            <ul data-testid="bar-limitations">
              {evidence.limitations.map((limitation, index) => <li key={index}>{limitation}</li>)}
            </ul>
          </div>
        </div>
      </div>
    </>}
  </section>
}
