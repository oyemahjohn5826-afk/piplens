// Pure client-side analytics over the normalized PipLens trade list. No network or state.
export type Period = 'day' | 'week' | 'month'
export type Trade = any
export type StatsFilter = {
  startDate?: string; endDate?: string; minLots?: string; maxLots?: string; symbols?: string; side?: 'all' | 'buy' | 'sell';
  dow?: string; magic?: string; hour?: string; comment?: string
}
export const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
export const closeTime = (t: Trade) => String(t.close_time || t.open_time || '')
export const openTime = (t: Trade) => String(t.open_time || closeTime(t))
export const dayKey = (s: string) => s.slice(0, 10)
export const monthKey = (s: string) => s.slice(0, 7)
export const hourKey = (s: string) => `${s.slice(11, 13)}:00`
export const dateObj = (s: string) => new Date(dayKey(s) + 'T00:00:00Z')
export const iso = (d: Date) => d.toISOString().slice(0, 10)
export const addDays = (d: Date, n: number) => { const x = new Date(d); x.setUTCDate(x.getUTCDate() + n); return x }
export function weekEndKey(s: string) { const d = dateObj(s); d.setUTCDate(d.getUTCDate() + ((7 - d.getUTCDay()) % 7)); return iso(d) }
export function weekMondayKey(s: string) { const d = dateObj(s); d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7)); return iso(d) }
export function dowNumber(s: string) { const n = dateObj(s).getUTCDay(); return n === 0 ? 7 : n } // 1 Mon … 7 Sun
export function dowName(n: number) { return WEEKDAYS[n % 7] }
export const monthLabel = (key: string) => new Date(key + '-01T00:00:00Z').toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' })
export const prettyDay = (key: string) => new Date(key + 'T00:00:00Z').toLocaleDateString('en-US', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' })
export function periodKey(t: Trade, period: Period, basis: 'close' | 'open' = 'close') {
  const s = basis === 'close' ? closeTime(t) : openTime(t)
  return period === 'day' ? dayKey(s) : period === 'week' ? weekEndKey(s) : monthKey(s)
}
export function analysisScope(trades: Trade[], from: string, to: string, basis: 'close' | 'open') {
  return trades.filter(t => { const d = dayKey(basis === 'close' ? closeTime(t) : openTime(t)); return (!from || d >= from) && (!to || d <= to) })
}
export function statsFilter(trades: Trade[], f: StatsFilter) {
  const wanted = (f.symbols || '').split(',').map(x => x.trim().toUpperCase()).filter(Boolean)
  return trades.filter(t => {
    const s = closeTime(t), d = dayKey(s)
    if (f.startDate && d < f.startDate) return false
    if (f.endDate && d > f.endDate) return false
    const lots = Number(t.volume || 0)
    if (f.minLots !== '' && f.minLots !== undefined && Number.isFinite(Number(f.minLots)) && lots < Number(f.minLots)) return false
    if (f.maxLots !== '' && f.maxLots !== undefined && Number.isFinite(Number(f.maxLots)) && lots > Number(f.maxLots)) return false
    if (wanted.length && !wanted.includes(String(t.symbol || '').toUpperCase())) return false
    if (f.side && f.side !== 'all' && String(t.side).toLowerCase() !== f.side) return false
    if (f.dow && String(dowNumber(s)) !== String(f.dow)) return false
    if (f.hour !== undefined && f.hour !== '' && String(Number(s.slice(11, 13))) !== String(Number(f.hour))) return false
    if (f.magic && !`${t.model || ''} ${t.ticket || ''}`.toLowerCase().includes(f.magic.toLowerCase())) return false
    if (f.comment && !`${t.comment || ''} ${t.exit_reason || ''} ${t.model || ''}`.toLowerCase().includes(f.comment.toLowerCase())) return false
    return true
  })
}
export function openingBalance(all: Trade[], selected: Trade[], initial: number) {
  if (!selected.length) return initial
  const ids = new Set(selected.map(t => t.seq ?? t.ticket)); let bal = initial
  for (const t of [...all].sort((a, b) => closeTime(a).localeCompare(closeTime(b)))) {
    if (ids.has(t.seq ?? t.ticket)) return bal
    bal += Number(t.net_profit || 0)
  }
  return initial
}
export type Summary = ReturnType<typeof summarize>
export function summarize(ts: Trade[], opening = 0) {
  const sorted = [...ts].sort((a, b) => closeTime(a).localeCompare(closeTime(b)))
  const n = sorted.length, wins = sorted.filter(t => Number(t.net_profit) > 0), losses = sorted.filter(t => Number(t.net_profit) < 0)
  const gp = wins.reduce((s, t) => s + Number(t.net_profit), 0), gl = losses.reduce((s, t) => s + Number(t.net_profit), 0), net = gp + gl
  const posP = sorted.filter(t => Number(t.pips) > 0), negP = sorted.filter(t => Number(t.pips) < 0)
  const winPips = posP.reduce((s, t) => s + Number(t.pips || 0), 0), lossPips = negP.reduce((s, t) => s + Number(t.pips || 0), 0), pips = winPips + lossPips
  const lots = sorted.reduce((s, t) => s + Number(t.volume || 0), 0), dur = sorted.reduce((s, t) => s + Number(t.duration_minutes || 0), 0)
  let cw = 0, cl = 0, mcw = 0, mcl = 0, cs = 0, cps = 0, bestSeq = 0, worstSeq = 0, bestPipSeq = 0, worstPipSeq = 0
  for (const t of sorted) {
    const p = Number(t.net_profit || 0), pp = Number(t.pips || 0)
    if (p > 0) { cw++; cl = 0; cs += p; cps += pp; bestSeq = Math.max(bestSeq, cs); bestPipSeq = Math.max(bestPipSeq, cps) } else if (p < 0) { cl++; cw = 0; cs = p; cps = pp; worstSeq = Math.min(worstSeq, cs); worstPipSeq = Math.min(worstPipSeq, cps) } else { cw = 0; cl = 0; cs = 0; cps = 0 }
    mcw = Math.max(mcw, cw); mcl = Math.max(mcl, cl)
  }
  let cum = 0, peak = 0, valley = 0, cumP = 0, peakP = 0, valleyP = 0
  for (const t of sorted) { cum += Number(t.net_profit || 0); peak = Math.max(peak, cum); valley = Math.min(valley, cum - peak); cumP += Number(t.pips || 0); peakP = Math.max(peakP, cumP); valleyP = Math.min(valleyP, cumP - peakP) }
  const avgDur = n ? dur / n : null, wDur = wins.length ? wins.reduce((s, t) => s + Number(t.duration_minutes || 0), 0) / wins.length : null, lDur = losses.length ? losses.reduce((s, t) => s + Number(t.duration_minutes || 0), 0) / losses.length : null
  const best = sorted.reduce((a, b) => Number(a?.net_profit ?? -Infinity) >= Number(b.net_profit) ? a : b, sorted[0] as any), worst = sorted.reduce((a, b) => Number(a?.net_profit ?? Infinity) <= Number(b.net_profit) ? a : b, sorted[0] as any)
  return {
    trades: n, wins: wins.length, losses: losses.length, grossProfit: gp, grossLoss: gl, net, final: opening + net, opening,
    returnPct: opening ? net / opening * 100 : 0, profitFactor: gl < 0 ? gp / Math.abs(gl) : null,
    winRate: n ? wins.length / n * 100 : 0, lossRate: n ? losses.length / n * 100 : 0, avgWin: wins.length ? gp / wins.length : null, avgLoss: losses.length ? gl / losses.length : null,
    avgTrade: n ? net / n : null, bestTrade: best ? Number(best.net_profit) : null, worstTrade: worst ? Number(worst.net_profit) : null,
    buy: sorted.filter(t => String(t.side).toLowerCase() === 'buy').length, sell: sorted.filter(t => String(t.side).toLowerCase() === 'sell').length,
    lots, avgLots: n ? lots / n : null, maxLots: n ? Math.max(...sorted.map(t => Number(t.volume || 0))) : null, minLots: n ? Math.min(...sorted.map(t => Number(t.volume || 0))) : null,
    durationAvg: avgDur, durationMax: n ? Math.max(...sorted.map(t => Number(t.duration_minutes || 0))) : null, durationMin: n ? Math.min(...sorted.map(t => Number(t.duration_minutes || 0))) : null,
    avgWinDuration: wDur, avgLossDuration: lDur, avgWinHours: wDur === null ? null : wDur / 60, avgLossHours: lDur === null ? null : lDur / 60,
    pips, winPips, lossPips, pipProfitFactor: lossPips < 0 ? winPips / Math.abs(lossPips) : null, avgPips: n ? pips / n : null,
    avgWinPips: posP.length ? winPips / posP.length : null, avgLossPips: negP.length ? lossPips / negP.length : null,
    consecWins: mcw, consecLosses: mcl, consecProfit: bestSeq, consecLoss: worstSeq, consecWinPips: bestPipSeq, consecLossPips: worstPipSeq,
    valleyCash: valley, valleyPips: valleyP, commission: sorted.reduce((s, t) => s + Number(t.commission || 0), 0), swap: sorted.reduce((s, t) => s + Number(t.swap || 0), 0),
  }
}
const keyMaps: Record<string, (t: Trade) => string> = {
  symbol: t => String(t.symbol || '—'), direction: t => String(t.side).toLowerCase() === 'buy' ? 'Buy' : 'Sell', symdir: t => `${t.symbol || '—'} / ${String(t.side).toLowerCase() === 'buy' ? 'Buy' : 'Sell'}`,
  month: t => monthKey(closeTime(t)), week: t => weekEndKey(closeTime(t)), day: t => dayKey(closeTime(t)), hour: t => hourKey(closeTime(t)), dow: t => dowName(dowNumber(closeTime(t))), strategy: t => String(t.model || t.comment || 'Unassigned'),
}
export type BreakdownRow = Summary & { key: string; label: string }
export function breakdown(ts: Trade[], kind: string, opening = 10000, withBalance = false): BreakdownRow[] {
  const fn = keyMaps[kind] || ((t: Trade) => String(t.model || 'Unassigned'))
  const sorted = [...ts].sort((a, b) => closeTime(a).localeCompare(closeTime(b))), groups = new Map<string, Trade[]>()
  for (const t of sorted) { const k = fn(t); if (!groups.has(k)) groups.set(k, []); groups.get(k)!.push(t) }
  const rows: BreakdownRow[] = []
  for (const [key, arr] of groups) {
    const opens = arr[0]?.balance_after !== undefined ? Number(arr[0].balance_after) - Number(arr[0].net_profit || 0) : opening
    const s = summarize(arr, opens)
    const label = kind === 'month' ? monthLabel(key) : kind === 'week' ? `Week ending ${prettyDay(key)}` : kind === 'day' ? prettyDay(key) : kind === 'dow' ? key : key
    rows.push({ ...s, key, label, ...(withBalance ? { openingBalance: opens, closingBalance: s.final, pctChange: opens ? s.net / opens * 100 : 0 } : {}) } as BreakdownRow)
  }
  return rows
}
export function periodRows(ts: Trade[], period: Period) { return breakdown(ts, period, 10000, true) }
export function csvDownload(filename: string, cols: { key: string; label: string }[], rows: any[]) {
  const esc = (v: any) => { if (v === null || v === undefined || Number.isNaN(v)) return ''; const s = String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s }
  const text = '\uFEFF' + [cols.map(c => esc(c.label)).join(','), ...rows.map(r => cols.map(c => esc(typeof c.key === 'string' && c.key.startsWith('=') ? '' : r[c.key])).join(','))].join('\r\n')
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' })); const a = document.createElement('a'); a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1500)
}
export function percentChange(a: number, b: number) { return a ? b / a * 100 : 0 }
export function balanceCurve(trades: Trade[], initial: number) {
  let bal = initial; return [...trades].sort((a, b) => closeTime(a).localeCompare(closeTime(b))).map((t, i) => { bal += Number(t.net_profit || 0); return { idx: i + 1, time: closeTime(t), balance: bal, net: Number(t.net_profit || 0), pips: Number(t.pips || 0) } })
}
// Deterministic local projection from historical closed-trade daily returns. This is our transparent estimate, not FX Blue's proprietary formula.
export function ruinProjection(trades: Trade[], paths = 3000, horizon = 252) {
  const rows = breakdown(trades, 'day').filter(r => r.opening > 0); const r = rows.map(x => x.net / x.opening).filter(Number.isFinite); if (!r.length) return []
  let seed = 3306817; const rnd = () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296 }
  return Array.from({ length: 10 }, (_, i) => { const loss = (i + 1) * 10, bar = 1 - loss / 100; let hit = 0; for (let p = 0; p < paths; p++) { let eq = 1; for (let d = 0; d < horizon; d++) { eq *= 1 + r[Math.floor(rnd() * r.length)]; if (eq <= bar) { hit++; break } } } return { loss: `${loss}%`, threshold: loss, probability: hit / paths * 100 } })
}
export const RETURN_BINS = ['<-10%', '-10%', '-9%', '-8%', '-7%', '-6%', '-5%', '-4%', '-3%', '-2%', '-1%', 'Flat', '+1%', '+2%', '+3%', '+4%', '+5%', '+6%', '+7%', '+8%', '+9%', '+10%', '>+10%']
export function returnBin(v: number) { if (v < -10) return '<-10%'; if (v > 10) return '>+10%'; if (v > -1 && v < 1) return 'Flat'; const n = Math.round(Math.abs(v)); return v < 0 ? `-${n}%` : `+${n}%` }
export function returnSpread(trades: Trade[], period: 'day' | 'week') {
  const rows = breakdown(trades, period).filter(r => r.opening > 0).map(r => ({ ...r, returnPct: r.net / r.opening * 100 })); const counts = Object.fromEntries(RETURN_BINS.map(b => [b, 0])); const weighted = Object.fromEntries(RETURN_BINS.map(b => [b, 0])); for (const r of rows) { const b = returnBin(r.returnPct); counts[b]++; weighted[b] += r.trades } return { rows, histogram: RETURN_BINS.map(label => ({ label, count: counts[label], weighted: weighted[label] })) }
}
