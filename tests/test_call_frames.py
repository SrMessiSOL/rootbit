"""Local compiler invariants for immutable wire seeds and adjacent CPI records."""
from types import SimpleNamespace
import unittest

from rb import cpi_frame, ir
from rb.build_profile import ARITY_DISPATCH, CHECKED, DISPATCH
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.sbpf import FP, LOAD, STORE


PDA = """program receipt
checked integers
input tag:u8 number:u64
account maker signer
account line mut owned nonce:u64
pda line = ["note",maker.key,le64(number)]
line.nonce = number
accept
"""


class CallFrames(unittest.TestCase):
    def test_seeds_only_borrow_immutable_input(self):
        field = PDA.replace("le64(number)", "le64(line.nonce)")
        for source in (PDA, field):
            blob = ir.encode(source)
            control = compile_program(blob)[0]
            self.assertEqual(control, compile_program(blob, wire_seeds=False, cpi_slots=False)[0])
            old = compile_program(blob, **dict(CHECKED, wire_seeds=False))[0]
            new = compile_program(blob, **CHECKED)[0]
            a, b = [bundle([(87, source)], **policy) for policy in (ARITY_DISPATCH, DISPATCH)]
            if source == field:
                self.assertEqual(old, new)
                self.assertEqual(a, b)
            else:
                self.assertLess(len(new), len(old))
                self.assertLess(len(b), len(a))

    def test_options_are_boolean(self):
        for option in ("wire_seeds", "cpi_slots"):
            for fn, source in ((compile_program, ir.encode(PDA)), (bundle, [(1, PDA)])):
                with self.assertRaisesRegex(ValueError, "seed and CPI"):
                    fn(source, **{option: 1})

    def test_only_identical_index_privileges_and_stack_locations(self):
        a, b, d = (SimpleNamespace(name=k) for k in ("left", "right", "changed"))
        writer = (a, True, False)
        signer = (b, False, True)
        def layout(*roles, base=-16):
            return cpi_frame.signature(d, roles, -40, base, -184)
        first = layout(writer, signer)
        c = SimpleNamespace(payment_pending=True, body_index=2, insns=[], failures={13: "reject"},
                            _transfer_frame=(1, first, 0))
        self.assertEqual(cpi_frame.retained_roles(c, first), {0, 1})
        self.assertEqual(cpi_frame.retained_roles(c, layout(writer, (d, False, True))), {0})
        self.assertEqual(cpi_frame.retained_roles(c, layout((a, False, False), signer)), {1})
        for other in (layout(writer, signer, base=-32), layout(signer, writer), layout(writer),
                      layout((a, False, False), (b, False, False))):
            self.assertFalse(cpi_frame.retained_roles(c, other))
        c.insns = [(LOAD[8], 2, 6, 80, 0, ""), (0x55, 2, 0, "reject", 0, "")]
        self.assertEqual(cpi_frame.retained_roles(c, first), {0, 1})
        for barrier in ((STORE[8], FP, 3, -8, 0, ""), (0x85, 0, 0, 0, 1, ""),
                        (0x55, 2, 0, "other", 0, "")):
            c.insns = [barrier]
            self.assertFalse(cpi_frame.retained_roles(c, first))
        c.insns = []
        c.payment_pending = False
        self.assertFalse(cpi_frame.retained_roles(c, first))
        c.payment_pending = True
        c.body_index += 1
        self.assertFalse(cpi_frame.retained_roles(c, first))
