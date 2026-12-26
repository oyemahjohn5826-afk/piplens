from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof import generator
from proof.generator import GenerationError, KNOBS, generate_variants, write_generated
from proof.setfile import read_set
from proof.util import sha256_file

FIXTURE = Path(__file__).parent / "fixtures" / "HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
FIXTURE_SHA = "5bd522862df0e51cf2d706ec5bc7b97332dc974bf0762abed35abebf729b2641"
EXPECTED_KNOBS = {
    *(f"InpBalanceRefGhost{c}" for c in "ABCDEFGHIJKL"),
    *(f"InpFixedLotGhost{c}" for c in "ABCDEFGHIJKL"),
    "InpMaxPositionsPerSide", "InpMaxSpreadPoints",
    "InpNewsMinutesBefore", "InpNewsMinutesAfter",
}


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.sf = read_set(FIXTURE)
        self.variants = generate_variants(self.sf.inputs, count=49, seed=20261226)

    def test_curated_set_is_numeric_live_only(self):
        self.assertEqual({k.name for k in KNOBS}, EXPECTED_KNOBS)
        self.assertEqual(len(KNOBS), 28)
        forbidden_tokens = ("Enable", "LotMode", "TradingMode", "Dyn", "RiskGhost", "Magic",
                            "Comment", "Record", "PropFirm", "Dashboard", "Tester", "WebRequest")
        for knob in KNOBS:
            self.assertIn(knob.name, self.sf.inputs)
            float(self.sf.inputs[knob.name])
            self.assertFalse(any(tok in knob.name for tok in forbidden_tokens), knob.name)
            self.assertIn(knob.kind, ("int", "float"))
            self.assertLess(knob.minimum, knob.maximum)
            self.assertGreater(knob.max_relative_delta, 0)
            self.assertLessEqual(knob.max_relative_delta, 0.20)

    def test_49_configs_are_distinct_and_base_is_unchanged(self):
        self.assertEqual(len(self.variants), 49)
        self.assertEqual(self.variants[0]["id"], "base")
        self.assertEqual(self.variants[0]["changed"], [])
        self.assertEqual(self.variants[0]["values"], dict(self.sf.inputs))
        keys = [tuple(sorted(v["values"].items())) for v in self.variants]
        self.assertEqual(len(set(keys)), 49)
        ids = [v["id"] for v in self.variants]
        self.assertEqual(ids, ["base"] + [f"v{i:03d}" for i in range(1, 49)])
        for variant in self.variants[1:]:
            changed = variant["changed"]
            self.assertGreaterEqual(len(changed), 1)
            self.assertLessEqual(len(changed), 3)
            self.assertEqual(len({c["input"] for c in changed}), len(changed))
            self.assertTrue(changed)
            for change in changed:
                name = change["input"]
                self.assertIn(name, EXPECTED_KNOBS)
                self.assertEqual(change["from"], self.sf.inputs[name])
                self.assertNotEqual(change["to"], change["from"])
                self.assertEqual(variant["values"][name], change["to"])
                base = float(change["from"])
                value = float(change["to"])
                self.assertAlmostEqual(change["delta_pct"], (value - base) / base * 100.0, places=2)
                self.assertGreaterEqual(change["delta_pct"], -20.0001)
                self.assertLessEqual(change["delta_pct"], 20.0001)
                knob = next(k for k in KNOBS if k.name == name)
                self.assertGreaterEqual(value, knob.minimum)
                self.assertLessEqual(value, knob.maximum)
                if knob.kind == "int":
                    self.assertEqual(value, int(value))
            # everything not listed as changed is identical to base
            changed_names = {c["input"] for c in changed}
            for key, value in self.sf.inputs.items():
                if key not in changed_names:
                    self.assertEqual(variant["values"][key], value)

    def test_all_28_knobs_are_exercised(self):
        touched = {c["input"] for v in self.variants[1:] for c in v["changed"]}
        self.assertEqual(touched, EXPECTED_KNOBS)

    def test_generation_is_deterministic_per_seed(self):
        again = generate_variants(self.sf.inputs, count=49, seed=20261226)
        self.assertEqual(again, self.variants)
        other = generate_variants(self.sf.inputs, count=49, seed=7)
        self.assertEqual(len(other), 49)
        self.assertNotEqual([v["changed"] for v in other], [v["changed"] for v in self.variants])
        self.assertNotEqual(
            [tuple(sorted(v["values"].items())) for v in other],
            [tuple(sorted(v["values"].items())) for v in self.variants],
        )

    def test_default_seed_is_documented_value(self):
        self.assertEqual(generator.DEFAULT_SEED, 20261226)
        self.assertEqual(generator.DEFAULT_COUNT, 49)
        self.assertEqual(generate_variants(self.sf.inputs), self.variants)

    def test_count_one_is_base_only_and_bad_inputs_fail(self):
        self.assertEqual(len(generate_variants(self.sf.inputs, count=1)), 1)
        with self.assertRaises(GenerationError):
            generate_variants(self.sf.inputs, count=0)
        bad = dict(self.sf.inputs)
        bad["InpBalanceRefGhostA"] = "1000"  # LF preset, not the curated HF base
        with self.assertRaises(GenerationError):
            generate_variants(bad, count=49)
        missing = dict(self.sf.inputs)
        del missing["InpNewsMinutesBefore"]
        with self.assertRaises(GenerationError):
            generate_variants(missing, count=49)
        nonnumeric = dict(self.sf.inputs)
        nonnumeric["InpMaxPositionsPerSide"] = "six"
        with self.assertRaises(GenerationError):
            generate_variants(nonnumeric, count=49)

    def test_manifest_hashes_and_written_files_match(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "run"
            manifest = write_generated(FIXTURE, out, count=49, seed=20261226)
            on_disk = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(on_disk, manifest)
            self.assertEqual(manifest["seed"], 20261226)
            self.assertEqual(manifest["count"], 49)
            self.assertEqual(manifest["base_set"]["sha256"], FIXTURE_SHA)
            self.assertEqual(sha256_file(FIXTURE), FIXTURE_SHA)
            configs = manifest["configs"]
            self.assertEqual(len(configs), 49)
            self.assertEqual(len({c["sha256"] for c in configs}), 49)
            base = configs[0]
            self.assertEqual(base["id"], "base")
            self.assertEqual(base["sha256"], FIXTURE_SHA)
            self.assertEqual((out / base["file"]).read_bytes(), FIXTURE.read_bytes())
            for cfg in configs:
                path = out / cfg["file"]
                self.assertTrue(path.exists())
                self.assertEqual(sha256_file(path), cfg["sha256"])
                parsed = read_set(path)
                if cfg["role"] == "neighbour":
                    for change in cfg["changed"]:
                        self.assertEqual(parsed.inputs[change["input"]], change["to"])
                else:
                    self.assertEqual(dict(parsed.inputs), dict(self.sf.inputs))
            self.assertEqual(len(manifest["tunables"]), 28)

    def test_utf8_txt_source_is_accepted_and_written_as_utf16_sets(self):
        with tempfile.TemporaryDirectory() as td:
            txt = Path(td) / "preset.txt"
            txt.write_text(self.sf.text, encoding="utf-8")
            out = Path(td) / "run"
            manifest = write_generated(txt, out, count=5, seed=20261226)
            self.assertTrue(manifest["base_set"]["transcoded"])
            self.assertEqual(manifest["base_set"]["sha256"], sha256_file(txt))
            for cfg in manifest["configs"]:
                parsed = read_set(out / cfg["file"])
                self.assertEqual(parsed.encoding, "utf-16")
                self.assertEqual(sha256_file(out / cfg["file"]), cfg["sha256"])
            self.assertEqual(dict(read_set(out / "configs" / "base.set").inputs), dict(self.sf.inputs))

    def test_cli_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "never"
            rc = generator.main([
                "--base-set", str(FIXTURE), "--count", "49", "--seed", "20261226",
                "--out-dir", str(out), "--dry-run",
            ])
            self.assertEqual(rc, 0)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
