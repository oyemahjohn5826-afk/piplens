from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from proof.setfile import SetFileError, read_set
from proof.util import sha256_file

FIXTURE = Path(__file__).parent / "fixtures" / "HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set"
FIXTURE_SHA = "5bd522862df0e51cf2d706ec5bc7b97332dc974bf0762abed35abebf729b2641"


class SetFileTests(unittest.TestCase):
    def test_fixture_parses_in_order_and_keeps_hash(self):
        sf = read_set(FIXTURE)
        self.assertEqual(sha256_file(FIXTURE), FIXTURE_SHA)
        self.assertEqual(len(sf.inputs), 160)
        keys = list(sf.inputs)
        self.assertEqual(keys[0], "InpTradingMode")
        self.assertEqual(keys[-1], "InpRecordFile")
        self.assertEqual(sf.inputs["InpTradingMode"], "0")
        self.assertEqual(sf.inputs["InpBalanceRefGhostA"], "200.0")
        self.assertEqual([*sf.inputs][:6], [
            "InpTradingMode", "InpDynAtrTf", "InpDynAtrPeriod", "InpDynRefDays",
            "InpDynAtrRef", "InpDynMinK",
        ])

    def test_round_trip_is_byte_identical(self):
        sf = read_set(FIXTURE)
        self.assertEqual(sf.render(sf.inputs), sf.text)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "copy.set"
            sf.write(sf.inputs, out)
            self.assertEqual(out.read_bytes(), FIXTURE.read_bytes())
            self.assertEqual(read_set(out).inputs, sf.inputs)

    def test_changed_line_keeps_headers_comments_and_neighbours(self):
        sf = read_set(FIXTURE)
        changed = dict(sf.inputs)
        changed["InpMaxSpreadPoints"] = "96"
        text = sf.render(changed)
        self.assertIn("InpMaxSpreadPoints=96", text)
        self.assertIn("[ 1 ]  STRATEGIES  (true = active)=", text)
        self.assertEqual(text.count("InpMaxSpreadPoints="), 1)
        self.assertEqual(len(text.splitlines()), len(sf.text.splitlines()))
        # Unchanged lines are kept exactly, including CRLF if present.
        old_lines = sf.text.splitlines(keepends=True)
        new_lines = text.splitlines(keepends=True)
        diffs = [i for i, (a, b) in enumerate(zip(old_lines, new_lines)) if a != b]
        self.assertEqual(len(diffs), 1)
        self.assertTrue(new_lines[diffs[0]].startswith("InpMaxSpreadPoints=96"))

    def test_utf8_with_suffix_and_comments_is_supported(self):
        text = (
            "; a comment line\r\n"
            "[Group A]\r\n"
            "Alpha=1\r\n"
            "Beta=2.5||1||0.1||10||N\r\n"
            "Gamma=hello world\r\n"
        )
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "mini.set"
            src.write_bytes(text.encode("utf-8"))
            sf = read_set(src)
            self.assertEqual(list(sf.inputs.items()), [("Alpha", "1"), ("Beta", "2.5"), ("Gamma", "hello world")])
            rendered = sf.render({"Alpha": "2", "Beta": "3.5"})
            self.assertIn("; a comment line\r\n", rendered)
            self.assertIn("[Group A]\r\n", rendered)
            self.assertIn("Alpha=2\r\n", rendered)
            self.assertIn("Beta=3.5||1||0.1||10||N\r\n", rendered)
            self.assertIn("Gamma=hello world\r\n", rendered)
            out = Path(td) / "out.set"
            sf.write({"Alpha": "2"}, out)
            self.assertEqual(read_set(out).inputs["Alpha"], "2")

    def test_utf16_bom_input_round_trips_with_bom(self):
        text = "[Header]\r\nA=1\r\nB=2\r\n"
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "bom.set"
            src.write_bytes(text.encode("utf-16"))
            sf = read_set(src)
            self.assertEqual(sf.encoding, "utf-16")
            out = Path(td) / "out.set"
            sf.write(sf.inputs, out)
            self.assertEqual(out.read_bytes(), src.read_bytes())

    def test_duplicate_and_unknown_and_multiline_values_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            dup = Path(td) / "dup.set"
            dup.write_text("A=1\nA=2\n", encoding="utf-8")
            with self.assertRaises(SetFileError):
                read_set(dup)
            no_inputs = Path(td) / "none.set"
            no_inputs.write_text("[only a header]\n", encoding="utf-8")
            with self.assertRaises(SetFileError):
                read_set(no_inputs)
            sf = read_set(FIXTURE)
            with self.assertRaises(SetFileError):
                sf.render({"NotAnInput": "1"})
            with self.assertRaises(SetFileError):
                sf.render({"InpMaxSpreadPoints": "80\nInjected=1"})


if __name__ == "__main__":
    unittest.main()
