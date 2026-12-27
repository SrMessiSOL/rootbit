"""Observable equivalence and independent linked checks for bounded tail clears."""
from struct import pack
import unittest

from rb import ir
from rb.checks.check_bundle import check_bundle
from rb.checks.check_writes import prove_window
from rb.compiler import compile_program
from rb.dispatch import bundle
from test_compact_families import LiteSVM, execute


LEDGER = """program retire
checked integers
input tag:u8 offset:u64
account ledger mut owned prefix nonce:u64
for j in 0..12
    store64(tail(ledger), offset + j * 8, 0)
done
require tag != 2 else 71
accept
"""
BUFFER = """program flush
checked integers
input tag:u8 revision:u64
account meter signer mut owned prefix samples:u64 revision:u64
require meter.samples > 0 else 93
for i in 0..1000
    store64(tail(meter), i * 8, 0)
done
meter.revision = revision
require tag != 2 else 94
accept
"""

CONDITIONAL = """program retire_band
checked integers
input tag:u8 amount:u64
account logbook mut owned prefix revision:u64
let charge:u64 = amount
let threshold:u64 = 1
if tag > 0
    require logbook.revision + charge >= threshold else 81
end
if charge == 1
    logbook.revision = 0
    for k in 0..6
        store64(tail(logbook), k * 8, 0)
    done
else
    for i in 0..12
        store64(tail(logbook), charge - 2 + i * 8, 0)
    done
end
accept
"""

OPTIONS = dict(typed_ranges=True, register_alloc=True, word_proofs=True)


def images(source):
    blob = ir.encode(source)
    return (compile_program(blob, False)[0], compile_program(blob, **OPTIONS)[0],
            compile_program(blob, **OPTIONS, tail_zero=True)[0])


class TailPolicy(unittest.TestCase):
    def test_opt_in_and_unmatched_loops(self):
        with self.assertRaisesRegex(ValueError, "tail zero"):
            compile_program(ir.encode(LEDGER), tail_zero=True)
        with self.assertRaisesRegex(ValueError, "tail zero"):
            bundle([(1, BUFFER)], typed_ranges=True, tail_zero=1)
        for source in (LEDGER.replace("* 8", "* 9"), LEDGER.replace(", 0)", ", 9)"),
                       LEDGER.replace("done", "    require tag != 3 else 92\ndone"),
                       LEDGER.replace("..12", "..2")):
            blob = ir.encode(source)
            control = compile_program(blob, **OPTIONS)[0]
            self.assertTrue(control == compile_program(blob, **OPTIONS, tail_zero=False)[0])
            self.assertTrue(control == compile_program(blob, **OPTIONS, tail_zero=True)[0])

    def test_reject_shifted_threshold_subtraction_base_width(self):
        prove_window(8, 12, 104, 104, 96, 96)
        for bad in ((105, 104, 96, 96), (104, 103, 96, 96), (104, 104, 97, 96),
                    (104, 104, 96, 88)):
            with self.assertRaisesRegex(ValueError, "unproved clear"):
                prove_window(8, 12, *bad)

    def test_two_linked_paths_and_corruptions(self):
        routes = [(1, LEDGER), (2, BUFFER)]
        options = dict(OPTIONS, decode_first=True, tail_zero=True)
        image = bundle(routes, **options)
        report = check_bundle(routes, image, **options)
        for handler, count in zip(report["handlers"], (12, 1000), strict=True):
            site, = (s for s in handler["sites"] if "words" in s)
            self.assertEqual(site["kind"], "word")
            self.assertEqual((site["words"], site["span"], site["memset"]), (count, 8*count, count > 16))
            self.assertEqual(len(site["stores"]), 1 if count > 16 else count)
            for pc, field in ((site["guard"] + 1, 4), (site["stores"][0], 4 if count > 16 else 2)):
                damaged = bytearray(image)
                damaged[120 + pc*8 + field] ^= 1
                with self.assertRaises(ValueError):
                    check_bundle(routes, bytes(damaged), **options)

    def test_span_is_not_a_declared_field(self):
        options = dict(OPTIONS, decode_first=True, tail_zero=True)
        for src in (LEDGER, BUFFER):
            routes = [(1, src)]
            image = bundle(routes, **options)
            checks = dict(reads=True, records=True, fixed_regions=True, direct_fields=True)
            handler, = check_bundle(routes, image, **checks, **options)["handlers"]
            site, = handler["sites"]
            self.assertEqual(site["span"], 96 if src == LEDGER else 8000)
            self.assertEqual(handler["assignments"], [])
            self.assertEqual([d["field"] for d in handler["direct_fields"]],
                             [] if src == LEDGER else ["revision"])
            for direct in handler["direct_fields"]:
                self.assertTrue(set(direct["pcs"]).isdisjoint(site["stores"]))
            changed = bytearray(image)
            changed[120+site["stores"][0]*8+4] ^= 1
            with self.assertRaises(ValueError) as error:
                check_bundle(routes, bytes(changed), **checks, **options)
            self.assertNotIn("image differs", str(error.exception))


@unittest.skipIf(LiteSVM is None, "solders required")
class SignedClears(unittest.TestCase):
    def check(self, builds, tag, offset, initial, expected=None, error=None):
        message = pack("<BQ", tag, offset)
        (a, _), (b, before), (c, after) = (execute(image, message, initial) for image in builds)
        self.assertEqual(a, b)
        self.assertEqual(b, c)
        self.assertLess(after, before)
        self.assertEqual(c[1], initial if error else expected)
        if error:
            self.assertIn(f"Custom({error})", c[0])
        else:
            self.assertIsNone(c[0])

    def test_offset_boundaries_and_first_error(self):
        for count in (12, 16, 17):
            builds = images(LEDGER.replace("..12", f"..{count}"))
            self.assertLess(len(builds[2]), len(builds[1]))
            for offset in (0, 1, 16):
                for spare in (0, 17):
                    head = b"h"*(8+offset)
                    suffix = b"s"*spare
                    self.check(builds, 1, offset, head+b"x"*(8*count)+suffix, head+bytes(8*count)+suffix)
            data = b"x"*(8+8*count)
            self.check(builds, 2, 0, data, error=71)
            self.check(builds, 2, 0, data[:-1], error=13)
            for offset in (1, (1 << 64) - 1):
                self.check(builds, 2, offset, data, error=13)

    def test_post_syscall_input_and_rollback(self):
        builds = images(BUFFER)
        self.assertLess(len(builds[2]), len(builds[1]))
        data = b"x"*8016
        for tail in (b"", b"y"*16):
            self.check(builds, 1, 9, data+tail, data[:8]+pack("<Q", 9)+bytes(8000)+tail)
        self.check(builds, 2, 9, data, error=94)
        self.check(builds, 2, 9, data[:-1], error=13)

    def test_disjoint_branch_retains_spill_elimination(self):
        builds = images(CONDITIONAL)
        data = b"x"*104
        self.check(builds, 1, 1, data, bytes(56)+data[56:])
        # The other branch has a checked subtraction and keeps its loop.
        # Removing private loop slots used to put a dead spill back into
        # a preceding condition, costing one CU even on this path.
        (a, _), (b, before), (c, after) = (execute(image, pack("<BQ", 2, 2), data) for image in builds)
        self.assertEqual(a, b)
        self.assertEqual(b, c)
        self.assertIsNone(c[0])
        self.assertEqual(c[1], data[:8]+bytes(96))
        self.assertEqual(after, before)
