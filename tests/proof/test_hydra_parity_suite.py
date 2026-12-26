from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof import hydra_parity_suite as suite  # noqa: E402


def _payload(verdict="EXACT_PARITY", oracle=95, sim=95, entries=95, strict=95, first=None):
    return {
        "verdict": verdict,
        "oracle": {"report": "r.htm", "report_sha256": "abc"},
        "comparison": {
            "oracle_trades": oracle, "simulated_trades": sim,
            "entries_matched": entries, "strict_trade_matches": strict,
            "entry_coverage": entries / oracle if oracle else None,
            "strict_coverage": strict / oracle if oracle else None,
            "first_divergence": first,
            "metrics": {"oracle": {"trades": oracle}, "simulated": {"trades": sim}},
        },
    }


class SuiteTests(unittest.TestCase):
    def test_default_windows_are_contiguous(self):
        ws = suite.WINDOWS
        self.assertEqual([w["from_date"] for w in ws], ["2025-05-01", "2025-05-08"])
        self.assertEqual(ws[0]["to_date"], ws[1]["from_date"])

    def test_aggregate_keeps_each_window_verdict_and_never_hides_a_failure(self):
        calls = []

        def fake_runner(report, preset, bars, start, end, out_path, seed):
            calls.append((start, end, seed))
            if start == "2025-05-01":
                return _payload()
            return _payload("INCOMPLETE", oracle=181, sim=180, entries=179, strict=174,
                            first={"index": 85})

        windows = [
            {"id": "w1", "from_date": "2025-05-01", "to_date": "2025-05-08", "report": "r1.htm"},
            {"id": "w2", "from_date": "2025-05-08", "to_date": "2025-05-22", "report": "r2.htm"},
        ]
        with tempfile.TemporaryDirectory() as td:
            agg = suite.run_suite(windows, ROOT / suite.DEFAULT_PRESET, ROOT / "bars", td,
                                  seed=7, runner=fake_runner)
            on_disk = json.loads((Path(td) / "parity_suite.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["schema"], "hydra-parity-suite/1")
        self.assertEqual(on_disk["total_windows"], 2)
        self.assertEqual(on_disk["exact_windows"], 1)
        self.assertFalse(on_disk["all_exact"])
        self.assertEqual([w["exact"] for w in on_disk["windows"]], [True, False])
        self.assertEqual(on_disk["windows"][1]["strict_trade_matches"], 174)
        self.assertEqual(on_disk["windows"][1]["first_divergence"], {"index": 85})
        self.assertEqual(agg["windows"][0]["verdict"], "EXACT_PARITY")
        self.assertEqual(calls, [("2025-05-01", "2025-05-08", 7), ("2025-05-08", "2025-05-22", 7)])

    def test_empty_window_list_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as td:
            agg = suite.run_suite([], ROOT / suite.DEFAULT_PRESET, ROOT / "bars", td)
        self.assertFalse(agg["all_exact"])
        self.assertEqual(agg["total_windows"], 0)


if __name__ == "__main__":
    unittest.main()
