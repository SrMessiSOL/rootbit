"""The diagnostic must cover all 49 local images and replay every distinct change.

The main matrix keeps its word-proof profile. Exact ELF equality needs no
additional VM claim. A changed image must match its control and the oracle
on success and rejection, and one slower case must fail even if smaller.
"""
from dataclasses import replace
from importlib.util import find_spec
import json
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scale.matrix import portable
from scale.matrix.model import Case, Program


SOURCE = """program thermometer
checked integers
input count:u64
account meter signer mut owned raw:u16 temperature:u64
let reading:u64 = u64(meter.raw)
for i in 0..16
    if i < count
        meter.temperature = meter.temperature + reading
    end
done
require count <= 16 else 420
accept
"""


class Portable(unittest.TestCase):
    def test_identity_requires_no_vm(self):
        from scale.matrix.simple import programs
        from scale.matrix import run
        from rb import ir
        from rb.compiler import compile_program
        first = next(iter(programs()))
        with patch.object(portable, "measure_pair", side_effect=AssertionError("unexpected VM replay")):
            row = portable.measure_one(first)
        base = compile_program(ir.encode((run.ROOT / first.path).read_text(encoding="utf8")),
                               compact_math=True, typed_ranges=True, register_alloc=True,
                               word_proofs=True)[0]
        self.assertEqual(row["base_sha256"], run.digest(base))
        self.assertEqual(set(row["profiles"]), {"prefix_loops", "packed_loads", "combined",
                                                "wide_ratio", "tail_zero", "all_options"})
        for p in row["profiles"].values():
            self.assertEqual(p["sha256"], row["base_sha256"])
            self.assertEqual(p["status"], "identical")
        with self.assertRaisesRegex(ValueError, "49"):
            portable.report([row]*49)

    @unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
    def test_changed_images_need_both_outcomes_and_preserved_state(self):
        from scale.matrix import run
        before = pack("<BBQ", 5, 2, 3)
        cases = (Case("two readings", pack("<Q", 2), before, pack("<BBQ", 5, 2, 1037)),
                 Case("late rollback", pack("<Q", 17), before, before, 420))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "meter.root"
            path.write_text(SOURCE, encoding="utf8")
            program = Program(1, "Meter", str(path), "test", cases)
            row = portable.measure_one(program)
            self.assertEqual(row["base_sha256"], run.measure(program)["test_sha256"])
            for policy, p in row["profiles"].items():
                if policy in ("wide_ratio", "tail_zero"):
                    self.assertEqual(p["status"], "identical")
                    self.assertEqual(p["sha256"], row["base_sha256"])
                    continue
                self.assertEqual(p["status"], "reused" if policy == "all_options" else "replayed")
                if policy == "all_options":
                    self.assertEqual(p["reused_from"], "combined")
                self.assertEqual([r["custom"] for r in p["cases"]], [None, 420])
                self.assertEqual(p["slower"], 0)
            bad = replace(cases[1], error=421)
            with self.assertRaisesRegex(ValueError, "wrong outcome"):
                portable.measure_one(replace(program, cases=(cases[0], bad)))

    def test_write_before_cost_failure(self):
        from scale.matrix.simple import programs
        row = portable.measure_one(next(iter(programs())))
        rows = [dict(row, number=i, path=f"{i}.root", source_sha256=str(i)) for i in range(1, 50)]
        rows[0] = dict(rows[0], profiles=dict(row["profiles"]))
        rows[0]["profiles"]["combined"] = dict(row["profiles"]["combined"], status="replayed",
                                               cases=[dict(success=True, base_cu=10, test_cu=3),
                                                      dict(success=False, base_cu=12, test_cu=15)],
                                               bytes=row["base_bytes"]-8, slower=1, max_increase=3)
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            with self.assertRaisesRegex(SystemExit, "regression"):
                portable.save(out, rows)
            data = json.loads((out / "portable.json").read_text(encoding="utf8"))
            self.assertEqual(data["totals"]["combined"]["slower"], 1)
            self.assertEqual(data["totals"]["combined"]["accepted"]["faster"], 1)
            self.assertEqual(data["totals"]["combined"]["rejected"]["test_cu"], 15)
            self.assertIn("49", (out / "portable.md").read_text(encoding="utf8"))
