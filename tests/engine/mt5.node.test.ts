// Node-native tests for the pure half of the browser MT5 port (no DOMParser needed).
// Run: node --test tests/engine/mt5.node.test.ts
import test from 'node:test'
import assert from 'node:assert/strict'
import {
  clean, num, pyRound, parseTimestamp, isoFromMs, slugify, guessDelimiter, parseDelimited,
  normalizeDeals, normalizeOrders, reconstructTrades, parseCsvReport, buildAnalytics,
} from '../../src/engine/mt5.ts'

test('clean collapses whitespace and turns NaN into empty text', () => {
  assert.equal(clean('  a \n b  c '), 'a b c')
  assert.equal(clean(null), '')
  assert.equal(clean(Number.NaN), '')
  assert.equal(clean('\u00a0x\u00a0'), 'x')
})

test('num mirrors the Python number reader', () => {
  assert.equal(num('10 000.00'), 10000)
  assert.equal(num('10 000.00 USD'), null) // trailing currency text makes float() fail in the backend too
  assert.equal(num('−213.00'), -213)
  assert.equal(num('–1,234.5'), -1234.5)
  assert.equal(num('  '), null)
  assert.equal(num('-'), null)
  assert.equal(num('n/a'), null)
  assert.equal(num('abc'), null)
  assert.equal(num(42), 42)
  assert.equal(num(null), null)
})

test('pyRound matches Python round() on binary-float ties', () => {
  const cases: [number, number, number][] = [
    [2.675, 2, 2.67], [0.125, 2, 0.12], [1.005, 2, 1], [-2.675, 2, -2.67], [1234.565, 2, 1234.57],
    [0.135, 2, 0.14], [1.0049999999, 2, 1], [2.5, 0, 2], [3.5, 0, 4], [-0.125, 2, -0.12],
    [870322.9849999999, 2, 870322.98], [10000, 2, 10000], [2.675, 1, 2.7], [1234.565, 3, 1234.565],
  ]
  for (const [x, nd, want] of cases) assert.equal(pyRound(x, nd), want, `round(${x}, ${nd})`)
  assert.ok(Number.isNaN(pyRound(Number.NaN, 2)))
})

test('report timestamps are parsed as naive wall time and formatted like pandas isoformat', () => {
  assert.equal(isoFromMs(parseTimestamp('2023.01.03 01:00:00')), '2023-01-03 01:00:00')
  assert.equal(parseTimestamp('2023-01-03 01:00:00'), Date.UTC(2023, 0, 3, 1))
  assert.equal(isoFromMs(parseTimestamp('2023-01-03')), '2023-01-03 00:00:00')
  assert.equal(parseTimestamp(''), null)
  assert.equal(parseTimestamp('not a date'), null)
  assert.equal(parseTimestamp('2023-02-30 00:00:00'), null)
  assert.equal(isoFromMs(null), null)
})

test('slugify produces ASCII-safe run ids', () => {
  assert.equal(slugify('TN_Master / Rebuild__v1.11 -- sample'), 'tn-master-rebuild-v1-11-sample')
  assert.equal(slugify('...'), 'backtest')
  assert.match(slugify('Équipe测试'), /^[a-z0-9-]+$/)
})

test('CSV reader detects delimiters and honours quotes', () => {
  assert.equal(guessDelimiter('a;b;c\n1;2;3'), ';')
  assert.equal(guessDelimiter('a\tb\tc\n1\t2\t3'), '\t')
  assert.equal(guessDelimiter('a|b|c\n1|2|3'), '|')
  assert.deepEqual(parseDelimited('a,b\r\n"x ""y""",2\r\n"multi\nline",3\r\n', ','), [['a', 'b'], ['x "y"', '2'], ['multi\nline', '3']])
  assert.deepEqual(parseDelimited('a,b,\n1,2,3\n', ','), [['a', 'b', ''], ['1', '2', '3']])
})

const csv = [
  'Orders',
  'open_time;ticket;symbol;type;volume;price;sl;tp;close_time;state;comment',
  '2024-01-02 10:00:00;10;XAUUSD;buy;1.0;2000.00;1990.00;2020.00;2024-01-02 10:00:00;filled;TN Storm',
  '',
  'Deals',
  'time;deal;symbol;type;direction;volume;price;order;commission;swap;profit;balance;comment',
  '2024-01-02 10:00:00;1;XAUUSD;buy;in;1.0;2000.00;10;0;0;0;10000.00;TN Storm',
  '2024-01-02 11:00:00;2;XAUUSD;sell;out;1.0;2010.00;11;0;0;1000.00;11000.00;tp 2010',
].join('\r\n')

test('CSV with Orders + Deals sections normalizes like the backend', () => {
  const parsed = parseCsvReport(csv, 'semi_report')
  assert.equal(parsed.format, 'csv')
  assert.equal(parsed.deals.length, 2)
  assert.equal(parsed.orders.length, 1)
  assert.equal(parsed.meta.strategy, 'semi_report')
  assert.equal(parsed.meta.symbol, 'XAUUSD')
  assert.equal(parsed.meta.timeframe, 'M1')
  assert.equal(parsed.meta.modeling_quality, 'CSV deal import')
  assert.equal(parsed.meta.from_date, '2024-01-02')
  assert.equal(parsed.meta.to_date, '2024-01-02')
  assert.equal(parsed.meta.initial_deposit, 10000)
  assert.equal(parsed.deals[0].symbol, 'XAUUSD')
  assert.equal(parsed.deals[0].type, 'buy')
  assert.equal(parsed.deals[0].direction, 'in')
  assert.equal(parsed.deals[0].model, 'Storm')
  assert.equal(parsed.deals[1].model, null)
  assert.equal(parsed.orders[0].type, 'buy')
  assert.equal(parsed.orders[0].state, 'filled')
  assert.equal(parsed.orders[0].symbol, 'XAUUSD')
})

test('lone deals export with tabs is recognized without an Orders section', () => {
  const tsv = [
    'time\tdeal\tsymbol\ttype\tdirection\tvolume\tprice\torder\tcommission\tswap\tprofit\tbalance\tcomment',
    '2024-01-02 10:00:00\t1\tXAUUSD\tbuy\tin\t1\t2000\t10\t0\t0\t0\t10000\tTN Storm',
    '2024-01-02 11:00:00\t2\tXAUUSD\tsell\tout\t1\t2010\t11\t0\t0\t1000\t11000\ttp 2010',
  ].join('\n')
  const parsed = parseCsvReport(tsv, 'deals_only')
  assert.equal(parsed.deals.length, 2)
  assert.equal(parsed.orders.length, 0)
  assert.equal(parsed.meta.symbol, 'XAUUSD')
})

test('CSV metadata key=value rows are applied when present', () => {
  const text = [
    'strategy|My EA', 'deposit|2500', 'leverage|1:500', 'Deals',
    'time|deal|symbol|type|direction|volume|price|order|commission|swap|profit|balance|comment',
    '2024-01-02 10:00:00|1|XAUUSD|buy|in|1|2000|10|0|0|0|10000|TN Storm',
  ].join('\n')
  const parsed = parseCsvReport(text, 'meta')
  assert.equal(parsed.meta.strategy, 'My EA')
  assert.equal(parsed.meta.initial_deposit, 2500)
  assert.equal(parsed.meta.leverage, '1:500')
  assert.equal(parsed.deals.length, 1)
})

test('hedging profit match pairs entry and exit and derives every trade field', () => {
  const deals = normalizeDeals([
    { time: '2024-01-02 10:00:00', deal: '1', symbol: 'xauusd', type: 'buy', direction: 'in', volume: '1.0', price: '2000.00', order: '10', commission: '-5', swap: '0', profit: '0', balance: '10000', comment: 'TN Storm' },
    { time: '2024-01-02 11:00:00', deal: '2', symbol: 'XAUUSD', type: 'sell', direction: 'out', volume: '1.0', price: '2010.00', order: '11', commission: '-5', swap: '0.5', profit: '1000', balance: '10990.5', comment: 'tp 2010' },
  ])
  const orders = normalizeOrders([{ ticket: '10', open_time: '2024-01-02 10:00:00', symbol: 'XAUUSD', type: 'buy limit', volume: '1.0', price: '2000', sl: '1990.00', tp: '2020.00', close_time: '2024-01-02 10:00:00', state: 'filled', comment: 'TN Storm' }])
  const { trades, diag } = reconstructTrades(deals, orders)
  assert.equal(diag.method, 'hedging_profit_match')
  assert.equal(diag.input_deals, 2)
  assert.equal(diag.closed_trades, 1)
  assert.equal(diag.point, 0.1) // integer prices -> one inferred digit (same as the backend)
  assert.equal(diag.pip_size, 1)
  assert.equal(trades.length, 1)
  assert.deepEqual(trades[0], {
    ticket: '10', open_deal: '1', close_deal: '2', open_time: '2024-01-02 10:00:00', close_time: '2024-01-02 11:00:00',
    symbol: 'XAUUSD', side: 'buy', type: 'BUY', volume: 1, open_price: 2000, close_price: 2010,
    stop_loss: 1990, take_profit: 2020, commission: -10, swap: 0.5, profit: 1000, net_profit: 990.5,
    balance_after: 10990.5, comment: 'tp 2010', exit_reason: 'Take Profit', model: 'Storm',
    seq: 1, points: 100, pips: 10, duration_seconds: 3600, duration_minutes: 60, hour: 10, dow: 1, day_name: 'Tue', month: '2024-01', year: 2024,
  })
})

test('changing the exit comment does not leak into the model (model comes from the entry deal)', () => {
  const deals = normalizeDeals([
    { time: '2024-01-02 10:00:00', deal: '1', symbol: 'XAUUSD', type: 'buy', direction: 'in', volume: '1', price: '2000', order: '10', comment: 'TN Blade' },
    { time: '2024-01-02 11:00:00', deal: '2', symbol: 'XAUUSD', type: 'sell', direction: 'out', volume: '1', price: '2001', order: '11', profit: '100', comment: 'TN close' },
  ])
  const { trades } = reconstructTrades(deals, [])
  assert.equal(trades[0].model, 'Blade')
  assert.equal(trades[0].exit_reason, 'EA Exit')
  assert.equal(trades[0].stop_loss, null)
})

test('position_id grouping aggregates partial entries and exits', () => {
  const deals = normalizeDeals([
    { time: '2024-01-02 10:00:00', deal: '1', symbol: 'XAUUSD', type: 'buy', direction: 'in', volume: '0.3', price: '100', order: '7', commission: '-1', comment: 'TN Lotus', position_id: '77' },
    { time: '2024-01-02 10:05:00', deal: '2', symbol: 'XAUUSD', type: 'buy', direction: 'in', volume: '0.7', price: '102', order: '8', commission: '-2', comment: 'TN Lotus', position_id: '77' },
    { time: '2024-01-02 11:00:00', deal: '3', symbol: 'XAUUSD', type: 'sell', direction: 'out', volume: '0.4', price: '104', order: '9', commission: '-1', swap: '0.25', profit: '20', balance: '1016', comment: 'tp 104', position_id: '77' },
    { time: '2024-01-02 11:30:00', deal: '4', symbol: 'XAUUSD', type: 'sell', direction: 'out', volume: '0.6', price: '106', order: '10', commission: '-1', swap: '0.5', profit: '80', balance: '1094', comment: 'sl 102', position_id: '77' },
  ])
  const orders = normalizeOrders([{ ticket: '7', symbol: 'XAUUSD', sl: '98', tp: '110' }])
  assert.ok(deals[0].position_id === '77')
  const { trades, diag } = reconstructTrades(deals, orders)
  assert.equal(diag.method, 'position_id')
  assert.equal(trades.length, 1)
  const t = trades[0]
  assert.equal(t.ticket, '7')
  assert.equal(t.open_deal, '1,2')
  assert.equal(t.close_deal, '4')
  assert.equal(t.open_time, '2024-01-02 10:00:00')
  assert.equal(t.close_time, '2024-01-02 11:30:00')
  assert.equal(t.volume, 1)
  assert.equal(t.open_price, 101.4)
  assert.equal(t.close_price, 105.2)
  assert.equal(t.stop_loss, 98)
  assert.equal(t.take_profit, 110)
  assert.equal(t.commission, -5)
  assert.equal(t.swap, 0.75)
  assert.equal(t.profit, 100)
  assert.equal(t.net_profit, 95.75)
  assert.equal(t.balance_after, 1094)
  assert.equal(t.comment, 'sl 102')
  assert.equal(t.exit_reason, 'Stop Loss')
  assert.equal(t.model, 'Lotus')
  assert.equal(t.pips, 3.8)
})

test('FIFO fallback aggregates lots when no one-to-one hedge match exists', () => {
  const deals = normalizeDeals([
    { time: '2024-01-02 10:00:00', deal: '1', symbol: 'XAUUSD', type: 'buy', direction: 'in', volume: '0.3', price: '2000', order: '20', commission: '-1', comment: 'TN Storm' },
    { time: '2024-01-02 10:01:00', deal: '2', symbol: 'XAUUSD', type: 'buy', direction: 'in', volume: '0.7', price: '2002', order: '21', commission: '-1', comment: 'TN Blade' },
    { time: '2024-01-02 11:00:00', deal: '3', symbol: 'XAUUSD', type: 'sell', direction: 'out', volume: '1.0', price: '2005', order: '22', commission: '-2', swap: '0.1', profit: '600', balance: '10596.1', comment: 'close all' },
  ])
  const { trades, diag } = reconstructTrades(deals, [])
  assert.equal(diag.method, 'hedging_profit_match+fifo_fallback')
  assert.equal(trades.length, 1)
  const t = trades[0]
  assert.equal(t.ticket, '20')
  assert.equal(t.open_deal, '1,2')
  assert.equal(t.close_deal, '3')
  assert.equal(t.volume, 1)
  assert.equal(t.open_price, 2001.4)
  assert.equal(t.close_price, 2005)
  assert.equal(t.commission, -4)
  assert.equal(t.swap, 0.1)
  assert.equal(t.profit, 600)
  assert.equal(t.net_profit, 596.1)
  assert.equal(t.balance_after, 10596.1)
  assert.equal(t.model, null)
  assert.equal(t.exit_reason, 'close') // unknown first token is kept verbatim by the backend
  assert.equal(t.stop_loss, '') // the backend FIFO branch passes "" for SL/TP
  assert.equal(t.take_profit, '')
  assert.equal(t.duration_seconds, 3600)
  assert.equal(t.duration_minutes, 60)
})

test('unsupported or empty CSV input is rejected with a clear error', () => {
  assert.throws(() => parseCsvReport('nothing here\n1,2,3\n', 'x'), /CSV did not contain a recognizable deals table/)
})

test('buildAnalytics produces the backend analytics structure and headline numbers', () => {
  const deals = normalizeDeals([
    { time: '2024-01-02 10:00:00', deal: '1', symbol: 'XAUUSD', type: 'buy', direction: 'in', volume: '1.0', price: '2000.00', order: '10', comment: 'TN Storm' },
    { time: '2024-01-02 11:00:00', deal: '2', symbol: 'XAUUSD', type: 'sell', direction: 'out', volume: '1.0', price: '2010.00', order: '11', profit: '1000', swap: '0', commission: '0', balance: '11000', comment: 'tp 2010' },
    { time: '2024-02-05 10:00:00', deal: '3', symbol: 'XAUUSD', type: 'buy', direction: 'in', volume: '0.5', price: '2020.00', order: '12', comment: 'TN Storm' },
    { time: '2024-02-05 10:30:00', deal: '4', symbol: 'XAUUSD', type: 'sell', direction: 'out', volume: '0.5', price: '2015.00', order: '13', profit: '-250', swap: '0', commission: '0', balance: '10750', comment: 'sl 2015' },
  ])
  const orders = normalizeOrders([{ ticket: '10', symbol: 'XAUUSD', sl: '1990', tp: '2020' }, { ticket: '12', symbol: 'XAUUSD', sl: '2015', tp: '2040' }])
  const { trades, diag } = reconstructTrades(deals, orders)
  const meta: Record<string, any> = { initial_deposit: 10000, from_date: '2024-01-02', to_date: '2024-02-29' }
  const a = buildAnalytics(meta, trades, diag)
  for (const k of ['metrics', 'monthly', 'yearly', 'by_symbol', 'by_direction', 'by_hour', 'by_dow', 'by_duration', 'by_model', 'by_exit', 'curve', 'drawdown_episodes', 'diag']) {
    assert.ok(k in a, `missing analytics.${k}`)
  }
  assert.equal(a.metrics.total_trades, 2)
  assert.equal(a.metrics.winning_trades, 1)
  assert.equal(a.metrics.losing_trades, 1)
  assert.equal(a.metrics.net_profit, 750)
  assert.equal(a.metrics.final_balance, 10750)
  assert.equal(a.metrics.profit_factor, 4)
  assert.equal(a.metrics.gross_profit, 1000)
  assert.equal(a.metrics.gross_loss, -250)
  assert.equal(a.metrics.total_return_pct, 7.5)
  assert.equal(a.metrics.avg_pips, 2.5) // (10 + -5) / 2; integer prices infer point 0.1
  assert.equal(a.metrics.max_balance_drawdown_abs, 250)
  assert.equal(a.metrics.max_consecutive_wins, 1)
  assert.equal(a.metrics.max_consecutive_losses, 1)
  assert.equal(a.monthly.length, 2)
  assert.deepEqual(a.monthly.map((r: any) => r.month), ['2024-01', '2024-02'])
  assert.equal(a.monthly[0].net, 1000)
  assert.equal(a.monthly[1].net, -250)
  assert.equal(a.monthly[1].start_balance, 11000)
  assert.equal(a.monthly[1].end_balance, 10750)
  assert.equal(a.yearly.length, 1)
  assert.equal(a.yearly[0].year, 2024)
  assert.equal(a.yearly[0].net, 750)
  assert.equal(a.by_symbol.length, 1)
  assert.equal(a.by_symbol[0].symbol, 'XAUUSD')
  assert.equal(a.by_direction.length, 1) // both trades are buys
  assert.equal(a.by_direction[0].side, 'buy')
  assert.equal(a.by_hour.length, 24)
  assert.equal(a.by_hour[10].trades, 2)
  assert.equal(a.by_dow.length, 5)
  assert.equal(a.by_dow[0].trades, 1) // 2024-02-05 is a Monday
  assert.equal(a.by_dow[1].trades, 1) // 2024-01-02 is a Tuesday
  assert.equal(a.by_duration.length, 5)
  assert.equal(a.by_duration[0].bucket, '<5m')
  assert.equal(a.by_duration[0].trades, 0)
  assert.equal(a.by_duration[1].trades, 1)
  assert.equal(a.by_duration[2].trades, 1)
  assert.equal(a.by_model.length, 1)
  assert.equal(a.by_model[0].model, 'Storm')
  assert.equal(a.by_exit.length, 2)
  assert.deepEqual(a.by_exit.map((r: any) => r.reason).sort(), ['Stop Loss', 'Take Profit'])
  assert.equal(a.curve.length, 3)
  assert.equal(a.curve[0].balance, 10000)
  assert.equal(a.curve[0].time, '2024-01-02 00:00:00')
  assert.equal(a.curve[2].balance, 10750)
  assert.equal(a.diag.closed_trades, 2)
  assert.equal(a.drawdown_episodes, a.metrics.drawdown_episodes)
})

test('buildAnalytics returns {empty:true} for no trades like the backend', () => {
  assert.deepEqual(buildAnalytics({ initial_deposit: 10000 }, [], { method: 'x', input_deals: 0, closed_trades: 0, pip_size: 0.1, point: 0.01 }), { empty: true })
})
