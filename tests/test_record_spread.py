"""Packed record composition with two-argument wide functions on unrelated applications."""

from struct import iter_unpack
import unittest

from rb import ir
from rb.compiler import Compiler
from rb.language import Program
from rb.record_views import expand
from rb.semantics import analyze

if __package__:
    from .test_wide_calls import LiteSVM, calculate, encode, run
else:
    from test_wide_calls import LiteSVM, calculate, encode, run


def instrument(kind, spread):
    # Signed and unsigned instruments share a fixed 34-byte account contract.
    # The manual reference defines the whole account without any records.
    layout = f"""record Header status:u8 serial:u64
record Sample level:{kind} turns:u64
record Meter ...Header ...Sample
input delta:{kind} commit:u8
account device mut owned ...Meter sentinel:u8""" if spread else f"""input delta:{kind} commit:u8
account device mut owned status:u8 serial:u64 level:{kind} turns:u64 sentinel:u8"""
    return f"""program instrument
checked integers
{layout}
native fn increment(x:{kind}, y:{kind}) -> {kind} = x + y
device.turns = device.turns + 1
device.level = increment(device.level, delta)
require commit == 1 else 93
accept
"""


def inventory(spread):
    # A 9-byte header is shared by the page and each 27-byte row. Both
    # the row stride and the prefix offset must survive composition.
    layout = """record Header kind:u8 seq:u64
record Entry ...Header amount:u128 label:u16
record Page ...Header rows:opaque54
input idx:u64 divisor:u128
account page mut owned prefix ...Page reserved:u8""" if spread else """record Entry kind:u8 seq:u64 amount:u128 label:u16
input idx:u64 divisor:u128
account page mut owned prefix kind:u8 seq:u64 rows:opaque54 reserved:u8"""
    return f"""program inventory
checked integers
{layout}
native fn normalize(x:u128, y:u128) -> u128 = x / y
view mut line = page.rows[idx] as Entry
line.seq = line.seq + 1
line.amount = normalize(line.amount,divisor)
line.label = line.label + 1
endview
accept
"""


def build(blob, optimize=True):
    return Compiler(Program(blob), optimize=optimize).build()[0]


class Spread(unittest.TestCase):
    def test_identical_declarations_rbb_and_elf(self):
        cases = [
            (instrument(kind, True), instrument(kind, False), "increment",
             (("status", "u8"), ("serial", "u64"), ("level", kind), ("turns", "u64"), ("sentinel", "u8")))
            for kind in ("u128", "i128")
        ]
        cases.append((inventory(True), inventory(False), "normalize",
                      (("kind", "u8"), ("seq", "u64"), ("rows", "opaque54"), ("reserved", "u8"))))
        for source, manual, native, fields in cases:
            with self.subTest(native=native, fields=fields):
                blob, model = ir.encode_typed(source)
                reference, flat = ir.encode_typed(manual)
                self.assertEqual(model.analysis.native, (native,))
                self.assertIsNotNone(model.analysis.entry)
                self.assertEqual(model.analysis.declarations[-1].fields, fields)
                self.assertEqual(model.analysis.declarations, flat.analysis.declarations)
                self.assertEqual(blob[4], ir.WIDE_CALLS | ir.CHECKED)
                self.assertEqual(blob, reference)
                for opt in (False, True):
                    binary = build(blob, opt)
                    self.assertEqual(binary, build(reference, opt))
                    calls = sum(op == 0x85 and regs == 16 for op, regs, _, _ in
                                iter_unpack("<BBhi", binary[120:]))
                    self.assertEqual(calls, 1)

    def test_spread_order_and_diagnostics(self):
        src = instrument("i128", True)
        for old, new, error in [
            ("...Header", "...Meter", "expected earlier packed record"),
            ("...Sample", "...Missing", "expected earlier packed record"),
            ("...Meter", "...", "expected earlier packed record"),
            ("...Meter", "...Meter:bad", "expected earlier packed record"),
            ("...Header", "...Header ...Header", "duplicate composed field"),
            ("...Header", "serial:u32 ...Header", "duplicate composed field"),
            ("...Sample", "...Sample level:u64", "duplicate composed field"),
            ("...Meter", "...Header ...Meter", "duplicate composed field"),
            ("...Meter", "...Meter serial:u64", "duplicate composed field"),
            ("...Sample", "...Sample padding:opaque32760", "packed account too large"),
            ("...Meter", "...Header", "unknown value device.turns"),
        ]:
            with self.subTest(change=new), self.assertRaisesRegex(ValueError, error):
                analyze(src.replace(old, new))
        swapped = src.replace("...Header ...Sample", "...Sample ...Header")
        self.assertIn("account device mut owned level:i128 turns:u64 status:u8 serial:u64 sentinel:u8",
                      expand(swapped))
        self.assertNotEqual(ir.encode(swapped), ir.encode(src))

    def test_no_privileges_or_conversions_from_spread(self):
        for flag in (True, False):
            for program, old, new, error in [
                (instrument("i128", flag), "mut owned", "owned", "immutable device.turns"),
                (instrument("i128", flag), "mut owned", "mut", "immutable device.turns"),
                (instrument("i128", flag), "delta:i128", "delta:u128", "explicit integer conversion"),
                (inventory(flag), "opaque54", "opaque53", "region must hold whole records"),
                (inventory(flag), "mut owned", "owned", "writable owned account"),
                (inventory(flag), "mut owned", "mut", "writable owned account"),
                (inventory(flag), "view mut", "view", "assignment through shared record view"),
                (inventory(flag), "divisor:u128", "divisor:u64", "explicit integer conversion"),
            ]:
                with self.subTest(spread=flag, change=new), self.assertRaisesRegex(ValueError, error):
                    analyze(program.replace(old, new))


@unittest.skipIf(LiteSVM is None, "solders required")
class SpreadRuntime(unittest.TestCase):
    def check_transaction(self, binaries, data, before, after, code):
        observed, flat, inline = [run(binary, data, before) for binary in binaries]
        self.assertEqual(observed, flat)
        self.assertEqual(observed, inline)
        error, account, fee, inner = observed
        self.assertEqual((fee, inner), (5000, [[]]))
        if code is None:
            self.assertIsNone(error)
            self.assertEqual(account, after)
        else:
            self.assertIn(f"Custom({code})", error)
            self.assertEqual(account, before)

    def test_meter_extremes_and_late_rejection(self):
        for kind in ("u128", "i128"):
            src = instrument(kind, True)
            flat = instrument(kind, False)
            binaries = [build(ir.encode(s)) for s in (src, flat, flat.replace("native ", ""))]
            top = (1 << (127 if kind == "i128" else 128)) - 1
            cases = [(0, 0, 1), ((1 << 64)-1, 1, 1), (top-1, 1, 1), (top, 1, 1),
                     (top, 1, 0), (13, 8, 0)]
            if kind == "i128":
                cases += [(-top-1, -1, 1), (-top-1, top, 1), (-5, 8, 1), (8, -12, 1)]
            for value, delta, commit in cases:
                with self.subTest(kind=kind, value=value, delta=delta, commit=commit):
                    header = b"\x9f" + encode(4217, 8)
                    before = header + encode(value) + encode(35, 8) + b"Q"
                    expected = calculate(kind, "+", value, delta, False)
                    code = 11 if expected is None else None if commit else 93
                    after = header + encode(expected) + encode(36, 8) + b"Q" if code is None else None
                    self.check_transaction(binaries, encode(delta) + bytes([commit]), before, after, code)

    def test_packed_row_bounds_and_rollback(self):
        flat = inventory(False)
        binaries = [build(ir.encode(s)) for s in (inventory(True), flat, flat.replace("native ", ""))]

        def row(k, seq, amount, label):
            return bytes([k]) + encode(seq, 8) + encode(amount) + encode(label, 2)

        for idx, divisor, label, size, code in [
            (0, 17, 21, 64, None), (1, 3, 21, 69, None),
            (0, 0, 21, 69, 11), (1, 3, 65535, 69, 11),
            (2, 1, 21, 69, 13), (2**64-1, 0, 21, 69, 13), (0, 3, 21, 63, 6),
        ]:
            with self.subTest(idx=idx, divisor=divisor, label=label, size=size):
                header = b"\x0f" + encode(91, 8)
                tail = b"Xextra"
                values = [(4, 8, (1 << 128)-1, 7), (5, 10, (1 << 65)+15, label)]
                rows = [row(*item) for item in values]
                before = (header + b"".join(rows) + tail)[:size]
                after = None
                if code is None:
                    k, seq, amount, old = values[idx]
                    rows[idx] = row(k, seq + 1, amount // divisor, old + 1)
                    after = (header + b"".join(rows) + tail)[:size]
                self.check_transaction(binaries, encode(idx, 8) + encode(divisor), before, after, code)
