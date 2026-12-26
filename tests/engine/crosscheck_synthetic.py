import json, sys, subprocess, os
from pathlib import Path
ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
import ingest_mt5 as ing
import pandas as pd

cases = {
 "hedge": {
  "deals": [
   {"time": "2024-01-02 10:00:00", "deal": "1", "symbol": "xauusd", "type": "buy", "direction": "in", "volume": "1.0", "price": "2000.00", "order": "10", "commission": "-5", "swap": "0", "profit": "0", "balance": "10000", "comment": "TN Storm"},
   {"time": "2024-01-02 11:00:00", "deal": "2", "symbol": "XAUUSD", "type": "sell", "direction": "out", "volume": "1.0", "price": "2010.00", "order": "11", "commission": "-5", "swap": "0.5", "profit": "1000", "balance": "10990.5", "comment": "tp 2010"}],
  "orders": [{"ticket": "10", "open_time": "2024-01-02 10:00:00", "symbol": "XAUUSD", "type": "buy limit", "volume": "1.0", "price": "2000", "sl": "1990.00", "tp": "2020.00", "close_time": "2024-01-02 10:00:00", "state": "filled", "comment": "TN Storm"}],
 },
 "position": {
  "deals": [
   {"time": "2024-01-02 10:00:00", "deal": "1", "symbol": "XAUUSD", "type": "buy", "direction": "in", "volume": "0.3", "price": "100", "order": "7", "commission": "-1", "comment": "TN Lotus", "position_id": "77"},
   {"time": "2024-01-02 10:05:00", "deal": "2", "symbol": "XAUUSD", "type": "buy", "direction": "in", "volume": "0.7", "price": "102", "order": "8", "commission": "-2", "comment": "TN Lotus", "position_id": "77"},
   {"time": "2024-01-02 11:00:00", "deal": "3", "symbol": "XAUUSD", "type": "sell", "direction": "out", "volume": "0.4", "price": "104", "order": "9", "commission": "-1", "swap": "0.25", "profit": "20", "balance": "1016", "comment": "tp 104", "position_id": "77"},
   {"time": "2024-01-02 11:30:00", "deal": "4", "symbol": "XAUUSD", "type": "sell", "direction": "out", "volume": "0.6", "price": "106", "order": "10", "commission": "-1", "swap": "0.5", "profit": "80", "balance": "1094", "comment": "sl 102", "position_id": "77"}],
  "orders": [{"ticket": "7", "symbol": "XAUUSD", "sl": "98", "tp": "110"}],
 },
 "fifo": {
  "deals": [
   {"time": "2024-01-02 10:00:00", "deal": "1", "symbol": "XAUUSD", "type": "buy", "direction": "in", "volume": "0.3", "price": "2000", "order": "20", "commission": "-1", "comment": "TN Storm"},
   {"time": "2024-01-02 10:01:00", "deal": "2", "symbol": "XAUUSD", "type": "buy", "direction": "in", "volume": "0.7", "price": "2002", "order": "21", "commission": "-1", "comment": "TN Blade"},
   {"time": "2024-01-02 11:00:00", "deal": "3", "symbol": "XAUUSD", "type": "sell", "direction": "out", "volume": "1.0", "price": "2005", "order": "22", "commission": "-2", "swap": "0.1", "profit": "600", "balance": "10596.1", "comment": "close all"}],
  "orders": [],
 },
 "analytics": {
  "deals": [
   {"time": "2024-01-02 10:00:00", "deal": "1", "symbol": "XAUUSD", "type": "buy", "direction": "in", "volume": "1.0", "price": "2000.00", "order": "10", "comment": "TN Storm"},
   {"time": "2024-01-02 11:00:00", "deal": "2", "symbol": "XAUUSD", "type": "sell", "direction": "out", "volume": "1.0", "price": "2010.00", "order": "11", "profit": "1000", "swap": "0", "commission": "0", "balance": "11000", "comment": "tp 2010"},
   {"time": "2024-02-05 10:00:00", "deal": "3", "symbol": "XAUUSD", "type": "buy", "direction": "in", "volume": "0.5", "price": "2020.00", "order": "12", "comment": "TN Storm"},
   {"time": "2024-02-05 10:30:00", "deal": "4", "symbol": "XAUUSD", "type": "sell", "direction": "out", "volume": "0.5", "price": "2015.00", "order": "13", "profit": "-250", "swap": "0", "commission": "0", "balance": "10750", "comment": "sl 2015"}],
  "orders": [{"ticket": "10", "symbol": "XAUUSD", "sl": "1990", "tp": "2020"}, {"ticket": "12", "symbol": "XAUUSD", "sl": "2015", "tp": "2040"}],
 },
}
path = ROOT / "tests" / "engine" / "_synthetic_cases.json"
path.write_text(json.dumps(cases), encoding="utf-8")
node_script = ROOT / "tests" / "engine" / "_xcheck.ts"
node_script.write_text("""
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
""", encoding="utf-8")
subprocess.run(["node", str(node_script)], check=True, cwd=ROOT)
ts_out = json.loads((ROOT / "tests" / "engine" / "_ts_out.json").read_text(encoding="utf-8"))
def py_reconstruct(recs, orders):
    d = ing.normalize_deals(pd.DataFrame(recs))
    o = ing.normalize_orders(pd.DataFrame(orders))
    trades, diag = ing.reconstruct_trades(d, o)
    return trades, diag
def plain(x): return json.loads(json.dumps(x, default=str))
fail = 0
for name, c in cases.items():
    trades, diag = py_reconstruct(c["deals"], c["orders"])
    ref = {"trades": plain(trades), "diag": plain(diag)}
    if name == "analytics":
        meta = {"initial_deposit": 10000.0, "from_date": "2024-01-02", "to_date": "2024-02-29"}
        d = ing.normalize_deals(pd.DataFrame(c["deals"])); o = ing.normalize_orders(pd.DataFrame(c["orders"]))
        odj, ddj = ing._orders_json(o), ing._deals_json(d)
        ref["analytics"] = plain(ing.build_analytics(meta, odj, ddj, trades, diag))
    got = ts_out[name]
    if got == ref:
        print("MATCH", name, "trades", len(got["trades"]), "method", got["diag"]["method"])
    else:
        fail += 1
        print("MISMATCH", name)
        def diff(a, b, p="$", out=[]):
            if isinstance(a, dict) and isinstance(b, dict):
                for k in sorted(set(a)|set(b)):
                    if k not in a or k not in b: out.append((p+"."+k, a.get(k, "<missing>"), b.get(k, "<missing>")))
                    else: diff(a[k], b[k], p+"."+k, out)
            elif isinstance(a, list) and isinstance(b, list):
                if len(a)!=len(b): out.append((p+".length", len(a), len(b)))
                for i,(x,y) in enumerate(zip(a,b)): diff(x,y,f"{p}[{i}]", out)
            elif a != b: out.append((p, a, b))
            return out
        ds = diff(ref, got)
        for d in ds[:25]: print("  ", d)
        print("  total diffs", len(ds))
print("SYNTHETIC_CROSSCHECK", "PASS" if fail == 0 else "FAIL")
sys.exit(1 if fail else 0)
