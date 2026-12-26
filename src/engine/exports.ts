// Browser-native exports (port of exporter.py + server.py CSV views).
// Workbook generation uses SheetJS (xlsx); CSV layout matches the backend byte for byte (UTF-8 BOM, CRLF).
import * as XLSX from 'xlsx'
import type { RunPayload } from '../lib'

export type ExportKind = 'workbook' | 'trades' | 'summary' | 'monthly' | 'symbols'
export const EXPORT_KINDS: ExportKind[] = ['workbook', 'trades', 'summary', 'monthly', 'symbols']

export const XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

export const TRADE_COLS = ['seq', 'ticket', 'open_deal', 'close_deal', 'open_time', 'close_time', 'symbol', 'type', 'side', 'volume',
  'open_price', 'close_price', 'stop_loss', 'take_profit', 'pips', 'points', 'duration_minutes', 'commission', 'swap',
  'profit', 'net_profit', 'balance_after', 'model', 'exit_reason', 'comment']

export const MONTHLY_COLS = ['month', 'net', 'return_pct', 'trades', 'wins', 'win_rate', 'start_balance', 'end_balance']
export const SYMBOL_COLS = ['symbol', 'trades', 'long', 'short', 'wins', 'losses', 'win_rate', 'net_profit', 'pips', 'profit_factor', 'gross_profit', 'gross_loss']

export const SUMMARY_ROWS: [string, string, string][] = [
  ['Total net profit', 'net_profit', '$'], ['Final balance', 'final_balance', '$'], ['Initial deposit', 'initial_deposit', '$'],
  ['Total return', 'total_return_pct', '%'], ['Profit factor', 'profit_factor', ''], ['Expected payoff per trade', 'expected_payoff', '$'],
  ['Total trades', 'total_trades', ''], ['Winning trades', 'winning_trades', ''], ['Losing trades', 'losing_trades', ''],
  ['Win rate', 'win_rate', '%'], ['Gross profit', 'gross_profit', '$'], ['Gross loss', 'gross_loss', '$'],
  ['Average win', 'average_win', '$'], ['Average loss', 'average_loss', '$'], ['Average win / average loss', 'payoff_ratio', ''],
  ['Largest win', 'largest_win', '$'], ['Largest loss', 'largest_loss', '$'], ['Avg pips', 'avg_pips', ''],
  ['Avg winning pips', 'avg_win_pips', ''], ['Avg losing pips', 'avg_loss_pips', ''], ['Total commissions', 'total_commissions', '$'],
  ['Total swaps', 'total_swaps', '$'], ['Average lots', 'average_lots', ''], ['Max consecutive wins', 'max_consecutive_wins', ''],
  ['Max consecutive losses', 'max_consecutive_losses', ''], ['Max winning streak USD', 'max_winning_streak_usd', '$'],
  ['Max losing streak USD', 'max_losing_streak_usd', '$'], ['Max balance drawdown amount', 'max_balance_drawdown_abs', '$'],
  ['Max balance drawdown %', 'max_balance_drawdown_pct', '%'], ['Deepest relative balance drawdown %', 'deepest_relative_balance_drawdown_pct', '%'],
  ['Max equity drawdown amount', 'max_equity_drawdown_abs', '$'], ['Max equity drawdown %', 'max_equity_drawdown_pct', '%'],
  ['Average drawdown amount', 'average_drawdown_abs', '$'], ['Average drawdown %', 'average_drawdown_pct', '%'],
  ['Longest drawdown days', 'longest_drawdown_days', ''], ['Longest drawdown trades', 'longest_drawdown_trades', ''],
  ['Recovery factor', 'recovery_factor', ''], ['Sharpe ratio', 'sharpe_ratio', ''], ['Sortino ratio', 'sortino_ratio', ''],
  ['Calmar ratio', 'calmar_ratio', ''], ['Annualised return (CAGR)', 'annual_return_pct_cagr', '%'],
  ['Std dev of trade returns %', 'std_dev_returns_pct', '%'], ['Z-score', 'zscore', ''], ['AHPR %', 'ahpr_pct', '%'], ['GHPR %', 'ghpr_pct', '%'],
  ['Trades / day', 'trades_per_day', ''], ['Trades / week', 'trades_per_week', ''], ['Trades / month', 'trades_per_month', ''],
  ['Average trade duration minutes', 'avg_duration_minutes', ''], ['Active calendar days', 'active_days', ''],
]

const SUMMARY_INT_KEYS = new Set(['total_trades', 'winning_trades', 'losing_trades', 'max_consecutive_wins', 'max_consecutive_losses', 'longest_drawdown_trades', 'active_days'])
const TRADE_INT_COLS = new Set(['seq', 'hour', 'dow', 'year', 'duration_seconds'])
const TRADE_FLOAT_COLS = new Set(['volume', 'open_price', 'close_price', 'stop_loss', 'take_profit', 'pips', 'points', 'duration_minutes', 'commission', 'swap', 'profit', 'net_profit', 'balance_after'])
const MONTHLY_INT_COLS = new Set(['trades', 'wins'])
const MONTHLY_FLOAT_COLS = new Set(['net', 'return_pct', 'win_rate', 'start_balance', 'end_balance'])
const SYMBOL_INT_COLS = new Set(['trades', 'long', 'short', 'wins', 'losses'])
const SYMBOL_FLOAT_COLS = new Set(['win_rate', 'net_profit', 'pips', 'profit_factor', 'gross_profit', 'gross_loss'])
const SUMMARY_STR_KEYS = new Set<string>([])

/** Python str(float): integral floats keep a trailing ".0"; Python str(int) does not. */
export function pyFloatStr(v: number): string {
  if (!Number.isFinite(v)) return String(v)
  if (Number.isInteger(v)) return Object.is(v, -0) ? '-0.0' : `${String(v)}.0`
  return String(v)
}

function csvEscape(s: string): string {
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

function csvField(v: unknown, fmt: 'int' | 'float' | 'auto'): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return ''
    if (fmt === 'int') return String(Math.trunc(v))
    if (fmt === 'float') return pyFloatStr(v)
    return String(v)
  }
  return String(v)
}

function toCsv(rows: string[][]): string {
  return rows.map(r => r.map(csvEscape).join(',')).join('\r\n') + '\r\n'
}

export function summaryCsvText(run: RunPayload): string {
  const m: Record<string, any> = run.analytics?.metrics ?? {}
  const rows: string[][] = [['metric', 'value', 'unit']]
  for (const [label, key, unit] of SUMMARY_ROWS) rows.push([label, csvField(m[key], SUMMARY_INT_KEYS.has(key) ? 'int' : 'float'), unit])
  return toCsv(rows)
}

export function tradesCsvText(run: RunPayload): string {
  const rows: string[][] = [TRADE_COLS.slice()]
  for (const t of run.trades ?? []) {
    rows.push(TRADE_COLS.map(k => csvField(t[k], TRADE_INT_COLS.has(k) ? 'int' : TRADE_FLOAT_COLS.has(k) ? 'float' : 'auto')))
  }
  return toCsv(rows)
}

export function monthlyCsvText(run: RunPayload): string {
  const rows: string[][] = [MONTHLY_COLS.slice()]
  for (const r of run.analytics?.monthly ?? []) {
    rows.push(MONTHLY_COLS.map(k => csvField(r[k], MONTHLY_INT_COLS.has(k) ? 'int' : MONTHLY_FLOAT_COLS.has(k) ? 'float' : 'auto')))
  }
  return toCsv(rows)
}

export function symbolsCsvText(run: RunPayload): string {
  const rows: string[][] = [SYMBOL_COLS.slice()]
  for (const r of run.analytics?.by_symbol ?? []) {
    rows.push(SYMBOL_COLS.map(k => csvField(r[k], SYMBOL_INT_COLS.has(k) ? 'int' : SYMBOL_FLOAT_COLS.has(k) ? 'float' : 'auto')))
  }
  return toCsv(rows)
}

/** CSV text WITHOUT the BOM (useful for previews/tests). */
export function csvText(run: RunPayload, kind: Exclude<ExportKind, 'workbook'>): string {
  if (kind === 'trades') return tradesCsvText(run)
  if (kind === 'summary') return summaryCsvText(run)
  if (kind === 'monthly') return monthlyCsvText(run)
  return symbolsCsvText(run)
}

/** CSV bytes WITH the same UTF-8 BOM + CRLF layout the backend serves. */
export function csvBytes(run: RunPayload, kind: Exclude<ExportKind, 'workbook'>): Uint8Array {
  const body = new TextEncoder().encode(csvText(run, kind))
  const out = new Uint8Array(body.length + 3)
  out.set([0xef, 0xbb, 0xbf], 0)
  out.set(body, 3)
  return out
}

export function buildWorkbook(run: RunPayload): XLSX.WorkBook {
  const m: Record<string, any> = run.analytics?.metrics ?? {}
  const meta: Record<string, any> = run.metadata ?? {}
  const wb = XLSX.utils.book_new()

  const summary: any[][] = [['Metric', 'Value', 'Unit']]
  const metaPre: [string, any][] = [
    ['Strategy', meta.strategy ?? ''], ['Symbol', meta.symbol ?? ''], ['Timeframe', meta.timeframe ?? ''], ['From', meta.from_date ?? ''],
    ['To', meta.to_date ?? ''], ['Broker / server', meta.broker_server ?? ''], ['Modelling quality', meta.modeling_quality ?? ''],
    ['Leverage', meta.leverage ?? ''], ['Currency', meta.currency ?? 'USD'],
  ]
  for (const [a, b] of metaPre) summary.push([a, b, ''])
  for (const [label, key, unit] of SUMMARY_ROWS) summary.push([label, m[key] ?? null, unit])
  XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(summary), 'Summary Metrics')

  const monthly: any[][] = [['Year', 'Month', 'Net profit', 'Return %', 'Trades', 'Wins', 'Win rate', 'Start balance', 'End balance']]
  const monthlyRows: any[] = run.analytics?.monthly ?? []
  const mmap = new Map<string, any>(monthlyRows.map(r => [String(r.month), r]))
  const years = [...new Set(monthlyRows.map(r => parseInt(String(r.month).slice(0, 4), 10)))].filter(Number.isFinite).sort((a, b) => a - b)
  for (const y of years) {
    for (let mo = 1; mo <= 12; mo++) {
      const r = mmap.get(`${y}-${String(mo).padStart(2, '0')}`)
      if (r) monthly.push([y, mo, r.net, r.return_pct, r.trades, r.wins, r.win_rate, r.start_balance, r.end_balance])
    }
  }
  XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(monthly), 'Monthly Returns')

  const symRows: any[][] = [['Symbol', 'Trades', 'Long', 'Short', 'Wins', 'Losses', 'Win rate', 'Net profit', 'Pips', 'Profit factor', 'Gross profit', 'Gross loss']]
  const symKeys = ['symbol', 'trades', 'long', 'short', 'wins', 'losses', 'win_rate', 'net_profit', 'pips', 'profit_factor', 'gross_profit', 'gross_loss']
  for (const r of run.analytics?.by_symbol ?? []) symRows.push(symKeys.map(k => r[k] ?? null))
  XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(symRows), 'Symbol Breakdown')

  const tradeRows: any[][] = [TRADE_COLS.slice()]
  for (const t of run.trades ?? []) tradeRows.push(TRADE_COLS.map(k => (t[k] === undefined ? null : t[k])))
  XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(tradeRows), 'Full Cleaned Trade List')
  return wb
}

export function workbookBytes(run: RunPayload): Uint8Array {
  const out = XLSX.write(buildWorkbook(run), { type: 'array', bookType: 'xlsx' }) as ArrayBuffer | Uint8Array
  return out instanceof Uint8Array ? out : new Uint8Array(out)
}

const CSV_SUFFIX: Record<Exclude<ExportKind, 'workbook'>, string> = { trades: 'trades', summary: 'summary', monthly: 'monthly_returns', symbols: 'symbol_breakdown' }
export function exportMediaType(kind: ExportKind): string {
  return kind === 'workbook' ? XLSX_MIME : 'text/csv;charset=utf-8'
}

/** Same filename rules as server.py: <safe run id>.xlsx or <safe run id>_<suffix>.csv. */
export function exportFilename(runId: string, kind: ExportKind): string {
  const safe = String(runId).replace(/[^A-Za-z0-9_.-]+/g, '_')
  return kind === 'workbook' ? `${safe}.xlsx` : `${safe}_${CSV_SUFFIX[kind]}.csv`
}

export function buildExportBytes(run: RunPayload, kind: ExportKind): Uint8Array {
  return kind === 'workbook' ? workbookBytes(run) : csvBytes(run, kind)
}

export function buildExportBlob(run: RunPayload, kind: ExportKind): Blob {
  const bytes = buildExportBytes(run, kind)
  return new Blob([bytes as unknown as BlobPart], { type: exportMediaType(kind) })
}

/** Trigger a browser download for one export kind; returns the filename used. */
export function downloadExport(run: RunPayload, kind: ExportKind): string {
  const filename = exportFilename(run.id, kind)
  const blob = buildExportBlob(run, kind)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = filename; a.style.display = 'none'
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1500)
  return filename
}
