"""Keep upstream behavior separate from successful Rootbit comparisons."""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from scale.foundation import run


class FoundationRun(TestCase):
    def test_group_partition_and_initial_expectations(self):
        groups = [name for group in run.GROUPS.values() for name in group]
        self.assertCountEqual(groups, ("native", "pinocchio", "anchor", "asm"))
        for framework in groups:
            row = dict(topic="basics/hello-solana", path=f"basics/hello-solana/{framework}")
            self.assertEqual(run.expected_probe(row), "accepted")
        for key in ("pinocchio", "native"):
            row = dict(topic="basics/processing-instructions",
                       path=f"basics/processing-instructions/{key}/program")
            self.assertEqual(run.expected_probe(row), "vm-failure" if key == "pinocchio" else "rejected")

    def test_valid_park_payloads(self):
        raw = b"Rootbit!" + pack("<I", 5)
        self.assertEqual(run.park_input("pinocchio", 5), raw)
        self.assertEqual(run.park_input("native", 5), pack("<I", 8) + raw)
        self.assertEqual(run.park_input("anchor", 5)[8:], run.park_input("native", 5))
        self.assertEqual(len(run.park_input("anchor", 5)), 24)

    def test_replay_difference_and_wrong_branch_fail(self):
        with mock.patch.object(run, "replay", side_effect=[{"cu": 7}, {"cu": 8}]):
            with self.assertRaisesRegex(ValueError, "repeat execution differed"):
                run.repeat(b"", None, b"")
        row = dict(topic="basics/processing-instructions", framework="pinocchio")
        with mock.patch.object(run, "probe_data", return_value=(None, b"0")), \
                mock.patch.object(run, "repeat", return_value={"outcome": "accepted", "logs": ["Congratulations"]}):
            with self.assertRaisesRegex(ValueError, "height 5"):
                run.check(row, Path(), b"")

    def test_drift_is_reported_before_failing(self):
        row = dict(path="basics/hello-solana/asm", topic="basics/hello-solana", framework="asm")
        with TemporaryDirectory() as tmp, mock.patch.object(run, "catalog", return_value=[row]), \
                mock.patch.object(run, "check", return_value=dict(outcome="rejected")), \
                mock.patch("sys.argv", ["run", "--source", tmp, "--elf-dir", tmp, "--out", tmp]), \
                mock.patch("sys.stderr"), mock.patch("sys.stdout"):
            elf = Path(tmp, row["path"] + ".so")
            elf.parent.mkdir(parents=True)
            elf.write_bytes(b"fixture")
            with self.assertRaisesRegex(SystemExit, "hello-solana/asm"):
                run.main()
            self.assertIn("| accepted | rejected |", Path(tmp, "foundation.md").read_text(encoding="utf8"))
