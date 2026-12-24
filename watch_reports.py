#!/usr/bin/env python3
"""Drop-folder watcher for MT5 Strategy Tester reports.

Run:  python watch_reports.py
Drop any .htm/.html/.xml/.csv report into mt5_reports/. It is parsed, stored
in SQLite + data/backtests/ and the exports folder is refreshed automatically.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from ingest_mt5 import REPORT_DIR, SUPPORTED, ingest

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
except Exception as e:  # pragma: no cover
    print("watchdog is required: python -m pip install watchdog", file=sys.stderr)
    raise


class ReportHandler(FileSystemEventHandler):
    def __init__(self):
        super().__init__()
        self._timers: dict[str, threading.Timer] = {}
        self._lock = threading.Lock()

    def on_created(self, event):
        if not event.is_directory:
            self._schedule(event.src_path)

    def on_modified(self, event):
        if not event.is_directory:
            self._schedule(event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            self._schedule(event.dest_path)

    def _schedule(self, src: str):
        p = Path(src)
        if p.suffix.lower() not in SUPPORTED or p.name.startswith("~"):
            return
        with self._lock:
            old = self._timers.pop(str(p), None)
            if old:
                old.cancel()
            timer = threading.Timer(2.5, self._process, args=(str(p),))
            timer.daemon = True
            self._timers[str(p)] = timer
            timer.start()

    def _process(self, src: str):
        p = Path(src)
        try:
            if not p.exists():
                return
            # wait for copy to settle
            last = -1
            for _ in range(20):
                size = p.stat().st_size
                if size == last and size > 0:
                    break
                last = size
                time.sleep(0.4)
            print(f"[watch] ingesting {p.name} ...", flush=True)
            res = ingest(p, force=False)
            if res.get("skipped"):
                print(f"[watch] unchanged: {p.name}", flush=True)
            else:
                print(f"[watch] OK {res['id']} · net {res.get('net_profit')} · trades {res.get('trades')}", flush=True)
        except Exception as e:
            print(f"[watch] ERROR {p.name}: {e}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", default=str(REPORT_DIR))
    ap.add_argument("--rescan-first", action="store_true")
    a = ap.parse_args()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    folder = Path(a.folder)
    if a.rescan_first:
        for p in sorted(folder.iterdir()):
            if p.suffix.lower() in SUPPORTED:
                try:
                    r = ingest(p, force=False); print("rescan", r.get("id"), "skipped" if r.get("skipped") else "ok", flush=True)
                except Exception as e:
                    print("rescan error", p, e, flush=True)
    observer = Observer()
    observer.schedule(ReportHandler(), str(folder), recursive=False)
    observer.start()
    print(f"[watch] monitoring {folder}", flush=True)
    print("[watch] drop an MT5 Strategy Tester .html/.htm/.xml/.csv report here; Ctrl+C to stop.", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()


if __name__ == "__main__":
    main()
