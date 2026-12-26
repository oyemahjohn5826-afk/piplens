// Static-mode vetting: load the run and only its matching peer payloads, then evaluate in the page.
import { apiGet, type RunPayload, type RunSummary } from '../lib'
import { evaluateVetting, type VettingConfig, type VettingReport } from './vetting'

// Same match keys the engine's parameter_grid gate uses (engine/vetting.ts MATCH_KEYS).
const MATCH_KEYS = ['strategy', 'symbol', 'timeframe', 'from_date', 'to_date'] as const

/**
 * Evaluate all seven gates for any run available to the static app (snapshot or uploaded).
 * The manifest is filtered first so only same-strategy/symbol/timeframe/period peers are fetched.
 */
export async function evaluateInBrowser(runId: string, overrides?: Partial<VettingConfig> | null): Promise<VettingReport> {
  const run = await apiGet<RunPayload>(`/api/runs/${encodeURIComponent(runId)}`)
  const index = await apiGet<{ runs: RunSummary[] }>('/api/runs')
  const meta: Record<string, any> = run.metadata ?? {}
  const peers = (index.runs || []).filter(summary =>
    summary.id !== run.id && MATCH_KEYS.every(key => (summary[key] ?? null) === (meta[key] ?? null)))
  const peerRuns = await Promise.all(peers.map(summary => apiGet<RunPayload>(`/api/runs/${encodeURIComponent(summary.id)}`)))
  return evaluateVetting(run, peerRuns, overrides ?? {})
}
