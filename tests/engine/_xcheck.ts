
import { readFileSync, writeFileSync } from 'node:fs'
import { normalizeDeals, normalizeOrders, reconstructTrades, buildAnalytics } from '../../src/engine/mt5.ts'
const cases = JSON.parse(readFileSync(new URL('./_synthetic_cases.json', import.meta.url), 'utf8'))
const out: any = {}
for (const [name, c] of Object.entries<any>(cases)) {
  const deals = normalizeDeals(c.deals), orders = normalizeOrders(c.orders)
  const { trades, diag } = reconstructTrades(deals, orders)
  out[name] = { trades, diag }
  if (name === 'analytics') out[name].analytics = buildAnalytics({ initial_deposit: 10000, from_date: '2024-01-02', to_date: '2024-02-29' }, trades, diag)
}
writeFileSync(new URL('./_ts_out.json', import.meta.url), JSON.stringify(out))
