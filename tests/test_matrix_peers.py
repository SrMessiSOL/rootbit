"""Check source regeneration, identity, case pairing and rejection of partial evidence."""
from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "peer replay requires solders")
class PeerReplay(unittest.TestCase):
    def test_rebuild_assembly_and_replay(self):
        from scale.matrix import peers
        from scale.matrix.equivalence import ROOT, SAMPLE, archive, references, simulate
        _, refs, _ = references()
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / "src").mkdir()
            (dest / "bin/assembly").mkdir(parents=True)
            subprocess.run([sys.executable, "-X", "utf8", "-B",
                            "compare/ports/assembly.py", tmp], cwd=ROOT, check=True)
            image = peers.load_peer(dest, "assembly", refs["assembly"])
            actual = simulate("assembly", image, SAMPLE, 2)
            self.assertEqual(len(actual), 28)
            self.assertEqual(actual, archive(refs, 2)["assembly"])

    def test_missing_and_substituted_elf(self):
        from scale.matrix import peers
        ref = dict(path="candidate.so", size=3, sha256="0" * 64)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                peers.load_peer(root, "c", ref)
            (root / "candidate.so").write_bytes(b"abc")
            with self.assertRaisesRegex(ValueError, "c ELF identity mismatch"):
                peers.load_peer(root, "c", ref)

    def test_sample_cannot_be_scored_as_full(self):
        from scale.matrix import peers
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "partial.csv").write_bytes(peers.eq.SAMPLE)
            with self.assertRaisesRegex(ValueError, "full input"):
                peers.replay(d, d / "partial.csv")

    def test_case_pairing_is_stricter_than_equal_mean(self):
        from scale.matrix.peers import check_costs
        check_costs("rust", [100, 500], [100, 500])
        with self.assertRaisesRegex(ValueError, "incomplete CU"):
            check_costs("rust", [100], [100, 500])
        with self.assertRaisesRegex(ValueError, "operation 2 case 0"):
            check_costs("rust", [3] * 10000 + [100, 500], [3] * 10000 + [500, 100])
