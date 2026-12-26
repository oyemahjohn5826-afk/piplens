from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof.run_proof import (
    ProofError, build_arg_parser, build_tester_ini, run_proof,
)
from proof.setfile import read_set
from proof.util import sha256_file, utc_now

FIXTURE = Path(__file__).parent / "fixtures" / "HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
EXPERT = r"HYDRA Rebuild\HydraBreakoutScalperRebuild.ex5"


class FakeExecutor:
    """Unit-test double only. It writes placeholder reports; it is never used by the real CLI."""

    def __init__(self, outcomes=None):
        self.outcomes = outcomes or {}
        self.calls = []
        self.manifest_snapshots = []
        self.results_snapshots = []

    def __call__(self, spec, ctx):
        out = Path(ctx["out_dir"])
        self.calls.append((spec["id"], spec["from_date"], spec["to_date"], spec["attempt"]))
        self.manifest_snapshots.append(json.loads((out / "manifest.json").read_text(encoding="utf-8")))
        self.results_snapshots.append((out / "results.jsonl").read_text(encoding="utf-8"))
        outcome = self.outcomes.get(spec["id"], ("valid", 100.0))
        if callable(outcome):
            outcome = outcome(spec)
        if isinstance(outcome, list):
            outcome = outcome[min(spec["attempt"] - 1, len(outcome) - 1)]
        if isinstance(outcome, str):
            outcome = (outcome, None)
        status, value = outcome
        started = utc_now()
        base = {
            "from_date": spec["from_date"], "to_date": spec["to_date"],
            "started_utc": started, "finished_utc": utc_now(), "elapsed_sec": 0.001,
            "exit_code": 0 if status == "valid" else 1, "timed_out": False,
            "terminated_tree": False, "ini_path": None, "ini_sha256": None,
            "log_path": f"logs/{spec['id']}.attempt{spec['attempt']}.log", "command": None,
            "report_path": None, "report_sha256": None, "report_size": None, "metrics": None,
        }
        if status == "failed":
            base.update({"status": "failed", "error": f"fake failure: {value}"})
            return base
        text = (f"placeholder unit-test report for {spec['id']} attempt {spec['attempt']} "
                f"window {spec['from_date']}..{spec['to_date']}\n") * 30
        path = out / "reports" / f"{spec['id']}.htm"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        net = float(value) if value is not None else 100.0
        metrics = {
            "net_profit": net, "profit_factor": 1.5, "trades": 10,
            "max_balance_drawdown_abs": 10.0, "max_balance_drawdown_pct": 2.0,
            "max_equity_drawdown_abs": 12.0, "max_equity_drawdown_pct": 2.4,
            "win_rate": 55.0, "final_balance": 500.0 + net,
            "total_return_pct": round(net / 5.0, 2), "trades_reconstructed": 10,
            "parse_error": None, "summary_source": "unit-test placeholder",
        }
        base.update({
            "status": "valid", "error": None,
            "report_path": f"reports/{spec['id']}.htm",
            "report_sha256": sha256_file(path), "report_size": path.stat().st_size,
            "metrics": metrics,
        })
        return base


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        self.terminal = self.tmp / "terminal"
        experts = self.terminal / "MQL5" / "Experts" / "HYDRA Rebuild"
        experts.mkdir(parents=True)
        (self.terminal / "terminal64.exe").write_bytes(b"unit-test placeholder terminal exe")
        (experts / "HydraBreakoutScalperRebuild.ex5").write_bytes(b"unit-test placeholder ex5")
        self.preset = FIXTURE
        self.out = self.tmp / "run"

    def tearDown(self):
        self._td.cleanup()

    def args(self, *flags, out=None, count=3, extra=None):
        argv = [
            "--preset", str(self.preset), "--terminal", str(self.terminal), "--expert", EXPERT,
            "--symbol", "XAUUSD", "--period", "M30", "--from", "2025-05-01", "--to", "2025-05-08",
            "--deposit", "500", "--leverage", "500", "--seed", "20261226",
            "--out-dir", str(out or self.out), "--count", str(count),
        ] + list(flags) + list(extra or [])
        return build_arg_parser().parse_args(argv)

    def test_tester_ini_has_required_flags_and_all_inputs(self):
        parsed = read_set(FIXTURE)
        ini = build_tester_ini(
            inputs=parsed.inputs, expert=EXPERT, symbol="XAUUSD", period="M30",
            start="2025-05-01", end="2025-05-08", deposit=500, leverage=500, model=1,
            execution_mode=239, report=r"proof_reports\abc\base",
        )
        self.assertTrue(ini.endswith("\r\n"))
        for expected in (
            "[Tester]", f"Expert={EXPERT}", "Symbol=XAUUSD", "Period=M30", "Optimization=0",
            "Model=1", "FromDate=2025.05.01", "ToDate=2025.05.08", "ForwardMode=0",
            "Deposit=500", "Currency=USD", "Leverage=500", "ExecutionMode=239",
            "Visual=0", r"Report=proof_reports\abc\base", "ReplaceReport=1", "ShutdownTerminal=1",
            "[TesterInputs]", "InpTradingMode=0", "InpBalanceRefGhostA=200.0",
        ):
            self.assertIn(expected, ini)
        after_header = ini.split("[TesterInputs]\r\n", 1)[1].splitlines()
        self.assertEqual(len(after_header), sum(1 for v in parsed.inputs.values() if v != ""))

    def test_dry_run_generates_configs_and_manifest_only(self):
        fake = FakeExecutor()
        manifest = run_proof(self.args("--dry-run", "--limit", "2"), executor=fake)
        self.assertEqual(fake.calls, [])
        self.assertEqual(len(manifest["configs"]), 3)
        self.assertEqual(len(list((self.out / "configs").glob("*.set"))), 3)
        self.assertEqual(manifest["summary"]["attempted"], 0)
        self.assertEqual(manifest["summary"]["pending"], 3)
        self.assertEqual(manifest["summary"]["gate_status"], "incomplete")
        self.assertEqual((self.out / "results.jsonl").read_text(encoding="utf-8"), "")
        self.assertTrue((self.out / "manifest.json").exists())

    def test_limit_resume_and_per_run_persistence(self):
        fake = FakeExecutor()
        m1 = run_proof(self.args("--limit", "2", count=5), executor=fake)
        self.assertEqual([c[0] for c in fake.calls], ["base", "v001"])
        self.assertEqual(m1["summary"]["valid"], 2)
        self.assertEqual(m1["summary"]["pending"], 3)
        self.assertEqual(m1["summary"]["attempted"], 2)
        self.assertEqual(m1["summary"]["gate_status"], "incomplete")
        self.assertEqual(len((self.out / "results.jsonl").read_text(encoding="utf-8").splitlines()), 2)
        # The second run's executor call saw the first run already persisted.
        self.assertEqual(fake.manifest_snapshots[1]["runs"]["base"]["status"], "valid")
        self.assertEqual(len(fake.results_snapshots[1].splitlines()), 1)
        self.assertTrue(all(r["status"] == "pending" for k, r in m1["runs"].items()
                            if k in ("v002", "v003", "v004")))

        fake2 = FakeExecutor()
        m2 = run_proof(self.args("--resume", "--limit", "2", count=5), executor=fake2)
        self.assertEqual([c[0] for c in fake2.calls], ["v002", "v003"])
        self.assertEqual(m2["summary"]["valid"], 4)
        self.assertEqual(m2["summary"]["pending"], 1)
        self.assertEqual(len(m2["runs"]["base"]["attempts"]), 1)
        self.assertEqual(len(m2["runs"]["v001"]["attempts"]), 1)
        self.assertEqual(m2["summary"]["gate_status"], "incomplete")

        fake3 = FakeExecutor()
        m3 = run_proof(self.args("--resume", "--limit", "10", count=5), executor=fake3)
        self.assertEqual([c[0] for c in fake3.calls], ["v004"])
        self.assertEqual(m3["summary"]["valid"], 5)
        self.assertEqual(m3["summary"]["failed"], 0)
        self.assertEqual(m3["summary"]["pending"], 0)
        self.assertEqual(m3["summary"]["profitable"], 5)
        self.assertEqual(m3["summary"]["profitable_pct"], 100.0)
        self.assertEqual(m3["summary"]["gate_status"], "pass")
        self.assertEqual(m3["holdout"]["status"], "not_certified")
        self.assertEqual(len((self.out / "results.jsonl").read_text(encoding="utf-8").splitlines()), 5)

    def test_failed_runs_are_excluded_and_retried_on_resume(self):
        fake = FakeExecutor({"v001": ("failed", "boom")})
        m1 = run_proof(self.args(count=3), executor=fake)
        self.assertEqual([c[0] for c in fake.calls], ["base", "v001", "v002"])
        s = m1["summary"]
        self.assertEqual((s["valid"], s["failed"], s["pending"], s["attempted"]), (2, 1, 0, 3))
        self.assertEqual(s["profitable"], 2)
        self.assertEqual(s["profitable_pct"], 100.0)  # failed v001 is excluded from the denominator
        self.assertEqual(s["gate_status"], "fail")
        self.assertEqual(s["outlier_failures"][0]["id"], "v001")
        self.assertIn("boom", s["outlier_failures"][0]["error"])
        self.assertEqual(m1["runs"]["v001"]["status"], "failed")
        self.assertEqual(m1["runs"]["v001"]["metrics"], None)

        fake2 = FakeExecutor({"v001": ("valid", 50.0)})
        m2 = run_proof(self.args("--resume", count=3), executor=fake2)
        self.assertEqual([c[0] for c in fake2.calls], ["v001"])
        self.assertEqual([c[3] for c in fake2.calls], [2])  # second attempt number
        s2 = m2["summary"]
        self.assertEqual((s2["valid"], s2["failed"], s2["pending"]), (3, 0, 0))
        self.assertEqual(s2["profitable"], 3)
        self.assertEqual(s2["profitable_pct"], 100.0)
        self.assertEqual(s2["gate_status"], "pass")
        self.assertEqual(len(m2["runs"]["v001"]["attempts"]), 2)
        self.assertEqual(m2["runs"]["v001"]["attempts"][0]["status"], "failed")
        self.assertEqual(m2["runs"]["v001"]["attempts"][1]["status"], "valid")
        self.assertEqual(len((self.out / "results.jsonl").read_text(encoding="utf-8").splitlines()), 4)

    def test_profitability_counts_nonpositive_and_failed_runs_excluded(self):
        fake = FakeExecutor({"base": ("valid", 5.0), "v001": ("failed", "nope"), "v002": ("valid", -10.0)})
        m = run_proof(self.args(count=3), executor=fake)
        s = m["summary"]
        self.assertEqual((s["valid"], s["failed"], s["pending"]), (2, 1, 0))
        self.assertEqual((s["profitable"], s["profitable_pct"]), (1, 50.0))
        self.assertEqual(s["gate_status"], "fail")

    def test_resume_rejects_changed_seed_or_parameters(self):
        run_proof(self.args("--dry-run", count=2), executor=FakeExecutor())
        fake = FakeExecutor()
        other_seed = build_arg_parser().parse_args([
            "--preset", str(self.preset), "--terminal", str(self.terminal), "--expert", EXPERT,
            "--from", "2025-05-01", "--to", "2025-05-08", "--out-dir", str(self.out), "--count", "2",
            "--resume", "--seed", "20261227",
        ])
        with self.assertRaises(ProofError):
            run_proof(other_seed, executor=fake)
        self.assertEqual(fake.calls, [])
        other_out = self.tmp / "run2"
        run_proof(self.args("--dry-run", count=2, out=other_out), executor=FakeExecutor())
        other_to = build_arg_parser().parse_args([
            "--preset", str(self.preset), "--terminal", str(self.terminal), "--expert", EXPERT,
            "--from", "2025-05-01", "--to", "2025-05-09", "--out-dir", str(other_out), "--count", "2",
            "--resume",
        ])
        with self.assertRaises(ProofError):
            run_proof(other_to, executor=fake)
        self.assertEqual(fake.calls, [])
        # Existing dir without --resume is refused rather than overwritten.
        with self.assertRaises(ProofError):
            run_proof(self.args(count=2), executor=fake)

    def test_missing_or_modified_report_is_rerun_on_resume(self):
        m = run_proof(self.args(count=2), executor=FakeExecutor())
        self.assertEqual(m["summary"]["gate_status"], "pass")
        (self.out / "reports" / "v001.htm").unlink()
        fake = FakeExecutor()
        m2 = run_proof(self.args("--resume", count=2), executor=fake)
        self.assertEqual([c[0] for c in fake.calls], ["v001"])
        self.assertEqual(len(m2["runs"]["v001"]["attempts"]), 2)
        self.assertEqual(m2["summary"]["valid"], 2)
        self.assertEqual(m2["summary"]["gate_status"], "pass")

    def test_holdout_locked_until_is_complete_then_once_and_reused(self):
        fake = FakeExecutor()
        m1 = run_proof(self.args("--limit", "2", count=3, extra=["--oos-from", "2025-05-08", "--oos-to", "2025-05-15"]),
                       executor=fake)
        self.assertEqual([c[0] for c in fake.calls], ["base", "v001"])
        self.assertEqual(m1["holdout"]["requested"], True)
        self.assertEqual(m1["holdout"]["status"], "not_certified")
        self.assertEqual(m1["holdout"]["attestation"], "historical_not_certified")
        self.assertNotIn("holdout_base", m1["runs"])
        self.assertEqual(m1["summary"]["gate_status"], "incomplete")

        fake2 = FakeExecutor()
        m2 = run_proof(self.args("--resume", "--limit", "2", count=3,
                                 extra=["--oos-from", "2025-05-08", "--oos-to", "2025-05-15"]),
                       executor=fake2)
        self.assertEqual([c[0] for c in fake2.calls], ["v002", "holdout_base"])
        holdout_call = fake2.calls[1]
        self.assertEqual((holdout_call[1], holdout_call[2]), ("2025-05-08", "2025-05-15"))
        self.assertEqual(m2["holdout"]["status"], "executed_once")
        self.assertEqual(m2["holdout"]["attestation"], "historical_not_certified")
        self.assertEqual(m2["holdout"]["certification"], "historical_not_certified")
        self.assertEqual(m2["runs"]["holdout_base"]["phase"], "oos")
        self.assertEqual(m2["runs"]["holdout_base"]["config_id"], "base")
        self.assertEqual(m2["summary"]["valid"], 3)  # OOS run is extra, never in the IS count
        self.assertEqual(m2["summary"]["attempted"], 3)
        self.assertEqual(m2["summary"]["gate_status"], "pass")
        self.assertIsNotNone(m2["holdout"]["report_sha256"])
        self.assertEqual(m2["holdout"]["metrics"]["net_profit"], 100.0)

        fake3 = FakeExecutor()
        m3 = run_proof(self.args("--resume", count=3,
                                 extra=["--oos-from", "2025-05-08", "--oos-to", "2025-05-15"]),
                       executor=fake3)
        self.assertEqual(fake3.calls, [])
        self.assertEqual(m3["holdout"]["status"], "reused")
        self.assertEqual(m3["summary"]["gate_status"], "pass")
        self.assertEqual(len(m3["runs"]["holdout_base"]["attempts"]), 1)

    def test_holdout_attestation_requires_explicit_flag(self):
        fake = FakeExecutor()
        m = run_proof(self.args(count=2, extra=[
            "--oos-from", "2025-05-08", "--oos-to", "2025-05-15", "--attest-holdout-untouched",
        ]), executor=fake)
        self.assertEqual([c[0] for c in fake.calls], ["base", "v001", "holdout_base"])
        self.assertEqual(m["holdout"]["status"], "executed_once")
        self.assertEqual(m["holdout"]["attestation"], "attested_untouched")
        self.assertEqual(m["holdout"]["certification"], "attested_untouched")
        self.assertTrue(m["holdout"]["attested_by_user"])
        self.assertTrue(m["provenance"]["attest_holdout_untouched"])

    def test_holdout_failure_blocks_gate_and_is_retried(self):
        fake = FakeExecutor({"holdout_base": ("failed", "oos timeout")})
        m = run_proof(self.args(count=2, extra=["--oos-from", "2025-05-08", "--oos-to", "2025-05-15"]),
                      executor=fake)
        self.assertEqual(m["holdout"]["status"], "failed")
        self.assertEqual(m["summary"]["valid"], 2)
        self.assertEqual(m["summary"]["failed"], 0)
        self.assertEqual(m["summary"]["gate_status"], "fail")
        self.assertIn("OOS base run failed", m["holdout"]["reason"])
        self.assertEqual(len((self.out / "results.jsonl").read_text(encoding="utf-8").splitlines()), 3)

        fake2 = FakeExecutor()
        m2 = run_proof(self.args("--resume", count=2, extra=["--oos-from", "2025-05-08", "--oos-to", "2025-05-15"]),
                       executor=fake2)
        self.assertEqual([c[0] for c in fake2.calls], ["holdout_base"])
        self.assertEqual(m2["holdout"]["status"], "executed_once")
        self.assertEqual(m2["summary"]["gate_status"], "pass")
        self.assertEqual(len(m2["runs"]["holdout_base"]["attempts"]), 2)

    def test_holdout_argument_validation(self):
        # Overlap (half-open intervals) is refused.
        with self.assertRaises(ProofError):
            run_proof(self.args(count=2, extra=["--oos-from", "2025-05-07", "--oos-to", "2025-05-15"]),
                      executor=FakeExecutor())
        # Only one OOS bound is refused.
        with self.assertRaises(ProofError):
            run_proof(self.args(count=2, extra=["--oos-from", "2025-05-08"]), executor=FakeExecutor())
        # Attestation without an OOS window is refused.
        with self.assertRaises(ProofError):
            run_proof(self.args(count=2, extra=["--attest-holdout-untouched"]), executor=FakeExecutor())
        self.assertFalse(self.out.exists() and any(self.out.iterdir()))
        # A disjoint OOS window before the IS window is allowed.
        fake = FakeExecutor()
        m = run_proof(self.args(count=2, extra=["--oos-from", "2025-04-01", "--oos-to", "2025-05-01"]),
                      executor=fake)
        self.assertEqual(m["holdout"]["status"], "executed_once")
        self.assertIn("holdout_base", m["runs"])

    def test_dry_run_with_existing_complete_manifest_does_not_launch_holdout(self):
        m = run_proof(self.args(count=2, extra=["--oos-from", "2025-05-08", "--oos-to", "2025-05-15"]),
                      executor=FakeExecutor())
        self.assertEqual(m["holdout"]["status"], "executed_once")
        # A corrupt OOS report is detected and makes the run pending, but dry-run launches nothing.
        (self.out / "reports" / "holdout_base.htm").write_text("tampered", encoding="utf-8")
        fake = FakeExecutor()
        m2 = run_proof(self.args("--resume", "--dry-run", count=2,
                                 extra=["--oos-from", "2025-05-08", "--oos-to", "2025-05-15"]),
                       executor=fake)
        self.assertEqual(fake.calls, [])
        self.assertEqual(m2["runs"]["holdout_base"]["status"], "pending")
        self.assertEqual(m2["holdout"]["status"], "not_certified")
        self.assertEqual(m2["summary"]["gate_status"], "incomplete")


if __name__ == "__main__":
    unittest.main()
