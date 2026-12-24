#!/usr/bin/env python3
"""Local-first MT5 Strategy Tester report ingestion.

Usage:
    python ingest_mt5.py path/to/report.htm [--name "Friendly name"]
    python ingest_mt5.py --rescan

Supports the HTML/HTM Strategy Tester report exported by MT5 (the primary
format used by this project), flexible CSV deal exports/report tables, and
XML composed of <order>/<deal> elements.  Parsed trades, orders and deals are
stored in SQLite at data/backtests.sqlite and mirrored to data/backtests/*.json.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import sys
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import numpy as np
import pandas as pd
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
REPORT_DIR = ROOT / "mt5_reports"
DATA_DIR = ROOT / "data"
JSON_DIR = DATA_DIR / "backtests"
DB_PATH = DATA_DIR / "backtests.sqlite"
EXPORT_DIR = ROOT / "exports"

SUPPORTED = {".htm", ".html", ".xml", ".csv"}


def clean(v: Any) -> str:
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except Exception:
        pass
    return re.sub(r"\s+", " ", str(v)).strip()


def num(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float, np.floating, np.integer)):
        try:
            f = float(v)
            return None if math.isnan(f) else f
        except Exception:
            return None
    s = clean(v).replace("\u00a0", " ").replace("−", "-").replace("–", "-")
    s = s.replace(" ", "").replace(",", "")
    if s in {"", "-", "n/a", "N/A"}:
        return None
    try:
        f = float(s)
        return None if math.isnan(f) else f
    except Exception:
        return None


def dt(v: Any):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return pd.NaT
    if isinstance(v, (pd.Timestamp, datetime)):
        return pd.Timestamp(v)
    s = clean(v).replace(".", "-")
    try:
        return pd.Timestamp(s)
    except Exception:
        return pd.NaT


def iso(v: Any) -> str | None:
    t = pd.Timestamp(v)
    return None if pd.isna(t) else t.isoformat(sep=" ")


def read_text(path: Path) -> str:
    b = path.read_bytes()
    if b[:2] in (b"\xff\xfe", b"\xfe\xff") or b.count(b"\x00") > max(20, len(b) // 10):
        for enc in ("utf-16", "utf-16-le", "utf-16-be"):
            try:
                return b.decode(enc).replace("\x00", "")
            except Exception:
                pass
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return b.decode(enc)
        except Exception:
            pass
    return b.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Deal / order schemas
# ---------------------------------------------------------------------------
DEAL_ALIASES = {
    "time": "time", "date": "time", "closed": "time",
    "deal": "deal", "deal_id": "deal", "dealid": "deal", "id": "deal",
    "symbol": "symbol", "pair": "symbol", "instrument": "symbol",
    "type": "type", "side": "type",
    "direction": "direction", "entry": "direction", "inout": "direction",
    "volume": "volume", "lots": "volume", "size": "volume",
    "price": "price", "fill_price": "price",
    "order": "order", "order_id": "order", "orderid": "order", "ticket": "order",
    "commission": "commission", "comm": "commission",
    "swap": "swap", "rollover": "swap",
    "profit": "profit", "pnl": "profit", "p/l": "profit",
    "balance": "balance",
    "comment": "comment", "remarks": "comment", "reason": "comment",
    "position": "position_id", "position_id": "position_id", "positionid": "position_id",
    "magic": "magic", "symbol_digits": "digits",
}
ORDER_ALIASES = {
    "open_time": "open_time", "opentime": "open_time", "open": "open_time",
    "time_setup": "open_time", "time": "open_time", "date": "open_time",
    "ticket": "ticket", "order": "ticket", "order_id": "ticket",
    "symbol": "symbol", "pair": "symbol",
    "type": "type", "ordertype": "type",
    "volume": "volume", "lots": "volume", "volume_current": "volume",
    "price": "price", "open_price": "price", "price_open": "price",
    "sl": "sl", "stop_loss": "sl", "stoploss": "sl",
    "tp": "tp", "take_profit": "tp", "takeprofit": "tp",
    "close_time": "close_time", "closetime": "close_time",
    "state": "state", "status": "state", "comment": "comment",
}


def _norm_columns(df: pd.DataFrame, aliases: dict[str, str]) -> pd.DataFrame:
    ren: dict[str, str] = {}
    for c in df.columns:
        key = re.sub(r"[^a-z0-9_]+", "_", clean(c).lower()).strip("_")
        key = aliases.get(key, key)
        if key in ren.values():
            continue
        ren[c] = key
    out = df.rename(columns=ren).copy()
    return out


def normalize_deals(df: pd.DataFrame) -> pd.DataFrame:
    df = _norm_columns(df, DEAL_ALIASES)
    for c in ["time", "symbol", "type", "direction", "comment"]:
        if c not in df.columns:
            df[c] = ""
    for c in ["deal", "order", "volume", "price", "commission", "swap", "profit", "balance"]:
        if c not in df.columns:
            df[c] = np.nan
        df[c] = pd.to_numeric(df[c].astype(str).str.replace(" ", "").str.replace(",", ""), errors="coerce")
    if "position_id" in df.columns:
        df["position_id"] = df["position_id"].astype(str).str.replace(r"\.0$", "", regex=True)
        df.loc[df["position_id"].isin(["", "nan", "None"]), "position_id"] = np.nan
    df["time"] = df["time"].map(dt)
    df["symbol"] = df["symbol"].fillna("").astype(str).str.upper().str.strip()
    df["type"] = df["type"].fillna("").astype(str).str.lower().str.strip()
    df["direction"] = df["direction"].fillna("").astype(str).str.lower().str.strip()
    df["comment"] = df["comment"].fillna("").astype(str)
    df = df[df["time"].notna() | (df["direction"].isin(["in", "out"]))].copy()
    df = df.sort_values(["time", "deal"], kind="stable").reset_index(drop=True)
    df["model"] = df["comment"].str.extract(r"^TN\s+(\w+)")[0]
    return df


def normalize_orders(df: pd.DataFrame) -> pd.DataFrame:
    df = _norm_columns(df, ORDER_ALIASES)
    for c in ["open_time", "close_time"]:
        if c not in df.columns:
            df[c] = np.nan
        df[c] = df[c].map(dt)
    for c in ["ticket", "volume", "price", "sl", "tp"]:
        if c not in df.columns:
            df[c] = np.nan
        df[c] = pd.to_numeric(df[c].astype(str).str.replace(" ", "").str.replace(",", ""), errors="coerce")
    for c in ["symbol", "type", "state", "comment"]:
        if c not in df.columns:
            df[c] = ""
        df[c] = df[c].fillna("").astype(str)
    df["symbol"] = df["symbol"].str.upper().str.strip()
    df["type"] = df["type"].str.lower().str.strip()
    df["state"] = df["state"].str.lower().str.strip()
    return df.reset_index(drop=True)


# ---------------------------------------------------------------------------
# HTML parser — native MT5 Strategy Tester report
# ---------------------------------------------------------------------------
def _table_rows(tb) -> list[list[str]]:
    rows = []
    for tr in tb.find_all("tr"):
        row = [clean(c.get_text(" ", strip=True)) for c in tr.find_all(["td", "th"])]
        if any(row):
            rows.append(row)
    return rows


def parse_html_report(path: Path) -> dict[str, Any]:
    text = read_text(path)
    soup = BeautifulSoup(text, "lxml")
    chosen = None
    for tb in soup.find_all("table"):
        rows = _table_rows(tb)
        if any(r and r[0] == "Orders" for r in rows) and any(r and r[0] == "Deals" for r in rows):
            chosen = rows
            break
    if chosen is None:
        raise ValueError("No MT5 Orders/Deals tables found in HTML report")
    start_orders = next(i for i, r in enumerate(chosen) if r and r[0] == "Orders")
    start_deals = next(i for i, r in enumerate(chosen) if r and r[0] == "Deals")
    order_rows = chosen[start_orders + 2:start_deals]
    deal_rows = chosen[start_deals + 2:]
    # Drop possible trailing total rows / empty separators
    order_rows = [r for r in order_rows if r and re.match(r"^\d{4}\.", r[0] or "")]
    deal_rows = [r for r in deal_rows if r and re.match(r"^\d{4}\.", r[0] or "")]

    def rows_to_df(rows: list[list[str]], cols: list[str]) -> pd.DataFrame:
        fixed = []
        for r in rows:
            if len(r) < len(cols):
                r = r + [""] * (len(cols) - len(r))
            fixed.append(r[:len(cols)])
        return pd.DataFrame(fixed, columns=cols)

    oc = ["open_time", "ticket", "symbol", "type", "volume", "price", "sl", "tp", "close_time", "state", "comment"]
    dc = ["time", "deal", "symbol", "type", "direction", "volume", "price", "order", "commission", "swap", "profit", "balance", "comment"]
    orders = rows_to_df(order_rows, oc)
    deals = rows_to_df(deal_rows, dc)
    # volume in reports is "lots / filled"
    if "volume" in orders:
        lots = orders["volume"].astype(str).str.split("/", expand=True)
        orders["volume"] = lots[0]
    orders = normalize_orders(orders)
    deals = normalize_deals(deals)

    # Metadata / summary rows live in neighbouring tables, so use all HTML cells.
    cells = [clean(c.get_text(" ", strip=True)) for c in soup.find_all(["td", "th"])]

    def cell_after(label: str) -> str:
        for i, c in enumerate(cells):
            if c == label or c.startswith(label):
                for j in range(i + 1, min(i + 4, len(cells))):
                    if cells[j] and cells[j] != label:
                        return cells[j]
        return ""

    alltext = " ".join(soup.stripped_strings)
    meta: dict[str, Any] = {}
    m = re.search(r"Expert:\s*(.*?)\s+Symbol:\s*([^\s]+)\s+Period:\s*([^\s]+)\s*\(([^)]+)\)", alltext)
    if m:
        meta["strategy"] = clean(m.group(1))
        meta["symbol"] = clean(m.group(2)).upper()
        meta["timeframe"] = clean(m.group(3))
        rng = m.group(4)
    else:
        meta["strategy"] = cell_after("Expert:") or path.stem
        meta["symbol"] = cell_after("Symbol:") or (deals.symbol.mode().iloc[0] if len(deals) else "")
        meta["timeframe"] = cell_after("Period:") or "M1"
        rng = ""
    dates = re.findall(r"(\d{4}\.\d{2}\.\d{2})", rng)
    if len(dates) >= 2:
        meta["from_date"], meta["to_date"] = [x.replace(".", "-") for x in dates[:2]]
    server = re.search(r"(.+?)\s*\(Build\s*(\d+)\)", alltext[:600])
    if server:
        meta["broker_server"] = clean(server.group(1)).replace("Strategy Tester Report", "").strip()
        meta["build"] = int(server.group(2))
    dep = cell_after("Initial Deposit:")
    meta["initial_deposit"] = num(dep) or 10000.0
    cm = re.search(r"\b([A-Z]{3})\b", dep)
    meta["currency"] = cm.group(1) if cm else "USD"
    meta["leverage"] = cell_after("Leverage:") or "1:1000"
    meta["history_quality"] = cell_after("History Quality:")
    meta["bars"] = num(cell_after("Bars:"))
    for lab in ["Model:", "Modelling Quality:", "Modeling Quality:"]:
        val = cell_after(lab)
        if val:
            meta["modeling_quality"] = val
            break
    if "modeling_quality" not in meta:
        mm = re.search(r"(Every tick(?: based on real ticks)?|1 minute OHLC|Open prices only)", alltext)
        # Standard MT5 Strategy Tester HTML does not print a "Model" row.
        # Do not invent a claim of real-tick modelling: leave it explicit.
        meta["modeling_quality"] = mm.group(1) if mm else "Not specified in HTML report"
    inputs = dict(re.findall(r"\b(Inp[A-Za-z0-9_]+)=([^\s<]+)", alltext))
    meta["inputs"] = inputs
    # Keep report's native summary figures for reconciliation.
    summary_labels = {
        "total_net_profit": "Total Net Profit:", "gross_profit": "Gross Profit:", "gross_loss": "Gross Loss:",
        "profit_factor": "Profit Factor:", "expected_payoff": "Expected Payoff:", "recovery_factor": "Recovery Factor:",
        "sharpe_ratio": "Sharpe Ratio:", "total_trades": "Total Trades:", "total_deals": "Total Deals:",
        "balance_dd_absolute": "Balance Drawdown Absolute:", "balance_dd_maximal": "Balance Drawdown Maximal:",
        "equity_dd_maximal": "Equity Drawdown Maximal:", "profit_trades": "Profit Trades (% of total):",
        "loss_trades": "Loss Trades (% of total):", "short_trades": "Short Trades (won %):",
        "long_trades": "Long Trades (won %):", "largest_profit_trade": "Largest profit trade:",
        "largest_loss_trade": "Largest loss trade:", "average_profit_trade": "Average profit trade:",
        "average_loss_trade": "Average loss trade:", "margin_level": "Margin Level:", "total_return": "Total Return:",
    }
    summary: dict[str, Any] = {}
    for key, lab in summary_labels.items():
        val = cell_after(lab)
        if val:
            summary[key] = val
    meta["report_summary"] = summary
    return {"meta": meta, "orders_df": orders, "deals_df": deals, "format": "mt5_html_report", "text": alltext[:800] if False else ""}


# ---------------------------------------------------------------------------
# CSV / XML adaptive parsers
# ---------------------------------------------------------------------------
def _rows_to_deals_orders(rows: list[list[str]]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Recognise MT5-style Orders / Deals sections or a lone deal export."""
    orders: list[pd.DataFrame] = []
    deals: list[pd.DataFrame] = []
    cleaned = [[clean(x) for x in r] for r in rows if any(clean(x) for x in r)]
    if not cleaned:
        return pd.DataFrame(), pd.DataFrame()
    # Try named sections
    i = 0
    while i < len(cleaned):
        title = (cleaned[i][0] if cleaned[i] else "").lower().strip()
        if title in ("orders", "deals"):
            j = i + 1
            while j < len(cleaned) and not any(x.lower() in ("time", "open_time", "ticket", "deal") for x in cleaned[j]):
                if cleaned[j] and cleaned[j][0].lower() in ("orders", "deals"):
                    break
                j += 1
            if j >= len(cleaned):
                break
            header = cleaned[j]
            body = []
            k = j + 1
            while k < len(cleaned):
                first = cleaned[k][0].lower() if cleaned[k] else ""
                if first in ("orders", "deals") or len(cleaned[k]) < max(2, len(header) // 2):
                    break
                body.append(cleaned[k])
                k += 1
            if body:
                df = pd.DataFrame(body, columns=header[:len(body[0])] if len(header) >= len(body[0]) else header)
                if title == "orders":
                    orders.append(df)
                else:
                    deals.append(df)
            i = k
            continue
        i += 1
    if deals:
        return (pd.concat(orders, ignore_index=True) if orders else pd.DataFrame(), pd.concat(deals, ignore_index=True))
    # Header-sniffing path for a plain deal CSV.
    for i, r in enumerate(cleaned):
        lowered = {re.sub(r"[^a-z0-9_]", "", x.lower()) for x in r if x}
        if ("deal" in lowered or "deal_id" in lowered or "dealid" in lowered) and ("time" in lowered or "date" in lowered):
            header = r
            body = [x for x in cleaned[i + 1:] if len(x) >= len(header) - 1 and any(re.search(r"\d", y) for y in x)]
            if body:
                return pd.DataFrame(), pd.DataFrame(body, columns=header)
    return pd.DataFrame(), pd.DataFrame()


def parse_csv_report(path: Path) -> dict[str, Any]:
    text = read_text(path)
    sample = "\n".join(text.splitlines()[:8])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except Exception:
        delimiter = max([",", ";", "\t", "|"], key=lambda d: sample.count(d))
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    odf, ddf = _rows_to_deals_orders(rows)
    if ddf.empty:
        raise ValueError("CSV did not contain a recognizable deals table")
    deals = normalize_deals(ddf)
    orders = normalize_orders(odf) if not odf.empty else pd.DataFrame(columns=["ticket", "symbol", "type", "volume", "price", "sl", "tp", "open_time", "close_time", "state", "comment"])
    meta = {"strategy": path.stem, "symbol": deals.symbol.mode().iloc[0] if len(deals) else "", "timeframe": "M1", "initial_deposit": 10000.0, "currency": "USD", "leverage": "", "modeling_quality": "CSV deal import", "history_quality": "CSV deal import", "inputs": {}}
    dates = deals.time.dropna()
    if len(dates):
        meta["from_date"] = dates.min().strftime("%Y-%m-%d")
        meta["to_date"] = dates.max().strftime("%Y-%m-%d")
    # Allow key=value metadata rows before the table.
    for r in rows[:20]:
        if len(r) >= 2 and clean(r[0]).lower() in ("expert", "strategy", "symbol", "timeframe", "deposit", "currency", "leverage", "broker"):
            k = clean(r[0]).lower()
            v = clean(r[1])
            if k == "deposit": meta["initial_deposit"] = num(v) or meta["initial_deposit"]
            elif k == "strategy": meta["strategy"] = v
            else: meta[k] = v
    return {"meta": meta, "orders_df": orders, "deals_df": deals, "format": "csv", "text": ""}


def _xml_records(root: ET.Element, names: set[str]) -> list[dict[str, str]]:
    recs = []
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower().replace("_", "").replace("-", "")
        if tag in names:
            rec: dict[str, str] = {k.lower(): v for k, v in el.attrib.items()}
            for ch in el:
                k = ch.tag.split("}")[-1].lower()
                rec[k] = clean(ch.text or ch.attrib.get("value", ""))
            if rec:
                recs.append(rec)
    return recs


def parse_xml_report(path: Path) -> dict[str, Any]:
    root = ET.fromstring(read_text(path).strip())
    deals_raw = _xml_records(root, {"deal", "dealsdeal", "historydeal", "trade"})
    orders_raw = _xml_records(root, {"order", "ordersorder", "historyorder"})
    if not deals_raw:
        raise ValueError("XML did not contain <deal> records")
    deals = normalize_deals(pd.DataFrame(deals_raw))
    orders = normalize_orders(pd.DataFrame(orders_raw)) if orders_raw else pd.DataFrame(columns=["ticket", "symbol", "type", "volume", "price", "sl", "tp", "open_time", "close_time", "state", "comment"])
    meta: dict[str, Any] = {"strategy": path.stem, "symbol": deals.symbol.mode().iloc[0] if len(deals) else "", "timeframe": "M1", "initial_deposit": 10000.0, "currency": "USD", "leverage": "", "modeling_quality": "XML deal import", "history_quality": "XML deal import", "inputs": {}}
    # Metadata can be root attributes or simple child elements.
    props = {**{k.lower(): v for k, v in root.attrib.items()}}
    for ch in list(root):
        tag = ch.tag.split("}")[-1].lower()
        if not list(ch) and ch.attrib == {} and (ch.text or "").strip():
            props[tag] = clean(ch.text)
    aliases = {"expert": "strategy", "strategy": "strategy", "strategy_name": "strategy", "symbol": "symbol", "period": "timeframe", "timeframe": "timeframe", "deposit": "initial_deposit", "initialdeposit": "initial_deposit", "initial_deposit": "initial_deposit", "currency": "currency", "leverage": "leverage", "from": "from_date", "to": "to_date", "from_date": "from_date", "to_date": "to_date", "model": "modeling_quality", "history_quality": "history_quality"}
    for k, v in props.items():
        kk = k.replace(" ", "_").replace("-", "_").lower()
        if kk in aliases:
            meta[aliases[kk]] = v
    if isinstance(meta.get("initial_deposit"), str):
        meta["initial_deposit"] = num(meta["initial_deposit"]) or 10000.0
    if not meta.get("from_date"):
        dates = deals.time.dropna()
        if len(dates):
            meta["from_date"] = dates.min().strftime("%Y-%m-%d"); meta["to_date"] = dates.max().strftime("%Y-%m-%d")
    return {"meta": meta, "orders_df": orders, "deals_df": deals, "format": "xml", "text": ""}


# ---------------------------------------------------------------------------
# Round-trip reconstruction
# ---------------------------------------------------------------------------
def _contract_size(symbol: str) -> float:
    s = symbol.upper()
    if s.startswith("XAU"): return 100.0
    if s.startswith("XAG"): return 5000.0
    if s in {"US30", "US100", "US500", "NAS100", "SPX500"}: return 1.0
    if s.startswith("BTC"): return 1.0
    return 100000.0


def _pip_and_point(trades: list[dict[str, Any]]) -> tuple[float, float]:
    # infer point from the most common number of decimal places in prices
    decs = []
    for t in trades:
        for k in ("open_price", "close_price"):
            s = f"{t.get(k):.10f}".rstrip("0")
            if "." in s:
                decs.append(len(s.split(".")[1]))
    digits = max(1, min(5, int(np.median(decs)))) if decs else 2
    point = 10 ** (-digits)
    # FX/metals convention: one pip = ten points.
    return point * 10.0, point


def reconstruct_trades(deals: pd.DataFrame, orders: pd.DataFrame|None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Pair opening and closing deals into closed round trips.

    * Preferred: use ``position_id`` when the CSV/XML provides it. This handles
      both hedging (one position id per position) and netting/partial fills.
    * HTML reports do not include position ids. For hedging reports each out
      deal closes one in-deal: match by symbol, volume, opposite operation and
      the implied entry price from the reported profit. If one-to-one matching
      is not possible, FIFO lot consumption is used (netting fallback).
    """
    orders = orders if orders is not None else pd.DataFrame()
    dd = deals[deals.direction.isin(["in", "out"])].copy().sort_values(["time", "deal"], kind="stable").reset_index(drop=True)
    orders_by_ticket: dict[str, dict[str, Any]] = {}
    if len(orders):
        for _, o in orders.iterrows():
            try:
                orders_by_ticket[str(int(o["ticket"]))] = o.to_dict()
            except Exception:
                continue
    trades: list[dict[str, Any]] = []
    method = "position_id"
    if "position_id" in dd.columns and dd["position_id"].notna().any():
        for pid, g in dd[dd.position_id.notna()].groupby("position_id", sort=False):
            ins = g[g.direction == "in"].sort_values(["time", "deal"])
            outs = g[g.direction == "out"].sort_values(["time", "deal"])
            if len(ins) == 0 or len(outs) == 0:
                continue
            _append_trade_from_groups(trades, ins, outs, orders_by_ticket, str(pid))
    else:
        # Try one-to-one profit-implied hedging match first.
        method = "hedging_profit_match"
        available = {}
        for i, r in dd[dd.direction == "in"].iterrows():
            available[i] = float(r.volume)
        used_out = 0
        for oi, out in dd[dd.direction == "out"].iterrows():
            cands = []
            for ii, vol in list(available.items()):
                if vol <= 0: continue
                inn = dd.loc[ii]
                if inn.symbol != out.symbol or inn.time > out.time: continue
                if inn.type == out.type: continue
                if abs(vol - float(out.volume)) > max(1e-7, 1e-6 * float(out.volume)): continue
                contract = _contract_size(out.symbol)
                diff = float(out.price) - float(inn.price) if inn.type == "buy" else float(inn.price) - float(out.price)
                expected = diff * float(out.volume) * contract
                if out.profit is not None and not pd.isna(out.profit):
                    score = abs(expected - float(out.profit))
                else:
                    score = 0.0
                cands.append((score, abs((out.time - inn.time).total_seconds()), ii))
            if not cands:
                continue
            cands.sort()
            ii = cands[0][2]
            inn = dd.loc[ii]
            _append_trade_single(trades, inn, out, orders_by_ticket)
            available[ii] = 0.0
            used_out += 1
        if used_out != len(dd[dd.direction == "out"]):
            # Netting / partial close fallback: consume FIFO lots for remaining outs.
            method += "+fifo_fallback"
            queues: dict[tuple[str, str], deque] = defaultdict(deque)
            used_in_idx = set()
            for i, r in dd[dd.direction == "in"].iterrows():
                queues[(r.symbol, r.type)].append([i, float(r.volume)])
            # Restart from scratch because partial aggregated trades differ.
            trades = []
            for oi, out in dd[dd.direction == "out"].iterrows():
                needed = float(out.volume)
                qkey = (out.symbol, "sell" if out.type == "buy" else "buy")
                q = queues[qkey]
                lots = []
                while needed > 1e-9 and q:
                    ii, rem = q[0]
                    take = min(needed, rem)
                    lots.append((ii, take))
                    if rem - take <= 1e-9: q.popleft()
                    else: q[0][1] = rem - take
                    needed -= take
                if abs(needed) > 1e-6:
                    continue
                # Construct one aggregated round-trip for this out deal.
                total_v = sum(x[1] for x in lots)
                entry_px = sum(float(dd.loc[i, "price"]) * v for i, v in lots) / total_v
                open_t = min(dd.loc[i, "time"] for i, _ in lots)
                ticket = str(int(dd.loc[lots[0][0], "order"])) if pd.notna(dd.loc[lots[0][0], "order"]) else ""
                commission = sum(float(dd.loc[i, "commission"] if pd.notna(dd.loc[i, "commission"]) else 0) * (v / float(dd.loc[i, "volume"])) for i, v in lots)
                commission += float(out.commission) if pd.notna(out.commission) else 0
                swap = float(out.swap) if pd.notna(out.swap) else 0
                profit = float(out.profit) if pd.notna(out.profit) else 0
                t = _trade_dict(open_t, out.time, dd.loc[lots[0][0], "symbol"], dd.loc[lots[0][0], "type"], total_v, entry_px, float(out.price), ticket, "", "", commission, swap, profit, profit + commission + swap, float(out.balance) if pd.notna(out.balance) else None, out.comment, str(out.deal), ",".join(str(int(dd.loc[i, "deal"])) for i, _ in lots), orders_by_ticket)
                trades.append(t)
    # Sort chronologically by close, add sequence and derived fields.
    trades.sort(key=lambda t: (t["close_time"] or "", t["close_deal"] or ""))
    pip_size, point = _pip_and_point(trades)
    for i, t in enumerate(trades, start=1):
        t["seq"] = i
        diff = (t["close_price"] - t["open_price"]) if t["side"] == "buy" else (t["open_price"] - t["close_price"])
        t["points"] = round(diff / point, 2) if point else None
        t["pips"] = round(diff / pip_size, 2) if pip_size else None
        open_t = pd.Timestamp(t["open_time"]); close_t = pd.Timestamp(t["close_time"])
        t["duration_seconds"] = max(0, int((close_t - open_t).total_seconds()))
        t["duration_minutes"] = round(t["duration_seconds"] / 60.0, 2)
        t["hour"] = open_t.hour
        t["dow"] = open_t.dayofweek
        t["day_name"] = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][t["dow"]]
        t["month"] = close_t.strftime("%Y-%m")
        t["year"] = close_t.year
    return trades, {"method": method, "input_deals": int(len(dd)), "closed_trades": len(trades), "pip_size": pip_size, "point": point}


def _entry_strategy_tag(comment: Any) -> str | None:
    """Return the EA strategy tag carried by an entry deal/order comment.

    HYDRA uses ``SONIC S1`` / ``GR-SWB|CODE`` style comments on the opening
    order.  MT5 replaces the exit deal comment with broker text such as
    ``sl 1979.90``, so the exit comment cannot be used for strategy grouping.
    Keep the human-readable strategy name and drop the per-order code suffix.
    """
    text = str(comment or "").strip()
    if not text:
        return None
    head = text.split("|", 1)[0].strip()
    if re.fullmatch(r"SONIC [BS][1-5]", head) or re.fullmatch(r"GR-[A-Z0-9]+", head):
        return head
    return None


def _apply_entry_strategy_tag(t: dict[str, Any], entry_comment: Any) -> None:
    """Expose the entry strategy tag in trade rows without losing exit detail."""
    tag = _entry_strategy_tag(entry_comment)
    if not tag:
        return
    t["entry_comment"] = str(entry_comment or "").strip()
    t["exit_comment"] = t.get("comment")
    t["strategy"] = tag
    t["model"] = tag
    t["comment"] = tag


def _trade_dict(open_time, close_time, symbol, side, volume, open_price, close_price, ticket, sl, tp, commission, swap, profit, net_profit, balance_after, comment, close_deal, open_deal, orders_by_ticket) -> dict[str, Any]:
    t = {
        "ticket": ticket, "open_deal": open_deal, "close_deal": close_deal,
        "open_time": iso(open_time), "close_time": iso(close_time), "symbol": symbol,
        "side": side, "type": side.upper(), "volume": round(float(volume), 4),
        "open_price": round(float(open_price), 6), "close_price": round(float(close_price), 6),
        "stop_loss": sl, "take_profit": tp,
        "commission": round(float(commission or 0), 2), "swap": round(float(swap or 0), 2),
        "profit": round(float(profit or 0), 2), "net_profit": round(float(net_profit or 0), 2),
        "balance_after": round(float(balance_after), 2) if balance_after is not None else None,
        "comment": str(comment or "").strip(),
    }
    ex = str(comment or "").split()[0] if str(comment or "").strip() else ""
    t["exit_reason"] = {"sl": "Stop Loss", "tp": "Take Profit", "TN": "EA Exit"}.get(ex, ex if ex else "Close")
    m = re.search(r"TN\s+(\w+)", str(comment or ""))
    t["model"] = m.group(1) if m else None
    return t


def _append_trade_single(trades, inn, out, orders_by_ticket):
    ticket = str(int(inn.order)) if pd.notna(inn.order) else ""
    o = orders_by_ticket.get(ticket, {})
    sl = o.get("sl") if o.get("sl") is not None and not pd.isna(o.get("sl")) else None
    tp = o.get("tp") if o.get("tp") is not None and not pd.isna(o.get("tp")) else None
    comm = (float(inn.commission) if pd.notna(inn.commission) else 0) + (float(out.commission) if pd.notna(out.commission) else 0)
    swap = float(out.swap) if pd.notna(out.swap) else 0
    profit = float(out.profit) if pd.notna(out.profit) else 0
    t = _trade_dict(inn.time, out.time, inn.symbol, inn.type, float(out.volume), float(inn.price), float(out.price), ticket,
                    sl, tp, comm, swap, profit, profit + comm + swap,
                    float(out.balance) if pd.notna(out.balance) else None, out.comment, str(int(out.deal)), str(int(inn.deal)), orders_by_ticket)
    # Model comes from the entry deal comment; the exit comment is often "TN close".
    m = re.search(r"TN\s+(\w+)", str(inn.comment or "")); t["model"] = m.group(1) if m else None
    _apply_entry_strategy_tag(t, inn.comment)
    trades.append(t)


def _append_trade_from_groups(trades, ins, outs, orders_by_ticket, pid):
    vol = float(ins.volume.sum())
    op = float((ins.price * ins.volume).sum() / vol) if vol else float(ins.price.iloc[0])
    clvol = float(outs.volume.sum())
    cp = float((outs.price * outs.volume).sum() / clvol) if clvol else float(outs.price.iloc[-1])
    ticket = str(int(ins.iloc[0].order)) if pd.notna(ins.iloc[0].order) else str(pid)
    o = orders_by_ticket.get(ticket, {})
    sl = o.get("sl") if o.get("sl") is not None and not pd.isna(o.get("sl")) else None
    tp = o.get("tp") if o.get("tp") is not None and not pd.isna(o.get("tp")) else None
    comm = float(ins.commission.fillna(0).sum()) + float(outs.commission.fillna(0).sum())
    swap = float(outs.swap.fillna(0).sum())
    profit = float(outs.profit.fillna(0).sum())
    t = _trade_dict(ins.time.min(), outs.time.max(), ins.symbol.iloc[0], ins.type.iloc[0], vol, op, cp, ticket, sl, tp,
                    comm, swap, profit, profit + comm + swap, float(outs.balance.iloc[-1]) if pd.notna(outs.balance.iloc[-1]) else None,
                    outs.comment.iloc[-1], str(int(outs.deal.iloc[-1])), ",".join(str(int(x)) for x in ins.deal), orders_by_ticket)
    m = re.search(r"TN\s+(\w+)", str(ins.comment.iloc[0] or "")); t["model"] = m.group(1) if m else None
    _apply_entry_strategy_tag(t, ins.comment.iloc[0])
    trades.append(t)


def _parse_money_pair(s: str) -> tuple[float | None, float | None]:
    if not s: return None, None
    x = clean(s).replace("\u00a0", " ").replace("−", "-").replace(",", "")
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", x.replace(" ", ""))
    a = float(nums[0]) if nums else None
    b = float(nums[1]) if len(nums) > 1 else None
    return a, b


def _parse_win_counts(s: str) -> tuple[int | None, float | None]:
    if not s: return None, None
    nums = re.findall(r"\d+(?:\.\d+)?", clean(s).replace(" ", ""))
    return (int(float(nums[0])) if nums else None, float(nums[1]) if len(nums) > 1 else None)


def _metadata_numeric(meta: dict[str, Any], keys: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    summary = meta.get("report_summary", {}) or {}
    for k, lab in keys.items():
        if lab in summary:
            out[k] = summary[lab]
    return out


def build_analytics(meta: dict[str, Any], orders: list[dict[str, Any]], deals: list[dict[str, Any]], trades: list[dict[str, Any]], diag: dict[str, Any]) -> dict[str, Any]:
    """Compute all pre-materialised metrics and chart series for one run."""
    start = float(meta.get("initial_deposit") or 10000.0)
    n = len(trades)
    if n == 0:
        return {"empty": True}
    tdf = pd.DataFrame(trades)
    tdf["open_dt"] = pd.to_datetime(tdf.open_time); tdf["close_dt"] = pd.to_datetime(tdf.close_time)
    tdf["net_profit"] = pd.to_numeric(tdf.net_profit, errors="coerce").fillna(0)
    tdf["profit"] = pd.to_numeric(tdf.profit, errors="coerce").fillna(0)
    tdf["volume"] = pd.to_numeric(tdf.volume, errors="coerce").fillna(0)
    tdf["pips"] = pd.to_numeric(tdf.pips, errors="coerce").fillna(0)
    # Running balance after each close; initial point.
    balances = tdf.balance_after.astype(float).tolist()
    times = tdf.close_dt.tolist()
    first_dt = pd.to_datetime(meta.get("from_date") or tdf.open_dt.min())
    last_dt = tdf.close_dt.max()
    days = max(1.0, (last_dt - first_dt).total_seconds() / 86400.0)
    years = days / 365.25
    net = float(tdf.net_profit.sum())
    wins = tdf.net_profit > 0
    losses = tdf.net_profit < 0
    gross_p = float(tdf.loc[wins, "net_profit"].sum())
    gross_l = float(tdf.loc[losses, "net_profit"].sum())
    avgwin = float(tdf.loc[wins, "net_profit"].mean()) if wins.any() else 0.0
    avgloss = float(tdf.loc[losses, "net_profit"].mean()) if losses.any() else 0.0
    pf = gross_p / abs(gross_l) if gross_l else None
    # Balance drawdown curve.
    b = np.array([start] + balances, dtype=float)
    peak = np.maximum.accumulate(b)
    dd = b - peak
    ddpct = dd / np.where(peak == 0, np.nan, peak) * 100.0
    trough_idx = int(np.argmin(dd))
    maxdd_abs = float(-dd[trough_idx])
    maxdd_pct_at_trough = float(-ddpct[trough_idx])
    deepest_pct = float(-np.nanmin(ddpct))
    # Equity path at deal-close timestamps. Intratrade floating is not present in HTML; this is marked-to-market at closes.
    eq = b.copy()
    # Drawdown episodes from balance peaks.
    episodes = []
    peak_idx = 0
    cur_trough = 0
    for i in range(1, len(b)):
        if b[i] >= peak[i - 1]:
            if i - 1 > peak_idx and b[cur_trough] < b[peak_idx]:
                episodes.append((peak_idx, cur_trough, i))
            peak_idx = i
            cur_trough = i
        elif b[i] < b[cur_trough]:
            cur_trough = i
    if cur_trough > peak_idx and b[cur_trough] < b[peak_idx]:
        episodes.append((peak_idx, cur_trough, len(b) - 1))
    curve_times = [first_dt] + times
    dd_eps = []
    for ps, ts, reci in episodes:
        recovered = bool(b[reci] >= b[ps] and reci < len(b) - 1 or (reci == len(b) - 1 and b[reci] >= b[ps]))
        dur_s = max(0.0, (pd.Timestamp(curve_times[reci]) - pd.Timestamp(curve_times[ps])).total_seconds()) if reci < len(curve_times) else 0.0
        dd_eps.append({"peak_index": ps, "trough_index": ts, "recovery_index": reci, "peak": float(b[ps]), "trough": float(b[ts]),
                       "depth_abs": float(b[ts] - b[ps]), "depth_pct": float((b[ts] / b[ps] - 1) * 100) if b[ps] else 0.0,
                       "peak_time": iso(curve_times[ps]), "trough_time": iso(curve_times[ts]), "recovery_time": iso(curve_times[reci]),
                       "duration_days": round(dur_s / 86400.0, 2), "duration_trades": int(reci - ps), "recovered": recovered})
    longest_ep = max(dd_eps, key=lambda e: e["duration_days"], default=None)
    avg_dd = float(dd[dd < 0].mean()) if (dd < 0).any() else 0.0
    avg_dd_pct = float(ddpct[dpct_mask].mean()) if (dpct_mask := (ddpct < 0)).any() else 0.0
    # Trade returns relative to equity immediately before the trade.
    prev_balances = np.array([start] + balances[:-1], dtype=float)
    returns = tdf.net_profit.to_numpy(dtype=float) / prev_balances
    returns = returns[np.isfinite(returns)]
    mean_ret = float(np.mean(returns)) if len(returns) else 0.0
    std_ret = float(np.std(returns, ddof=1)) if len(returns) > 1 else 0.0
    downside = np.minimum(returns, 0.0)
    downside_dev = float(np.sqrt(np.mean(downside ** 2))) if len(returns) else 0.0
    trades_per_year = n / years if years > 0 else 0.0
    sharpe_calc = (mean_ret / std_ret * math.sqrt(trades_per_year)) if std_ret > 0 else None
    sortino = (mean_ret / downside_dev * math.sqrt(trades_per_year)) if downside_dev > 0 else None
    cagr = ((balances[-1] / start) ** (1.0 / years) - 1.0) * 100.0 if years > 0 and balances[-1] > 0 and start > 0 else None
    # streaks
    bestw = bestl = cw = cl = 0
    for w in wins.tolist():
        if w: cw += 1; cl = 0
        else: cl += 1; cw = 0
        bestw = max(bestw, cw); bestl = max(bestl, cl)
    best_win_streak_usd = best_loss_streak_usd = cur_w = cur_l = 0.0
    for val in tdf.net_profit:
        if val > 0: cur_w += val; cur_l = 0
        elif val < 0: cur_l += val; cur_w = 0
        else: cur_w = cur_l = 0
        best_win_streak_usd = max(best_win_streak_usd, cur_w); best_loss_streak_usd = min(best_loss_streak_usd, cur_l)
    # Run-test Z score.
    W = int(wins.sum()); L = int(losses.sum()); k = W + L
    if k > 1 and W > 0 and L > 0:
        runs = 1 + int((wins.astype(int).diff().fillna(0) != 0).sum())
        exp_runs = 1 + 2 * W * L / k
        var_runs = (2 * W * L * (2 * W * L - k)) / (k * k * (k - 1))
        zscore = (runs - exp_runs) / math.sqrt(var_runs) if var_runs > 0 else None
    else:
        runs = None; exp_runs = None; zscore = None
    # AHPR / GHPR (per-trade holding-period returns).
    growth = 1.0 + returns
    ahpr = float(np.mean(growth)) if len(growth) else None
    ghpr = float(np.exp(np.mean(np.log(growth[growth > 0])))) if (growth > 0).any() and len(growth) else None
    # Calendar monthly returns.
    by_month = tdf.assign(_ym=tdf.close_dt.dt.to_period("M")).groupby("_ym")
    monthly_rows = []
    running = start
    all_months = pd.period_range(tdf.close_dt.min().to_period("M"), tdf.close_dt.max().to_period("M"), freq="M")
    for m in all_months:
        g = by_month.get_group(m) if m in by_month.groups else None
        netm = float(g.net_profit.sum()) if g is not None else 0.0
        sbal = running; running = running + netm
        monthly_rows.append({"month": str(m), "net": round(netm, 2), "return_pct": round(netm / sbal * 100.0, 2) if sbal else 0.0,
                             "trades": int(len(g)) if g is not None else 0, "wins": int((g.net_profit > 0).sum()) if g is not None else 0,
                             "win_rate": round(float((g.net_profit > 0).mean() * 100.0), 2) if g is not None else 0.0,
                             "start_balance": round(sbal, 2), "end_balance": round(running, 2)})
    yearly_rows = []
    for y in sorted(tdf.close_dt.dt.year.unique()):
        gy = tdf[tdf.close_dt.dt.year == y]
        sy = float(gy.iloc[0].balance_after - gy.iloc[0].net_profit) if len(gy) else running
        netm = float(gy.net_profit.sum())
        yearly_rows.append({"year": int(y), "net": round(netm, 2), "return_pct": round(netm / sy * 100.0, 2) if sy else 0.0,
                            "trades": int(len(gy)), "win_rate": round(float((gy.net_profit > 0).mean() * 100.0), 2),
                            "profit_factor": round(float(gy.net_profit[gy.net_profit > 0].sum() / abs(gy.net_profit[gy.net_profit < 0].sum())), 2) if (gy.net_profit < 0).any() else None,
                            "end_balance": round(float(gy.iloc[-1].balance_after), 2)})
    # Breakdown dimensions.
    def agg_frame(g: pd.DataFrame) -> dict[str, Any]:
        gp = float(g.net_profit[g.net_profit > 0].sum()); gl = float(g.net_profit[g.net_profit < 0].sum())
        return {"trades": int(len(g)), "wins": int((g.net_profit > 0).sum()), "losses": int((g.net_profit < 0).sum()),
                "win_rate": round(float((g.net_profit > 0).mean() * 100.0), 2) if len(g) else 0.0,
                "net_profit": round(float(g.net_profit.sum()), 2), "pips": round(float(g.pips.sum()), 1),
                "gross_profit": round(gp, 2), "gross_loss": round(gl, 2), "profit_factor": round(gp / abs(gl), 2) if gl else None,
                "avg_pips": round(float(g.pips.mean()), 2) if len(g) else 0.0}
    by_symbol = []
    for sym, g in tdf.groupby("symbol"):
        d = agg_frame(g); d.update({"symbol": sym, "long": int((g.side == "buy").sum()), "short": int((g.side == "sell").sum())}); by_symbol.append(d)
    by_direction = []
    for side, g in tdf.groupby("side"):
        d = agg_frame(g); d.update({"side": side, "avg_win": round(float(g.loc[g.net_profit > 0, "net_profit"].mean()), 2) if (g.net_profit > 0).any() else 0.0,
                                    "avg_loss": round(float(g.loc[g.net_profit < 0, "net_profit"].mean()), 2) if (g.net_profit < 0).any() else 0.0}); by_direction.append(d)
    by_hour = []
    for hour in range(24):
        g = tdf[tdf.open_dt.dt.hour == hour]
        d = agg_frame(g) if len(g) else {"trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0, "net_profit": 0.0, "pips": 0.0, "gross_profit": 0.0, "gross_loss": 0.0, "profit_factor": None, "avg_pips": 0.0}
        d["hour"] = hour; d["label"] = f"{hour:02d}:00"; by_hour.append(d)
    by_dow = []
    for dow in range(5):
        g = tdf[tdf.open_dt.dt.dayofweek == dow]
        d = agg_frame(g) if len(g) else {"trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0, "net_profit": 0.0, "pips": 0.0, "gross_profit": 0.0, "gross_loss": 0.0, "profit_factor": None, "avg_pips": 0.0}
        d["dow"] = dow; d["label"] = ["Mon", "Tue", "Wed", "Thu", "Fri"][dow]; by_dow.append(d)
    duration_edges = [(0, 5, "<5m"), (5, 60, "5m–1h"), (60, 240, "1h–4h"), (240, 1440, "4h–24h"), (1440, 10**9, ">24h")]
    by_duration = []
    for lo, hi, label in duration_edges:
        g = tdf[(tdf.duration_minutes >= lo) & (tdf.duration_minutes < hi)]
        d = agg_frame(g) if len(g) else {"trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0, "net_profit": 0.0, "pips": 0.0, "gross_profit": 0.0, "gross_loss": 0.0, "profit_factor": None, "avg_pips": 0.0}
        d["bucket"] = label; by_duration.append(d)
    by_model = []
    if "model" in tdf.columns and tdf.model.notna().any():
        for model, g in tdf.groupby(tdf.model.fillna("Unassigned")):
            d = agg_frame(g); d["model"] = model; by_model.append(d)
    by_exit = []
    for reason, g in tdf.groupby("exit_reason"):
        d = agg_frame(g); d["reason"] = reason; by_exit.append(d)
    # curve for chart
    cum_pips = tdf.pips.cumsum().tolist()
    curve = [{"i": 0, "ts": int(first_dt.timestamp() * 1000), "time": iso(first_dt), "balance": round(start, 2), "equity": round(start, 2),
              "drawdown": 0.0, "drawdown_pct": 0.0, "return_pct": 0.0, "cum_pips": 0.0, "balance_peak": round(start, 2)}]
    for i in range(n):
        row = tdf.iloc[i]
        ts_i = int(row.close_dt.timestamp() * 1000)
        curve.append({"i": i + 1, "ts": ts_i, "time": iso(row.close_dt), "balance": round(balances[i], 2), "equity": round(eq[i + 1], 2),
                      "drawdown": round(float(dd[i + 1]), 2), "drawdown_pct": round(float(ddpct[i + 1]), 3),
                      "return_pct": round((balances[i] / start - 1) * 100.0, 2), "cum_pips": round(float(cum_pips[i]), 1),
                      "balance_peak": round(float(peak[i + 1]), 2)})
    # Official report values where available.
    summary = meta.get("report_summary", {}) or {}
    def pairval(key):
        return _parse_money_pair(summary.get(key, ""))
    rep_net = num(summary.get("total_net_profit"))
    rep_gp = num(summary.get("gross_profit")); rep_gl = num(summary.get("gross_loss"))
    rep_pf = num(summary.get("profit_factor")); rep_ep = num(summary.get("expected_payoff"))
    rep_rf = num(summary.get("recovery_factor")); rep_sh = num(summary.get("sharpe_ratio"))
    rep_ntr = num(summary.get("total_trades")); rep_ndl = num(summary.get("total_deals"))
    bal_dd_amt, bal_dd_pct_rep = pairval("balance_dd_maximal")
    eq_dd_amt, eq_dd_pct_rep = pairval("equity_dd_maximal")
    ptr, ptr_pct = _parse_win_counts(summary.get("profit_trades", ""))
    ltr, ltr_pct = _parse_win_counts(summary.get("loss_trades", ""))
    strd, strd_pct = _parse_win_counts(summary.get("short_trades", ""))
    lngd, lngd_pct = _parse_win_counts(summary.get("long_trades", ""))
    max_bal_dd_amt = bal_dd_amt if bal_dd_amt is not None else maxdd_abs
    max_bal_dd_pct_main = bal_dd_pct_rep if bal_dd_pct_rep is not None else maxdd_pct_at_trough
    metrics = {
        "initial_deposit": start, "final_balance": round(balances[-1], 2), "net_profit": round(net, 2),
        "total_return_pct": round(net / start * 100.0, 2) if start else None,
        "monthly_return_pct": round(((balances[-1] / start) ** (1.0 / max(1, len(all_months))) - 1) * 100.0, 2) if start > 0 and balances[-1] > 0 else None,
        "weekly_return_pct": round(((balances[-1] / start) ** (7.0 / days) - 1) * 100.0, 2) if start > 0 and balances[-1] > 0 and days > 0 else None,
        "annual_return_pct_cagr": round(cagr, 2) if cagr is not None else None,
        "total_trades": n, "winning_trades": int(wins.sum()), "losing_trades": int(losses.sum()), "win_rate": round(float(wins.mean() * 100.0), 2),
        "profit_factor": round(float(pf), 2) if pf is not None else None,
        "gross_profit": round(gross_p, 2), "gross_loss": round(gross_l, 2),
        "expected_payoff": round(net / n, 2), "average_win": round(avgwin, 2), "average_loss": round(avgloss, 2),
        "payoff_ratio": round(avgwin / abs(avgloss), 2) if avgloss else None,
        "largest_win": round(float(tdf.net_profit.max()), 2), "largest_loss": round(float(tdf.net_profit.min()), 2),
        "largest_win_time": iso(tdf.loc[tdf.net_profit.idxmax(), "close_time"]), "largest_loss_time": iso(tdf.loc[tdf.net_profit.idxmin(), "close_time"]),
        "largest_win_pips": round(float(tdf.loc[tdf.net_profit.idxmax(), "pips"]), 2), "largest_loss_pips": round(float(tdf.loc[tdf.net_profit.idxmin(), "pips"]), 2),
        "avg_pips": round(float(tdf.pips.mean()), 2), "avg_win_pips": round(float(tdf.loc[wins, "pips"].mean()), 2) if wins.any() else 0.0, "avg_loss_pips": round(float(tdf.loc[losses, "pips"].mean()), 2) if losses.any() else 0.0,
        "total_commissions": round(float(tdf.commission.sum()), 2), "total_swaps": round(float(tdf.swap.sum()), 2),
        "average_lots": round(float(tdf.volume.mean()), 3), "max_lots": round(float(tdf.volume.max()), 3),
        "max_consecutive_wins": bestw, "max_consecutive_losses": bestl,
        "max_winning_streak_usd": round(best_win_streak_usd, 2), "max_losing_streak_usd": round(best_loss_streak_usd, 2),
        "max_balance_drawdown_abs": round(max_bal_dd_amt, 2), "max_balance_drawdown_pct": round(max_bal_dd_pct_main, 2),
        "deepest_relative_balance_drawdown_pct": round(deepest_pct, 2),
        "max_equity_drawdown_abs": round(eq_dd_amt if eq_dd_amt is not None else maxdd_abs, 2),
        "max_equity_drawdown_pct": round(eq_dd_pct_rep if eq_dd_pct_rep is not None else maxdd_pct_at_trough, 2),
        "average_drawdown_abs": round(abs(avg_dd), 2), "average_drawdown_pct": round(avg_dd_pct, 2),
        "longest_drawdown_days": longest_ep["duration_days"] if longest_ep else 0.0, "longest_drawdown_trades": longest_ep["duration_trades"] if longest_ep else 0,
        "longest_drawdown_ep": longest_ep,
        "recovery_factor": round(rep_rf if rep_rf is not None else (net / max(eq_dd_amt or 1, 1)), 2),
        "sharpe_ratio": round(rep_sh if rep_sh is not None else (sharpe_calc or 0.0), 2),
        "sortino_ratio": round(sortino, 2) if sortino is not None else None,
        "calmar_ratio": round(cagr / (eq_dd_pct_rep or 1), 2) if cagr is not None else None,
        "std_dev_returns_pct": round(std_ret * 100.0, 2),
        "zscore": round(zscore, 3) if zscore is not None else None, "runs": runs, "expected_runs": round(exp_runs, 2) if exp_runs is not None else None,
        "ahpr_pct": round((ahpr - 1) * 100.0, 3) if ahpr is not None else None, "ghpr_pct": round((ghpr - 1) * 100.0, 3) if ghpr is not None else None,
        "trades_per_day": round(n / days, 3), "trades_per_week": round(n / (days / 7.0), 2), "trades_per_month": round(n / (days / 30.4375), 2),
        "avg_duration_minutes": round(float(tdf.duration_minutes.mean()), 2), "avg_duration_hours": round(float(tdf.duration_minutes.mean()) / 60.0, 2),
        "active_days": int(days), "first_trade": iso(tdf.open_dt.min()), "last_trade": iso(tdf.close_dt.max()),
        "long_trades": int((tdf.side == "buy").sum()), "short_trades": int((tdf.side == "sell").sum()),
        "long_info": {"trades": lngd, "win_rate": lngd_pct}, "short_info": {"trades": strd, "win_rate": strd_pct},
        "report_metrics": {"sharpe_ratio": rep_sh, "recovery_factor": rep_rf, "total_trades": rep_ntr, "total_deals": rep_ndl,
                           "balance_dd_amount": bal_dd_amt, "balance_dd_pct": bal_dd_pct_rep, "equity_dd_amount": eq_dd_amt, "equity_dd_pct": eq_dd_pct_rep},
        "drawdown_episodes": sorted(dd_eps, key=lambda e: -e["duration_days"])[:8],
    }
    # sanitize numpy floats
    def clean_json(o):
        if isinstance(o, dict): return {k: clean_json(v) for k, v in o.items()}
        if isinstance(o, list): return [clean_json(v) for v in o]
        if isinstance(o, (np.integer,)): return int(o)
        if isinstance(o, (np.floating,)): return float(o)
        return o
    analytics = {"metrics": metrics, "monthly": monthly_rows, "yearly": yearly_rows, "by_symbol": by_symbol, "by_direction": by_direction,
                 "by_hour": by_hour, "by_dow": by_dow, "by_duration": by_duration, "by_model": by_model, "by_exit": by_exit,
                 "curve": curve, "drawdown_episodes": metrics["drawdown_episodes"], "diag": diag}
    return clean_json(analytics)


def _orders_json(df: pd.DataFrame) -> list[dict[str, Any]]:
    out = []
    for _, r in df.iterrows():
        d = {}
        for k in ["ticket", "open_time", "close_time", "symbol", "type", "volume", "price", "sl", "tp", "state", "comment"]:
            if k in r.index:
                v = r[k]
                if k in ("open_time", "close_time"): d[k] = iso(v)
                elif k in ("ticket",):
                    try: d[k] = int(float(v))
                    except Exception: d[k] = None
                elif k in ("volume", "price", "sl", "tp"):
                    d[k] = None if pd.isna(v) else float(v)
                else: d[k] = None if pd.isna(v) else str(v)
        out.append(d)
    return out


def _deals_json(df: pd.DataFrame) -> list[dict[str, Any]]:
    out = []
    for _, r in df.iterrows():
        d = {"time": iso(r.time), "deal": int(r.deal) if pd.notna(r.deal) else None, "symbol": clean(r.symbol), "type": clean(r.type),
             "direction": clean(r.direction), "volume": float(r.volume) if pd.notna(r.volume) else None, "price": float(r.price) if pd.notna(r.price) else None,
             "order": int(r.order) if pd.notna(r.order) else None, "commission": float(r.commission) if pd.notna(r.commission) else 0.0,
             "swap": float(r.swap) if pd.notna(r.swap) else 0.0, "profit": float(r.profit) if pd.notna(r.profit) else 0.0,
             "balance": float(r.balance) if pd.notna(r.balance) else None, "comment": clean(r.comment), "model": clean(r.model) if pd.notna(r.model) else None}
        if "position_id" in r.index and pd.notna(r.position_id): d["position_id"] = str(r.position_id)
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# SQLite + JSON storage
# ---------------------------------------------------------------------------
def init_db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True); JSON_DIR.mkdir(parents=True, exist_ok=True); EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, name TEXT, source_path TEXT, source_format TEXT, sha256 TEXT, ingested_at TEXT, payload TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS source_files (sha256 TEXT PRIMARY KEY, run_id TEXT, path TEXT, mtime TEXT)")
    con.commit()
    return con


def slugify(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:64] or "backtest"


def ingest(path: Path, name: str | None = None, force: bool = False) -> dict[str, Any]:
    path = Path(path).resolve()
    if path.suffix.lower() not in SUPPORTED:
        raise ValueError(f"Unsupported report extension: {path.suffix}")
    if not path.exists():
        raise FileNotFoundError(path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    con = init_db()
    old = con.execute("SELECT run_id FROM source_files WHERE sha256=?", (sha,)).fetchone()
    if old and not force:
        row = con.execute("SELECT payload FROM runs WHERE id=?", (old[0],)).fetchone()
        if row:
            return {"id": old[0], "skipped": True, "message": "Already ingested (same SHA-256). Use --force to re-ingest."}
    ext = path.suffix.lower()
    parsed = parse_html_report(path) if ext in (".htm", ".html") else parse_csv_report(path) if ext == ".csv" else parse_xml_report(path)
    meta, odf, ddf = parsed["meta"], parsed["orders_df"], parsed["deals_df"]
    if len(ddf) == 0:
        raise ValueError("No deals parsed")
    trades, diag = reconstruct_trades(ddf, odf)
    balances = [t["balance_after"] for t in trades if t.get("balance_after") is not None]
    meta.setdefault("initial_deposit", 10000.0); meta.setdefault("currency", "USD"); meta.setdefault("timeframe", "M1")
    meta["final_balance"] = round(float(balances[-1]), 2) if balances else float(meta["initial_deposit"])
    meta["deal_count"] = int(len(ddf)); meta["order_count"] = int(len(odf)); meta["closed_trade_count"] = len(trades)
    meta["first_deal"] = iso(ddf.time.min()); meta["last_deal"] = iso(ddf.time.max())
    # friendly title
    strat = clean(meta.get("strategy") or path.stem)
    default_name = f"{strat} · {meta.get('symbol','')} {meta.get('timeframe','')} · {meta.get('from_date','')} → {meta.get('to_date','')}"
    title = name or default_name
    analytics = build_analytics(meta, _orders_json(odf), _deals_json(ddf), trades, diag)
    m = analytics.get("metrics", {})
    run_id = slugify(f"{strat}-{path.stem}-{sha[:6]}")
    payload = {"id": run_id, "name": title, "source_file": str(path), "source_name": path.name, "source_format": parsed["format"], "sha256": sha,
               "ingested_at": datetime.now(timezone.utc).isoformat(), "metadata": meta, "orders": _orders_json(odf), "deals": _deals_json(ddf),
               "trades": trades, "analytics": analytics}
    (JSON_DIR / f"{run_id}.json").write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
    now = datetime.now(timezone.utc).isoformat()
    con.execute("INSERT OR REPLACE INTO runs(id,name,source_path,source_format,sha256,ingested_at,payload) VALUES(?,?,?,?,?,?,?)", (run_id, title, str(path), parsed["format"], sha, now, json.dumps(payload, ensure_ascii=False, default=str)))
    con.execute("INSERT OR REPLACE INTO source_files(sha256,run_id,path,mtime) VALUES(?,?,?,?)", (sha, run_id, str(path), datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()))
    con.commit(); con.close()
    try:
        from exporter import write_exports
        write_exports(payload, EXPORT_DIR)
    except Exception as e:
        print(f"[ingest] export warning: {e}", file=sys.stderr)
    return {"id": run_id, "skipped": False, "name": title, "net_profit": m.get("net_profit"), "trades": len(trades), "metrics": m}


def list_runs() -> list[dict[str, Any]]:
    con = init_db()
    rows = con.execute("SELECT payload FROM runs ORDER BY ingested_at DESC").fetchall()
    con.close()
    out = []
    for (p,) in rows:
        d = json.loads(p); m = d["analytics"].get("metrics", {})
        out.append({"id": d["id"], "name": d["name"], "strategy": d["metadata"].get("strategy"), "symbol": d["metadata"].get("symbol"),
                    "timeframe": d["metadata"].get("timeframe"), "from_date": d["metadata"].get("from_date"), "to_date": d["metadata"].get("to_date"),
                    "net_profit": m.get("net_profit"), "total_return_pct": m.get("total_return_pct"), "profit_factor": m.get("profit_factor"),
                    "trades": m.get("total_trades"), "win_rate": m.get("win_rate"), "max_dd_pct": m.get("max_equity_drawdown_pct")})
    return out


def get_run(run_id: str) -> dict[str, Any] | None:
    con = init_db()
    row = con.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone(); con.close()
    return json.loads(row[0]) if row else None


def main():
    ap = argparse.ArgumentParser(description="Ingest an MT5 Strategy Tester report into the local analytics store.")
    ap.add_argument("report", nargs="?", help="path to .html/.htm/.xml/.csv report or folder")
    ap.add_argument("--name", help="friendly run name shown in the selector")
    ap.add_argument("--force", action="store_true", help="re-ingest even if SHA-256 already exists")
    ap.add_argument("--rescan", action="store_true", help="ingest every supported file in mt5_reports/")
    args = ap.parse_args()
    if args.rescan:
        files = [p for p in REPORT_DIR.iterdir() if p.suffix.lower() in SUPPORTED]
        for f in sorted(files):
            r = ingest(f, force=args.force)
            print(f"{'SKIP' if r.get('skipped') else 'OK'} {r['id']} ({f.name})")
        return
    if not args.report:
        ap.error("provide a report path or --rescan")
    p = Path(args.report)
    files = sorted(x for x in p.iterdir() if x.suffix.lower() in SUPPORTED) if p.is_dir() else [p]
    for f in files:
        r = ingest(f, name=args.name if len(files) == 1 else None, force=args.force)
        print(json.dumps(r, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
