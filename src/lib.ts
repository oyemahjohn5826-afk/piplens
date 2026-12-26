export type TabKey = 'overview' | 'analysis' | 'stats' | 'risk' | 'vetting' | 'widgets' | 'excel'
export type RunSummary = {
  id: string; name: string; strategy: string; symbol: string; timeframe: string; from_date: string; to_date: string;
  net_profit: number; total_return_pct: number; profit_factor: number; trades: number; win_rate: number; max_dd_pct: number;
  source?: 'snapshot' | 'uploaded'
}
export type RunPayload = {
  id: string; name: string; source_name: string; source_format: string; sha256: string; ingested_at: string;
  metadata: Record<string, any>; analytics: Record<string, any>; trades: any[]; orders: any[]; deals: any[]
}

export const fmt = (v: number | null | undefined, d = 2, sign = false): string => {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—'
  const n=Number(v)
  return `${sign&&n>0?'+':''}${n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })}`
}
export const money = (v: number | null | undefined, d = 2, sign = false): string => {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—'
  const n = Number(v); const body = `$${Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })}`
  if (n < 0) return `−${body}`
  return (sign && n > 0 ? '+' : '') + body
}
export const compactMoney = (v: number | null | undefined): string => {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—'
  const n = Number(v), a = Math.abs(n)
  const s = a >= 1e9 ? `$${(a / 1e9).toFixed(2)}B` : a >= 1e6 ? `$${(a / 1e6).toFixed(2)}M` : a >= 1000 ? `$${(a / 1000).toFixed(1)}k` : `$${a.toFixed(0)}`
  return n < 0 ? `−${s}` : s
}
export const pct = (v: number | null | undefined, d = 2, sign = false): string => {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—'
  const n = Number(v)
  return `${sign && n > 0 ? '+' : ''}${n.toFixed(d)}%`
}
export const tone = (v: number | null | undefined): string => (Number(v) < 0 ? 'negative' : Number(v) > 0 ? 'positive' : '')
export const shortDate = (s: string | null | undefined) => s ? s.slice(0, 10) : '—'
export const dateTime = (s: string | null | undefined) => s ? s.replace('T', ' ').slice(0, 19) : '—'
export const duration = (mins: number | null | undefined): string => {
  const m = Number(mins || 0)
  if (m < 1) return `${Math.round(m * 60)}s`
  if (m < 60) return `${m.toFixed(m < 10 ? 1 : 0)}m`
  const h = m / 60
  if (h < 24) return `${h.toFixed(h < 10 ? 1 : 0)}h`
  return `${(h / 24).toFixed(1)}d`
}
export const heatBg = (value: number, maxAbs = 1, alpha = 0.9): string => {
  const t = maxAbs ? Math.min(1, Math.abs(value) / maxAbs) : 0
  const a = (0.12 + t * 0.7) * alpha
  return value >= 0 ? `rgba(22,147,112,${a})` : `rgba(207,75,65,${a})`
}
export const dateLabel = (ts: number): string => new Date(ts).toLocaleDateString('en-US', { month: 'short', year: 'numeric' })
export const fullDateLabel = (ts: number): string => new Date(ts).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
export const STATIC_MODE = import.meta.env.VITE_STATIC === '1'

export const staticAsset = (path: string): string => {
  const base = new URL(import.meta.env.BASE_URL, document.baseURI)
  return new URL(`static/${path.replace(/^\/+/, '')}`, base).toString()
}

export const apiGet = async <T,>(url: string): Promise<T> => {
  if (!STATIC_MODE) {
    const r = await fetch(url)
    if (!r.ok) throw new Error(`${r.status} ${r.statusText} — ${await r.text()}`)
    return r.json()
  }
  const path = url.split(/[?#]/)[0]
  if (path === '/api/runs') {
    const r = await fetch(staticAsset('runs.json'))
    if (!r.ok) throw new Error(`Could not load the built-in snapshot run list (${r.status} ${r.statusText})`)
    const data = await r.json() as { runs?: RunSummary[] }
    const snapshot: RunSummary[] = (data.runs || []).map(run => ({ ...run, source: 'snapshot' as const }))
    let uploads: RunSummary[] = []
    try {
      const { listUploadedRunSummaries } = await import('./engine/uploadStore')
      uploads = await listUploadedRunSummaries()
    } catch {
      uploads = [] // no usable IndexedDB: the snapshot still works; importing shows the storage error
    }
    const uploadedIds = new Set(uploads.map(run => run.id))
    return { runs: [...uploads, ...snapshot.filter(run => !uploadedIds.has(run.id))] } as T
  }
  const vet = /^\/api\/runs\/([^/]+)\/vet$/.exec(path)
  if (vet) {
    const id = decodeURIComponent(vet[1])
    if (!id.startsWith('web-')) {
      const r = await fetch(staticAsset(`vet/${id}.json`))
      if (r.ok) return r.json()
    }
    // Uploaded runs (and any snapshot run without a precomputed report) are evaluated in the page.
    const { evaluateInBrowser } = await import('./engine/browserVetting')
    return (await evaluateInBrowser(id)) as T
  }
  const run = /^\/api\/runs\/([^/]+)$/.exec(path)
  if (run) {
    const id = decodeURIComponent(run[1])
    const uploadedId = id.startsWith('web-')
    if (!uploadedId) {
      const r = await fetch(staticAsset(`runs/${id}.json`))
      if (r.ok) return r.json()
    }
    try {
      const { getUploadedRun } = await import('./engine/uploadStore')
      const stored = await getUploadedRun(id)
      if (stored) return stored as T
    } catch (error) {
      if (uploadedId) throw error
    }
    throw new Error(`Run "${id}" was not found in the built-in snapshot or in this browser's saved uploads.`)
  }
  throw new Error(`${url} is not available in the browser edition`)
}
