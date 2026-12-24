#!/usr/bin/env python3
"""Local API + static server for PipLens (MT5 backtest analytics).

Run during development:  python server.py --port 8000
Vite proxies /api to this port. After `npm run build`, `python server.py` serves
the built app from the same local origin.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from exporter import TRADE_COLS, SUMMARY_ROWS, workbook_bytes
from ingest_mt5 import REPORT_DIR, get_run, ingest, list_runs
import vetting

app = FastAPI(title="PipLens local MT5 analytics", version=vetting.VERSION)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class VettingOverrides(BaseModel):
    """Optional POST overrides; ranges and rounding are rechecked by vetting.validate_config."""
    model_config = ConfigDict(extra="forbid")
    holdout_pct: float | None = Field(default=None, ge=5, le=50)
    min_profit_factor: float | None = Field(default=None, ge=0, le=100)
    min_trades: float | None = Field(default=None, ge=1, le=100000)
    noise_paths: float | None = Field(default=None, ge=50, le=5000)
    noise_bps: float | None = Field(default=None, ge=0, le=100)
    random_paths: float | None = Field(default=None, ge=100, le=10000)
    random_beat_pct: float | None = Field(default=None, ge=50, le=100)
    delay_bars: float | None = Field(default=None, ge=1, le=50)
    delay_bps_per_bar: float | None = Field(default=None, ge=0, le=100)
    monte_carlo_paths: float | None = Field(default=None, ge=100, le=10000)
    monte_carlo_drop_pct: float | None = Field(default=None, ge=0, le=50)
    required_grid_size: float | None = Field(default=None, ge=1, le=1000)
    required_profitable_pct: float | None = Field(default=None, ge=0, le=100)
    seed: float | None = Field(default=None, ge=0, le=4294967295)


@app.get("/api/health")
def health():
    return {"ok": True, "service": "PipLens", "version": vetting.VERSION, "mode": "local-first", "runs": len(list_runs())}


@app.get("/api/info")
def info():
    return {"app": "PipLens", "version": vetting.VERSION, "report_folder": str(REPORT_DIR), "app_folder": str(ROOT),
            "ingest_command": f'python "{ROOT / "ingest_mt5.py"}" "<report path>"', "watcher_command": f'python "{ROOT / "watch_reports.py"}"',
            "api_port": 8000, "dev_url": "http://127.0.0.1:5173"}


@app.get("/api/runs")
def runs():
    return {"runs": list_runs()}


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str):
    d = get_run(run_id)
    if not d:
        raise HTTPException(404, "Run not found")
    return JSONResponse(d)


@app.get("/api/runs/{run_id}/vet")
def vet_run(run_id: str):
    report = vetting.load_vetting_report(run_id)
    if report is None:
        raise HTTPException(404, "Run not found")
    return JSONResponse(report)


@app.post("/api/runs/{run_id}/vet")
async def vet_run_post(run_id: str, overrides: VettingOverrides | None = None):
    payload = overrides.model_dump(exclude_none=True) if overrides is not None else {}
    try:
        report = await run_in_threadpool(vetting.load_vetting_report, run_id, payload)
    except ValueError as exc:
        raise HTTPException(422, f"Invalid vetting config: {exc}") from exc
    if report is None:
        raise HTTPException(404, "Run not found")
    return JSONResponse(report)


def _filename(d: dict) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", d["id"])


@app.get("/api/runs/{run_id}/export.xlsx")
def export_xlsx(run_id: str):
    d = get_run(run_id)
    if not d: raise HTTPException(404, "Run not found")
    data = workbook_bytes(d)
    fn = _filename(d) + ".xlsx"
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{fn}"'})


def _csv_bytes(rows: list[dict], cols: list[str]) -> bytes:
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows: w.writerow({k: r.get(k) for k in cols})
    return out.getvalue().encode("utf-8-sig")


@app.get("/api/runs/{run_id}/export.csv")
def export_csv(run_id: str, view: str = Query("trades", pattern="^(trades|summary|monthly|symbols)$")):
    d = get_run(run_id)
    if not d: raise HTTPException(404, "Run not found")
    if view == "trades":
        data = _csv_bytes(d["trades"], TRADE_COLS); suffix = "trades"
    elif view == "summary":
        s = io.StringIO(newline=""); w = csv.writer(s); w.writerow(["metric", "value", "unit"])
        for lab, key, unit in SUMMARY_ROWS: w.writerow([lab, d["analytics"]["metrics"].get(key), unit])
        data = s.getvalue().encode("utf-8-sig"); suffix = "summary"
    elif view == "monthly":
        data = _csv_bytes(d["analytics"]["monthly"], ["month", "net", "return_pct", "trades", "wins", "win_rate", "start_balance", "end_balance"]); suffix = "monthly_returns"
    else:
        data = _csv_bytes(d["analytics"]["by_symbol"], ["symbol", "trades", "long", "short", "wins", "losses", "win_rate", "net_profit", "pips", "profit_factor", "gross_profit", "gross_loss"]); suffix = "symbol_breakdown"
    fn = f"{_filename(d)}_{suffix}.csv"
    return Response(content=data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fn}"'})


@app.post("/api/import")
async def import_report(request: Request, filename: str = Query(..., min_length=3)):
    ext = Path(filename).suffix.lower()
    if ext not in {".htm", ".html", ".xml", ".csv"}:
        raise HTTPException(400, "Supported report types: .html .htm .xml .csv")
    body = await request.body()
    if len(body) < 200 or len(body) > 100_000_000:
        raise HTTPException(400, "Report body is empty or larger than 100 MB")
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(filename).name)
    dest = REPORT_DIR / safe
    dest.write_bytes(body)
    try:
        res = await run_in_threadpool(ingest, dest, None, True)
    except Exception as e:
        raise HTTPException(400, f"Parser error: {e}")
    return {"ok": True, "result": res}


# Production single-origin mode: serve Vite build if present.
DIST = ROOT / "dist"
if DIST.exists():
    assets = DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        candidate = DIST / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")


if __name__ == "__main__":
    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    uvicorn.run("server:app", host=a.host, port=a.port, reload=False)
