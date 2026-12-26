"""Independent frame controls for a music score and a printing stencil."""

from hashlib import sha256
from importlib.util import find_spec
import struct
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import Compiler, compile_program
from tools.check_writes import check_writes


SCORE = """program score
checked integers
record Cue beat:u64 shift:i128 velocity:u8
input index:u64 offset:u64 delta:i128 volume:u8
account track mut owned prefix tempo:u16
account scratch mut owned grow tail:opaque8 version:u8
zero_tail(scratch)
view mut note = tail(track)[index] as Cue
    note.shift = note.shift + delta
    note.velocity = volume
endview
store64(tail(scratch), offset, index)
store64(tail(scratch), offset, index)
accept
"""

STAMP = """program stencil
checked integers
input offset:u64 ink:u64
account sheet mut owned prefix edition:u8
store64(tail(sheet), offset, ink)
accept
"""
STORE = "store64(tail(sheet), offset, ink)"
CLEAR = STAMP.replace(STORE, "zero_tail(sheet)")
INSTRUCTION = struct.Struct("<BBhI")


def instructions(source, optimize=True):
    image, _ = compile_program(ir.encode(source), optimize=optimize)
    return list(INSTRUCTION.iter_unpack(image[120:]))


@unittest.skipUnless(find_spec("z3"), "install z3-solver for dynamic frame checks")
class WriteFrames(unittest.TestCase):
    def check_sites(self, source, expected, optimize=True):
        report = check_writes(source, optimize=optimize)
        image, _ = compile_program(ir.encode(source), optimize=optimize)
        self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
        sites = report["sites"]
        self.assertEqual([(s["kind"], s["account"], s["header"]) for s in sites], expected)
        code = instructions(source, optimize)
        pcs = [site["pc"] for site in sites]
        self.assertEqual(pcs, sorted(set(pcs)))
        for site in sites:
            pc = site["pc"]
            self.assertIs(type(pc), int)
            self.assertGreaterEqual(pc, 0)
            if site["kind"] == "word":
                self.assertEqual(code[pc], (0x7B, 0x24, 88 + site["header"], 0))
            else:
                self.assertEqual(code[pc], (0x85, 0, 0, 0x3770FB22))
        return pcs

    def test_score_preserves_site_order_in_both_images(self):
        # One clear, two halves of the signed shift, one short field's
        # read-modify-write window and two identical raw stores.
        expected = ([("clear", "scratch", 9)] + [("word", "track", 2)] * 3
                    + [("word", "scratch", 9)] * 2)
        for optimize in (False, True):
            with self.subTest(optimize=optimize):
                self.check_sites(SCORE, expected, optimize)

    def test_header_displacement_and_spilled_account(self):
        self.check_sites(STAMP, [("word", "sheet", 1)])
        large = STAMP.replace("edition:u8", "edition:opaque32679")
        self.check_sites(large, [("word", "sheet", 32679)])
        # Four prior accounts force a pointer reload from the stack.
        prior = "".join(f"account {name} owned bit:u8\n" for name in "abcd")
        fifth = STAMP.replace("account sheet", prior + "account sheet")
        fifth = fifth.replace(STORE, "zero_tail(sheet)\n" + STORE)
        self.check_sites(fifth, [("clear", "sheet", 1), ("word", "sheet", 1)])

    def test_loop_counts_static_sites(self):
        loop = STAMP.replace(STORE, """for slot in 0..offset limit 64
    store64(tail(sheet), slot * 8, ink)
done""")
        self.check_sites(loop, [("word", "sheet", 1)])

    def test_no_dynamic_writes_cannot_pass(self):
        for text in (STAMP.replace(STORE, "sheet.edition = 1"),
                     STAMP.replace("edition:u8", "tail:opaque8").replace("tail(sheet)", "sheet.tail")):
            with self.subTest(source=text):
                instructions(text)  # valid, but no suffix store
                with self.assertRaises(ValueError):
                    check_writes(text)

    def test_reject_invalid_destinations(self):
        for text in (STAMP, CLEAR):
            for invalid in ("mut prefix", "owned prefix", "mut owned"):
                with self.subTest(flags=invalid, source=text), self.assertRaises(ValueError):
                    check_writes(text.replace("mut owned prefix", invalid))

    def reject_image_change(self, source, pc, byte):
        # Change only the final ELF. Keep the compiler's assembly listing,
        # internal instruction records and source identical.
        original = Compiler.build
        changed = []

        def alter(compiler, *args, **kwargs):
            image, listing = original(compiler, *args, **kwargs)
            modified = bytearray(image)
            modified[120 + 8 * pc + byte] ^= 1
            changed.append(pc)
            return bytes(modified), listing

        with patch.object(Compiler, "build", alter), self.assertRaises(ValueError):
            check_writes(source)
        self.assertIn(pc, changed)

    def test_each_word_and_clear_checked_even_when_overwritten(self):
        changes = []
        for pc, (op, regs, _, imm) in enumerate(instructions(SCORE)):
            if (op, regs) == (0x7B, 0x24):
                changes.append((pc, 2))  # store displacement
            elif op == 0x85 and imm == 0x3770FB22:
                changes.append((pc, 4))  # syscall number
        self.assertEqual(len(changes), 6)
        for pc, byte in changes:
            with self.subTest(pc=pc):
                self.reject_image_change(SCORE, pc, byte)

    def test_bad_bound_branch_and_saved_pointer(self):
        code = instructions(STAMP)
        for pair, byte in (
            ((0xA5, 3), 4),     # length threshold
            ((0x17, 3), 4),     # subtraction
            ((0x2D, 0x32), 2),  # bounds exit target
            ((0x7B, 0x4A), 2),  # stack slot for saved address
            ((0x79, 0xA4), 2),  # reloaded address
        ):
            with self.subTest(instruction=pair):
                pc, = [i for i, word in enumerate(code) if word[:2] == pair]
                self.reject_image_change(STAMP, pc, byte)

    def test_clear_checks_empty_branch_length_and_start(self):
        code = instructions(CLEAR)
        for pair in ((0x15, 3), (0x17, 3), (0x07, 1)):
            with self.subTest(instruction=pair):
                pc, = [i for i, word in enumerate(code) if word[:2] == pair
                       and (pair != (0x07, 1) or word[3] == 89)]
                self.reject_image_change(CLEAR, pc, 4)

    def test_unknown_is_never_a_proof(self):
        import z3
        from tools.check_writes import prove_frame
        prove_frame.cache_clear()
        with patch.object(z3.Solver, "check", side_effect=[z3.sat, z3.sat, z3.unknown]):
            with self.assertRaisesRegex(ValueError, "unproved"):
                check_writes(STAMP)
        self.check_sites(STAMP, [("word", "sheet", 1)])

    def test_reject_jump_into_write(self):
        pc = check_writes(STAMP)["sites"][0]["pc"]
        original = Compiler.build

        def enter_store(compiler, *args, **kwargs):
            image, listing = original(compiler, *args, **kwargs)
            modified = bytearray(image)
            INSTRUCTION.pack_into(modified, 120, 0x05, 0, pc-1, 0)
            return bytes(modified), listing

        with patch.object(Compiler, "build", enter_store):
            with self.assertRaisesRegex(ValueError, "external jump"):
                check_writes(STAMP)


if __name__ == "__main__":
    unittest.main()
