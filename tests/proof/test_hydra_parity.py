from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof import hydra_parity as hp  # noqa: E402

REPORT = ROOT / "proof/results/smoke-2025-05-01_2025-05-08/reports/base.htm"
BARS_DIR = ROOT.parent.parent / "hydra-breakout-scalper" / "_data"


def _trade(side="buy", ot="2025-05-01 09:00:00", ct="2025-05-01 09:10:00",
           op=100.0, cp=101.0, vol=0.02, net=2.0, bal=502.0):
    return {"side": side, "open_time": ot, "close_time": ct, "open_price": op, "close_price": cp,
            "volume": vol, "net_profit": net, "balance_after": bal}


class MetricTests(unittest.TestCase):
    def test_metrics_from_trades(self):
        m = hp.compute_metrics([
            _trade(net=10.0, bal=510.0), _trade(net=-4.0, bal=506.0), _trade(net=-2.0, bal=504.0),
        ])
        self.assertEqual(m["trades"], 3)
        self.assertEqual(m["net_profit"], 4.0)
        self.assertEqual(m["gross_profit"], 10.0)
        self.assertEqual(m["gross_loss"], -6.0)
        self.assertEqual(m["profit_factor"], 1.67)
        self.assertEqual(m["win_rate_pct"], 33.33)
        self.assertEqual(m["final_balance"], 504.0)

    def test_empty_trades_have_zero_metrics(self):
        m = hp.compute_metrics([])
        self.assertEqual(m["trades"], 0)
        self.assertIsNone(m["profit_factor"])
        self.assertEqual(m["win_rate_pct"], 0.0)


class CompareTests(unittest.TestCase):
    def test_identical_lists_are_exact_parity(self):
        tr = [_trade(), _trade(side="sell", ot="2025-05-01 10:00:00",
                              ct="2025-05-01 10:05:00", op=110.0, cp=109.0, net=2.0, bal=504.0)]
        r = hp.compare_trades(tr, tr)
        self.assertEqual(r["verdict"], "EXACT_PARITY")
        self.assertIsNone(r["first_divergence"])
        self.assertEqual(r["entries_matched"], 2)
        self.assertEqual(r["strict_trade_matches"], 2)
        self.assertEqual(r["entry_coverage"], 1.0)
        self.assertEqual(r["metrics"]["delta"]["net_profit"], 0.0)

    def test_exit_price_mismatch_is_reported_not_hidden(self):
        o = [_trade(cp=101.0)]
        s = [_trade(cp=101.01)]
        r = hp.compare_trades(s, o)
        self.assertEqual(r["verdict"], "INCOMPLETE")
        self.assertEqual(r["entries_matched"], 1)
        self.assertEqual(r["strict_trade_matches"], 0)
        self.assertIn("close_price", r["first_divergence"]["fields"])
        self.assertEqual(r["first_divergence"]["index"], 0)

    def test_missing_trade_reduces_coverage(self):
        a, b = _trade(), _trade(ot="2025-05-01 11:00:00", ct="2025-05-01 11:05:00",
                                op=101.0, cp=102.0, net=2.0, bal=506.0)
        r = hp.compare_trades([a], [a, b])
        self.assertEqual(r["verdict"], "INCOMPLETE")
        self.assertEqual(r["entries_matched"], 1)
        self.assertEqual(r["entry_coverage"], 0.5)
        self.assertEqual(r["strict_coverage"], 0.5)
        self.assertEqual(r["first_divergence"]["fields"], ["missing_trade"])
        self.assertIsNone(r["first_divergence"]["simulated"])

    def test_extra_simulated_trade_is_noticeable(self):
        a, b = _trade(), _trade(ot="2025-05-01 11:00:00", ct="2025-05-01 11:05:00",
                                op=101.0, cp=102.0, net=2.0, bal=506.0)
        r = hp.compare_trades([a, b], [a])
        self.assertEqual(r["verdict"], "INCOMPLETE")
        self.assertEqual(r["trade_count_delta"], 1)
        self.assertEqual(r["entries_matched"], 1)


@unittest.skipUnless(REPORT.is_file(), "smoke oracle report not present")
class OracleReportTests(unittest.TestCase):
    def test_oracle_report_parses_to_95_trades_and_expected_metrics(self):
        trades, meta = hp.load_oracle_trades(REPORT)
        self.assertEqual(len(trades), 95)
        self.assertEqual(meta["symbol"], "XAUUSD")
        self.assertEqual(meta["strategy"], "HydraBreakoutScalperRebuild")
        summary = meta["report_summary"]
        self.assertEqual(summary["total_trades"], "95")
        self.assertEqual(summary["total_net_profit"], "69.37")
        m = hp.compute_metrics(trades)
        self.assertEqual(m["trades"], 95)
        self.assertEqual(m["net_profit"], 69.37)
        self.assertEqual(m["profit_factor"], 1.32)
        self.assertEqual(m["win_rate_pct"], 49.47)
        self.assertEqual(m["final_balance"], 569.37)

    def test_first_oracle_trade_shape(self):
        trades, _ = hp.load_oracle_trades(REPORT)
        t = hp.normalise_trade(trades[0])
        self.assertEqual(t["side"], "sell")
        self.assertEqual(t["open_time"], "2025-05-01 09:28:40")
        self.assertEqual(t["open_price"], 3226.08)
        self.assertEqual(t["close_price"], 3225.01)
        self.assertEqual(t["volume"], 0.02)
        self.assertEqual(t["net_profit"], 2.14)
        self.assertEqual(t["strategy"], "GR-INB")


@unittest.skipUnless(REPORT.is_file() and (BARS_DIR / "xauusd_m1.npy").is_file(),
                     "smoke oracle report or HYDRA bars not present")
class EndToEndParityTests(unittest.TestCase):
    def test_smoke_window_exact_parity(self):
        with tempfile.TemporaryDirectory() as td:
            payload = hp.run_parity(
                REPORT, ROOT / hp.DEFAULT_PRESET, BARS_DIR, out_path=Path(td) / "parity.json")
            self.assertEqual(payload["verdict"], "EXACT_PARITY")
            c = payload["comparison"]
            self.assertEqual(c["oracle_trades"], 95)
            self.assertEqual(c["simulated_trades"], 95)
            self.assertEqual(c["entries_matched"], 95)
            self.assertEqual(c["strict_trade_matches"], 95)
            self.assertEqual(c["strict_coverage"], 1.0)
            self.assertIsNone(c["first_divergence"])
            self.assertEqual(c["metrics"]["simulated"], c["metrics"]["oracle"])
            self.assertEqual(c["metrics"]["simulated"]["net_profit"], 69.37)
            self.assertEqual(c["metrics"]["simulated"]["profit_factor"], 1.32)
            self.assertEqual(payload["engine_open_positions"], 0)
            self.assertTrue((Path(td) / "simulated_trades.json").is_file())


if __name__ == "__main__":
    unittest.main()
