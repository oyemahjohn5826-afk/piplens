// Browser-context parity harness. Loaded by tests/engine/run_engine_tests.py through a Vite dev server.
// Results are exposed on window.__RESULT (JSON) and window.__EXPORTS (base64 blobs).
import { buildRunFromFile } from '../../src/engine/mt5'
import { buildExportBlob, exportFilename, EXPORT_KINDS } from '../../src/engine/exports'

type Check = { name: string; ok: boolean; detail: string }
type Diff = { path: string; expected: unknown; actual: unknown }
const checks: Check[] = []
const check = (name: string, ok: boolean, detail = '') => { checks.push({ name, ok, detail }) }

function bytesToBase64(u8: Uint8Array): string {
  let s = ''
  const chunk = 0x8000
  for (let i = 0; i < u8.length; i += chunk) s += String.fromCharCode(...Array.from(u8.subarray(i, i + chunk)))
  return btoa(s)
}

interface CompareStats { diffs: Diff[]; totalDiffs: number; toleranceDiffs: number; maxDelta: number; firstTolerance: Diff[] }
function compareDeep(expected: unknown, actual: unknown, tol = 1e-9): CompareStats {
  const stats: CompareStats = { diffs: [], totalDiffs: 0, toleranceDiffs: 0, maxDelta: 0, firstTolerance: [] }
  const push = (path: string, e: unknown, a: unknown) => { stats.totalDiffs++; if (stats.diffs.length < 60) stats.diffs.push({ path, expected: e, actual: a }) }
  const walk = (e: any, a: any, path: string) => {
    if (typeof e === 'number' && typeof a === 'number') {
      if (e === a) return
      const delta = Math.abs(e - a)
      const scale = Math.max(1, Math.abs(e), Math.abs(a))
      if (delta <= tol * scale) {
        stats.toleranceDiffs++; stats.maxDelta = Math.max(stats.maxDelta, delta)
        if (stats.firstTolerance.length < 40) stats.firstTolerance.push({ path, expected: e, actual: a })
        return
      }
      push(path, e, a); return
    }
    if (e === null || a === null || typeof e !== 'object' || typeof a !== 'object') {
      if (e !== a) push(path, e, a)
      return
    }
    if (Array.isArray(e) || Array.isArray(a)) {
      if (!Array.isArray(e) || !Array.isArray(a)) { push(path, e, a); return }
      if (e.length !== a.length) push(`${path}.length`, e.length, a.length)
      const n = Math.min(e.length, a.length)
      for (let i = 0; i < n; i++) walk(e[i], a[i], `${path}[${i}]`)
      return
    }
    for (const k of Object.keys(e)) { if (!(k in a)) push(`${path}.${k}`, e[k], '<missing>'); else walk(e[k], a[k], `${path}.${k}`) }
    for (const k of Object.keys(a)) if (!(k in e)) push(`${path}.${k}`, '<absent>', a[k])
  }
  walk(expected, actual, '$')
  return stats
}

function nonFiniteCount(v: unknown): number {
  if (typeof v === 'number') return Number.isFinite(v) ? 0 : 1
  if (Array.isArray(v)) return v.reduce((s, x) => s + nonFiniteCount(x), 0)
  if (v && typeof v === 'object') return Object.values(v as Record<string, unknown>).reduce((s: number, x) => s + nonFiniteCount(x), 0)
  return 0
}
function pathLeak(v: unknown): boolean {
  const s = JSON.stringify(v)
  return /[A-Za-z]:\\\\|[A-Za-z]:\\|\/thai-ninja-master\/|source_file/.test(s)
}

// Fixture bytes (UTF-16 .html reports etc.) are served raw by the driver's CORS static server because
// Vite would try to parse HTML files as app entry HTML and reject the MT5 report.
const FIXTURES = new URLSearchParams(location.search).get('fixtures') || ''
const fx = (p: string) => `${FIXTURES}${p}`

const getJson = async (url: string) => {
  const r = await fetch(url)
  if (!r.ok) throw new Error(`${url} -> ${r.status}`)
  return r.json()
}
const getBytes = async (url: string) => {
  const r = await fetch(url)
  if (!r.ok) throw new Error(`${url} -> ${r.status}`)
  return r.arrayBuffer()
}

interface CaseSummary { name: string; trades: number; orders: number; deals: number; metrics: Record<string, unknown>; compare: Record<string, CompareStats>; keys: string[] }

async function run(): Promise<void> {
  const started = performance.now()
  const result: any = { checks, cases: {} as Record<string, CaseSummary> }

  // ---------------- HTML (real 5.2MB MT5 report, UTF-16LE BOM) -----------------
  const stored = await getJson(fx('/public/static/runs/tn-master-rebuild-v1-11-sample-mt5-report-5e4449.json'))
  const htmlBytes = await getBytes(fx('/mt5_reports/sample_mt5_report.html'))
  const htmlRun = await buildRunFromFile('sample_mt5_report.html', htmlBytes)
  const m = htmlRun.analytics.metrics
  check('html: trades >= 1101', htmlRun.trades.length >= 1101, `trades=${htmlRun.trades.length}`)
  check('html: trades == stored 1101', htmlRun.trades.length === stored.trades.length, `${htmlRun.trades.length} vs ${stored.trades.length}`)
  check('html: orders == stored', htmlRun.orders.length === stored.orders.length, `${htmlRun.orders.length} vs ${stored.orders.length}`)
  check('html: deals == stored', htmlRun.deals.length === stored.deals.length, `${htmlRun.deals.length} vs ${stored.deals.length}`)
  check('html: net $870,322.98', m.net_profit === 870322.98, String(m.net_profit))
  check('html: PF 4.29', m.profit_factor === 4.29, String(m.profit_factor))
  check('html: final balance $880,322.98', m.final_balance === 880322.98, String(m.final_balance))
  check('html: sha256 equals stored', htmlRun.sha256 === stored.sha256, htmlRun.sha256)
  check('html: source_format', htmlRun.source_format === 'mt5_html_report', htmlRun.source_format)
  check('html: source_name', htmlRun.source_name === 'sample_mt5_report.html', htmlRun.source_name)
  check('html: id is web- prefixed ASCII slug + first8 sha', /^web-[a-z0-9-]+-[0-9a-f]{8}$/.test(htmlRun.id) && htmlRun.id.endsWith(htmlRun.sha256.slice(0, 8)), htmlRun.id)
  check('html: distinct from seeded id', htmlRun.id !== stored.id, `${htmlRun.id} != ${stored.id}`)
  check('html: ingested_at ISO UTC', typeof htmlRun.ingested_at === 'string' && !Number.isNaN(Date.parse(htmlRun.ingested_at)) && htmlRun.ingested_at.endsWith('Z'), htmlRun.ingested_at)
  check('html: no source_file field', !('source_file' in (htmlRun as any)), Object.keys(htmlRun).join(','))
  check('html: no local path leak', !pathLeak(htmlRun), '')
  const topKeysExpected = ['id', 'name', 'source_name', 'source_format', 'sha256', 'ingested_at', 'metadata', 'orders', 'deals', 'trades', 'analytics']
  check('html: top-level keys exact', JSON.stringify(Object.keys(htmlRun).sort()) === JSON.stringify(topKeysExpected.slice().sort()), Object.keys(htmlRun).join(','))
  check('html: analytics keys exact', JSON.stringify(Object.keys(htmlRun.analytics).sort()) === JSON.stringify(Object.keys(stored.analytics).sort()), Object.keys(htmlRun.analytics).join(','))
  check('html: all JSON numbers finite', nonFiniteCount(htmlRun) === 0, String(nonFiniteCount(htmlRun)))
  const htmlCompare: Record<string, CompareStats> = {}
  const parts: [string, unknown, unknown][] = [
    ['metadata', stored.metadata, htmlRun.metadata], ['orders', stored.orders, htmlRun.orders], ['deals', stored.deals, htmlRun.deals],
    ['trades', stored.trades, htmlRun.trades], ['analytics', stored.analytics, htmlRun.analytics],
  ]
  for (const [name, e, a] of parts) {
    htmlCompare[name] = compareDeep(e, a)
    if (name === 'metadata') {
      // Known snapshot enrichment: the stored winner says "Every tick based on real ticks", but that phrase
      // does not exist anywhere in this HTML file and current ingest_mt5.py returns "Not specified in HTML report".
      const unexpected = htmlCompare[name].diffs.filter(d => d.path !== '$.modeling_quality')
      check('html parity: metadata (except known snapshot modeling_quality enrichment)', unexpected.length === 0, `unexpectedDiffs=${unexpected.length} tol=${htmlCompare[name].toleranceDiffs} knownDiff=${JSON.stringify(htmlCompare[name].diffs.filter(d => d.path === '$.modeling_quality'))}`)
    } else {
      check(`html parity: ${name}`, htmlCompare[name].totalDiffs === 0, `diffs=${htmlCompare[name].totalDiffs} tol=${htmlCompare[name].toleranceDiffs} maxDelta=${htmlCompare[name].maxDelta}`)
    }
  }
  check('html: modeling_quality equals current ingest_mt5.py output (no Model row in report)', htmlRun.metadata.modeling_quality === 'Not specified in HTML report' && stored.metadata.modeling_quality === 'Every tick based on real ticks', `ours=${htmlRun.metadata.modeling_quality} storedSnapshot=${stored.metadata.modeling_quality}`)
  result.cases.html = {
    name: 'sample_mt5_report.html', trades: htmlRun.trades.length, orders: htmlRun.orders.length, deals: htmlRun.deals.length,
    metrics: { net_profit: m.net_profit, profit_factor: m.profit_factor, final_balance: m.final_balance, total_trades: m.total_trades, win_rate: m.win_rate, max_equity_drawdown_pct: m.max_equity_drawdown_pct, sharpe_ratio: m.sharpe_ratio },
    compare: htmlCompare, keys: Object.keys(htmlRun),
  }

  // UTF-8 variant of the same report text (decoder path + identical output)
  const utf8Text = new TextDecoder('utf-16le').decode(new Uint8Array(htmlBytes))
  const utf8Bytes = new TextEncoder().encode(utf8Text).buffer
  const utf8Run = await buildRunFromFile('sample_mt5_report.html', utf8Bytes as ArrayBuffer)
  check('utf8 html: same trades/net as utf16', utf8Run.trades.length === htmlRun.trades.length && (utf8Run.analytics.metrics.net_profit === m.net_profit), `${utf8Run.trades.length} ${utf8Run.analytics.metrics.net_profit}`)
  check('utf8 html: same metadata', compareDeep(htmlRun.metadata, utf8Run.metadata).totalDiffs === 0, '')

  // ---------------- CSV round-trip fixture (same bytes as tests/fixtures/roundtrip_trades.csv) ----
  const storedCsv = await getJson(fx('/public/static/runs/watch-roundtrip-csv-watch-roundtrip-csv-7a3aba.json'))
  const csvBytes = await getBytes(fx('/mt5_reports/watch_roundtrip_csv.csv'))
  const csvRun = await buildRunFromFile('watch_roundtrip_csv.csv', csvBytes)
  const cm = csvRun.analytics.metrics
  check('csv: trades == stored', csvRun.trades.length === storedCsv.trades.length, `${csvRun.trades.length} vs ${storedCsv.trades.length}`)
  check('csv: sha256 equals stored', csvRun.sha256 === storedCsv.sha256, csvRun.sha256)
  check('csv: source_format csv', csvRun.source_format === 'csv', csvRun.source_format)
  check('csv: id web- prefixed', /^web-[a-z0-9-]+-[0-9a-f]{8}$/.test(csvRun.id), csvRun.id)
  check('csv: net $870,322.98', cm.net_profit === 870322.98, String(cm.net_profit))
  check('csv: PF 4.29', cm.profit_factor === 4.29, String(cm.profit_factor))
  const csvCompare: Record<string, CompareStats> = {}
  for (const [name, e, a] of [['metadata', storedCsv.metadata, csvRun.metadata], ['orders', storedCsv.orders, csvRun.orders], ['deals', storedCsv.deals, csvRun.deals], ['trades', storedCsv.trades, csvRun.trades], ['analytics', storedCsv.analytics, csvRun.analytics]] as [string, unknown, unknown][]) {
    csvCompare[name] = compareDeep(e, a)
    check(`csv parity: ${name}`, csvCompare[name].totalDiffs === 0, `diffs=${csvCompare[name].totalDiffs} tol=${csvCompare[name].toleranceDiffs} maxDelta=${csvCompare[name].maxDelta}`)
  }
  result.cases.csv = { name: 'watch_roundtrip_csv.csv', trades: csvRun.trades.length, orders: csvRun.orders.length, deals: csvRun.deals.length, metrics: { net_profit: cm.net_profit, profit_factor: cm.profit_factor, final_balance: cm.final_balance, sharpe_ratio: cm.sharpe_ratio }, compare: csvCompare, keys: Object.keys(csvRun) }

  // ---------------- XML fixture with position_id ----------------
  const xmlBytes = await getBytes(fx('/tests/fixtures/roundtrip_positionid.xml'))
  const xmlRun = await buildRunFromFile('roundtrip_positionid.xml', xmlBytes)
  const xm = xmlRun.analytics.metrics
  result.cases.xml = { name: 'roundtrip_positionid.xml', trades: xmlRun.trades.length, orders: xmlRun.orders.length, deals: xmlRun.deals.length, metrics: { net_profit: xm.net_profit, profit_factor: xm.profit_factor, final_balance: xm.final_balance, total_trades: xm.total_trades, win_rate: xm.win_rate, sharpe_ratio: xm.sharpe_ratio }, compare: {}, keys: Object.keys(xmlRun) }
  check('xml: source_format xml', xmlRun.source_format === 'xml', xmlRun.source_format)
  check('xml: diag.method position_id', xmlRun.analytics?.diag?.method === 'position_id', JSON.stringify(xmlRun.analytics?.diag))
  check('xml: 1101 closed trades', xmlRun.trades.length === 1101, String(xmlRun.trades.length))
  check('xml: net $870,322.98', xm.net_profit === 870322.98, String(xm.net_profit))
  check('xml: PF 4.29', xm.profit_factor === 4.29, String(xm.profit_factor))
  check('xml: final balance $880,322.98', xm.final_balance === 880322.98, String(xm.final_balance))
  check('xml: has position_id on deals', 'position_id' in (xmlRun.deals[0] || {}), JSON.stringify(Object.keys(xmlRun.deals[0] || {})))
  check('xml: metadata strategy from root attribute', xmlRun.metadata.strategy === 'TN_Master_Rebuild_v1_11', String(xmlRun.metadata.strategy))
  const xmlVsCsvTrades = compareDeep(storedCsv.trades, xmlRun.trades)
  check('xml: trades economically match stored CSV run', xmlVsCsvTrades.totalDiffs === 0, `diffs=${xmlVsCsvTrades.totalDiffs} tol=${xmlVsCsvTrades.toleranceDiffs} first=${JSON.stringify(xmlVsCsvTrades.diffs.slice(0, 3))}`)
  // Python oracle for the XML fixture: produced by ingest_mt5.parse_xml_report / reconstruct_trades / build_analytics
  // in tests/engine/run_engine_tests.py (XML metadata.from_date differs from CSV, so analytics legitimately differ).
  const xmlOracle = await getJson(fx('/tests/engine/artifacts/xml_oracle.json'))
  const xmlCompare: Record<string, CompareStats> = {}
  for (const [name, e, a] of [['metadata', xmlOracle.metadata, xmlRun.metadata], ['orders', xmlOracle.orders, xmlRun.orders], ['deals', xmlOracle.deals, xmlRun.deals], ['trades', xmlOracle.trades, xmlRun.trades], ['analytics', xmlOracle.analytics, xmlRun.analytics]] as [string, unknown, unknown][]) {
    xmlCompare[name] = compareDeep(e, a)
    check(`xml parity vs Python oracle: ${name}`, xmlCompare[name].totalDiffs === 0, `diffs=${xmlCompare[name].totalDiffs} tol=${xmlCompare[name].toleranceDiffs} maxDelta=${xmlCompare[name].maxDelta}`)
  }
  result.cases.xml.compare = { oracle: xmlCompare, trades_vs_stored_csv: xmlVsCsvTrades }

  // ---------------- XML child-field variant (attributes optional; position_id present) ----------------
  const childXml = '<report><orders><order><ticket>10</ticket><open_time>2024-01-02 10:00:00</open_time><symbol>XAUUSD</symbol><type>buy</type><volume>1</volume><price>2000</price><state>filled</state><comment>TN Storm</comment></order></orders><deals><deal><time>2024-01-02 10:00:00</time><deal>1</deal><symbol>XAUUSD</symbol><type>buy</type><direction>in</direction><volume>1</volume><price>2000</price><order>10</order><comment>TN Storm</comment><position_id>5</position_id></deal><deal><time>2024-01-02 11:00:00</time><deal>2</deal><symbol>XAUUSD</symbol><type>sell</type><direction>out</direction><volume>1</volume><price>2010</price><order>11</order><profit>1000</profit><balance>11000</balance><comment>tp 2010</comment><position_id>5</position_id></deal></deals></report>'
  const childRun = await buildRunFromFile('child_fields.xml', new TextEncoder().encode(childXml).buffer as ArrayBuffer)
  check('xml child fields: parses order/deal elements', childRun.trades.length === 1 && childRun.orders.length === 1 && childRun.deals.length === 2, `trades=${childRun.trades.length} orders=${childRun.orders.length} deals=${childRun.deals.length}`)
  check('xml child fields: trade values + position_id', childRun.trades[0]?.net_profit === 1000 && childRun.trades[0]?.model === 'Storm' && childRun.trades[0]?.exit_reason === 'Take Profit' && childRun.deals[0]?.position_id === '5' && childRun.analytics.diag.method === 'position_id', JSON.stringify({ net: childRun.trades[0]?.net_profit, model: childRun.trades[0]?.model, pid: childRun.deals[0]?.position_id, diag: childRun.analytics.diag }))

  // ---------------- Error handling ----------------
  const expectError = async (label: string, re: RegExp, fn: () => Promise<unknown>) => {
    try { await fn(); check(label, false, 'did not throw') } catch (err: any) { check(label, err instanceof Error && re.test(String(err.message)), String(err?.message ?? err)) }
  }
  await expectError('error: unsupported extension', /Unsupported report extension/, () => buildRunFromFile('report.pdf', new ArrayBuffer(32)))
  await expectError('error: empty bytes', /empty/i, () => buildRunFromFile('report.csv', new ArrayBuffer(0)))
  await expectError('error: html without orders/deals tables', /No MT5 Orders\/Deals tables/, () => buildRunFromFile('report.html', new TextEncoder().encode('<html><body><table><tr><td>hello</td></tr></table></body></html>').buffer as ArrayBuffer))
  await expectError('error: invalid xml', /Invalid XML/, () => buildRunFromFile('report.xml', new TextEncoder().encode('<report><deal time="x"').buffer as ArrayBuffer))
  await expectError('error: xml without deal', /XML did not contain <deal>/, () => buildRunFromFile('report.xml', new TextEncoder().encode('<report><orders/></report>').buffer as ArrayBuffer))
  await expectError('error: csv without deals', /CSV did not contain a recognizable deals table/, () => buildRunFromFile('report.csv', new TextEncoder().encode('a,b\n1,2\n').buffer as ArrayBuffer))
  await expectError('error: binary garbage html', /No MT5 Orders\/Deals tables/, () => buildRunFromFile('report.html', new Uint8Array([0x00, 0x01, 0x02, 0x03, 0xff]).buffer as ArrayBuffer))

  // ---------------- Export blobs ----------------
  const exportsOut: { kind: string; filename: string; type: string; size: number; base64: string }[] = []
  for (const kind of EXPORT_KINDS) {
    const blob = buildExportBlob(htmlRun, kind)
    const buf = new Uint8Array(await blob.arrayBuffer())
    exportsOut.push({ kind, filename: exportFilename(htmlRun.id, kind), type: blob.type, size: buf.length, base64: bytesToBase64(buf) })
    check(`export blob: ${kind} non-empty`, buf.length > 0, `${buf.length} bytes, ${blob.type}`)
    if (kind === 'workbook') check('export workbook: PK zip magic', buf[0] === 0x50 && buf[1] === 0x4b, `${buf[0]},${buf[1]}`)
    else check(`export ${kind}: UTF-8 BOM`, buf[0] === 0xef && buf[1] === 0xbb && buf[2] === 0xbf, `${buf[0]},${buf[1]},${buf[2]}`)
  }
  ;(window as any).__EXPORTS = exportsOut
  result.exportFilenames = exportsOut.map(e => e.filename)
  result.exportSize = Object.fromEntries(exportsOut.map(e => [e.kind, e.size]))
  result.durationMs = Math.round(performance.now() - started)
  result.ok = checks.every(c => c.ok)
  ;(window as any).__RESULT = result
  document.getElementById('log')!.textContent = JSON.stringify({ ok: result.ok, failed: checks.filter(c => !c.ok), durationMs: result.durationMs }, null, 2)
}

run().catch(err => {
  const e: any = err
  ;(window as any).__RESULT = { ok: false, fatal: String(e?.stack || e), checks }
  document.getElementById('log')!.textContent = String(e?.stack || e)
})

