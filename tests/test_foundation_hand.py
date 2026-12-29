"""Hand's CPI bytes, downstream failure and evidence boundaries."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "solders required")
class Hand(unittest.TestCase):
    def test_two_abis_and_late_rollback(self):
        from scale.foundation import hand
        native, pin = hand.run()
        self.assertEqual([len(row["cases"]) for row in (native, pin)], [8, 6])
        for row in (native, pin):
            self.assertEqual(row["status"], "model-only")
            self.assertEqual(row["dependency_origin"], "rootbit-model")
            self.assertTrue(row["dependency_path"].endswith("/programs/lever"))
            self.assertEqual(len(row["dependency_sha256"]), 64)
            self.assertGreater(row["dependency_bytes"], 0)
            self.assertIsNone(row["upstream_sha256"])
            cases = {case["name"]: case for case in row["cases"]}
            self.assertTrue(all(c["upstream_cu"] is None for c in cases.values()))
            self.assertEqual(len({c["tx_sha256"] for c in cases.values()}), len(cases))
            self.assertEqual(cases["switch on"]["final"], 1)
            self.assertEqual(cases["switch off"]["final"], 0)
            self.assertEqual(cases["switch twice"]["final"], 1)
            self.assertEqual(cases["ASCII boundaries"]["cpis"], 3)
            for c in cases.values():
                if c["error"]:
                    self.assertEqual(c["initial"], c["final"])
                    self.assertEqual(c["error_index"], int(c["name"].startswith("rollback")))
            late = cases["rollback on invalid name"]
            if row is native:
                self.assertEqual(late["error"], "BorshIoError")
                self.assertEqual(late["cpi_data"], ["0100000041"])
                self.assertEqual(cases["rollback on missing lever"]["cpis"], 1)
                self.assertEqual(cases["missing lever"]["cpis"], 0)
            else:
                self.assertEqual(late["error"], "InvalidInstructionData")
                self.assertEqual(late["cpi_data"], ["0141", "01ff"])

    def test_wrong_forwarded_name_cannot_hide_behind_the_right_toggle(self):
        from scale.foundation import hand
        text = (hand.HERE / "hand_pinocchio.root").read_text(encoding="utf8")
        image = hand.compile_program(hand.encode(text.replace("u8(name)", "u8(65)")))[0]
        tx, payloads = hand.signed("pinocchio", b"B", None)
        lever = hand.compile_example("lever", "pinocchio")
        with self.assertRaisesRegex(ValueError, "unexpected Lever CPI"):
            hand.replay(image, lever, tx, 0, payloads, None)

    def test_hand_without_original_lever_never_counts_as_paired(self):
        from scale.foundation import hand
        with self.assertRaisesRegex(ValueError, "requires original ELFs"):
            hand.sweep(None)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "basics/cross-program-invocation/native/programs"
            folder.mkdir(parents=True)
            (folder / "hand.so").write_bytes(hand.compile_hand("native"))
            with self.assertRaisesRegex(FileNotFoundError, "lever.so"):
                hand.run(tmp)
            with self.assertRaisesRegex(FileNotFoundError, "lever.so"):
                hand.sweep(tmp)
            for row in hand.run(tmp, allow_missing=True):
                self.assertEqual(row["status"], "model-only")
                self.assertIsNone(row["upstream_bytes"])
                self.assertEqual(row["dependency_origin"], "rootbit-model")
