// Browser-native port of ingest_mt5.py (the source of truth for parsing rules and payload shape).
// Pure ES module: DOMParser/TextDecoder/Web Crypto only. No Node built-ins, no filesystem.
import type { RunPayload } from '../lib'

export type SourceFormat = 'mt5_html_report' | 'csv' | 'xml'
export const SUPPORTED_EXTENSIONS = ['.html', '.htm', '.xml', '.csv'] as const

export type RawRecord = Record<string, unknown>
export interface NormalizedDeal {
  time: number | null; deal: number | null; symbol: string; type: string; direction: string
  volume: number | null; price: number | null; order: number | null; commission: number | null
  swap: number | null; profit: number | null; balance: number | null; comment: string; model: string | null
  position_id?: string
}
export interface NormalizedOrder {
  ticket: number | null; open_time: number | null; close_time: number | null; symbol: string; type: string
  volume: number | null; price: number | null; sl: number | null; tp: number | null; state: string; comment: string
}
export type Trade = Record<string, any>
export interface ParsedReport { meta: Record<string, any>; orders: NormalizedOrder[]; deals: NormalizedDeal[]; format: SourceFormat }
export interface ReconstructDiag { method: string; input_deals: number; closed_trades: number; pip_size: number; point: number }

// ---------------------------------------------------------------------------
// Primitive readers (faithful to clean/num/round/iso in ingest_mt5.py)
// ---------------------------------------------------------------------------
export function clean(v: unknown): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'number') return Number.isNaN(v) ? '' : String(v)
  return String(v).replace(/\s+/g, ' ').trim()
}

export function num(v: unknown): number | null {
  if (v === null || v === undefined) return null
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  let s = clean(v).replace(/\u00a0/g, ' ').replace(/\u2212/g, '-').replace(/\u2013/g, '-')
  s = s.replace(/ /g, '').replace(/,/g, '')
  if (s === '' || s === '-' || s === 'n/a' || s === 'N/A') return null
  const f = Number(s)
  return Number.isFinite(f) ? f : null
}

const POW10 = [1n, 10n, 100n, 1000n, 10000n, 100000n, 1000000n, 10000000n]

/** Python round(x, nd): round-half-even on the exact binary double, not Math.round(x*100)/100. */
export function pyRound(x: number, nd = 0): number {
  if (!Number.isFinite(x) || x === 0) return x
  const neg = x < 0
  const ax = Math.abs(x)
  const view = new DataView(new ArrayBuffer(8))
  view.setFloat64(0, ax)
  const hi = view.getUint32(0), lo = view.getUint32(4)
  const expBits = (hi >>> 20) & 0x7ff
  let mant = (BigInt(hi & 0xfffff) << 32n) | BigInt(lo)
  let exp: number
  if (expBits === 0) { exp = -1074 } else { mant |= 1n << 52n; exp = expBits - 1075 }
  let pow5 = 1n
  for (let i = 0; i < nd; i++) pow5 *= 5n
  let numr = mant * pow5
  let den = 1n
  const e2 = exp + nd
  if (e2 >= 0) numr <<= BigInt(e2); else den = 1n << BigInt(-e2)
  let q = numr / den
  const r = numr % den
  const twice = r * 2n
  if (twice > den || (twice === den && (q & 1n) === 1n)) q += 1n
  const scale = nd < POW10.length ? POW10[nd] : 10n ** BigInt(nd)
  const val = Number(q) / Number(scale)
  return neg ? -val : val
}

const pad2 = (n: number): string => String(n).padStart(2, '0')

/** Parse MT5-style wall-clock timestamps as epoch ms in UTC (the store was built on a UTC host). */
export function parseTimestamp(v: unknown): number | null {
  if (v === null || v === undefined) return null
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  const s = clean(v).replace(/\./g, '-')
  if (!s) return null
  const m = /^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$/.exec(s)
  if (!m) return null
  const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3])
  const hh = Number(m[4] ?? 0), mi = Number(m[5] ?? 0), ss = Number(m[6] ?? 0)
  if (mo < 1 || mo > 12 || d < 1 || d > 31 || hh > 23 || mi > 59 || ss > 59) return null
  const ms = Date.UTC(y, mo - 1, d, hh, mi, ss)
  const dt = new Date(ms)
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d || dt.getUTCHours() !== hh) return null
  return ms
}

export function isoFromMs(ms: number | null): string | null {
  if (ms === null || !Number.isFinite(ms)) return null
  const d = new Date(ms)
  const base = `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())} ${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}:${pad2(d.getUTCSeconds())}`
  const frac = d.getUTCMilliseconds()
  return frac ? `${base}.${String(frac).padStart(3, '0')}` : base
}

export function slugify(s: string): string {
  const out = s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  return out.slice(0, 64) || 'backtest'
}

function fileStem(fileName: string): string {
  const base = (fileName.split(/[\\/]/).pop() || fileName).trim()
  const i = base.lastIndexOf('.')
  return i > 0 ? base.slice(0, i) : base
}

export function decodeReportBytes(input: ArrayBuffer | Uint8Array): string {
  const b = input instanceof Uint8Array ? input : new Uint8Array(input)
  if (!b.length) return ''
  let zeros = 0
  for (let i = 0; i < b.length; i++) if (b[i] === 0) zeros++
  const leBom = b[0] === 0xff && b[1] === 0xfe, beBom = b[0] === 0xfe && b[1] === 0xff
  if (leBom || beBom || zeros > Math.max(20, Math.floor(b.length / 10))) {
    const encs = leBom ? ['utf-16le'] : beBom ? ['utf-16be'] : ['utf-16le', 'utf-16be']
    for (const enc of encs) {
      try { return new TextDecoder(enc, { fatal: true }).decode(b).replace(/\0/g, '') } catch { /* next */ }
    }
  }
  try { return new TextDecoder('utf-8', { fatal: true }).decode(b) } catch { /* next */ }
  try { return new TextDecoder('windows-1252', { fatal: true }).decode(b) } catch { /* next */ }
  let s = ''
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000))
  return s
}

// ---------------------------------------------------------------------------
// CSV / XML adaptive parsers
// ---------------------------------------------------------------------------
export function guessDelimiter(text: string): string {
  const sample = text.split(/\r\n|\r|\n/).slice(0, 8).join('\n')
  let best = ',', bestCount = 0
  for (const d of [',', ';', '\t', '|']) {
    const c = sample.split(d).length - 1
    if (c > bestCount) { bestCount = c; best = d }
  }
  return best
}

export function parseDelimited(text: string, delimiter: string): string[][] {
  const rows: string[][] = []
  let row: string[] = [], field = '', inQuotes = false, i = 0
  const n = text.length
  let started = false
  const endField = () => { row.push(field); field = '' }
  const endRow = () => { endField(); rows.push(row); row = []; started = false }
  while (i < n) {
    const ch = text[i]
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') { field += '"'; i += 2; continue }
        inQuotes = false; i++; continue
      }
      field += ch; i++; continue
    }
    if (ch === '"' && field === '') { inQuotes = true; started = true; i++; continue }
    if (ch === delimiter) { endField(); started = true; i++; continue }
    if (ch === '\r' || ch === '\n') {
      if (ch === '\r' && text[i + 1] === '\n') i++
      i++
      if (started || field !== '' || row.length) endRow()
      continue
    }
    field += ch; started = true; i++
  }
  if (started || field !== '' || row.length) endRow()
  return rows
}

const DEAL_ALIASES: Record<string, string> = {
  time: 'time', date: 'time', closed: 'time',
  deal: 'deal', deal_id: 'deal', dealid: 'deal', id: 'deal',
  symbol: 'symbol', pair: 'symbol', instrument: 'symbol',
  type: 'type', side: 'type',
  direction: 'direction', entry: 'direction', inout: 'direction',
  volume: 'volume', lots: 'volume', size: 'volume',
  price: 'price', fill_price: 'price',
  order: 'order', order_id: 'order', orderid: 'order', ticket: 'order',
  commission: 'commission', comm: 'commission',
  swap: 'swap', rollover: 'swap',
  profit: 'profit', pnl: 'profit', 'p/l': 'profit',
  balance: 'balance',
  comment: 'comment', remarks: 'comment', reason: 'comment',
  position: 'position_id', position_id: 'position_id', positionid: 'position_id',
  magic: 'magic', symbol_digits: 'digits',
}

const ORDER_ALIASES: Record<string, string> = {
  open_time: 'open_time', opentime: 'open_time', open: 'open_time', time_setup: 'open_time', time: 'open_time', date: 'open_time',
  ticket: 'ticket', order: 'ticket', order_id: 'ticket',
  symbol: 'symbol', pair: 'symbol',
  type: 'type', ordertype: 'type',
  volume: 'volume', lots: 'volume', volume_current: 'volume',
  price: 'price', open_price: 'price', price_open: 'price',
  sl: 'sl', stop_loss: 'sl', stoploss: 'sl',
  tp: 'tp', take_profit: 'tp', takeprofit: 'tp',
  close_time: 'close_time', closetime: 'close_time',
  state: 'state', status: 'state', comment: 'comment',
}

function canonicalRecords(records: RawRecord[], aliases: Record<string, string>): { keys: Set<string>; rows: Record<string, unknown>[] } {
  const keys = new Set<string>()
  const rows = records.map(rec => {
    const out: Record<string, unknown> = {}
    for (const [rawKey, v] of Object.entries(rec)) {
      let key = clean(rawKey).toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^_+|_+$/g, '')
      key = aliases[key] ?? key
      if (key in out) continue
      out[key] = v
      keys.add(key)
    }
    return out
  })
  return { keys, rows }
}

const isBlank = (v: unknown): boolean => v === null || v === undefined || (typeof v === 'number' && Number.isNaN(v))

export function normalizeDeals(records: RawRecord[]): NormalizedDeal[] {
  const { keys, rows } = canonicalRecords(records, DEAL_ALIASES)
  const hasPositionId = keys.has('position_id')
  const out: NormalizedDeal[] = []
  for (const r of rows) {
    const comment = isBlank(r.comment) ? '' : String(r.comment)
    const d: NormalizedDeal = {
      time: parseTimestamp(r.time), deal: num(r.deal), symbol: clean(r.symbol).toUpperCase(), type: clean(r.type).toLowerCase(),
      direction: clean(r.direction).toLowerCase(), volume: num(r.volume), price: num(r.price), order: num(r.order),
      commission: num(r.commission), swap: num(r.swap), profit: num(r.profit), balance: num(r.balance), comment,
      model: /^TN\s+([A-Za-z0-9_]+)/.exec(comment)?.[1] ?? null,
    }
    if (hasPositionId) {
      let pid: unknown = r.position_id
      if (!isBlank(pid)) { pid = String(pid).replace(/\.0$/, '') }
      if (!isBlank(pid) && pid !== 'nan' && pid !== 'None' && pid !== '') d.position_id = String(pid)
    }
    out.push(d)
  }
  const kept = out.filter(d => d.time !== null || d.direction === 'in' || d.direction === 'out')
  kept.sort((a, b) => cmpNullableNum(a.time, b.time) || cmpNullableNum(a.deal, b.deal))
  return kept
}

export function normalizeOrders(records: RawRecord[]): NormalizedOrder[] {
  const { rows } = canonicalRecords(records, ORDER_ALIASES)
  return rows.map(r => ({
    ticket: num(r.ticket), open_time: parseTimestamp(r.open_time), close_time: parseTimestamp(r.close_time),
    symbol: clean(r.symbol).toUpperCase(), type: clean(r.type).toLowerCase(),
    volume: num(r.volume), price: num(r.price), sl: num(r.sl), tp: num(r.tp),
    state: clean(r.state).toLowerCase(), comment: isBlank(r.comment) ? '' : String(r.comment),
  }))
}

function cmpNullableNum(a: number | null, b: number | null): number {
  if (a === null) return b === null ? 0 : 1
  if (b === null) return -1
  return a - b
}
function cmpStr(a: string, b: string): number { return a < b ? -1 : a > b ? 1 : 0 }

function rowRecords(header: string[], body: string[][]): RawRecord[] {
  const width = Math.max(1, Math.min(header.length, body[0]?.length ?? header.length))
  const cols = header.slice(0, width)
  return body.map(r => {
    const rec: RawRecord = {}
    for (let i = 0; i < cols.length; i++) {
      const k = cols[i]
      if (k in rec) continue
      rec[k] = r[i] ?? ''
    }
    return rec
  })
}

/** Recognise Orders/Deals sections or a lone deals export (same rules as _rows_to_deals_orders). */
export function rowsToDealsOrders(rows: string[][]): { orderRows: RawRecord[]; dealRows: RawRecord[] } {
  const cleaned = rows.map(r => r.map(x => clean(x))).filter(r => r.some(x => x !== ''))
  if (!cleaned.length) return { orderRows: [], dealRows: [] }
  const orders: RawRecord[] = []
  const deals: RawRecord[] = []
  let i = 0
  while (i < cleaned.length) {
    const title = (cleaned[i][0] ?? '').toLowerCase().trim()
    if (title === 'orders' || title === 'deals') {
      let j = i + 1
      while (j < cleaned.length && !cleaned[j].some(x => ['time', 'open_time', 'ticket', 'deal'].includes(x.toLowerCase()))) {
        if (cleaned[j].length && ['orders', 'deals'].includes((cleaned[j][0] ?? '').toLowerCase())) break
        j++
      }
      if (j >= cleaned.length) break
      const header = cleaned[j]
      const body: string[][] = []
      let k = j + 1
      while (k < cleaned.length) {
        const first = (cleaned[k][0] ?? '').toLowerCase()
        if (first === 'orders' || first === 'deals' || cleaned[k].length < Math.max(2, Math.floor(header.length / 2))) break
        body.push(cleaned[k]); k++
      }
      if (body.length) {
        const recs = rowRecords(header, body)
        if (title === 'orders') orders.push(...recs); else deals.push(...recs)
      }
      i = k; continue
    }
    i++
  }
  if (deals.length) return { orderRows: orders, dealRows: deals }
  // Header-sniffing path for a plain deal CSV.
  for (let r = 0; r < cleaned.length; r++) {
    const row = cleaned[r]
    const lowered = new Set(row.filter(x => x !== '').map(x => x.toLowerCase().replace(/[^a-z0-9_]/g, '')))
    if ((lowered.has('deal') || lowered.has('deal_id') || lowered.has('dealid')) && (lowered.has('time') || lowered.has('date'))) {
      const header = row
      const body = cleaned.slice(r + 1).filter(x => x.length >= header.length - 1 && x.some(y => /\d/.test(y)))
      if (body.length) return { orderRows: [], dealRows: rowRecords(header, body) }
    }
  }
  return { orderRows: [], dealRows: [] }
}

function modeString(values: string[]): string {
  const counts = new Map<string, number>()
  for (const v of values) counts.set(v, (counts.get(v) ?? 0) + 1)
  let best = '', bestCount = -1
  for (const k of [...counts.keys()].sort(cmpStr)) {
    const c = counts.get(k)!
    if (c > bestCount) { best = k; bestCount = c }
  }
  return best
}

function dateOnly(ms: number | null): string { return ms === null ? '' : (isoFromMs(ms) ?? '').slice(0, 10) }

export function parseCsvReport(text: string, stem: string): ParsedReport {
  const delimiter = guessDelimiter(text)
  const rows = parseDelimited(text, delimiter)
  const { orderRows, dealRows } = rowsToDealsOrders(rows)
  if (!dealRows.length) throw new Error('CSV did not contain a recognizable deals table')
  const deals = normalizeDeals(dealRows)
  const orders = orderRows.length ? normalizeOrders(orderRows) : []
  const meta: Record<string, any> = {
    strategy: stem, symbol: modeString(deals.map(d => d.symbol)), timeframe: 'M1', initial_deposit: 10000.0,
    currency: 'USD', leverage: '', modeling_quality: 'CSV deal import', history_quality: 'CSV deal import', inputs: {},
  }
  const times = deals.map(d => d.time).filter((t): t is number => t !== null)
  if (times.length) { meta.from_date = dateOnly(arrMin(times)); meta.to_date = dateOnly(arrMax(times)) }
  const keys = ['expert', 'strategy', 'symbol', 'timeframe', 'deposit', 'currency', 'leverage', 'broker']
  for (const r of rows.slice(0, 20)) {
    if (r.length < 2) continue
    const k = clean(r[0]).toLowerCase()
    if (!keys.includes(k)) continue
    const v = clean(r[1])
    if (k === 'deposit') meta.initial_deposit = num(v) || meta.initial_deposit
    else if (k === 'strategy') meta.strategy = v
    else meta[k] = v
  }
  return { meta, orders, deals, format: 'csv' }
}

function localName(el: Element): string {
  return (el.localName || el.tagName).split(':').pop()!.toLowerCase()
}

function xmlRecord(el: Element): RawRecord {
  const rec: RawRecord = {}
  for (const a of Array.from(el.attributes)) rec[a.name.toLowerCase()] = a.value
  for (const ch of Array.from(el.children)) rec[localName(ch)] = clean(ch.textContent || ch.getAttribute('value') || '')
  return rec
}

export function parseXmlReport(text: string, stem: string): ParsedReport {
  if (typeof DOMParser === 'undefined') throw new Error('DOMParser is not available in this environment')
  const doc = new DOMParser().parseFromString(text.replace(/^\uFEFF/, '').trim(), 'application/xml')
  const err = doc.getElementsByTagName('parsererror')
  if (!doc.documentElement || err.length || doc.documentElement.localName === 'parsererror') {
    const detail = err[0]?.textContent?.trim().split(/\r?\n/)[0] || 'XML could not be parsed'
    throw new Error(`Invalid XML report: ${detail}`)
  }
  const root = doc.documentElement
  const dealsRaw: RawRecord[] = [], ordersRaw: RawRecord[] = []
  for (const el of Array.from(doc.getElementsByTagName('*'))) {
    const tag = localName(el).replace(/[_-]/g, '')
    if (['deal', 'dealsdeal', 'historydeal', 'trade'].includes(tag)) {
      const rec = xmlRecord(el); if (Object.keys(rec).length) dealsRaw.push(rec)
    }
    if (['order', 'ordersorder', 'historyorder'].includes(tag)) {
      const rec = xmlRecord(el); if (Object.keys(rec).length) ordersRaw.push(rec)
    }
  }
  if (!dealsRaw.length) throw new Error('XML did not contain <deal> records')
  const deals = normalizeDeals(dealsRaw)
  const orders = ordersRaw.length ? normalizeOrders(ordersRaw) : []
  const meta: Record<string, any> = {
    strategy: stem, symbol: modeString(deals.map(d => d.symbol)), timeframe: 'M1', initial_deposit: 10000.0,
    currency: 'USD', leverage: '', modeling_quality: 'XML deal import', history_quality: 'XML deal import', inputs: {},
  }
  const props: Record<string, unknown> = {}
  for (const a of Array.from(root.attributes)) props[a.name.toLowerCase()] = a.value
  for (const ch of Array.from(root.children)) {
    if (!ch.children.length && ch.attributes.length === 0 && (ch.textContent || '').trim()) props[localName(ch)] = clean(ch.textContent)
  }
  const aliases: Record<string, string> = {
    expert: 'strategy', strategy: 'strategy', strategy_name: 'strategy', symbol: 'symbol', period: 'timeframe', timeframe: 'timeframe',
    deposit: 'initial_deposit', initialdeposit: 'initial_deposit', initial_deposit: 'initial_deposit', currency: 'currency',
    leverage: 'leverage', from: 'from_date', to: 'to_date', from_date: 'from_date', to_date: 'to_date', model: 'modeling_quality',
    history_quality: 'history_quality',
  }
  for (const [k, v] of Object.entries(props)) {
    const kk = k.replace(/ /g, '_').replace(/-/g, '_').toLowerCase()
    if (kk in aliases) meta[aliases[kk]] = v
  }
  if (typeof meta.initial_deposit === 'string') meta.initial_deposit = num(meta.initial_deposit) || 10000.0
  if (!meta.from_date) {
    const times = deals.map(d => d.time).filter((t): t is number => t !== null)
    if (times.length) { meta.from_date = dateOnly(arrMin(times)); meta.to_date = dateOnly(arrMax(times)) }
  }
  return { meta, orders, deals, format: 'xml' }
}

// ---------------------------------------------------------------------------
// HTML parser (native MT5 Strategy Tester report) — needs DOMParser
// ---------------------------------------------------------------------------
const HIDDEN_TEXT_PARENTS = new Set(['style', 'script', 'noscript'])

/** Collect trimmed non-empty text strings in document order (soup.stripped_strings). */
function textStrings(root: Node): string[] {
  const out: string[] = []
  const walk = (node: Node) => {
    if (node.nodeType === 3) { const s = (node.nodeValue || '').trim(); if (s) out.push(s); return }
    if (node.nodeType !== 1 && node.nodeType !== 9 && node.nodeType !== 11) return
    if (node.nodeType === 1 && HIDDEN_TEXT_PARENTS.has((node as Element).tagName.toLowerCase())) return
    for (let c = node.firstChild; c; c = c.nextSibling) walk(c)
  }
  walk(root)
  return out
}
const soupText = (el: Node): string => clean(textStrings(el).join(' '))

export function parseHtmlReport(text: string, stem: string): ParsedReport {
  if (typeof DOMParser === 'undefined') throw new Error('DOMParser is not available in this environment')
  const doc = new DOMParser().parseFromString(text, 'text/html')
  let chosen: string[][] | null = null
  for (const tb of Array.from(doc.getElementsByTagName('table'))) {
    const rows: string[][] = []
    for (const tr of Array.from(tb.getElementsByTagName('tr'))) {
      const cells = Array.from(tr.children).filter(el => el.tagName === 'TD' || el.tagName === 'TH')
      const row = cells.map(c => soupText(c))
      if (row.some(x => x !== '')) rows.push(row)
    }
    if (rows.some(r => r[0] === 'Orders') && rows.some(r => r[0] === 'Deals')) { chosen = rows; break }
  }
  if (!chosen) throw new Error('No MT5 Orders/Deals tables found in HTML report')
  const startOrders = chosen.findIndex(r => r[0] === 'Orders')
  const startDeals = chosen.findIndex(r => r[0] === 'Deals')
  const dateRow = (r: string[]) => /^\d{4}\./.test(r[0] || '')
  const orderRows = chosen.slice(startOrders + 2, startDeals).filter(dateRow)
  const dealRows = chosen.slice(startDeals + 2).filter(dateRow)
  const oc = ['open_time', 'ticket', 'symbol', 'type', 'volume', 'price', 'sl', 'tp', 'close_time', 'state', 'comment']
  const dc = ['time', 'deal', 'symbol', 'type', 'direction', 'volume', 'price', 'order', 'commission', 'swap', 'profit', 'balance', 'comment']
  const fix = (r: string[], width: number): string[] => { const out = r.slice(0, width); while (out.length < width) out.push(''); return out }
  const orderRecords: RawRecord[] = orderRows.map(r => {
    const f = fix(r, oc.length); const rec: RawRecord = {}
    oc.forEach((k, i) => { rec[k] = k === 'volume' ? (f[i].split('/')[0] ?? '').trim() : f[i] })
    return rec
  })
  const dealRecords: RawRecord[] = dealRows.map(r => { const f = fix(r, dc.length); const rec: RawRecord = {}; dc.forEach((k, i) => { rec[k] = f[i] }); return rec })
  const orders = normalizeOrders(orderRecords)
  const deals = normalizeDeals(dealRecords)

  const cells: string[] = []
  for (const c of Array.from(doc.querySelectorAll('td,th'))) cells.push(soupText(c))
  const cellAfter = (label: string): string => {
    for (let i = 0; i < cells.length; i++) {
      const c = cells[i]
      if (c === label || c.startsWith(label)) {
        const end = Math.min(i + 4, cells.length)
        for (let j = i + 1; j < end; j++) if (cells[j] && cells[j] !== label) return cells[j]
      }
    }
    return ''
  }
  const alltext = textStrings(doc).join(' ')
  const meta: Record<string, any> = {}
  const m = /Expert:\s*(.*?)\s+Symbol:\s*([^\s]+)\s+Period:\s*([^\s]+)\s*\(([^)]+)\)/.exec(alltext)
  let rng = ''
  if (m) {
    meta.strategy = clean(m[1]); meta.symbol = clean(m[2]).toUpperCase(); meta.timeframe = clean(m[3]); rng = m[4]
  } else {
    meta.strategy = cellAfter('Expert:') || stem
    meta.symbol = cellAfter('Symbol:') || modeString(deals.map(d => d.symbol))
    meta.timeframe = cellAfter('Period:') || 'M1'
  }
  const dates = rng.match(/\d{4}\.\d{2}\.\d{2}/g) || []
  if (dates[0] && dates[1]) { meta.from_date = dates[0].replace(/\./g, '-'); meta.to_date = dates[1].replace(/\./g, '-') }
  const server = /(.+?)\s*\(Build\s*(\d+)\)/.exec(alltext.slice(0, 600))
  if (server) { meta.broker_server = clean(server[1]).replace(/Strategy Tester Report/g, '').trim(); meta.build = Number(server[2]) }
  const dep = cellAfter('Initial Deposit:')
  meta.initial_deposit = num(dep) || 10000.0
  const cm = /\b([A-Z]{3})\b/.exec(dep)
  meta.currency = cm ? cm[1] : 'USD'
  meta.leverage = cellAfter('Leverage:') || '1:1000'
  meta.history_quality = cellAfter('History Quality:')
  meta.bars = num(cellAfter('Bars:'))
  for (const lab of ['Model:', 'Modelling Quality:', 'Modeling Quality:']) {
    const val = cellAfter(lab)
    if (val) { meta.modeling_quality = val; break }
  }
  if (!('modeling_quality' in meta)) {
    const mm = /(Every tick(?: based on real ticks)?|1 minute OHLC|Open prices only)/.exec(alltext)
    meta.modeling_quality = mm ? mm[1] : 'Not specified in HTML report'
  }
  const inputs: Record<string, string> = {}
  const ire = /(?:^|[^A-Za-z0-9_])(Inp[A-Za-z0-9_]+)=([^\s<]+)/g
  let im: RegExpExecArray | null
  while ((im = ire.exec(alltext))) inputs[im[1]] = im[2]
  meta.inputs = inputs
  const summaryLabels: Record<string, string> = {
    total_net_profit: 'Total Net Profit:', gross_profit: 'Gross Profit:', gross_loss: 'Gross Loss:',
    profit_factor: 'Profit Factor:', expected_payoff: 'Expected Payoff:', recovery_factor: 'Recovery Factor:',
    sharpe_ratio: 'Sharpe Ratio:', total_trades: 'Total Trades:', total_deals: 'Total Deals:',
    balance_dd_absolute: 'Balance Drawdown Absolute:', balance_dd_maximal: 'Balance Drawdown Maximal:',
    equity_dd_maximal: 'Equity Drawdown Maximal:', profit_trades: 'Profit Trades (% of total):',
    loss_trades: 'Loss Trades (% of total):', short_trades: 'Short Trades (won %):',
    long_trades: 'Long Trades (won %):', largest_profit_trade: 'Largest profit trade:',
    largest_loss_trade: 'Largest loss trade:', average_profit_trade: 'Average profit trade:',
    average_loss_trade: 'Average loss trade:', margin_level: 'Margin Level:', total_return: 'Total Return:',
  }
  const summary: Record<string, string> = {}
  for (const [key, lab] of Object.entries(summaryLabels)) { const val = cellAfter(lab); if (val) summary[key] = val }
  meta.report_summary = summary
  return { meta, orders, deals, format: 'mt5_html_report' }
}

// ---------------------------------------------------------------------------
// Round-trip reconstruction
// ---------------------------------------------------------------------------
function contractSize(symbol: string): number {
  const s = symbol.toUpperCase()
  if (s.startsWith('XAU')) return 100.0
  if (s.startsWith('XAG')) return 5000.0
  if (['US30', 'US100', 'US500', 'NAS100', 'SPX500'].includes(s)) return 1.0
  if (s.startsWith('BTC')) return 1.0
  return 100000.0
}

function npMedian(xs: number[]): number {
  if (!xs.length) return NaN
  const a = [...xs].sort((x, y) => x - y)
  const mid = Math.floor(a.length / 2)
  return a.length % 2 ? a[mid] : (a[mid - 1] + a[mid]) / 2
}

export function pipAndPoint(trades: Trade[]): { pipSize: number; point: number } {
  const decs: number[] = []
  for (const t of trades) {
    for (const k of ['open_price', 'close_price']) {
      const x = Number(t[k])
      if (!Number.isFinite(x)) continue
      const s = x.toFixed(10).replace(/0+$/, '')
      if (s.includes('.')) decs.push(s.split('.')[1].length)
    }
  }
  const digits = decs.length ? Math.max(1, Math.min(5, Math.trunc(npMedian(decs)))) : 2
  const point = 10 ** (-digits)
  return { pipSize: point * 10.0, point }
}

type TradeFields = {
  ticket: string; openDeal: string; closeDeal: string; openMs: number | null; closeMs: number | null; symbol: string; side: string
  volume: number; openPrice: number; closePrice: number; sl: number | string | null; tp: number | string | null
  commission: number; swap: number; profit: number; netProfit: number; balanceAfter: number | null; comment: string
}

function tradeDict(f: TradeFields): Trade {
  const comment = String(f.comment ?? '').trim()
  const ex = comment ? comment.split(/\s+/)[0] : ''
  const exitReason = ex === 'sl' ? 'Stop Loss' : ex === 'tp' ? 'Take Profit' : ex === 'TN' ? 'EA Exit' : (ex || 'Close')
  const model = /TN\s+([A-Za-z0-9_]+)/.exec(comment)?.[1] ?? null
  const r2 = (v: number) => pyRound(v || 0, 2)
  return {
    ticket: f.ticket, open_deal: f.openDeal, close_deal: f.closeDeal,
    open_time: isoFromMs(f.openMs), close_time: isoFromMs(f.closeMs), symbol: f.symbol,
    side: f.side, type: String(f.side).toUpperCase(), volume: pyRound(Number(f.volume), 4),
    open_price: pyRound(Number(f.openPrice), 6), close_price: pyRound(Number(f.closePrice), 6),
    stop_loss: f.sl, take_profit: f.tp,
    commission: r2(f.commission), swap: r2(f.swap), profit: r2(f.profit), net_profit: r2(f.netProfit),
    balance_after: f.balanceAfter === null || f.balanceAfter === undefined ? null : pyRound(Number(f.balanceAfter), 2),
    comment, exit_reason: exitReason, model,
  }
}

function entryStrategyTag(comment: unknown): string | null {
  const text = String(comment ?? '').trim()
  if (!text) return null
  const head = text.split('|', 1)[0].trim()
  if (/^SONIC [BS][1-5]$/.test(head) || /^GR-[A-Z0-9]+$/.test(head)) return head
  return null
}

function applyEntryStrategyTag(t: Trade, entryComment: unknown): void {
  const tag = entryStrategyTag(entryComment)
  if (!tag) return
  t.entry_comment = String(entryComment ?? '').trim()
  t.exit_comment = t.comment
  t.strategy = tag
  t.model = tag
  t.comment = tag
}

const orderStop = (orders: Map<string, NormalizedOrder>, ticket: string, k: 'sl' | 'tp'): number | null => {
  const o = orders.get(ticket)
  const v = o ? o[k] : null
  return v === null || v === undefined || Number.isNaN(v) ? null : v
}
const nonNull = (v: number | null): number => (v === null || Number.isNaN(v) ? 0 : v)
const dealId = (d: NormalizedDeal): string => (d.deal === null ? '' : String(Math.trunc(d.deal)))

function appendTradeSingle(trades: Trade[], inn: NormalizedDeal, out: NormalizedDeal, orders: Map<string, NormalizedOrder>): void {
  const ticket = inn.order === null || Number.isNaN(inn.order) ? '' : String(Math.trunc(inn.order))
  const comm = nonNull(inn.commission) + nonNull(out.commission)
  const swap = nonNull(out.swap)
  const profit = nonNull(out.profit)
  const t = tradeDict({
    ticket, openDeal: dealId(inn), closeDeal: dealId(out), openMs: inn.time, closeMs: out.time,
    symbol: inn.symbol, side: inn.type, volume: Number(out.volume), openPrice: Number(inn.price), closePrice: Number(out.price),
    sl: orderStop(orders, ticket, 'sl'), tp: orderStop(orders, ticket, 'tp'), commission: comm, swap, profit,
    netProfit: profit + comm + swap, balanceAfter: out.balance, comment: out.comment,
  })
  t.model = /TN\s+([A-Za-z0-9_]+)/.exec(String(inn.comment || ''))?.[1] ?? null
  applyEntryStrategyTag(t, inn.comment)
  trades.push(t)
}

function appendTradeFromGroups(trades: Trade[], insIn: NormalizedDeal[], outsIn: NormalizedDeal[], orders: Map<string, NormalizedOrder>, pid: string): void {
  const byTimeDeal = (a: NormalizedDeal, b: NormalizedDeal) => cmpNullableNum(a.time, b.time) || cmpNullableNum(a.deal, b.deal)
  const ins = [...insIn].sort(byTimeDeal), outs = [...outsIn].sort(byTimeDeal)
  const vol = ins.reduce((s, d) => s + Number(d.volume), 0)
  const op = vol ? ins.reduce((s, d) => s + Number(d.price) * Number(d.volume), 0) / vol : Number(ins[0].price)
  const clvol = outs.reduce((s, d) => s + Number(d.volume), 0)
  const cp = clvol ? outs.reduce((s, d) => s + Number(d.price) * Number(d.volume), 0) / clvol : Number(outs[outs.length - 1].price)
  const ticket = ins[0].order === null || Number.isNaN(ins[0].order) ? pid : String(Math.trunc(ins[0].order))
  const comm = ins.reduce((s, d) => s + nonNull(d.commission), 0) + outs.reduce((s, d) => s + nonNull(d.commission), 0)
  const swap = outs.reduce((s, d) => s + nonNull(d.swap), 0)
  const profit = outs.reduce((s, d) => s + nonNull(d.profit), 0)
  const opens = ins.map(d => d.time).filter((x): x is number => x !== null)
  const closes = outs.map(d => d.time).filter((x): x is number => x !== null)
  const last = outs[outs.length - 1]
  const t = tradeDict({
    ticket, openDeal: ins.map(dealId).join(','), closeDeal: dealId(last),
    openMs: opens.length ? arrMin(opens) : null, closeMs: closes.length ? arrMax(closes) : null,
    symbol: ins[0].symbol, side: ins[0].type, volume: vol, openPrice: op, closePrice: cp,
    sl: orderStop(orders, ticket, 'sl'), tp: orderStop(orders, ticket, 'tp'), commission: comm, swap, profit,
    netProfit: profit + comm + swap, balanceAfter: last.balance, comment: last.comment,
  })
  t.model = /TN\s+([A-Za-z0-9_]+)/.exec(String(ins[0].comment || ''))?.[1] ?? null
  applyEntryStrategyTag(t, ins[0].comment)
  trades.push(t)
}

export function reconstructTrades(dealsIn: NormalizedDeal[], ordersIn: NormalizedOrder[]): { trades: Trade[]; diag: ReconstructDiag } {
  const dd = dealsIn.filter(d => d.direction === 'in' || d.direction === 'out').slice()
    .sort((a, b) => cmpNullableNum(a.time, b.time) || cmpNullableNum(a.deal, b.deal))
  const ordersByTicket = new Map<string, NormalizedOrder>()
  for (const o of ordersIn) {
    if (o.ticket === null || Number.isNaN(o.ticket)) continue
    ordersByTicket.set(String(Math.trunc(o.ticket)), o)
  }
  let trades: Trade[] = []
  let method = 'position_id'
  const outRows = dd.filter(d => d.direction === 'out')
  const inRows = dd.filter(d => d.direction === 'in')
  const hasPid = dd.some(d => d.position_id !== undefined)
  if (hasPid) {
    const groups = new Map<string, { ins: NormalizedDeal[]; outs: NormalizedDeal[] }>()
    for (const d of dd) {
      if (d.position_id === undefined) continue
      let g = groups.get(d.position_id)
      if (!g) { g = { ins: [], outs: [] }; groups.set(d.position_id, g) }
      if (d.direction === 'in') g.ins.push(d); else g.outs.push(d)
    }
    for (const [pid, g] of groups) {
      const ins = g.ins.slice().sort((a, b) => cmpNullableNum(a.time, b.time) || cmpNullableNum(a.deal, b.deal))
      const outs = g.outs.slice().sort((a, b) => cmpNullableNum(a.time, b.time) || cmpNullableNum(a.deal, b.deal))
      if (!ins.length || !outs.length) continue
      appendTradeFromGroups(trades, ins, outs, ordersByTicket, pid)
    }
  } else {
    method = 'hedging_profit_match'
    const available = new Map<number, number>()
    dd.forEach((d, i) => { if (d.direction === 'in') available.set(i, d.volume === null ? NaN : Number(d.volume)) })
    let usedOut = 0
    for (const out of outRows) {
      const cands: { score: number; dt: number; ii: number }[] = []
      for (const [ii, vol] of Array.from(available.entries())) {
        if (vol <= 0) continue
        const inn = dd[ii]
        if (inn.symbol !== out.symbol) continue
        if (inn.time !== null && out.time !== null && inn.time > out.time) continue
        if (inn.type === out.type) continue
        if (Math.abs(vol - Number(out.volume)) > Math.max(1e-7, 1e-6 * Number(out.volume))) continue
        const contract = contractSize(out.symbol)
        const diff = inn.type === 'buy' ? Number(out.price) - Number(inn.price) : Number(inn.price) - Number(out.price)
        const expected = diff * Number(out.volume) * contract
        const score = out.profit !== null && !Number.isNaN(out.profit) ? Math.abs(expected - Number(out.profit)) : 0.0
        const dt = inn.time !== null && out.time !== null ? Math.abs(out.time - inn.time) / 1000 : Infinity
        cands.push({ score, dt, ii })
      }
      if (!cands.length) continue
      cands.sort((a, b) => (a.score - b.score) || (a.dt - b.dt) || (a.ii - b.ii))
      const ii = cands[0].ii
      appendTradeSingle(trades, dd[ii], out, ordersByTicket)
      available.set(ii, 0.0)
      usedOut += 1
    }
    if (usedOut !== outRows.length) {
      method += '+fifo_fallback'
      const queues = new Map<string, [number, number][]>()
      dd.forEach((d, i) => {
        if (d.direction !== 'in') return
        const key = d.symbol + '\u0000' + d.type
        if (!queues.has(key)) queues.set(key, [])
        queues.get(key)!.push([i, Number(d.volume)])
      })
      trades = []
      for (const out of outRows) {
        let needed = Number(out.volume)
        const qkey = out.symbol + '\u0000' + (out.type === 'buy' ? 'sell' : 'buy')
        const q = queues.get(qkey) ?? []
        const lots: [number, number][] = []
        while (needed > 1e-9 && q.length) {
          const head = q[0]
          const rem = head[1]
          const take = Math.min(needed, rem)
          lots.push([head[0], take])
          if (rem - take <= 1e-9) q.shift(); else q[0][1] = rem - take
          needed -= take
        }
        if (Math.abs(needed) > 1e-6) continue
        const totalV = lots.reduce((s, x) => s + x[1], 0)
        const entryPx = lots.reduce((s, [i, v]) => s + Number(dd[i].price) * v, 0) / totalV
        const lotTimes = lots.map(([i]) => dd[i].time).filter((x): x is number => x !== null)
        const first = dd[lots[0][0]]
        const ticket = first.order === null || Number.isNaN(first.order) ? '' : String(Math.trunc(first.order))
        let commission = lots.reduce((s, [i, v]) => s + nonNull(dd[i].commission) * (v / Number(dd[i].volume)), 0)
        commission += nonNull(out.commission)
        const swap = nonNull(out.swap)
        const profit = nonNull(out.profit)
        trades.push(tradeDict({
          ticket, openDeal: lots.map(([i]) => dealId(dd[i])).join(','), closeDeal: dealId(out),
          openMs: lotTimes.length ? arrMin(lotTimes) : null, closeMs: out.time,
          symbol: first.symbol, side: first.type, volume: totalV, openPrice: entryPx, closePrice: Number(out.price),
          // Backend FIFO branch passes literal "" for SL/TP (other branches use None when unknown).
          sl: '', tp: '', commission, swap, profit, netProfit: profit + commission + swap, balanceAfter: out.balance, comment: out.comment,
        }))
      }
    }
  }
  trades.sort((a, b) => cmpStr(a.close_time || '', b.close_time || '') || cmpStr(a.close_deal || '', b.close_deal || ''))
  const { pipSize, point } = pipAndPoint(trades)
  trades.forEach((t, idx) => {
    t.seq = idx + 1
    const diff = t.side === 'buy' ? t.close_price - t.open_price : t.open_price - t.close_price
    t.points = point ? pyRound(diff / point, 2) : null
    t.pips = pipSize ? pyRound(diff / pipSize, 2) : null
    const openT = parseTimestamp(t.open_time) as number
    const closeT = parseTimestamp(t.close_time) as number
    t.duration_seconds = Math.max(0, Math.trunc((closeT - openT) / 1000))
    t.duration_minutes = pyRound(t.duration_seconds / 60.0, 2)
    const od = new Date(openT), cd = new Date(closeT)
    t.hour = od.getUTCHours()
    t.dow = (od.getUTCDay() + 6) % 7
    t.day_name = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][t.dow]
    t.month = `${cd.getUTCFullYear()}-${pad2(cd.getUTCMonth() + 1)}`
    t.year = cd.getUTCFullYear()
  })
  return { trades, diag: { method, input_deals: dd.length, closed_trades: trades.length, pip_size: pipSize, point } }
}

// ---------------------------------------------------------------------------
// Analytics (port of build_analytics)
// ---------------------------------------------------------------------------
/**
 * numpy's pairwise summation (add.reduce over a contiguous float64 array). A plain left-to-right
 * loop differs in the last bits, which flips Python round() on exact ties (e.g. hour 10 avg pips).
 */
export function numpySum(xs: number[]): number {
  const rec = (start: number, n: number): number => {
    if (n < 8) { let res = -0.0; for (let i = 0; i < n; i++) res += xs[start + i]; return res }
    if (n <= 128) {
      const r = [xs[start], xs[start + 1], xs[start + 2], xs[start + 3], xs[start + 4], xs[start + 5], xs[start + 6], xs[start + 7]]
      let i = 8
      const end = n - (n % 8)
      for (; i < end; i += 8) { for (let k = 0; k < 8; k++) r[k] += xs[start + i + k] }
      let res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]))
      for (; i < n; i++) res += xs[start + i]
      return res
    }
    let n2 = Math.floor(n / 2)
    n2 -= n2 % 8
    return rec(start, n2) + rec(start + n2, n - n2)
  }
  return xs.length ? rec(0, xs.length) : 0
}
const sum = (xs: number[]): number => numpySum(xs)
const mean = (xs: number[]): number => (xs.length ? numpySum(xs) / xs.length : NaN)
const arrMax = (xs: number[]): number => { let m = -Infinity; for (const x of xs) { if (Number.isNaN(x)) return NaN; if (x > m) m = x } return m }
const arrMin = (xs: number[]): number => { let m = Infinity; for (const x of xs) { if (Number.isNaN(x)) return NaN; if (x < m) m = x } return m }
const toNum0 = (v: unknown): number => { const x = Number(v); return Number.isFinite(x) ? x : 0 }
const emptyAgg = () => ({ trades: 0, wins: 0, losses: 0, win_rate: 0.0, net_profit: 0.0, pips: 0.0, gross_profit: 0.0, gross_loss: 0.0, profit_factor: null as number | null, avg_pips: 0.0 })

function parseMoneyPair(s: unknown): [number | null, number | null] {
  if (!s) return [null, null]
  const x = clean(s).replace(/\u00a0/g, ' ').replace(/\u2212/g, '-').replace(/,/g, '')
  const nums = x.replace(/ /g, '').match(/[-+]?\d+(?:\.\d+)?/g) || []
  return [nums.length ? Number(nums[0]) : null, nums.length > 1 ? Number(nums[1]) : null]
}
function parseWinCounts(s: unknown): [number | null, number | null] {
  if (!s) return [null, null]
  const nums = clean(s).replace(/ /g, '').match(/\d+(?:\.\d+)?/g) || []
  return [nums.length ? Math.trunc(Number(nums[0])) : null, nums.length > 1 ? Number(nums[1]) : null]
}

export function buildAnalytics(meta: Record<string, any>, trades: Trade[], diag: ReconstructDiag): Record<string, any> {
  const start = Number(meta.initial_deposit || 10000.0)
  const n = trades.length
  if (n === 0) return { empty: true }
  type Row = Trade & { openMs: number; closeMs: number; net: number; commission: number; swap: number; duration: number; balance: number }
  const rows: Row[] = trades.map(t => ({
    ...t,
    openMs: parseTimestamp(t.open_time) as number, closeMs: parseTimestamp(t.close_time) as number,
    net: toNum0(t.net_profit), commission: toNum0(t.commission), swap: toNum0(t.swap), duration: toNum0(t.duration_minutes),
    pips: toNum0(t.pips), volume: toNum0(t.volume), profit: toNum0(t.profit),
    balance: t.balance_after === null || t.balance_after === undefined ? NaN : Number(t.balance_after),
  }))
  const balances = rows.map(r => r.balance)
  const firstMs: number = meta.from_date ? (parseTimestamp(meta.from_date) as number) : arrMin(rows.map(r => r.openMs))
  const lastMs = arrMax(rows.map(r => r.closeMs))
  const days = Math.max(1.0, (lastMs - firstMs) / 86400000)
  const years = days / 365.25
  const net = sum(rows.map(r => r.net))
  const winRows = rows.filter(r => r.net > 0), lossRows = rows.filter(r => r.net < 0)
  const grossP = sum(winRows.map(r => r.net)), grossL = sum(lossRows.map(r => r.net))
  const avgwin = winRows.length ? mean(winRows.map(r => r.net)) : 0.0
  const avgloss = lossRows.length ? mean(lossRows.map(r => r.net)) : 0.0
  const pf = grossL ? grossP / Math.abs(grossL) : null

  const b: number[] = [start, ...balances]
  const peak: number[] = new Array(b.length)
  peak[0] = b[0]
  for (let i = 1; i < b.length; i++) peak[i] = Math.max(peak[i - 1], b[i])
  const dd = b.map((x, i) => x - peak[i])
  const ddpct = dd.map((x, i) => (peak[i] === 0 ? NaN : (x / peak[i]) * 100.0))
  let troughIdx = 0
  const firstNan = dd.findIndex(x => Number.isNaN(x))
  if (firstNan >= 0) troughIdx = firstNan
  else for (let i = 1; i < dd.length; i++) if (dd[i] < dd[troughIdx]) troughIdx = i
  const maxddAbs = -dd[troughIdx]
  const maxddPctAtTrough = -ddpct[troughIdx]
  const finiteDdpct = ddpct.filter(x => !Number.isNaN(x))
  const deepestPct = finiteDdpct.length ? -arrMin(finiteDdpct) : NaN

  const episodes: [number, number, number][] = []
  let peakIdx = 0, curTrough = 0
  for (let i = 1; i < b.length; i++) {
    if (b[i] >= peak[i - 1]) {
      if (i - 1 > peakIdx && b[curTrough] < b[peakIdx]) episodes.push([peakIdx, curTrough, i])
      peakIdx = i; curTrough = i
    } else if (b[i] < b[curTrough]) curTrough = i
  }
  if (curTrough > peakIdx && b[curTrough] < b[peakIdx]) episodes.push([peakIdx, curTrough, b.length - 1])
  const curveTimes: number[] = [firstMs, ...rows.map(r => r.closeMs)]
  const ddEps = episodes.map(([ps, ts, reci]) => {
    const recovered = b[reci] >= b[ps]
    const durS = reci < curveTimes.length ? Math.max(0, (curveTimes[reci] - curveTimes[ps]) / 1000) : 0
    return {
      peak_index: ps, trough_index: ts, recovery_index: reci, peak: b[ps], trough: b[ts],
      depth_abs: b[ts] - b[ps], depth_pct: b[ps] ? (b[ts] / b[ps] - 1) * 100 : 0.0,
      peak_time: isoFromMs(curveTimes[ps]), trough_time: isoFromMs(curveTimes[ts]), recovery_time: isoFromMs(curveTimes[reci]),
      duration_days: pyRound(durS / 86400.0, 2), duration_trades: reci - ps, recovered,
    }
  })
  let longestEp: (typeof ddEps)[number] | null = null
  for (const e of ddEps) if (!longestEp || e.duration_days > longestEp.duration_days) longestEp = e
  const ddNeg = dd.filter(x => x < 0), ddPctNeg = ddpct.filter(x => x < 0)
  const avgDd = ddNeg.length ? mean(ddNeg) : 0.0
  const avgDdPct = ddPctNeg.length ? mean(ddPctNeg) : 0.0

  const prevBalances = [start, ...balances.slice(0, -1)]
  const returns = rows.map((r, i) => r.net / prevBalances[i]).filter(Number.isFinite)
  const meanRet = returns.length ? mean(returns) : 0.0
  const stdRet = returns.length > 1 ? Math.sqrt(sum(returns.map(x => (x - meanRet) ** 2)) / (returns.length - 1)) : 0.0
  const downsideDev = returns.length ? Math.sqrt(mean(returns.map(x => Math.min(x, 0) ** 2))) : 0.0
  const tradesPerYear = years > 0 ? n / years : 0.0
  const sharpeCalc = stdRet > 0 ? (meanRet / stdRet) * Math.sqrt(tradesPerYear) : null
  const sortino = downsideDev > 0 ? (meanRet / downsideDev) * Math.sqrt(tradesPerYear) : null
  const cagr = years > 0 && balances[balances.length - 1] > 0 && start > 0 ? ((balances[balances.length - 1] / start) ** (1.0 / years) - 1.0) * 100.0 : null

  let bestw = 0, bestl = 0, cw = 0, cl = 0
  for (const r of rows) {
    if (r.net > 0) { cw++; cl = 0 } else { cl++; cw = 0 }
    bestw = Math.max(bestw, cw); bestl = Math.max(bestl, cl)
  }
  let bestWinStreakUsd = 0, bestLossStreakUsd = 0, curW = 0, curL = 0
  for (const r of rows) {
    const val = r.net
    if (val > 0) { curW += val; curL = 0 } else if (val < 0) { curL += val; curW = 0 } else { curW = curL = 0 }
    bestWinStreakUsd = Math.max(bestWinStreakUsd, curW); bestLossStreakUsd = Math.min(bestLossStreakUsd, curL)
  }
  const W = winRows.length, L = lossRows.length, k = W + L
  let runs: number | null = null, expRuns: number | null = null, zscore: number | null = null
  if (k > 1 && W > 0 && L > 0) {
    let changes = 0
    let prev = rows[0].net > 0
    for (let i = 1; i < rows.length; i++) { const cur = rows[i].net > 0; if (cur !== prev) changes++; prev = cur }
    runs = 1 + changes
    expRuns = 1 + (2 * W * L) / k
    const varRuns = (2 * W * L * (2 * W * L - k)) / (k * k * (k - 1))
    zscore = varRuns > 0 ? (runs - expRuns) / Math.sqrt(varRuns) : null
  }
  const growth = returns.map(x => 1 + x)
  const ahpr = growth.length ? mean(growth) : null
  const posGrowth = growth.filter(x => x > 0)
  const ghpr = growth.length && posGrowth.length ? Math.exp(mean(posGrowth.map(x => Math.log(x)))) : null

  // Calendar monthly returns (unrounded running balance, rounded output, like the backend).
  const monthOf = (ms: number) => { const d = new Date(ms); return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}` }
  const byMonth = new Map<string, Row[]>()
  for (const r of rows) { const key = monthOf(r.closeMs); if (!byMonth.has(key)) byMonth.set(key, []); byMonth.get(key)!.push(r) }
  let minYm = Infinity, maxYm = -Infinity
  for (const r of rows) { const d = new Date(r.closeMs); const ym = d.getUTCFullYear() * 12 + d.getUTCMonth(); if (ym < minYm) minYm = ym; if (ym > maxYm) maxYm = ym }
  const monthlyRows: Record<string, any>[] = []
  let running = start
  for (let ym = minYm; ym <= maxYm; ym++) {
    const key = `${Math.floor(ym / 12)}-${pad2((ym % 12) + 1)}`
    const g = byMonth.get(key) ?? []
    const netm = sum(g.map(r => r.net))
    const sbal = running; running = running + netm
    monthlyRows.push({
      month: key, net: pyRound(netm, 2), return_pct: sbal ? pyRound((netm / sbal) * 100.0, 2) : 0.0,
      trades: g.length, wins: g.filter(r => r.net > 0).length,
      win_rate: g.length ? pyRound((g.filter(r => r.net > 0).length / g.length) * 100.0, 2) : 0.0,
      start_balance: pyRound(sbal, 2), end_balance: pyRound(running, 2),
    })
  }
  const closeYear = (r: Row) => new Date(r.closeMs).getUTCFullYear()
  const yearKeys = [...new Set(rows.map(closeYear))].sort((a, b) => a - b)
  const yearlyRows: Record<string, any>[] = []
  for (const y of yearKeys) {
    const gy = rows.filter(r => closeYear(r) === y)
    const sy = gy[0].balance - gy[0].net
    const netm = sum(gy.map(r => r.net))
    const pos = gy.filter(r => r.net > 0), neg = gy.filter(r => r.net < 0)
    yearlyRows.push({
      year: y, net: pyRound(netm, 2), return_pct: sy ? pyRound((netm / sy) * 100.0, 2) : 0.0, trades: gy.length,
      win_rate: pyRound((pos.length / gy.length) * 100.0, 2),
      profit_factor: neg.length ? pyRound(sum(pos.map(r => r.net)) / Math.abs(sum(neg.map(r => r.net))), 2) : null,
      end_balance: pyRound(gy[gy.length - 1].balance, 2),
    })
  }
  const aggFrame = (g: Row[]) => {
    const gp = sum(g.filter(r => r.net > 0).map(r => r.net)), gl = sum(g.filter(r => r.net < 0).map(r => r.net))
    return {
      trades: g.length, wins: g.filter(r => r.net > 0).length, losses: g.filter(r => r.net < 0).length,
      win_rate: g.length ? pyRound((g.filter(r => r.net > 0).length / g.length) * 100.0, 2) : 0.0,
      net_profit: pyRound(sum(g.map(r => r.net)), 2), pips: pyRound(sum(g.map(r => r.pips)), 1),
      gross_profit: pyRound(gp, 2), gross_loss: pyRound(gl, 2),
      profit_factor: gl ? pyRound(gp / Math.abs(gl), 2) : null,
      avg_pips: g.length ? pyRound(mean(g.map(r => r.pips)), 2) : 0.0,
    }
  }
  const grouped = (keyFn: (r: Row) => string): [string, Row[]][] => {
    const m = new Map<string, Row[]>()
    for (const r of rows) { const key = keyFn(r); if (!m.has(key)) m.set(key, []); m.get(key)!.push(r) }
    return [...m.entries()].sort((a, b) => cmpStr(a[0], b[0]))
  }
  const bySymbol: Record<string, any>[] = []
  for (const [sym, g] of grouped(r => String(r.symbol ?? ''))) {
    bySymbol.push({ ...aggFrame(g), symbol: sym, long: g.filter(r => r.side === 'buy').length, short: g.filter(r => r.side === 'sell').length })
  }
  const byDirection: Record<string, any>[] = []
  for (const [side, g] of grouped(r => String(r.side ?? ''))) {
    const gw = g.filter(r => r.net > 0), gl = g.filter(r => r.net < 0)
    byDirection.push({
      ...aggFrame(g), side,
      avg_win: gw.length ? pyRound(mean(gw.map(r => r.net)), 2) : 0.0,
      avg_loss: gl.length ? pyRound(mean(gl.map(r => r.net)), 2) : 0.0,
    })
  }
  const hourOf = (r: Row) => new Date(r.openMs).getUTCHours()
  const dowOf = (r: Row) => (new Date(r.openMs).getUTCDay() + 6) % 7
  const byHour: Record<string, any>[] = []
  for (let h = 0; h < 24; h++) {
    const g = rows.filter(r => hourOf(r) === h)
    byHour.push({ ...(g.length ? aggFrame(g) : emptyAgg()), hour: h, label: `${pad2(h)}:00` })
  }
  const byDow: Record<string, any>[] = []
  for (let d = 0; d < 5; d++) {
    const g = rows.filter(r => dowOf(r) === d)
    byDow.push({ ...(g.length ? aggFrame(g) : emptyAgg()), dow: d, label: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'][d] })
  }
  const durationEdges: [number, number, string][] = [[0, 5, '<5m'], [5, 60, '5m–1h'], [60, 240, '1h–4h'], [240, 1440, '4h–24h'], [1440, 1e9, '>24h']]
  const byDuration: Record<string, any>[] = []
  for (const [lo, hi, label] of durationEdges) {
    const g = rows.filter(r => r.duration >= lo && r.duration < hi)
    byDuration.push({ ...(g.length ? aggFrame(g) : emptyAgg()), bucket: label })
  }
  const byModel: Record<string, any>[] = []
  const byExit: Record<string, any>[] = []
  if (rows.some(r => r.model !== null && r.model !== undefined)) {
    for (const [model, g] of grouped(r => (r.model === null || r.model === undefined ? 'Unassigned' : String(r.model)))) {
      byModel.push({ ...aggFrame(g), model })
    }
  }
  for (const [reason, g] of grouped(r => String(r.exit_reason ?? ''))) byExit.push({ ...aggFrame(g), reason })

  const cumPips: number[] = []
  let runPips = 0
  for (const r of rows) { runPips += r.pips; cumPips.push(runPips) }
  const curve: Record<string, any>[] = [{
    i: 0, ts: Math.trunc(firstMs), time: isoFromMs(firstMs), balance: pyRound(start, 2), equity: pyRound(start, 2),
    drawdown: 0.0, drawdown_pct: 0.0, return_pct: 0.0, cum_pips: 0.0, balance_peak: pyRound(start, 2),
  }]
  for (let i = 0; i < n; i++) {
    const r = rows[i]
    curve.push({
      i: i + 1, ts: Math.trunc(r.closeMs), time: isoFromMs(r.closeMs), balance: pyRound(balances[i], 2), equity: pyRound(b[i + 1], 2),
      drawdown: pyRound(dd[i + 1], 2), drawdown_pct: pyRound(ddpct[i + 1], 3),
      return_pct: pyRound((balances[i] / start - 1) * 100.0, 2), cum_pips: pyRound(cumPips[i], 1), balance_peak: pyRound(peak[i + 1], 2),
    })
  }

  const summary: Record<string, string> = meta.report_summary || {}
  const repRf = num(summary.recovery_factor), repSh = num(summary.sharpe_ratio)
  const repNtr = num(summary.total_trades), repNdl = num(summary.total_deals)
  const [balDdAmt, balDdPctRep] = parseMoneyPair(summary.balance_dd_maximal)
  const [eqDdAmt, eqDdPctRep] = parseMoneyPair(summary.equity_dd_maximal)
  const [strd, strdPct] = parseWinCounts(summary.short_trades)
  const [lngd, lngdPct] = parseWinCounts(summary.long_trades)
  const maxBalDdAmt = balDdAmt !== null ? balDdAmt : maxddAbs
  const maxBalDdPctMain = balDdPctRep !== null ? balDdPctRep : maxddPctAtTrough
  const netArr = rows.map(r => r.net), pipsArr = rows.map(r => r.pips)
  let idxMax = 0, idxMin = 0
  for (let i = 1; i < n; i++) { if (netArr[i] > netArr[idxMax]) idxMax = i; if (netArr[i] < netArr[idxMin]) idxMin = i }
  const closeTimes = rows.map(r => r.closeMs)
  const winsCount = winRows.length
  const metrics: Record<string, any> = {
    initial_deposit: start, final_balance: pyRound(balances[n - 1], 2), net_profit: pyRound(net, 2),
    total_return_pct: start ? pyRound((net / start) * 100.0, 2) : null,
    monthly_return_pct: start > 0 && balances[n - 1] > 0 ? pyRound(((balances[n - 1] / start) ** (1.0 / Math.max(1, monthlyRows.length)) - 1) * 100.0, 2) : null,
    weekly_return_pct: start > 0 && balances[n - 1] > 0 && days > 0 ? pyRound(((balances[n - 1] / start) ** (7.0 / days) - 1) * 100.0, 2) : null,
    annual_return_pct_cagr: cagr !== null ? pyRound(cagr, 2) : null,
    total_trades: n, winning_trades: winsCount, losing_trades: lossRows.length, win_rate: pyRound((winsCount / n) * 100.0, 2),
    profit_factor: pf !== null ? pyRound(pf, 2) : null, gross_profit: pyRound(grossP, 2), gross_loss: pyRound(grossL, 2),
    expected_payoff: pyRound(net / n, 2), average_win: pyRound(avgwin, 2), average_loss: pyRound(avgloss, 2),
    payoff_ratio: avgloss ? pyRound(avgwin / Math.abs(avgloss), 2) : null,
    largest_win: pyRound(arrMax(netArr), 2), largest_loss: pyRound(arrMin(netArr), 2),
    largest_win_time: isoFromMs(closeTimes[idxMax]), largest_loss_time: isoFromMs(closeTimes[idxMin]),
    largest_win_pips: pyRound(pipsArr[idxMax], 2), largest_loss_pips: pyRound(pipsArr[idxMin], 2),
    avg_pips: pyRound(mean(pipsArr), 2),
    avg_win_pips: winRows.length ? pyRound(mean(winRows.map(r => r.pips)), 2) : 0.0,
    avg_loss_pips: lossRows.length ? pyRound(mean(lossRows.map(r => r.pips)), 2) : 0.0,
    total_commissions: pyRound(sum(rows.map(r => r.commission)), 2), total_swaps: pyRound(sum(rows.map(r => r.swap)), 2),
    average_lots: pyRound(mean(rows.map(r => r.volume)), 3), max_lots: pyRound(arrMax(rows.map(r => r.volume)), 3),
    max_consecutive_wins: bestw, max_consecutive_losses: bestl,
    max_winning_streak_usd: pyRound(bestWinStreakUsd, 2), max_losing_streak_usd: pyRound(bestLossStreakUsd, 2),
    max_balance_drawdown_abs: pyRound(maxBalDdAmt, 2), max_balance_drawdown_pct: pyRound(maxBalDdPctMain, 2),
    deepest_relative_balance_drawdown_pct: pyRound(deepestPct, 2),
    max_equity_drawdown_abs: pyRound(eqDdAmt !== null ? eqDdAmt : maxddAbs, 2),
    max_equity_drawdown_pct: pyRound(eqDdPctRep !== null ? eqDdPctRep : maxddPctAtTrough, 2),
    average_drawdown_abs: pyRound(Math.abs(avgDd), 2), average_drawdown_pct: pyRound(avgDdPct, 2),
    longest_drawdown_days: longestEp ? longestEp.duration_days : 0.0, longest_drawdown_trades: longestEp ? longestEp.duration_trades : 0,
    longest_drawdown_ep: longestEp,
    recovery_factor: pyRound(repRf !== null ? repRf : net / Math.max(eqDdAmt || 1, 1), 2),
    sharpe_ratio: pyRound(repSh !== null ? repSh : (sharpeCalc ?? 0.0), 2),
    sortino_ratio: sortino !== null ? pyRound(sortino, 2) : null,
    calmar_ratio: cagr !== null ? pyRound(cagr / (eqDdPctRep || 1), 2) : null,
    std_dev_returns_pct: pyRound(stdRet * 100.0, 2),
    zscore: zscore !== null ? pyRound(zscore, 3) : null, runs, expected_runs: expRuns !== null ? pyRound(expRuns, 2) : null,
    ahpr_pct: ahpr !== null ? pyRound((ahpr - 1) * 100.0, 3) : null, ghpr_pct: ghpr !== null ? pyRound((ghpr - 1) * 100.0, 3) : null,
    trades_per_day: pyRound(n / days, 3), trades_per_week: pyRound(n / (days / 7.0), 2), trades_per_month: pyRound(n / (days / 30.4375), 2),
    avg_duration_minutes: pyRound(mean(rows.map(r => r.duration)), 2), avg_duration_hours: pyRound(mean(rows.map(r => r.duration)) / 60.0, 2),
    active_days: Math.trunc(days), first_trade: isoFromMs(arrMin(rows.map(r => r.openMs))), last_trade: isoFromMs(lastMs),
    long_trades: rows.filter(r => r.side === 'buy').length, short_trades: rows.filter(r => r.side === 'sell').length,
    long_info: { trades: lngd, win_rate: lngdPct }, short_info: { trades: strd, win_rate: strdPct },
    report_metrics: {
      sharpe_ratio: repSh, recovery_factor: repRf, total_trades: repNtr, total_deals: repNdl,
      balance_dd_amount: balDdAmt, balance_dd_pct: balDdPctRep, equity_dd_amount: eqDdAmt, equity_dd_pct: eqDdPctRep,
    },
    drawdown_episodes: ddEps.slice().sort((a, b) => b.duration_days - a.duration_days).slice(0, 8),
  }
  return {
    metrics, monthly: monthlyRows, yearly: yearlyRows, by_symbol: bySymbol, by_direction: byDirection,
    by_hour: byHour, by_dow: byDow, by_duration: byDuration, by_model: byModel, by_exit: byExit,
    curve, drawdown_episodes: metrics.drawdown_episodes, diag,
  }
}

// ---------------------------------------------------------------------------
// JSON shaping and the public entry point
// ---------------------------------------------------------------------------
function numOrNull(v: number | null): number | null { return v === null || Number.isNaN(v) ? null : v }

export function ordersJson(orders: NormalizedOrder[]): Record<string, any>[] {
  return orders.map(o => ({
    ticket: numOrNull(o.ticket) === null ? null : Math.trunc(o.ticket as number),
    open_time: isoFromMs(o.open_time), close_time: isoFromMs(o.close_time),
    symbol: o.symbol, type: o.type, volume: numOrNull(o.volume), price: numOrNull(o.price),
    sl: numOrNull(o.sl), tp: numOrNull(o.tp), state: o.state, comment: o.comment,
  }))
}

export function dealsJson(deals: NormalizedDeal[]): Record<string, any>[] {
  return deals.map(d => {
    const out: Record<string, any> = {
      time: isoFromMs(d.time),
      deal: numOrNull(d.deal) === null ? null : Math.trunc(d.deal as number),
      symbol: clean(d.symbol), type: clean(d.type), direction: clean(d.direction),
      volume: numOrNull(d.volume), price: numOrNull(d.price),
      order: numOrNull(d.order) === null ? null : Math.trunc(d.order as number),
      commission: d.commission ?? 0.0, swap: d.swap ?? 0.0, profit: d.profit ?? 0.0,
      balance: numOrNull(d.balance), comment: clean(d.comment), model: d.model === null ? null : clean(d.model),
    }
    if (d.position_id !== undefined) out.position_id = d.position_id
    return out
  })
}

function scrubNonFinite(v: unknown): any {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  if (Array.isArray(v)) return v.map(scrubNonFinite)
  if (v && typeof v === 'object') {
    const out: Record<string, unknown> = {}
    for (const key of Object.keys(v as Record<string, unknown>)) out[key] = scrubNonFinite((v as Record<string, unknown>)[key])
    return out
  }
  return v
}

export async function sha256Hex(bytes: ArrayBuffer): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(digest)).map(b => b.toString(16).padStart(2, '0')).join('')
}

/** Browser-native replacement for ingest(): parse bytes, rebuild trades, compute analytics, return a RunPayload. */
export async function buildRunFromFile(fileName: string, bytes: ArrayBuffer): Promise<RunPayload> {
  const lower = fileName.toLowerCase()
  const dot = lower.lastIndexOf('.')
  const ext = dot >= 0 ? lower.slice(dot) : ''
  if (!(SUPPORTED_EXTENSIONS as readonly string[]).includes(ext)) {
    throw new Error(`Unsupported report extension: ${ext || '(none)'}. Supported report types: .html .htm .xml .csv`)
  }
  if (!bytes || bytes.byteLength === 0) throw new Error('Report is empty (0 bytes)')
  const text = decodeReportBytes(bytes)
  if (!text.trim()) throw new Error('Report is empty or could not be decoded as text')
  const stem = fileStem(fileName)
  const parsed = ext === '.csv' ? parseCsvReport(text, stem) : ext === '.xml' ? parseXmlReport(text, stem) : parseHtmlReport(text, stem)
  if (!parsed.deals.length) throw new Error('No deals parsed from report')
  const { trades, diag } = reconstructTrades(parsed.deals, parsed.orders)
  const meta: Record<string, any> = parsed.meta
  if (meta.initial_deposit === undefined) meta.initial_deposit = 10000.0
  if (meta.currency === undefined) meta.currency = 'USD'
  if (meta.timeframe === undefined) meta.timeframe = 'M1'
  const balances = trades.filter(t => t.balance_after !== null && t.balance_after !== undefined).map(t => Number(t.balance_after))
  meta.final_balance = balances.length ? pyRound(balances[balances.length - 1], 2) : Number(meta.initial_deposit)
  meta.deal_count = parsed.deals.length
  meta.order_count = parsed.orders.length
  meta.closed_trade_count = trades.length
  const dealTimes = parsed.deals.map(d => d.time).filter((t): t is number => t !== null)
  meta.first_deal = dealTimes.length ? isoFromMs(arrMin(dealTimes)) : null
  meta.last_deal = dealTimes.length ? isoFromMs(arrMax(dealTimes)) : null
  const strat = clean(meta.strategy || stem)
  const title = `${strat} · ${meta.symbol ?? ''} ${meta.timeframe ?? ''} · ${meta.from_date ?? ''} → ${meta.to_date ?? ''}`
  const orders = ordersJson(parsed.orders)
  const deals = dealsJson(parsed.deals)
  const analytics = buildAnalytics(meta, trades, diag)
  const sha256 = await sha256Hex(bytes)
  const id = `web-${slugify(`${strat}-${stem}`)}-${sha256.slice(0, 8)}`
  const payload: RunPayload = {
    id, name: title, source_name: fileName, source_format: parsed.format, sha256, ingested_at: new Date().toISOString(),
    metadata: meta, orders, deals, trades, analytics,
  }
  return scrubNonFinite(payload) as RunPayload
}
