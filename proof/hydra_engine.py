"""HYDRA Breakout Scalper HF (GR engines) replay engine.

A pure-Python port of the ``InpTradingMode=0`` GR path of the MQL5 Expert Advisor
``HydraBreakoutScalperRebuild`` (source commit 13f9f68, compiled ex5 sha256
16440e9f...).  That is the build that produced the MT5 smoke oracle report
(proof/results/smoke-2025-05-01_2025-05-08/reports/base.htm, 95 trades).

Status: first honest slice.  The GR engines, their pending-order lifecycle,
trailing, session/news pulls, re-arm and equity-based sizing are ported.  The
legacy SONIC engines only exist before 2025-04-01 and the DYNAMIC burst add-ons
only exist in InpTradingMode=2, so neither can fire in the HF smoke window;
they are deliberately *not* ported (see ``UnsupportedMode``).

Tick model: the MT5 Strategy Tester "1 minute OHLC" model emits four ticks per
M1 bar: open (:00), the first extreme (:20), the other extreme (:40) and close
(:59).  For a bar with close >= open the path is open-low-high-close, else
open-high-low-close.  Bid is the bar price, ask = bid + 0.50 (fixed 50-point
spread).  Pending stop orders fill at their trigger price; SL/TP exit at the
stop/take level; EA market closes execute at the current bid/ask.

No tuning, no peeking at the oracle: every parameter comes from the preset and
every price from the bar arrays.
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import random
import time as _time
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from proof.setfile import read_set

# ---------------------------------------------------------------------------
# Constants copied from the MQL5 source
# ---------------------------------------------------------------------------
GHOSTS = 12
SIDES = 2
MAX_SLOTS = 8
MAX_PIV = 4096
MAX_NEWS = 128
GR_START = int(_dt.datetime(2025, 4, 1, tzinfo=_dt.timezone.utc).timestamp())
SPREAD = 0.50
CONTRACT = 100.0
# Inferred from the oracle: the only three "invalid price" placement failures
# are buy/sell stops 0.17-0.18 USD from the market, while the tightest accepted
# successful stop is 0.22 (buy) / 0.33 (sell).  Matches a 20-point stop level.
STOPS_LEVEL = 0.20
VOLUME_STEP = 0.01
VOLUME_MIN = 0.01
VOLUME_MAX = 10.0
MAX_PENDING_LOTS = 30.00001
EPS = 0.0000001
MAX_POSITIONS_PER_SIDE = 6

# Ghost table from InitCfg() of the 13f9f68 source.
_G = [
    # sid, letter, kind, tf, L, R, buyOff, sellOff, buySL, buyTP, sellSL, sellTP, aBuy, tBuy, aSell, tSell, rearm, capBuy, capSell
    (0,  "A", "pivot", "H1", 10, 7,  2.70, 2.40,  3.00, 11.0,  8.25, 20.0, 0.70, 1.5, 0.70, 1.5, True,  6, 7),
    (1,  "B", "pivot", "H1", 10, 2,  4.50, 2.30,  9.00, 25.0,  5.25, 13.0, 1.00, 1.5, 0.70, 1.1, False, 1, 1),
    (2,  "C", "pivot", "H1", 7,  5,  3.90, 2.50,  9.50, 25.0,  9.00, 13.0, 0.50, 1.3, 0.80, 1.2, True,  1, 1),
    (3,  "D", "pivot", "H1", 26, 20, 2.70, 1.50,  8.00, 11.0,  9.00, 12.0, 1.40, 1.3, 2.10, 0.7, True,  1, 1),
    (4,  "E", "pivot", "M15", 40, 10, 1.00, 1.00, 3.00, 25.0,  3.00, 25.0, 0.50, 1.3, 0.50, 1.3, False, 1, 1),
    (5,  "F", "pivot", "D1", 3,  2,  1.50, 1.50,  6.00, 25.0,  6.00, 25.0, 0.50, 1.3, 0.50, 1.3, False, 1, 1),
    (6,  "G", "pdb",   "D1", 0,  0,  2.50, 2.50,  4.50, 25.0,  4.50, 25.0, 0.70, 1.5, 0.70, 1.5, False, 1, 1),
    (7,  "H", "asr",   "H1", 0,  0,  1.50, 1.50,  3.00, 25.0,  3.00, 25.0, 0.70, 1.5, 0.70, 1.5, False, 1, 1),
    (8,  "I", "ldn",   "H1", 0,  0,  1.50, 1.50,  6.00, 25.0,  6.00, 25.0, 0.50, 1.3, 0.50, 1.3, False, 1, 1),
    (9,  "J", "pivot", "H4", 8,  4,  0.50, 0.50,  6.00, 25.0,  6.00, 25.0, 0.50, 1.3, 0.50, 1.3, False, 1, 1),
    (10, "K", "wkl",   "D1", 0,  0,  2.00, 2.00, 10.50, 25.0, 10.50, 25.0, 0.73, 1.5, 0.86, 1.5, False, 1, 1),
    (11, "L", "inb",   "H1", 0,  0,  0.00, 0.00,  7.50, 25.0,  7.50, 25.0, 0.50, 1.3, 0.50, 1.3, False, 1, 1),
]

TF_SECONDS = {"M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}
_TFS = ("M15", "H1", "H4", "D1")

# InitNews(): NFP 15:30 release + InpNewsMinutesBefore/After shield.
_NFP = ("2025.04.04", "2025.05.02", "2025.06.06", "2025.07.04", "2025.08.01", "2025.09.05",
        "2025.10.03", "2025.11.07", "2025.12.05", "2026.01.02", "2026.02.06", "2026.03.06",
        "2026.05.01", "2026.06.05", "2026.07.03", "2026.08.07", "2026.09.04", "2026.10.02",
        "2026.11.06")
_FOMC = ("2026.01.28", "2026.03.18", "2026.04.29", "2026.06.17", "2026.07.29", "2026.09.16",
         "2026.10.28")


class UnsupportedMode(ValueError):
    """The first slice only implements InpTradingMode=0 (HIGH FREQUENCY)."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _ts(date_str: str, hhmm: str = "00:00") -> int:
    y, m, d = (int(x) for x in date_str.split("."))
    hh, mm = (int(x) for x in hhmm.split(":"))
    return int(_dt.datetime(y, m, d, hh, mm, tzinfo=_dt.timezone.utc).timestamp())


def _norm(p: float) -> float:
    """NormalizeDouble(p, 2) for positive XAUUSD prices."""
    return math.floor(p * 100.0 + 0.5 + 1e-9) / 100.0


def _dow(ts: int) -> int:
    """MQL day_of_week: 0=Sunday, 1=Monday ... 6=Saturday."""
    return (_time.gmtime(ts).tm_wday + 1) % 7


def _hms(ts: int) -> tuple[int, int, int]:
    g = _time.gmtime(ts)
    return g.tm_hour, g.tm_min, g.tm_sec


def _parse_bool(v: Any) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes")


# ---------------------------------------------------------------------------
# Symbol swap spec (captured from the terminal-dev2 tester, see
# proof/hydra_xauusd_swap.json and proof/results/hydra-parity/swap_probe/).
# Default behaviour stays price-only: a spec must be passed explicitly.
# ---------------------------------------------------------------------------
DEFAULT_SWAP_SPEC = Path(__file__).with_name("hydra_xauusd_swap.json")


def load_swap_spec(path: Path | str | None = None) -> dict[str, Any]:
    """Load the recorded XAUUSD symbol swap settings (JSON)."""
    return json.loads(Path(path or DEFAULT_SWAP_SPEC).read_text(encoding="utf-8"))


def _swap_cash(spec: dict[str, Any], side: int, volume: float) -> float:
    """One-night swap in account currency for a position under ``spec``.

    ``side`` 0=buy (uses swap_long), 1=sell (uses swap_short).
    SYMBOL_SWAP_MODE_POINTS (1) is the only enabled mode captured for this
    tester: points * tick_value * (point / tick_size) * lots.  Mode 0 is
    disabled; any other mode raises instead of being silently ignored.
    """
    mode = int(spec.get("swap_mode", 0))
    if mode == 0:
        return 0.0
    if mode != 1:
        raise ValueError(
            f"unsupported swap mode {mode}: only 0 (disabled) and 1 (points) are implemented")
    rate = float(spec["swap_long"] if side == 0 else spec["swap_short"])
    return (rate * float(spec["tick_value"])
            * (float(spec["point"]) / float(spec["tick_size"])) * float(volume))


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
def build_config(inputs: dict[str, str], start: int, end: int, seed: int = 1) -> dict[str, Any]:
    """Turn the raw [TesterInputs] strings into the typed config the engine uses."""
    mode = int(float(inputs["InpTradingMode"]))
    if mode != 0:
        raise UnsupportedMode(f"InpTradingMode={mode}: first slice only implements 0 (HIGH FREQUENCY)")
    mo = 0.0  # ModeOffset(): only mode 1 adds +0.10
    ghosts = []
    for (sid, letter, kind, tf, L, R, bo, so, bsl, btp, ssl, stp, ab, tb, as_, ts_, rearm, cb, cs) in _G:
        g = {
            "sid": sid, "letter": letter, "kind": kind, "tf": tf, "L": L, "R": R, "R2": 0,
            "buyOff": bo + mo, "sellOff": so + mo, "buySL": bsl + mo, "buyTP": btp,
            "sellSL": ssl + mo, "sellTP": stp, "aBuy": ab, "tBuy": tb + mo,
            "aSell": as_, "tSell": ts_ + mo, "rearmAfterFill": rearm, "capBuy": cb, "capSell": cs,
            "enabled": _parse_bool(inputs.get(f"InpEnableGhost{letter}", "true")),
            "lotMode": int(float(inputs.get(f"InpLotModeGhost{letter}", "2"))),
            "fixedLot": float(inputs.get(f"InpFixedLotGhost{letter}", "0.01")),
            "riskPct": float(inputs.get(f"InpRiskGhost{letter}", "0.25")),
            "balRef": float(inputs.get(f"InpBalanceRefGhost{letter}", "200.0")),
            "label": str(inputs.get(f"InpCommentGhost{letter}", f"GR-{letter}")),
            "magic": int(float(inputs.get(f"InpMagicGhost{letter}", "0"))),
        }
        ghosts.append(g)
    cfg = {
        "inputs": dict(inputs),
        "mode": mode,
        "start": int(start),
        "end": int(end),
        "seed": int(seed),
        "ghosts": ghosts,
        "news_before": int(float(inputs.get("InpNewsMinutesBefore", "30"))),
        "news_after": int(float(inputs.get("InpNewsMinutesAfter", "30"))),
        "news_open_trades": int(float(inputs.get("InpNewsOpenTrades", "1"))),
        "use_news": int(float(inputs.get("InpUseNewsFilter", "1"))),
        "news_source": int(float(inputs.get("InpNewsSource", "0"))),
        "news_nfp": _parse_bool(inputs.get("InpNewsNFPJobs", "true")),
        "news_fomc": _parse_bool(inputs.get("InpNewsFOMC", "true")),
        "max_spread_points": float(inputs.get("InpMaxSpreadPoints", "80")),
        "max_positions_per_side": int(float(inputs.get("InpMaxPositionsPerSide", "6"))),
        "rollover_pull": int(float(inputs.get("InpRolloverPull", "2"))),
        "zone_risk_pct": float(inputs.get("InpZoneRiskPct", "0.0")),
        "daily_loss_limit_pct": float(inputs.get("InpDailyLossLimitPct", "0.0")),
        "shock_guard": _parse_bool(inputs.get("InpShockGuard", "false")),
        "prop_firm_mode": int(float(inputs.get("InpPropFirmMode", "0"))),
        "break_even_atr": float(inputs.get("InpBreakEvenAtr", "0.0")),
        "deposit": 500.0,
    }
    return cfg


def build_config_from_set(preset_path: Path | str, start: int, end: int, seed: int = 1) -> dict[str, Any]:
    sf = read_set(Path(preset_path))
    return build_config(dict(sf.inputs), start, end, seed)


def load_bars(data_dir: Path | str) -> dict[str, dict[str, np.ndarray]]:
    """Load the exported M1/M15/H1/H4/D1 numpy bar files into plain column dicts."""
    data_dir = Path(data_dir)
    out: dict[str, dict[str, np.ndarray]] = {}
    for tf, names in (("M1", ("xauusd_m1.npy",)), ("M15", ("xauusd_m15.npy",)),
                      ("H1", ("xauusd_h1.npy",)), ("H4", ("xauusd_h4.npy",)),
                      ("D1", ("xauusd_d1.npy",))):
        a = np.load(data_dir / names[0], allow_pickle=False)
        out[tf] = {k: np.asarray(a[k]) for k in ("time", "open", "high", "low", "close")}
    return out


# ---------------------------------------------------------------------------
# Runtime records
# ---------------------------------------------------------------------------
class Slot:
    __slots__ = ("active", "state", "ticket", "entry", "sl", "tp", "vol", "logicalSL", "peak",
                 "virt", "closing", "code", "comment", "pivotIdx", "rearm", "rearmKind", "rearmAt")

    def __init__(self) -> None:
        self.active = False
        self.state = 0
        self.ticket = 0
        self.entry = 0.0
        self.sl = 0.0
        self.tp = 0.0
        self.vol = 0.0
        self.logicalSL = 0.0
        self.peak = 0.0
        self.virt = False
        self.closing = False
        self.code = ""
        self.comment = ""
        self.pivotIdx = -1
        self.rearm = False
        self.rearmKind = 0
        self.rearmAt = 0


class Pivot:
    __slots__ = ("t", "price", "side", "used")

    def __init__(self, t: int, price: float, side: int) -> None:
        self.t = t
        self.price = price
        self.side = side
        self.used = False


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------
class HydraEngine:
    def __init__(self, config: dict[str, Any], bars: dict[str, dict[str, np.ndarray]],
                 fill_latency_bars: int = 0,
                 swap: dict[str, Any] | None = None) -> None:
        if (isinstance(fill_latency_bars, bool)
                or not isinstance(fill_latency_bars, (int, np.integer))
                or int(fill_latency_bars) < 0):
            raise ValueError(f"fill_latency_bars must be a non-negative integer, got {fill_latency_bars!r}")
        self.fill_latency_bars = int(fill_latency_bars)
        if swap is None:
            swap = config.get("swap")
        if swap is not None and int(swap.get("swap_mode", 0)) not in (0, 1):
            raise ValueError(f"unsupported swap mode {swap.get('swap_mode')}: "
                             "only 0 (disabled) and 1 (points) are implemented")
        self.swap = swap
        self._swap_day: int | None = None
        self.cfg = config
        self.bars = bars
        self.start = int(config["start"])
        self.end = int(config["end"])
        self.ghosts = config["ghosts"]
        self.balance = float(config.get("deposit", 500.0))
        self.initial_balance = self.balance
        self.rng = random.Random(int(config.get("seed", 1)))
        self.next_ticket = 2  # ticket 1 is the initial balance deal in the oracle
        self.place_fail = 0
        self.tick_stamp = -1
        self.trades: list[dict[str, Any]] = []
        self._live_trades: dict[int, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.positions: dict[int, dict[str, Any]] = {}   # ticket -> open position
        self.live_pending: set[int] = set()              # tickets with a resting stop order
        self.closed_tickets: set[int] = set()            # filled & closed, not yet noticed by EA
        self.fills: list[dict[str, Any]] = []
        # Optional entry-fill latency (0 = parity engine, no extra bookkeeping).
        self._pending_meta: dict[int, dict[str, Any]] = {}  # ticket -> latency state
        self.fill_records: list[dict[str, Any]] = []
        self._pending_placed = 0
        self._canceled_while_ineligible = 0
        self._canceled_after_eligible = 0
        self._gap_fills = 0
        self._trigger_fills = 0
        self._ineligible_triggers = 0

        self.slots = [[[Slot() for _ in range(MAX_SLOTS)] for _ in range(SIDES)] for _ in range(GHOSTS)]
        self.pivots: list[list[Pivot]] = [[] for _ in range(GHOSTS)]
        self.newPT = [[0, 0] for _ in range(GHOSTS)]
        self.candHas = [[False, False] for _ in range(GHOSTS)]
        self.candLevel = [[0.0, 0.0] for _ in range(GHOSTS)]
        self.candUsed = [[False, False] for _ in range(GHOSTS)]
        self.tf_bar_time = [self.start // TF_SECONDS[tf] * TF_SECONDS[tf] for tf in _TFS]

        self.news: list[tuple[int, int]] = []
        self.news_active = False
        self.last_day = 0
        self.last_fri_pull = 0
        self.last_sun = 0
        self.first_wkl = False
        self.swb_daily_scan = True

        self._init_news()
        self._init_pivots()

    # ---- logging ---------------------------------------------------------
    def _rec(self, event: str, sid: int, side: int, price: float, sl: float = 0.0, tp: float = 0.0,
             vol: float = 0.0, ticket: int = 0, comment: str = "", detail: str = "") -> None:
        self.events.append({
            "t": self.tick_stamp, "event": event, "sid": sid,
            "strategy": self.ghosts[sid]["label"] if sid >= 0 else "-",
            "side": ("BUY", "SELL", "-")[side] if side in (0, 1) else "-",
            "price": price, "sl": sl, "tp": tp, "volume": vol, "ticket": ticket,
            "comment": comment, "detail": detail,
        })

    def _event_time(self) -> str:
        return _dt.datetime.fromtimestamp(self.tick_stamp, tz=_dt.timezone.utc).strftime("%Y.%m.%d %H:%M:%S")

    # ---- news -------------------------------------------------------------
    def _init_news(self) -> None:
        cfg = self.cfg
        self.news = []
        if not cfg.get("use_news") or cfg.get("news_source") != 0:
            return
        before, after = cfg["news_before"], cfg["news_after"]
        if cfg.get("news_nfp"):
            for d in _NFP:
                ev = _ts(d, "15:30")
                self.news.append((ev - before * 60, ev + after * 60))
        if cfg.get("news_fomc"):
            for d in _FOMC:
                ev = _ts(d, "20:30")
                self.news.append((ev - before * 60, ev + after * 60))

    # ---- bars helpers -----------------------------------------------------
    def _tf_bars(self, tf: str) -> dict[str, np.ndarray]:
        return self.bars[tf]

    def _closed_index(self, tf: str, now: int) -> int:
        """Index of the newest closed TF bar at ``now`` (relative to the forming bar)."""
        t = self.bars[tf]["time"]
        cur = now // TF_SECONDS[tf] * TF_SECONDS[tf]
        return int(np.searchsorted(t, cur, side="left")) - 1

    def _add_pivot(self, sid: int, t: int, price: float, side: int, update_new: bool = True) -> None:
        piv = self.pivots[sid]
        for p in piv:
            if p.t == t and p.side == side:
                return
        if len(piv) >= MAX_PIV:
            return
        piv.append(Pivot(int(t), float(price), side))
        if update_new and t >= self.newPT[sid][side]:
            self.newPT[sid][side] = int(t)

    def _init_pivots(self) -> None:
        for sid, c in enumerate(self.ghosts):
            if c["kind"] != "pivot":
                continue
            b = self._tf_bars(c["tf"])
            times, highs, lows = b["time"], b["high"], b["low"]
            j = self._closed_index(c["tf"], self.start)
            n = min(1800, j + 1)
            if n < c["L"] + c["R"] + 2:
                continue
            Rh = c["R"]
            Rs = c["R2"] if c["R2"] > 0 else c["R"]
            Rmin = min(Rh, Rs)
            for p in range(n - 1 - c["L"], Rmin - 1, -1):
                if p >= Rh:
                    ok = True
                    for k in range(1, c["L"] + 1):
                        if highs[j - p - k] > highs[j - p]:
                            ok = False
                            break
                    if ok:
                        for k in range(1, Rh + 1):
                            if highs[j - p + k] > highs[j - p]:
                                ok = False
                                break
                    if ok:
                        self._add_pivot(sid, int(times[j - p]), float(highs[j - p]), 0, update_new=False)
                if p >= Rs:
                    ok = True
                    for k in range(1, c["L"] + 1):
                        if lows[j - p - k] < lows[j - p]:
                            ok = False
                            break
                    if ok:
                        for k in range(1, Rs + 1):
                            if lows[j - p + k] < lows[j - p]:
                                ok = False
                                break
                    if ok:
                        self._add_pivot(sid, int(times[j - p]), float(lows[j - p]), 1, update_new=False)
        for sid in range(GHOSTS):
            self.pivots[sid].sort(key=lambda p: p.t)
            self.newPT[sid][0] = 0
            self.newPT[sid][1] = 0

    def _scan_pivots(self, sid: int, p_hi_shift: int, now: int) -> None:
        c = self.ghosts[sid]
        b = self._tf_bars(c["tf"])
        times, highs, lows = b["time"], b["high"], b["low"]
        j = self._closed_index(c["tf"], now)
        Rh = c["R"]
        Rs = c["R2"] if c["R2"] > 0 else c["R"]
        Rmax, Rmin = max(Rh, Rs), min(Rh, Rs)
        need = c["L"] + Rmax + 4 + p_hi_shift
        if need > 4000:
            need = 4000
        n = min(need, j + 1)
        if n < c["L"] + Rmax + 2:
            return
        p_to = min(Rmax + p_hi_shift, n - 1 - c["L"])
        for p in range(Rmin, p_to + 1):
            idx = j - p
            if p >= Rh:
                ok = True
                for k in range(1, c["L"] + 1):
                    if highs[idx - k] > highs[idx]:
                        ok = False
                        break
                if ok:
                    for k in range(1, Rh + 1):
                        if highs[idx + k] > highs[idx]:
                            ok = False
                            break
                if ok:
                    self._add_pivot(sid, int(times[idx]), float(highs[idx]), 0)
            if p >= Rs:
                ok = True
                for k in range(1, c["L"] + 1):
                    if lows[idx - k] < lows[idx]:
                        ok = False
                        break
                if ok:
                    for k in range(1, Rs + 1):
                        if lows[idx + k] < lows[idx]:
                            ok = False
                            break
                if ok:
                    self._add_pivot(sid, int(times[idx]), float(lows[idx]), 1)

    # ---- prices -----------------------------------------------------------
    def _entry_price(self, sid: int, side: int, level: float) -> float:
        c = self.ghosts[sid]
        return _norm(level - c["buyOff"]) if side == 0 else _norm(level + c["sellOff"])

    def _sl_price(self, sid: int, side: int, entry: float) -> float:
        c = self.ghosts[sid]
        return _norm(entry - c["buySL"]) if side == 0 else _norm(entry + c["sellSL"])

    def _tp_price(self, sid: int, side: int, entry: float) -> float:
        c = self.ghosts[sid]
        return _norm(entry + c["buyTP"]) if side == 0 else _norm(entry - c["sellTP"])

    def _pivot_active(self, sid: int, pidx: int) -> bool:
        for s in range(SIDES):
            for k in range(MAX_SLOTS):
                sl = self.slots[sid][s][k]
                if sl.active and sl.pivotIdx == pidx:
                    return True
        return False

    def _best_pivot(self, sid: int, side: int, bid: float, ask: float) -> int:
        c = self.ghosts[sid]
        piv = self.pivots[sid]
        for i in range(len(piv) - 1, -1, -1):
            p = piv[i]
            if p.side != side:
                continue
            if c["rearmAfterFill"]:
                if self._pivot_active(sid, i):
                    continue
            elif p.used:
                continue
            if side == 0:
                ent = _norm(p.price - c["buyOff"])
                if ent > ask + EPS:
                    return i
            else:
                ent = _norm(p.price + c["sellOff"])
                if ent < bid - EPS:
                    return i
        return -1

    # ---- gates ------------------------------------------------------------
    @staticmethod
    def _trading_allowed(t: int) -> bool:
        if t < GR_START:
            return False
        h, m, _ = _hms(t)
        if h == 22 or h == 0:
            return False
        if h == 1 and m < 15:
            return False
        return True

    def _spread_ok(self, bid: float, ask: float) -> bool:
        lim = self.cfg.get("max_spread_points", 80.0)
        if lim <= 0:
            return True
        return (ask - bid) <= lim

    def _pending_lots(self, side: int) -> float:
        total = 0.0
        for sid in range(GHOSTS):
            for k in range(MAX_SLOTS):
                s = self.slots[sid][side][k]
                if s.active and s.state == 1:
                    total += s.vol
        return total

    def _open_position_count(self, sid: int, side: int) -> int:
        n = 0
        for k in range(MAX_SLOTS):
            s = self.slots[sid][side][k]
            if s.active and s.state == 2:
                n += 1
        return n

    def _equity(self, bid: float, ask: float) -> float:
        eq = self.balance
        for pos in self.positions.values():
            if pos["side"] == 0:
                eq += (bid - pos["entry"]) * pos["vol"] * CONTRACT
            else:
                eq += (pos["entry"] - ask) * pos["vol"] * CONTRACT
            eq += pos.get("swap", 0.0)
        return eq

    def _calc_volume(self, sid: int, sl_dist: float, bid: float, ask: float) -> float:
        c = self.ghosts[sid]
        eq = self._equity(bid, ask)
        step = VOLUME_STEP
        if c["lotMode"] == 0:
            raw = c["fixedLot"]
        elif c["lotMode"] == 1:
            raw = eq * (c["riskPct"] / 100.0) / (sl_dist * CONTRACT) if sl_dist > 0 else 0.0
        else:
            raw = eq / max(c["balRef"], 0.0001) * c["fixedLot"]
        v = math.floor(raw / step + 1e-9) * step
        v = max(VOLUME_MIN, min(VOLUME_MAX, v))
        return _norm(v)

    # ---- broker stub ------------------------------------------------------
    def _market_closed(self, now: int) -> bool:
        """Broker session observed in the oracle trace.

        * Sunday trading opens at 23:10 ('market closed' before that).
        * Server hour 22 rejects order operations ('market closed'): the only
          hour-22 event all week is a failed INB cancel at 22:01:00.
        """
        h, m, s = _hms(now)
        if h == 22 or (h == 23 and m < 5):
            return True
        if _dow(now) == 0 and h * 3600 + m * 60 + s < 23 * 3600 + 10 * 60:
            return True
        return False

    def _place_pending(self, sid: int, side: int, k: int, entry: float, sl: float, tp: float,
                       vol: float, code: str, comment: str, pivot_idx: int, bid: float,
                       ask: float, now: int) -> bool:
        c = self.ghosts[sid]
        entry, sl, tp = _norm(entry), _norm(sl), _norm(tp)
        if side == 0:
            if sl >= entry or tp <= entry:
                return False
        else:
            if sl <= entry or tp >= entry:
                return False
        fail = None
        if self._market_closed(now):
            fail = "10018 market closed"
        elif side == 0:
            if entry - ask < STOPS_LEVEL - 1e-9:
                fail = "10015 invalid price"
            elif entry - sl < STOPS_LEVEL - 1e-9 or tp - entry < STOPS_LEVEL - 1e-9:
                fail = "10016 invalid stops"
        else:
            if bid - entry < STOPS_LEVEL - 1e-9:
                fail = "10015 invalid price"
            elif sl - entry < STOPS_LEVEL - 1e-9 or entry - tp < STOPS_LEVEL - 1e-9:
                fail = "10016 invalid stops"
        if fail is not None:
            self.place_fail += 1
            if self.place_fail <= 20:
                self._rec("PLACE_FAIL", sid, side, entry, sl, tp, vol, 0, comment, "rc=" + fail)
            return False
        ticket = self.next_ticket
        self.next_ticket += 1
        s = Slot()
        s.active = True
        s.state = 1
        s.ticket = ticket
        s.entry, s.sl, s.tp, s.vol = entry, sl, tp, vol
        s.logicalSL = sl
        s.peak = entry
        s.code, s.comment = code, comment
        s.pivotIdx = pivot_idx
        self.slots[sid][side][k] = s
        self.live_pending.add(ticket)
        if self.fill_latency_bars > 0:
            self._pending_placed += 1
            self._pending_meta[ticket] = {
                "ticket": ticket, "sid": sid, "side": side, "order_price": entry,
                "placed_at": now, "eligible_at": now + self.fill_latency_bars * 60,
                "eligible_checked": False, "triggered_while_ineligible": False,
            }
        self._rec("PLACE", sid, side, entry, sl, tp, vol, ticket, comment,
                  "pivot=%d lots=%.2f" % (pivot_idx, self._pending_lots(side)))
        return True

    def _make_code(self) -> str:
        chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        return "".join(chars[self.rng.randrange(36)] for _ in range(6))

    # ---- position lifecycle ----------------------------------------------
    def _open_trade_record(self, ticket: int, sid: int, side: int, entry: float, vol: float,
                           now: int, comment: str) -> None:
        # A trade is recorded on fill; close fields are filled in later.
        self._live_trades[ticket] = {
            "ticket": ticket, "strategy": self.ghosts[sid]["label"], "sid": sid, "side": side,
            "volume": round(vol, 2), "open_price": entry, "open_time": now,
            "entry_comment": comment, "close_time": None, "close_price": None,
            "profit": 0.0, "swap": 0.0, "balance_after": None, "comment": "", "exit_reason": "",
        }

    def _accrue_swap(self, now: int) -> None:
        """Charge symbol swap at each server-day (00:00) boundary crossed.

        A position is charged when it is open before the boundary.  The
        rollover named by SYMBOL_SWAP_ROLLOVER3DAYS is the day the rollover
        starts (docs: "rolled over from Wednesday to Thursday" for Wednesday),
        i.e. the boundary's previous day.  A tick gap across several days
        charges each missed midnight.  Accrual is stored on the open position
        and in equity (floating), and settled in the closing deal.
        """
        spec = getattr(self, "swap", None)
        if spec is None:
            return
        day = now // 86400
        prev = getattr(self, "_swap_day", None)
        self._swap_day = day
        if prev is None or day <= prev:
            return
        roll3 = int(spec.get("swap_rollover3days", -1))
        for d in range(prev + 1, day + 1):
            midnight = d * 86400
            mult = 3 if _dow(midnight - 1) == roll3 else 1
            for ticket, pos in self.positions.items():
                if pos["open_time"] >= midnight:
                    continue
                amount = _swap_cash(spec, pos["side"], pos["vol"]) * mult
                pos["swap"] = pos.get("swap", 0.0) + amount
                tr = self._live_trades.get(ticket)
                if tr is not None:
                    tr["swap"] = tr.get("swap", 0.0) + amount

    def _close_position(self, ticket: int, price: float, now: int, reason: str,
                        stamp: int | None = None) -> None:
        pos = self.positions.pop(ticket)
        tr = self._live_trades.pop(ticket)
        side, entry, vol = pos["side"], pos["entry"], pos["vol"]
        raw = ((price - entry) if side == 0 else (entry - price)) * vol * CONTRACT
        profit = round(raw + 1e-9, 2)
        swap = round(tr.get("swap", 0.0) + 1e-9, 2)
        net = round(profit + swap, 2)
        self.balance = round(self.balance + net, 2)
        close_ts = now if stamp is None else stamp
        tr["close_time"], tr["close_price"] = close_ts, price
        tr["profit"] = profit
        tr["swap"] = swap
        tr["net_profit"] = net
        tr["balance_after"] = self.balance
        tr["comment"] = reason
        tr["exit_reason"] = {"sl": "Stop Loss", "tp": "Take Profit"}.get(reason, reason)
        tr["duration_seconds"] = close_ts - tr["open_time"]
        self.trades.append(tr)
        self.closed_tickets.add(ticket)

    def _on_position_gone(self, sid: int, side: int, k: int, was_filled: bool, now: int) -> None:
        s = self.slots[sid][side][k]
        self._rec("EXIT" if was_filled else "CANCEL_GONE", sid, side, s.entry, s.sl, s.tp, s.vol,
                  s.ticket, s.comment, "")
        if was_filled and self.ghosts[sid]["rearmAfterFill"]:
            s.state = 0
            s.active = True
            s.rearm = True
            s.rearmKind = 2 if self.ghosts[sid]["kind"] == "pivot" else 1
            s.rearmAt = 0
            s.virt = False
            s.closing = False
        else:
            s.active = False
            s.state = 0
            s.ticket = 0
            s.rearm = False
            s.rearmKind = 0
            s.rearmAt = 0
            s.virt = False
            s.closing = False
            s.pivotIdx = -1

    def _process_slots(self, now: int) -> None:
        for sid in range(GHOSTS):
            c = self.ghosts[sid]
            for side in range(SIDES):
                cap = c["capBuy"] if side == 0 else c["capSell"]
                for k in range(cap):
                    s = self.slots[sid][side][k]
                    if not s.active:
                        continue
                    if s.state == 1:
                        if s.ticket in self.live_pending:
                            continue
                        if s.ticket in self.positions:
                            pos = self.positions[s.ticket]
                            s.state = 2
                            s.entry = pos["entry"]
                            s.sl = pos["sl"]
                            s.tp = pos["tp"]
                            s.vol = pos["vol"]
                            s.logicalSL = s.sl
                            s.peak = s.entry
                            s.virt = False
                            s.closing = False
                            self._rec("FILL", sid, side, s.entry, s.sl, s.tp, s.vol, s.ticket,
                                      s.comment, "")
                        elif s.ticket in self.closed_tickets:
                            self.closed_tickets.discard(s.ticket)
                            self._on_position_gone(sid, side, k, True, now)
                        else:
                            self._on_position_gone(sid, side, k, False, now)
                    elif s.state == 2:
                        if s.ticket not in self.positions:
                            self.closed_tickets.discard(s.ticket)
                            self._on_position_gone(sid, side, k, True, now)

    # ---- trailing ---------------------------------------------------------
    @staticmethod
    def _stops_already_hit(side: int, sl: float, tp: float, bid: float, ask: float) -> bool:
        """Oracle: a PositionModify on a position whose SL/TP is already reached at the
        current quote is rejected as frozen (rc=10029). Window 2: GR-LDN BUY 2025-05-18
        23:10:00, bid 3242.49 above TP 3236.34 -> TRAIL_VIRT rc=10029."""
        if side == 0:
            return bid <= sl + EPS or bid >= tp - EPS
        return ask >= sl - EPS or ask <= tp + EPS

    def _manage_trailing(self, now: int, bid: float, ask: float) -> None:
        for sid in range(GHOSTS):
            c = self.ghosts[sid]
            for side in range(SIDES):
                cap = c["capBuy"] if side == 0 else c["capSell"]
                for k in range(cap):
                    s = self.slots[sid][side][k]
                    if not s.active or s.state != 2:
                        continue
                    pos = self.positions.get(s.ticket)
                    if pos is None or s.closing:
                        continue
                    entry = pos["entry"]
                    cur_sl = pos["sl"]
                    tp = pos["tp"]
                    a = c["aBuy"] if side == 0 else c["aSell"]
                    tr = c["tBuy"] if side == 0 else c["tSell"]
                    if side == 0:
                        if bid > s.peak:
                            s.peak = bid
                        m = s.peak - entry
                        if m >= a:
                            cand = _norm(s.peak - tr)
                            if cand > s.logicalSL + EPS:
                                s.logicalSL = cand
                                if cand > cur_sl + EPS:
                                    if self._market_closed(now):
                                        # Oracle: a modify during the closed session is rejected
                                        # (market closed); the EA keeps logicalSL and goes virtual.
                                        if not s.virt:
                                            self._rec("TRAIL_VIRT", sid, side, bid, cand, tp, s.vol,
                                                      s.ticket, s.comment, "rc=10018")
                                        s.virt = True
                                    elif self._stops_already_hit(side, cur_sl, tp, bid, ask):
                                        if not s.virt:
                                            self._rec("TRAIL_VIRT", sid, side, bid, cand, tp, s.vol,
                                                      s.ticket, s.comment, "rc=10029")
                                        s.virt = True
                                    else:
                                        pos["sl"] = cand
                                        s.sl = cand
                                        s.virt = False
                                        self._rec("TRAIL", sid, side, bid, cand, tp, s.vol,
                                                  s.ticket, s.comment, "broker")
                        if s.virt and bid <= s.logicalSL + EPS and not self._market_closed(now):
                            self._close_position(s.ticket, bid, now, "virtual")
                            s.closing = True
                            self._rec("VIRT_CLOSE", sid, side, bid, s.logicalSL, tp, s.vol,
                                      s.ticket, s.comment, "")
                    else:
                        if ask < s.peak:
                            s.peak = ask
                        m = entry - s.peak
                        if m >= a:
                            cand = _norm(s.peak + tr)
                            if cand < s.logicalSL - EPS:
                                s.logicalSL = cand
                                if cand < cur_sl - EPS:
                                    if self._market_closed(now):
                                        if not s.virt:
                                            self._rec("TRAIL_VIRT", sid, side, ask, cand, tp, s.vol,
                                                      s.ticket, s.comment, "rc=10018")
                                        s.virt = True
                                    elif self._stops_already_hit(side, cur_sl, tp, bid, ask):
                                        if not s.virt:
                                            self._rec("TRAIL_VIRT", sid, side, ask, cand, tp, s.vol,
                                                      s.ticket, s.comment, "rc=10029")
                                        s.virt = True
                                    else:
                                        pos["sl"] = cand
                                        s.sl = cand
                                        s.virt = False
                                        self._rec("TRAIL", sid, side, ask, cand, tp, s.vol,
                                                  s.ticket, s.comment, "broker")
                        if s.virt and ask >= s.logicalSL - EPS and not self._market_closed(now):
                            self._close_position(s.ticket, ask, now, "virtual")
                            s.closing = True
                            self._rec("VIRT_CLOSE", sid, side, ask, s.logicalSL, tp, s.vol,
                                      s.ticket, s.comment, "")

    # ---- order pulls / re-arms -------------------------------------------
    def _queue_rearm(self, s: Slot, ready_at: int) -> None:
        s.state = 0
        s.rearm = True
        s.rearmKind = 1
        s.rearmAt = ready_at
        s.active = True
        s.virt = False
        s.closing = False

    def _cancel_pending(self, sid: int, side: int, k: int, ready_at: int, keep_comment: bool,
                        bid: float, ask: float, now: int) -> bool:
        s = self.slots[sid][side][k]
        if not s.active or s.state != 1:
            return False
        if s.ticket not in self.live_pending:
            # already filled/closed at this tick's server phase; the EA still thinks it is a pending
            self._rec("CANCEL_FAIL", sid, side, s.entry, s.sl, s.tp, s.vol, s.ticket, s.comment,
                      "rc=10013")
            return False
        if self._market_closed(now):
            self._rec("CANCEL_FAIL", sid, side, s.entry, s.sl, s.tp, s.vol, s.ticket, s.comment,
                      "rc=10018")
            return False
        self.live_pending.discard(s.ticket)
        if self.fill_latency_bars > 0:
            meta = self._pending_meta.pop(s.ticket, None)
            if meta is not None:
                if now < meta["eligible_at"]:
                    self._canceled_while_ineligible += 1
                else:
                    self._canceled_after_eligible += 1
        self._rec("CANCEL", sid, side, s.entry, s.sl, s.tp, s.vol, s.ticket, s.comment,
                  "queue rearm" if keep_comment else "drop")
        if keep_comment:
            self._queue_rearm(s, ready_at)
        else:
            s.active = False
            s.state = 0
            s.ticket = 0
            s.rearm = False
            s.rearmKind = 0
            s.rearmAt = 0
            s.virt = False
            s.closing = False
            s.pivotIdx = -1
        return True

    def _pull_all_pending(self, ready_at: int, keep_comment: bool, bid: float, ask: float,
                          now: int) -> None:
        for sid in range(GHOSTS):
            for side in range(SIDES):
                cap = self.ghosts[sid]["capBuy"] if side == 0 else self.ghosts[sid]["capSell"]
                for k in range(cap):
                    s = self.slots[sid][side][k]
                    if s.active and s.state == 1:
                        self._cancel_pending(sid, side, k, ready_at, keep_comment, bid, ask, now)

    def _close_all_open(self, bid: float, ask: float, now: int) -> None:
        for sid in range(GHOSTS):
            for side in range(SIDES):
                cap = self.ghosts[sid]["capBuy"] if side == 0 else self.ghosts[sid]["capSell"]
                for k in range(cap):
                    s = self.slots[sid][side][k]
                    if not s.active or s.state != 2 or s.closing:
                        continue
                    if s.ticket not in self.positions:
                        continue
                    price = bid if side == 0 else ask
                    # The oracle report stamps the news-driven market-close deal 5s after
                    # the EA request tick (15:00:00 tick -> close deal 15:00:05).
                    self._close_position(s.ticket, price, now, "TN close", stamp=now + 5)
                    s.closing = True
                    self._rec("NEWS_CLOSE", sid, side, bid, s.sl, s.tp, s.vol, s.ticket,
                              s.comment, "")

    # ---- candidate helpers ------------------------------------------------
    def _set_candidate(self, sid: int, side: int, level: float) -> None:
        self.candHas[sid][side] = True
        self.candLevel[sid][side] = level
        self.candUsed[sid][side] = False

    def _fill_swb_grid(self, daily_scan: bool, now: int, bid: float, ask: float) -> None:
        c = self.ghosts[0]
        if not c["enabled"]:
            return
        if not self._trading_allowed(now) or self.news_active or not self._spread_ok(bid, ask):
            return
        sid = 0
        for side in range(SIDES):
            cap = c["capBuy"] if side == 0 else c["capSell"]
            pushed = self.newPT[sid][side] != 0
            if pushed:
                bp = self._best_pivot(sid, side, bid, ask)
                if bp < 0 or self.pivots[sid][bp].t != self.newPT[sid][side]:
                    continue
            elif not daily_scan:
                continue
            thr = -1e100 if side == 0 else 1e100
            for k in range(cap):
                if self.slots[sid][side][k].active:
                    continue
                if self._open_position_count(sid, side) >= self.cfg["max_positions_per_side"]:
                    break
                best = -1
                piv = self.pivots[sid]
                for i in range(len(piv) - 1, -1, -1):
                    p = piv[i]
                    if p.side != side or self._pivot_active(sid, i):
                        continue
                    conf = p.t + (c["R"] + 1) * 3600
                    if now - conf > 240 * 3600:
                        continue
                    ent = self._entry_price(sid, side, p.price)
                    if side == 0:
                        if ent <= ask + EPS or ent <= thr + EPS:
                            continue
                    else:
                        if ent >= bid - EPS or ent >= thr - EPS:
                            continue
                    best = i
                    break
                if best < 0:
                    break
                entry = self._entry_price(sid, side, piv[best].price)
                sl = self._sl_price(sid, side, entry)
                tp = self._tp_price(sid, side, entry)
                sl_dist = entry - sl if side == 0 else sl - entry
                vol = self._calc_volume(sid, sl_dist, bid, ask)
                if self._pending_lots(side) + vol > MAX_PENDING_LOTS:
                    break
                code = self._make_code()
                comment = c["label"] + "|" + code
                if self._place_pending(sid, side, k, entry, sl, tp, vol, code, comment, best,
                                       bid, ask, now):
                    thr = entry
                    if pushed:
                        pushed = False
                else:
                    break

    # ---- OnNewBar ---------------------------------------------------------
    def _on_new_bar(self, tf: str, missed: int, now: int, bid: float, ask: float) -> None:
        for sid, c in enumerate(self.ghosts):
            if c["tf"] != tf:
                continue
            if c["kind"] == "pivot":
                self.newPT[sid][0] = 0
                self.newPT[sid][1] = 0
                self._scan_pivots(sid, max(missed, 1) - 1, now)
                if c["capBuy"] == 1 and c["capSell"] == 1:
                    for side in range(SIDES):
                        if self.newPT[sid][side] == 0:
                            continue
                        best = self._best_pivot(sid, side, bid, ask)
                        if best < 0:
                            continue
                        if self.pivots[sid][best].t != self.newPT[sid][side]:
                            continue
                        new_entry = self._entry_price(sid, side, self.pivots[sid][best].price)
                        for k in range(MAX_SLOTS):
                            s = self.slots[sid][side][k]
                            if s.active and s.state == 1:
                                cur_entry = s.entry
                                better = (new_entry < cur_entry - EPS) if side == 0 else (
                                    new_entry > cur_entry + EPS)
                                if better:
                                    self._cancel_pending(sid, side, k, 0, False, bid, ask, now)
            elif c["kind"] == "inb":
                j = self._closed_index("H1", now)
                if j < 1:
                    continue
                h1 = self._tf_bars("H1")
                r0h, r0l, r1h, r1l = h1["high"][j], h1["low"][j], h1["high"][j - 1], h1["low"][j - 1]
                if r0h <= r1h and r0l >= r1l:
                    self._set_candidate(sid, 0, float(r1h))
                    self._set_candidate(sid, 1, float(r1l))
                    for side in range(SIDES):
                        for k in range(MAX_SLOTS):
                            s = self.slots[sid][side][k]
                            if s.active and s.state == 1:
                                self._cancel_pending(sid, side, k, 0, False, bid, ask, now)
            elif c["kind"] == "asr":
                j = self._closed_index("H1", now)
                if j + 1 < 8:
                    continue
                h1 = self._tf_bars("H1")
                r0t = int(h1["time"][j])
                h0, m0, s0 = _hms(r0t)
                if h0 != 7:
                    continue
                day_start = r0t - (h0 * 3600 + m0 * 60 + s0)
                n = min(16, j + 1)
                hh, ll = -1e100, 1e100
                for i in range(n):
                    idx = j - i
                    t = int(h1["time"][idx])
                    if t < day_start + 3600:
                        break
                    if t > day_start + 7 * 3600:
                        continue
                    hh = max(hh, float(h1["high"][idx]))
                    ll = min(ll, float(h1["low"][idx]))
                if hh > -1e90:
                    self._set_candidate(sid, 0, hh)
                    self._set_candidate(sid, 1, ll)
                    for side in range(SIDES):
                        for k in range(MAX_SLOTS):
                            s = self.slots[sid][side][k]
                            if s.active and s.state == 1:
                                self._cancel_pending(sid, side, k, 0, False, bid, ask, now)
            elif c["kind"] == "ldn":
                j = self._closed_index("H1", now)
                if j + 1 < 8:
                    continue
                h1 = self._tf_bars("H1")
                r0t = int(h1["time"][j])
                h0, m0, s0 = _hms(r0t)
                if h0 != 12:
                    continue
                day_start = r0t - (h0 * 3600 + m0 * 60 + s0)
                n = min(16, j + 1)
                hh, ll = -1e100, 1e100
                for i in range(n):
                    idx = j - i
                    t = int(h1["time"][idx])
                    if t < day_start + 9 * 3600:
                        break
                    if t > day_start + 12 * 3600:
                        continue
                    hh = max(hh, float(h1["high"][idx]))
                    ll = min(ll, float(h1["low"][idx]))
                if hh > -1e90:
                    self._set_candidate(sid, 0, hh)
                    self._set_candidate(sid, 1, ll)
                    for side in range(SIDES):
                        for k in range(MAX_SLOTS):
                            s = self.slots[sid][side][k]
                            if s.active and s.state == 1:
                                self._cancel_pending(sid, side, k, 0, False, bid, ask, now)
        if tf == "H1":
            trig = (self.newPT[0][0] != 0 or self.newPT[0][1] != 0 or self.swb_daily_scan)
            if trig:
                self._fill_swb_grid(self.swb_daily_scan, now, bid, ask)
            self.swb_daily_scan = False

    def _tick_bars(self, now: int, bid: float, ask: float) -> None:
        for i, tf in enumerate(_TFS):
            sec = TF_SECONDS[tf]
            bt = now // sec * sec
            if self.tf_bar_time[i] == 0:
                self.tf_bar_time[i] = bt
                continue
            if bt != self.tf_bar_time[i]:
                missed = (bt - self.tf_bar_time[i]) // sec
                missed = max(1, min(600, missed))
                self.tf_bar_time[i] = bt
                self._on_new_bar(tf, missed, now, bid, ask)

    # ---- timed events -----------------------------------------------------
    def _daily_open_block(self, now: int, bid: float, ask: float) -> None:
        self.swb_daily_scan = True
        d1 = self._tf_bars("D1")
        j = self._closed_index("D1", now)  # last completed D1 bar before today's
        # PDB: previous completed D1 bar high/low
        if j + 1 >= 2:
            self._set_candidate(6, 0, float(d1["high"][j]))
            self._set_candidate(6, 1, float(d1["low"][j]))
        monday = _dow(now) == 1
        if monday or not self.first_wkl:
            self.first_wkl = True
            for side in range(SIDES):
                for k in range(MAX_SLOTS):
                    s = self.slots[10][side][k]
                    if s.active and s.state == 1:
                        self._cancel_pending(10, side, k, 0, False, bid, ask, now)
            if j + 1 >= 7:
                hh = max(float(d1["high"][j - i]) for i in range(6))
                ll = min(float(d1["low"][j - i]) for i in range(6))
                self._set_candidate(10, 0, hh)
                self._set_candidate(10, 1, ll)

    def _in_news(self, now: int) -> bool:
        for a, b in self.news:
            if a <= now < b:
                return True
        return False

    def _timed_events(self, now: int, bid: float, ask: float) -> None:
        cfg = self.cfg
        in_news = self._in_news(now)
        if in_news and not self.news_active:
            self.news_active = True
            ready_at = now + 3600
            for a, b in self.news:
                if a <= now < b:
                    ready_at = b
                    break
            self._rec("NEWS_START", -1, -1, 0.0, detail="")
            self._pull_all_pending(ready_at, True, bid, ask, now)
            if cfg.get("news_open_trades", 1) != 0:
                self._close_all_open(bid, ask, now)
        elif not in_news and self.news_active:
            self.news_active = False
            self._rec("NEWS_END", -1, -1, 0.0, detail="")

        h, m, s = _hms(now)
        dow = _dow(now)
        day_key = now - now % 86400

        if dow == 5 and h == 15 and m == 0 and s < 3:
            if self.last_fri_pull != day_key:
                self.last_fri_pull = day_key
                ready_at = day_key + 16 * 3600
                self._rec("WEEKEND_PULL", -1, -1, 0.0)
                self._pull_all_pending(ready_at, True, bid, ask, now)

        roll_day = 1 <= dow <= 4 and h == 23 and m == 5
        roll_sun = dow == 0 and h == 23 and m == 10 and cfg["mode"] != 1
        if roll_day or roll_sun:
            if self.last_sun != day_key:
                self.last_sun = day_key
                qbo_ready = self._next_0115(now)
                for sid in (1, 7, 8, 11):
                    keep = sid == 1
                    for side in range(SIDES):
                        for k in range(MAX_SLOTS):
                            sl = self.slots[sid][side][k]
                            if sl.active and sl.state == 1:
                                self._cancel_pending(sid, side, k, qbo_ready if keep else 0,
                                                     keep, bid, ask, now)
                if roll_sun:
                    for sid in range(GHOSTS):
                        if sid in (1, 7, 8, 11):
                            continue
                        for k in range(MAX_SLOTS):
                            sl = self.slots[sid][1][k]
                            if sl.active and sl.state == 1:
                                self._cancel_pending(sid, 1, k, now + 40, True, bid, ask, now)

        if h > 1 or (h == 1 and m >= 15):
            if self.last_day != day_key:
                self.last_day = day_key
                self._daily_open_block(now, bid, ask)

        if h == 12 and m == 0 and s < 3:
            for side in range(SIDES):
                for k in range(MAX_SLOTS):
                    sl = self.slots[6][side][k]
                    if sl.active and sl.state == 1:
                        self._cancel_pending(6, side, k, 0, False, bid, ask, now)

    @staticmethod
    def _next_0115(now: int) -> int:
        g = _time.gmtime(now)
        x = int(_dt.datetime(g.tm_year, g.tm_mon, g.tm_mday, 1, 15, tzinfo=_dt.timezone.utc).timestamp())
        if x <= now:
            x += 86400
        return x

    # ---- placement --------------------------------------------------------
    def _try_queue_rearm(self, sid: int, side: int, k: int, bid: float, ask: float,
                         now: int) -> int:
        s = self.slots[sid][side][k]
        if not s.active or s.state != 0 or not s.rearm:
            return 0
        if side == 0:
            if s.entry <= ask + EPS:
                return -1
        else:
            if s.entry >= bid - EPS:
                return -1
        if self._pending_lots(side) > MAX_PENDING_LOTS:
            return 0
        sl_dist = (s.entry - s.sl) if side == 0 else (s.sl - s.entry)
        vol = self._calc_volume(sid, sl_dist, bid, ask)
        if self._pending_lots(side) + vol > MAX_PENDING_LOTS:
            return 0
        entry, sl, tp = s.entry, s.sl, s.tp
        code, comment, pidx = s.code, s.comment, s.pivotIdx
        if self._place_pending(sid, side, k, entry, sl, tp, vol, code, comment, pidx,
                               bid, ask, now):
            self._rec("REARM", sid, side, entry, sl, tp, vol,
                      self.slots[sid][side][k].ticket, comment, "")
            return 1
        return 0

    def _place_from_candidate(self, sid: int, side: int, k: int, bid: float, ask: float,
                              now: int) -> None:
        c = self.ghosts[sid]
        if not self.candHas[sid][side] or self.candUsed[sid][side]:
            return
        lvl = self.candLevel[sid][side]
        entry = self._entry_price(sid, side, lvl)
        if side == 0:
            if entry <= ask + EPS:
                return
        else:
            if entry >= bid - EPS:
                return
        sl = self._sl_price(sid, side, entry)
        tp = self._tp_price(sid, side, entry)
        sl_dist = entry - sl if side == 0 else sl - entry
        vol = self._calc_volume(sid, sl_dist, bid, ask)
        if self._pending_lots(side) + vol > MAX_PENDING_LOTS:
            return
        code = self._make_code()
        comment = c["label"] + "|" + code
        if self._place_pending(sid, side, k, entry, sl, tp, vol, code, comment, -1, bid, ask, now):
            self.candUsed[sid][side] = True

    def _place_new_entries(self, now: int, bid: float, ask: float) -> None:
        if not self._trading_allowed(now):
            return
        if self.news_active:
            return
        if not self._spread_ok(bid, ask):
            return
        max_pos = self.cfg["max_positions_per_side"]
        for sid, c in enumerate(self.ghosts):
            if not c["enabled"]:
                continue
            if c["kind"] == "pdb" and now < GR_START:
                continue
            for side in range(SIDES):
                cap = c["capBuy"] if side == 0 else c["capSell"]
                if c["kind"] == "pivot":
                    for k in range(cap):
                        s = self.slots[sid][side][k]
                        if s.active:
                            free_it = False
                            if s.state == 0 and s.rearm and now >= s.rearmAt:
                                r = self._try_queue_rearm(sid, side, k, bid, ask, now)
                                if r == 1:
                                    continue
                                if r == -1 and s.rearmKind == 2:
                                    free_it = True
                                if not free_it:
                                    continue
                            else:
                                continue
                            if free_it:
                                s.active = False
                                s.rearm = False
                                s.rearmKind = 0
                                s.pivotIdx = -1
                        if c["capBuy"] > 1 or c["capSell"] > 1:
                            continue
                        if self._open_position_count(sid, side) >= max_pos:
                            continue
                        best = self._best_pivot(sid, side, bid, ask)
                        if best < 0:
                            continue
                        lvl = self.pivots[sid][best].price
                        entry = self._entry_price(sid, side, lvl)
                        sl = self._sl_price(sid, side, entry)
                        tp = self._tp_price(sid, side, entry)
                        sl_dist = entry - sl if side == 0 else sl - entry
                        vol = self._calc_volume(sid, sl_dist, bid, ask)
                        if self._pending_lots(side) + vol > MAX_PENDING_LOTS:
                            continue
                        code = self._make_code()
                        comment = c["label"] + "|" + code
                        if self._place_pending(sid, side, k, entry, sl, tp, vol, code, comment,
                                               best, bid, ask, now):
                            if not c["rearmAfterFill"]:
                                self.pivots[sid][best].used = True
                else:
                    for k in range(cap):
                        s = self.slots[sid][side][k]
                        if s.active:
                            if s.state == 0 and s.rearm and now >= s.rearmAt:
                                self._try_queue_rearm(sid, side, k, bid, ask, now)
                            continue
                        if self._open_position_count(sid, side) >= max_pos:
                            continue
                        self._place_from_candidate(sid, side, k, bid, ask, now)

    # ---- tick -------------------------------------------------------------
    def _pre_tick(self, now: int, bid: float, ask: float) -> None:
        self._accrue_swap(now)
        # The tester's server does not trigger orders/positions while the session is closed.
        if self._market_closed(now):
            return
        # 1) trigger resting stop orders
        for sid in range(GHOSTS):
            c = self.ghosts[sid]
            for side in range(SIDES):
                cap = c["capBuy"] if side == 0 else c["capSell"]
                for k in range(cap):
                    s = self.slots[sid][side][k]
                    if not s.active or s.state != 1:
                        continue
                    if s.ticket in self.positions:
                        continue
                    if side == 0:
                        trig = ask >= s.entry - EPS
                    else:
                        trig = bid <= s.entry + EPS
                    fill_price = s.entry
                    fill_kind = "trigger_price"
                    meta = (self._pending_meta.get(s.ticket)
                            if self.fill_latency_bars > 0 else None)
                    if meta is not None:
                        if now < meta["eligible_at"]:
                            if trig and not meta["triggered_while_ineligible"]:
                                meta["triggered_while_ineligible"] = True
                                self._ineligible_triggers += 1
                            continue
                        if not meta["eligible_checked"]:
                            meta["eligible_checked"] = True
                            if trig:
                                # Already through the trigger at the first eligible tick:
                                # a gap/through fill at this tick's actual quote.
                                fill_price = _norm(ask if side == 0 else bid)
                                fill_kind = "gap_at_first_eligible_check"
                    if trig:
                        self.live_pending.discard(s.ticket)
                        fill_price = _norm(fill_price)
                        self.positions[s.ticket] = {
                            "ticket": s.ticket, "sid": sid, "side": side, "entry": fill_price,
                            "sl": s.sl, "tp": s.tp, "vol": s.vol, "open_time": now,
                            "comment": s.comment,
                        }
                        self._open_trade_record(s.ticket, sid, side, fill_price, s.vol, now,
                                                s.comment)
                        if meta is not None:
                            self._pending_meta.pop(s.ticket, None)
                            if fill_kind == "gap_at_first_eligible_check":
                                self._gap_fills += 1
                            else:
                                self._trigger_fills += 1
                            self.fill_records.append({
                                "ticket": s.ticket, "sid": sid,
                                "side": ("buy", "sell")[side],
                                "order_price": s.entry, "fill_price": fill_price,
                                "placed_at": meta["placed_at"],
                                "eligible_at": meta["eligible_at"], "filled_at": now,
                                "fill_kind": fill_kind,
                                "triggered_while_ineligible": meta["triggered_while_ineligible"],
                            })
        # 2) SL / TP of open positions. The tester checks stops before pending orders
        #    trigger, so a position filled on this tick cannot exit until the next tick
        #    (window 2: SWB 2025-05-14 04:01:20/12:18:59, LDN 2025-05-18 23:10:00).
        for ticket, pos in list(self.positions.items()):
            if pos["open_time"] == now:
                continue
            side = pos["side"]
            if side == 0:
                if bid <= pos["sl"] + EPS:
                    self._close_position(ticket, pos["sl"], now, "sl")
                elif bid >= pos["tp"] - EPS:
                    self._close_position(ticket, pos["tp"], now, "tp")
            else:
                if ask >= pos["sl"] - EPS:
                    self._close_position(ticket, pos["sl"], now, "sl")
                elif ask <= pos["tp"] + EPS:
                    self._close_position(ticket, pos["tp"], now, "tp")

    def _on_tick(self, now: int, bid: float, ask: float) -> None:
        self.tick_stamp = now
        self._tick_bars(now, bid, ask)
        self._timed_events(now, bid, ask)
        self._process_slots(now)
        self._manage_trailing(now, bid, ask)
        self._process_slots(now)
        self._place_new_entries(now, bid, ask)

    def run(self) -> dict[str, Any]:
        m1 = self.bars["M1"]
        times = m1["time"]
        i0 = int(np.searchsorted(times, self.start, side="left"))
        i1 = int(np.searchsorted(times, self.end, side="left"))
        for i in range(i0, i1):
            b = m1
            now_bar = int(times[i])
            o, h, l, c = float(b["open"][i]), float(b["high"][i]), float(b["low"][i]), float(b["close"][i])
            for _sec, bid, ask in _tick_quotes(o, h, l, c):
                now = now_bar + _sec
                self.tick_stamp = now
                self._pre_tick(now, bid, ask)
                self._on_tick(now, bid, ask)
        return self.result()

    # ---- result -----------------------------------------------------------
    def latency_summary(self) -> dict[str, Any]:
        """Entry-fill latency counters (meaningful when ``fill_latency_bars > 0``)."""
        return {
            "delay_bars": self.fill_latency_bars,
            "eligible_after_seconds": self.fill_latency_bars * 60,
            "pending_orders_placed": self._pending_placed,
            "filled_orders": len(self.fill_records),
            "gap_through_fills": self._gap_fills,
            "trigger_price_fills": self._trigger_fills,
            "triggered_while_ineligible": self._ineligible_triggers,
            "missed_before_eligible": self._canceled_while_ineligible,
            "canceled_after_eligible_unfilled": self._canceled_after_eligible,
            "unfilled_at_end": len(self._pending_meta),
            "rejected_at_placement": self.place_fail,
            "open_positions": len(self._live_trades),
            "fill_records": [dict(r) for r in self.fill_records],
        }

    def result(self) -> dict[str, Any]:
        for tr in self._live_trades.values():
            tr["status"] = "OPEN"
        rows = []
        for tr in self.trades:
            rows.append({
                "open_time": _iso(tr["open_time"]),
                "close_time": _iso(tr["close_time"]),
                "side": "buy" if tr["side"] == 0 else "sell",
                "volume": tr["volume"],
                "open_price": round(tr["open_price"], 2),
                "close_price": round(tr["close_price"], 2),
                "profit": tr["profit"],
                "swap": tr.get("swap", 0.0),
                "net_profit": tr["net_profit"],
                "balance_after": tr["balance_after"],
                "ticket": tr["ticket"],
                "strategy": tr["strategy"],
                "comment": tr["comment"],
                "entry_comment": tr["entry_comment"],
                "exit_reason": tr["exit_reason"],
                "duration_seconds": tr["duration_seconds"],
            })
        rows.sort(key=lambda t: (t["close_time"], t["ticket"]))
        for i, t in enumerate(rows, 1):
            t["seq"] = i
        gross_win = sum(t["net_profit"] for t in rows if t["net_profit"] > 0)
        gross_loss = sum(t["net_profit"] for t in rows if t["net_profit"] < 0)
        pf = (gross_win / abs(gross_loss)) if gross_loss else (float("inf") if gross_win else 0.0)
        wins = sum(1 for t in rows if t["net_profit"] > 0)
        res = {
            "engine": "proof.hydra_engine",
            "engine_version": "hydra-gr-hf-slice-2",
            "source_commit": "13f9f68",
            "oracle_expert_sha256": "16440e9f903f3e4241eb3c8fdbdfca506c1c7e3dbb2114a4ce19596a2f65bf3c",
            "status": "incomplete",
            "trades": rows,
            "open_trades": [dict(t) for t in self._live_trades.values()],
            "events": self.events,
            "metrics": {
                "trades": len(rows),
                "net_profit": round(sum(t["net_profit"] for t in rows), 2),
                "gross_profit": round(gross_win, 2),
                "gross_loss": round(gross_loss, 2),
                "profit_factor": round(pf, 2) if math.isfinite(pf) else None,
                "win_rate": round(100.0 * wins / len(rows), 2) if rows else 0.0,
                "final_balance": self.balance,
                "open_positions": len(self._live_trades),
            },
        }
        if self.fill_latency_bars > 0:
            res["fill_latency"] = self.latency_summary()
        return res


def _iso(ts: int) -> str:
    return _dt.datetime.fromtimestamp(int(ts), tz=_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _tick_quotes(o: float, h: float, l: float, c: float) -> list[tuple[int, float, float]]:
    """The four MT5 "1 minute OHLC" ticks of one M1 bar: (second_offset, bid, ask).

    Bullish (close > open): open, low, high, close.  Bearish or doji: open, high,
    low, close.  Quote convention observed in the oracle EA recorder: bid = bar
    value - 0.01, ask = bar value + 0.50 (the effective tester spread on these
    XAUUSD quotes is 51 points; the nominal fixed spread is 50).
    """
    bull = c > o
    first, second = (l, h) if bull else (h, l)
    out = []
    for sec, base in zip((0, 20, 40, 59), (o, first, second, c)):
        out.append((sec, _norm(base - 0.01), _norm(base + SPREAD)))
    return out


def run_backtest(config: dict[str, Any], bars: dict[str, dict[str, np.ndarray]],
                 fill_latency_bars: int = 0,
                 swap: dict[str, Any] | None = None) -> dict[str, Any]:
    """Deterministic pure-Python replay.  ``config`` from build_config/build_config_from_set.

    ``fill_latency_bars`` (default 0 = exact parity behaviour): entry-fill latency mode,
    see ``proof.late_fill``.  Exits are not delayed in that mode.
    """
    return HydraEngine(config, bars, fill_latency_bars=fill_latency_bars, swap=swap).run()

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: Iterable[str] | None = None) -> int:
    import argparse
    import json

    ap = argparse.ArgumentParser(description="HYDRA HF GR replay engine (first slice)")
    ap.add_argument("--preset", required=True)
    ap.add_argument("--bars-dir", required=True)
    ap.add_argument("--from", dest="start", required=True, help="YYYY-MM-DD (server time)")
    ap.add_argument("--to", dest="end", required=True, help="YYYY-MM-DD (exclusive)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--swap-spec", default=None,
                    help="optional symbol swap JSON (default: price-only, no swap)")
    a = ap.parse_args(list(argv) if argv is not None else None)
    start = _ts(a.start.replace("-", "."))
    end = _ts(a.end.replace("-", "."))
    cfg = build_config_from_set(a.preset, start, end, a.seed)
    bars = load_bars(a.bars_dir)
    res = run_backtest(cfg, bars, swap=(load_swap_spec(a.swap_spec) if a.swap_spec else None))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        payload = {k: v for k, v in res.items() if k != "events"}
        Path(a.out).write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(json.dumps(res["metrics"], indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
