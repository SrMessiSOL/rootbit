"""Local, final-ELF controls independent of the staking workload."""

from hashlib import sha256
from importlib.util import find_spec
import struct
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import Compiler
from rb.language import Program
from scale.collections.benchmark import build, source
from tools.check_keys import check_keys, prove


CREDITS = """program credits
input n:u8 seat:u64
account film mut owned year:u8 actors:pubkey[7] cut:u8
account artist signer
for k in 0..n limit 6
    require film.actors[k] != artist.key else 89
done
film.actors[seat] = artist.key
require film.actors[seat] == artist.key else 88
accept
"""
CHECKED = CREDITS.replace("input", "checked integers\ninput")


@unittest.skipUnless(find_spec("z3"), "install z3-solver for key bounds checks")
class KeyBounds(unittest.TestCase):
    def test_ordinary_and_checked(self):
        for text in (CREDITS, CHECKED):
            for opt in (False, True):
                with self.subTest(source=text, opt=opt):
                    report = check_keys(text, opt)
                    image, _ = Compiler(Program(ir.encode(text, native_loops=True)), opt).build()
                    self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
                    loop, store, read = report["sites"]
                    self.assertEqual(loop["kind"], "pointer" if text == CREDITS and opt else "counter")
                    self.assertEqual((loop["limit"], loop["capacity"]), (6, 7))
                    self.assertEqual((store["kind"], read["kind"]), ("write", "compare"))
                    self.assertEqual(len(loop["loads"]), 4)
                    self.assertEqual(len(read["loads"]), 4)
                    self.assertEqual(len(store["stores"]), 4)
                    self.assertEqual(store["offset"], 1)

    def test_single_trip_checked(self):
        text = CHECKED.replace("limit 6", "limit 1")
        for opt in (False, True):
            site = check_keys(text, opt)["sites"][0]
            self.assertEqual(site["kind"], "single" if opt else "counter")
            self.assertEqual((site["limit"], len(site["loads"])), (1, 4))

    def test_staking_compact_and_default_errors(self):
        for compact in (True, False):
            report = check_keys(source(32, expanded=False), compact_errors=compact)
            image = build(32, expanded=False, compact_errors=compact)
            self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
            self.assertEqual([(s["kind"], s["offset"]) for s in report["sites"]],
                             [("pointer", 136), ("write", 136), ("compare", 136)])

    def test_reject_missing_and_unsupported_operations(self):
        for text in (
            CREDITS.split("for k")[0] + "accept\n",
            CREDITS.replace("limit 6", "limit 8"),
            CREDITS.replace("= artist.key\nrequire", "= film.actors[n]\nrequire"),
            CREDITS.replace("accept", "require film.actors[n] == film.actors[seat]\naccept"),
        ):
            with self.subTest(source=text):
                Compiler(Program(ir.encode(text, native_loops=True))).build()
                with self.assertRaises(ValueError):
                    check_keys(text)

    def test_nonvacuous_arithmetic(self):
        # Even if the shape recognizer were to admit an excess count or
        # a vacuous capacity, the solver must refuse to certify it.
        for cap, limit in ((7, 8), (0, 0)):
            with self.assertRaises(ValueError):
                prove(89, cap, limit, False)

    def reject_mutation(self, text, pc, byte=0, *, redirect=None):
        build_original = Compiler.build

        def change(compiler, *args, **kwargs):
            image, listing = build_original(compiler, *args, **kwargs)
            data = bytearray(image)
            if redirect is None:
                data[120 + pc*8 + byte] ^= 1
            else:
                struct.pack_into("<BBhi", data, 120 + pc*8, 0x05, 0, redirect-pc-1, 0)
            return bytes(data), listing

        with self.subTest(pc=pc, byte=byte), patch.object(Compiler, "build", change):
            with self.assertRaises(ValueError):
                check_keys(text)

    def test_reject_changed_machine_words(self):
        loop, write, read = check_keys(CREDITS)["sites"]
        for pc, byte in (
            (loop["pc"], 4),                # limit
            (loop["pc"] + 1, 2),            # zero exit
            (loop["pc"] + 3, 4),            # stride
            (loop["loads"][-1], 2),         # final word
            (loop["end"] - 3, 2),           # duplicate exit
            (loop["end"] - 2, 4),           # pointer step
            (loop["end"] - 1, 2),           # loop latch
            (write["pc"] + 1, 4),           # capacity
            (write["pc"] + 2, 4),           # scaling
            (write["pc"] + 3, 1),           # pointer register
            (write["stores"][-1], 2),       # last store displacement
            (read["loads"][0], 1),          # load register
            (read["loads"][-1] + 2, 2),     # error edge
        ):
            self.reject_mutation(CREDITS, pc, byte)
        self.reject_mutation(CREDITS, 0, redirect=write["stores"][0])
        self.reject_mutation(CREDITS, 0, redirect=loop["loads"][0])

    def test_reject_changed_counter_loop(self):
        loop = check_keys(CHECKED)["sites"][0]
        for pc, byte in ((loop["pc"] + 3, 4), (loop["end"] - 4, 4),
                         (loop["end"] - 2, 2), (loop["end"] - 1, 2)):
            self.reject_mutation(CHECKED, pc, byte)
