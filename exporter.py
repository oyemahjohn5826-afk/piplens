"""Excel / CSV export for local MT5 backtest runs."""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


NAVY = "0B2239"
BLUE = "1668B3"
PALE = "EAF3FA"
WHITE = "FFFFFF"


def _style_sheet(ws, widths: dict[int, float] | None = None, money_cols: set[int] | None = None, pct_cols: set[int] | None = None):
    navy = PatternFill("solid", fgColor=NAVY)
    thin = Side(style="thin", color="D9E2EC")
    for cell in ws[1]:
        cell.fill = navy
        cell.font = Font(color=WHITE, bold=True, size=10)
        cell.alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 22
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.border = Border(bottom=thin)
            if isinstance(cell.value, (int, float)):
                if money_cols and cell.column in money_cols:
                    cell.number_format = '#,##0.00;[Red]-#,##0.00'
                elif pct_cols and cell.column in pct_cols:
                    cell.number_format = '0.00"%"'
    if widths:
        for col, w in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = w
    ws.freeze_panes = "A2"
    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions


SUMMARY_ROWS = [
    ("Total net profit", "net_profit", "$"),
    ("Final balance", "final_balance", "$"),
    ("Initial deposit", "initial_deposit", "$"),
    ("Total return", "total_return_pct", "%"),
    ("Profit factor", "profit_factor", ""),
    ("Expected payoff per trade", "expected_payoff", "$"),
    ("Total trades", "total_trades", ""),
    ("Winning trades", "winning_trades", ""),
    ("Losing trades", "losing_trades", ""),
    ("Win rate", "win_rate", "%"),
    ("Gross profit", "gross_profit", "$"),
    ("Gross loss", "gross_loss", "$"),
    ("Average win", "average_win", "$"),
    ("Average loss", "average_loss", "$"),
    ("Average win / average loss", "payoff_ratio", ""),
    ("Largest win", "largest_win", "$"),
    ("Largest loss", "largest_loss", "$"),
    ("Avg pips", "avg_pips", ""),
    ("Avg winning pips", "avg_win_pips", ""),
    ("Avg losing pips", "avg_loss_pips", ""),
    ("Total commissions", "total_commissions", "$"),
    ("Total swaps", "total_swaps", "$"),
    ("Average lots", "average_lots", ""),
    ("Max consecutive wins", "max_consecutive_wins", ""),
    ("Max consecutive losses", "max_consecutive_losses", ""),
    ("Max winning streak USD", "max_winning_streak_usd", "$"),
    ("Max losing streak USD", "max_losing_streak_usd", "$"),
    ("Max balance drawdown amount", "max_balance_drawdown_abs", "$"),
    ("Max balance drawdown %", "max_balance_drawdown_pct", "%"),
    ("Deepest relative balance drawdown %", "deepest_relative_balance_drawdown_pct", "%"),
    ("Max equity drawdown amount", "max_equity_drawdown_abs", "$"),
    ("Max equity drawdown %", "max_equity_drawdown_pct", "%"),
    ("Average drawdown amount", "average_drawdown_abs", "$"),
    ("Average drawdown %", "average_drawdown_pct", "%"),
    ("Longest drawdown days", "longest_drawdown_days", ""),
    ("Longest drawdown trades", "longest_drawdown_trades", ""),
    ("Recovery factor", "recovery_factor", ""),
    ("Sharpe ratio", "sharpe_ratio", ""),
    ("Sortino ratio", "sortino_ratio", ""),
    ("Calmar ratio", "calmar_ratio", ""),
    ("Annualised return (CAGR)", "annual_return_pct_cagr", "%"),
    ("Std dev of trade returns %", "std_dev_returns_pct", "%"),
    ("Z-score", "zscore", ""),
    ("AHPR %", "ahpr_pct", "%"),
    ("GHPR %", "ghpr_pct", "%"),
    ("Trades / day", "trades_per_day", ""),
    ("Trades / week", "trades_per_week", ""),
    ("Trades / month", "trades_per_month", ""),
    ("Average trade duration minutes", "avg_duration_minutes", ""),
    ("Active calendar days", "active_days", ""),
]

TRADE_COLS = ["seq", "ticket", "open_deal", "close_deal", "open_time", "close_time", "symbol", "type", "side", "volume",
              "open_price", "close_price", "stop_loss", "take_profit", "pips", "points", "duration_minutes", "commission", "swap",
              "profit", "net_profit", "balance_after", "model", "exit_reason", "comment"]


def build_workbook(payload: dict[str, Any]) -> Workbook:
    m = payload["analytics"]["metrics"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary Metrics"
    ws.append(["Metric", "Value", "Unit"])
    meta_pre = [("Strategy", payload["metadata"].get("strategy", ""), ""), ("Symbol", payload["metadata"].get("symbol", ""), ""),
                ("Timeframe", payload["metadata"].get("timeframe", ""), ""), ("From", payload["metadata"].get("from_date", ""), ""),
                ("To", payload["metadata"].get("to_date", ""), ""), ("Broker / server", payload["metadata"].get("broker_server", ""), ""),
                ("Modelling quality", payload["metadata"].get("modeling_quality", ""), ""), ("Leverage", payload["metadata"].get("leverage", ""), ""),
                ("Currency", payload["metadata"].get("currency", "USD"), "")]
    for a, b, c in meta_pre:
        ws.append([a, b, c])
    for label, key, unit in SUMMARY_ROWS:
        val = m.get(key)
        ws.append([label, val, unit])
    _style_sheet(ws, {1: 38, 2: 22, 3: 10}, {2}, set())

    ws = wb.create_sheet("Monthly Returns")
    ws.append(["Year", "Month", "Net profit", "Return %", "Trades", "Wins", "Win rate", "Start balance", "End balance"])
    mmap = {x["month"]: x for x in payload["analytics"]["monthly"]}
    years = sorted({int(x["month"][:4]) for x in payload["analytics"]["monthly"]})
    for y in years:
        for mo in range(1, 13):
            key = f"{y}-{mo:02d}"
            r = mmap.get(key)
            if r:
                ws.append([y, mo, r["net"], r["return_pct"], r["trades"], r["wins"], r["win_rate"], r["start_balance"], r["end_balance"]])
    _style_sheet(ws, {1: 8, 2: 8, 3: 16, 4: 11, 5: 9, 6: 9, 7: 11, 8: 16, 9: 16}, {3, 8, 9}, {4, 7})

    ws = wb.create_sheet("Symbol Breakdown")
    ws.append(["Symbol", "Trades", "Long", "Short", "Wins", "Losses", "Win rate", "Net profit", "Pips", "Profit factor", "Gross profit", "Gross loss"])
    for r in payload["analytics"].get("by_symbol", []):
        ws.append([r.get("symbol"), r.get("trades"), r.get("long"), r.get("short"), r.get("wins"), r.get("losses"), r.get("win_rate"), r.get("net_profit"), r.get("pips"), r.get("profit_factor"), r.get("gross_profit"), r.get("gross_loss")])
    _style_sheet(ws, {i: 15 for i in range(1, 13)}, {8, 11, 12}, {7})

    ws = wb.create_sheet("Full Cleaned Trade List")
    ws.append(TRADE_COLS)
    for t in payload["trades"]:
        ws.append([t.get(k) for k in TRADE_COLS])
    _style_sheet(ws, {1: 7, 2: 10, 3: 12, 4: 12, 5: 21, 6: 21, 7: 10, 8: 7, 9: 7, 10: 9, 11: 12, 12: 12, 13: 11, 14: 11, 15: 9, 16: 9, 17: 10, 18: 10, 19: 10, 20: 12, 21: 12, 22: 13, 23: 11, 24: 14, 25: 22},
                 {11, 12, 18, 19, 20, 21, 22}, set())
    return wb


def workbook_bytes(payload: dict[str, Any]) -> bytes:
    wb = build_workbook(payload)
    bio = io.BytesIO(); wb.save(bio)
    return bio.getvalue()


def _write_csv(path: Path, rows: list[dict[str, Any]], cols: list[str]):
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in cols})


def write_exports(payload: dict[str, Any], outdir: Path) -> dict[str, str]:
    outdir.mkdir(parents=True, exist_ok=True)
    stem = payload["id"]
    paths = {}
    xp = outdir / f"{stem}.xlsx"
    xp.write_bytes(workbook_bytes(payload)); paths["xlsx"] = str(xp)
    tp = outdir / f"{stem}_trades.csv"; _write_csv(tp, payload["trades"], TRADE_COLS); paths["trades_csv"] = str(tp)
    sp = outdir / f"{stem}_summary.csv"
    with sp.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["metric", "value", "unit"])
        for label, key, unit in SUMMARY_ROWS: w.writerow([label, payload["analytics"]["metrics"].get(key), unit])
    paths["summary_csv"] = str(sp)
    mp = outdir / f"{stem}_monthly_returns.csv"; _write_csv(mp, payload["analytics"]["monthly"], ["month", "net", "return_pct", "trades", "wins", "win_rate", "start_balance", "end_balance"]); paths["monthly_csv"] = str(mp)
    bp = outdir / f"{stem}_symbol_breakdown.csv"; _write_csv(bp, payload["analytics"]["by_symbol"], ["symbol", "trades", "long", "short", "wins", "losses", "win_rate", "net_profit", "pips", "profit_factor", "gross_profit", "gross_loss"]); paths["symbols_csv"] = str(bp)
    return paths
