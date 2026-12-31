"""Independent branch oracles for the exact checked profile ELF (#48)."""
from importlib.util import find_spec
import json
from struct import pack, pack_into
import unittest

from rb import build_profile


MAX = (1 << 64) - 1
SAMPLE = """program sample
checked integers
input baseline:u64 resume:u8 confirm:u8
account sensor signer mut owned reading:u64
require baseline <= 100 else 410
var value:u64 = baseline
if resume == 1
    value = sensor.reading
end
sensor.reading = value + 1
require confirm == 1 else 411
accept
"""
TICKETS = """program tickets
checked integers
input replacement:u64 channel:u8 enabled:u8
account venue signer mut owned available:u64 batch:u64
require venue.available >= 3 else 620
var seats:u64 = venue.available
if channel != 0
    seats = replacement
end
venue.available = seats - 3
require enabled != 0 else 621
accept
"""


def sample(fields):
    import z3 as z
    from rb.branches import word

    admitted = z.ULE(fields["baseline"], 100)
    resume = fields["resume"] == 1
    value = z.If(resume, fields["sensor.reading"], fields["baseline"])
    status = z.If(z.Not(admitted), word(410),
                  z.If(value == MAX, word(11),
                       z.If(fields["confirm"] == 1, word(0), word(411))))
    return (z.And(admitted, z.Not(resume)), z.And(admitted, resume),
            status, {"sensor.reading": value + 1})


def tickets(fields):
    import z3 as z
    from rb.branches import word

    admitted = z.UGE(fields["venue.available"], 3)
    local = fields["channel"] == 0
    count = z.If(local, fields["venue.available"], fields["replacement"])
    status = z.If(z.Not(admitted), word(620),
                  z.If(z.ULT(count, 3), word(11),
                       z.If(fields["enabled"] == 0, word(621), word(0))))
    return (z.And(admitted, local), z.And(admitted, z.Not(local)),
            status, {"venue.available": count - 3, "venue.batch": fields["venue.batch"]})


def build(source):
    metadata = {}
    blob, compiler = build_profile.prepare(source, metadata)
    image = compiler.build()[0]
    info = build_profile.manifest(blob, compiler, metadata, image)
    return compiler.p, image, info


@unittest.skipUnless(find_spec("z3"), "requires z3-solver")
class JoinGuard(unittest.TestCase):
    def test_unrelated_live_merge_cannot_explain_a_guard(self):
        import z3 as z
        from rb.branches import word
        from rb.checks.join_guard import prove_join
        from rb.checks.promise_vm import entry
        from rb.machine_ssa import analyze

        program, image, _ = build("""program journal_entry
checked integers
input amount:u64
account journal signer mut owned marker:u64 total:u64
var tag_value:u64 = 5
if amount > 100
    tag_value = 9
end
journal.marker = tag_value
journal.total = amount + 1
accept
""")

        def contract(fields):
            amount = fields["amount"]
            changed = z.UGT(amount, 100)
            return (z.Not(changed), changed, z.If(amount == MAX, word(11), word(0)),
                    {"journal.marker": z.If(changed, word(9), word(5)), "journal.total": amount + 1})

        # The marker merges. Overflow occurs only on the changed path,
        # but its guard checks the input directly, independently of marker.
        graph = analyze(entry(program, image)[0])
        self.assertTrue(graph.phis)
        with self.assertRaisesRegex(ValueError, "no necessary checked guard"):
            prove_join(program, image, contract)

    def test_necessary_guard(self):
        from rb.checks.join_guard import prove_join

        for source, oracle in ((SAMPLE, sample), (TICKETS, tickets)):
            with self.subTest(program=oracle.__name__):
                program, image, info = build(source)
                self.assertEqual(info["policy"], "checked")
                proof = prove_join(program, image, oracle)
                self.assertNotEqual(proof["kept_pc"], proof["changed_pc"])
                self.assertLessEqual(proof["join_pc"], proof["guard_pc"])
                self.assertTrue(proof["guard_phis"])
                for phi in proof["guard_phis"]:
                    self.assertNotEqual(phi["kept"], phi["changed"])
                # Delete exactly the reported decision in a copy of the ELF.
                mutant = bytearray(image)
                pack_into("<BBhi", mutant, 120 + proof["guard_pc"] * 8,
                          5, 0, proof["bypass_offset"], 0)
                with self.assertRaisesRegex(ValueError, "incorrect status or effect"):
                    prove_join(program, bytes(mutant), oracle)
                print(json.dumps(dict(program=oracle.__name__, elf_sha256=info["elf_sha256"],
                                      profile=info["profile"], guard_removed="refuted", **proof)))

    def test_wrong_partition_and_wrong_effect(self):
        from rb.checks.join_guard import prove_join
        program, image, _ = build(SAMPLE)

        def overlap(env):
            kept, changed, status, effects = sample(env)
            return kept, kept, status, effects

        def wrong(env):
            kept, changed, status, effects = sample(env)
            effects["sensor.reading"] += 1
            return kept, changed, status, effects

        with self.assertRaisesRegex(ValueError, "invalid edge partition"):
            prove_join(program, image, overlap)
        with self.assertRaisesRegex(ValueError, "incorrect status or effect"):
            prove_join(program, image, wrong)

    def test_reject_back_edge_and_jump_into_literal(self):
        from rb.machine_ssa import analyze

        with self.assertRaisesRegex(ValueError, "forward"):
            analyze([(5, 0, -1, 0)])
        with self.assertRaisesRegex(ValueError, "continuation"):
            analyze([(0x15, 1, 1, 5), (0x18, 0, 0, 7), (0, 0, 0, 3), (0x95, 0, 0, 0)])


@unittest.skipUnless(find_spec("solders"), "requires solders")
class SignedJoins(unittest.TestCase):
    def test_receipts(self):
        from tests.test_compact_families import execute

        # Input, initial words, first error, committed first word. Rows are
        # literal expectations independent of the symbolic specifications.
        for source, rows in (
            (SAMPLE, [
                ((100, 0, 1), (MAX,), 0, 101),
                ((0, 2, 1), (MAX,), 0, 1),
                ((1, 1, 1), (MAX - 1,), 0, MAX),
                ((1, 1, 1), (MAX,), 11, MAX),
                ((1, 1, 0), (MAX,), 11, MAX),
                ((101, 1, 0), (MAX,), 410, MAX),
                ((10, 0, 0), (9,), 411, 9),
                ((10, 1, 0), (9,), 411, 9),
            ]),
            (TICKETS, [
                ((0, 0, 1), (3, 8), 0, 0),
                ((0, 0, 1), (MAX, 9), 0, MAX - 3),
                ((3, 1, 1), (8, 9), 0, 0),
                ((MAX, 2, 2), (5, MAX), 0, MAX - 3),
                ((2, 1, 1), (7, 9), 11, 7),
                ((0, 1, 0), (9, 8), 11, 9),
                ((0, 1, 0), (2, 9), 620, 2),
                ((3, 1, 0), (9, 8), 621, 9),
                ((4, 0, 0), (5, 9), 621, 5),
            ]),
        ):
            program, image, info = build(source)
            receipts = []
            for args, initial, status, committed in rows:
                with self.subTest(args=args, initial=initial):
                    fmt = "<" + "Q" * len(initial)
                    (error, state, fee, _), cu = execute(
                        image, pack("<QBB", *args), pack(fmt, *initial))
                    if status:
                        self.assertIn(f"Custom({status})", error)
                    else:
                        self.assertIsNone(error)
                    self.assertEqual(state, pack(fmt, committed, *initial[1:]))
                    self.assertEqual(fee, 10_000)
                    receipts.append(dict(inputs=args, error=status, fee=fee, cu=cu))
            print(json.dumps(dict(elf_sha256=info["elf_sha256"], receipts=receipts)))
