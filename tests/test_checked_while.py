"""Checked bounded while conditions, loop-local exits and VM effects."""

import math
import operator
import struct
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import Compiler
from rb.language import Program
from rb.profile import analyze as static_costs
from rb.semantics import analyze

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


THERMAL = """program thermal
checked integers
input threshold:i64 step:i64
account probe mut owned temp:i64 ticks:u64
while probe.temp < threshold limit 4
    require step != 0 else 25
    probe.temp = probe.temp + step
    probe.ticks = probe.ticks + 1
done
accept
"""

REDUCER = """program reducer
checked integers
input a:u128 b:u128
account result mut owned divisor:u128
fn gcd(x:u128, y:u128) -> u128
    var r:u128 = x
    var s:u128 = y
    while s != 0 limit 32
        let rem:u128 = r % s
        r = s
        s = rem
    done
    return r
endfn
result.divisor = gcd(a, b)
accept
"""

NESTED = """program layers
checked integers
input stop:u64
account result mut owned total:u64
fn inner(stop_at:u64) -> u64
    var j:u64 = 0
    while j < 3 limit 3
        if j == stop_at
            break
        end
        j = j + 1
    done
    return j
endfn
var i:u64 = 0
while i < 4 limit 4
    i = i + 1
    result.total = result.total + inner(stop)
    if i == stop
        break
    end
done
result.total = result.total + 8
accept
"""

PREDICATE = """program precedence
checked integers
input decrement:u64
account result mut owned counter:u64
while 100 / result.counter > 0 limit 1
    require decrement != 8 else 26
    result.counter = result.counter - decrement
done
require decrement != 9 else 27
accept
"""


CALL_PREDICATE = """program countdown
checked integers
input increment:u64
account result mut owned ticks:u64 total:u64
fn active(value:u64) -> u64
    var copy:u64 = value
    while copy > 2 limit 3
        copy = copy - 1
    done
    return copy
endfn
while active(result.ticks) != 0 limit 5
    result.ticks = result.ticks - 1
    result.total = result.total + increment
done
accept
"""


def build(source, optimize=True):
    compiler = Compiler(Program(ir.encode(source)), optimize=optimize)
    binary, _ = compiler.build()
    return compiler, binary


def u64(n):
    return n.to_bytes(8, "little")


def u128(n):
    return n.to_bytes(16, "little")


class CheckedWhile(unittest.TestCase):
    def test_format_and_analysis(self):
        blob, typed = ir.encode_typed(THERMAL)
        self.assertEqual(blob[:5], ir.EXTENDED + bytes([ir.CHECKED | ir.LOOP_BREAK | ir.BOUNDED_WHILE]))
        loop = typed.analysis.entry.statements[0]
        self.assertEqual((loop.op, loop.limit), ("while", 4))
        physical = [row for row in ir.decode(blob) if row and row[0] == "while"]
        self.assertEqual(len(physical), 1)
        self.assertEqual(physical[0][-1], "5")
        self.assertIn(["break"], ir.decode(blob))
        for flags in (0, ir.CHECKED, ir.BOUNDED_WHILE, ir.CHECKED | ir.LOOP_BREAK,
                      ir.CHECKED | ir.BOUNDED_WHILE):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                ir.decode(blob[:4] + bytes([flags]) + blob[5:])
        with self.assertRaises(ValueError):
            ir.decode(ir.MAGIC + blob[5:])
        for head in ("while", "break"):
            invalid = struct.pack("<BIHHB", ir.HEADS.index(head), 999, 1, 0, 0)
            with self.assertRaises(ValueError):
                ir.decode(blob + invalid + bytes(2))
        with self.assertRaises(ValueError):
            Compiler(Program(blob)).build(verify_all=True)

    def test_while_requires_its_own_physical_guard(self):
        guard = "if n == 0\nbreak\nend\nrequire __rbi_guard19 < 3"
        # An unrelated exit must not satisfy a missing while guard.
        physical = """program physical
input n:u64
let __rbi_marker = 0
for i in 0..2
break
done
while __rbi_guard19 in 0..4
{guard}
require n != 0
done
accept
"""
        for invalid in (
            guard.replace("< 3", "< 4"),
            guard.replace("< 3", "< 2"),
            guard.replace("< 3", "<= 3"),
            guard.replace("__rbi_guard19", "n"),
            guard.replace("break\n", ""),
            guard.replace("require __rbi_guard19 < 3", ""),
            guard.replace("end\n", "end\nrequire n > 1\n"),
            "if n > 0\n" + guard + "\nend",
            "for k in 0..2\n" + guard + "\ndone",
            "",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                with patch("rb.numeric.lower", return_value=(physical.format(guard=invalid), {})):
                    build("placeholder")
        # An unused capability is invalid even before statement parsing.
        with self.assertRaises(ValueError):
            ir.header(ir.EXTENDED + bytes([ir.CHECKED | ir.BOUNDED_WHILE]))

    def test_rejected_source(self):
        for token in ("", "limit", "limit 0", "limit -1", "limit 01", "limit threshold",
                      "limit 2147483647", "limit 2 else 66", "limit 2.0"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                ir.encode(THERMAL.replace("limit 4", token))
        for old, new in (
            ("checked integers", ""), ("done", "end"), ("done", ""),
            ("probe.temp < threshold", "probe.temp"),
            ("probe.temp < threshold", "probe.temp < threshold < 0"),
            ("probe.temp < threshold", "probe.key == probe.owner"),
            ("probe.temp < threshold", "probe.temp < probe.ticks"),
            ("step != 0", "unknown != 0"),
        ):
            with self.subTest(new=new), self.assertRaises(ValueError):
                build(THERMAL.replace(old, new))
        with self.assertRaises(ValueError):
            analyze(REDUCER.replace("u128", "u256"))
        with self.assertRaises(ValueError):
            analyze(NESTED.replace("return j", "break\n    return j"))
        with self.assertRaises(ValueError):
            analyze(THERMAL.replace("done", "let copy:i64 = step\ndone\nrequire copy == step"))

    def test_static_bounds_and_legacy_limit(self):
        small, a = build(THERMAL)
        large, b = build(THERMAL.replace("limit 4", "limit 200000"))
        self.assertEqual(len(a), len(b))
        self.assertEqual(list(small.repeat_bounds.values()), [4])
        self.assertEqual(list(large.repeat_bounds.values()), [200000])
        self.assertGreater(static_costs(large)["max_instructions"], static_costs(small)["max_instructions"])
        for statement in ("for i in 0..65536", "for i in 0..probe.ticks limit 65536"):
            with self.subTest(statement=statement), self.assertRaises(ValueError):
                build(THERMAL.replace("while probe.temp < threshold limit 4", statement))
        # The callee's own bound is valid in isolation. Once lowered into
        # this call site the pair of caps exceeds the global product.
        with self.assertRaises(ValueError):
            build(NESTED.replace("limit 3", "limit 50000").replace("limit 4", "limit 50000"))
        for body in (
            "while step < threshold limit 50000\nwhile step < threshold limit 50000\ndone\ndone",
            "while step < threshold limit 1\n" * 9 + "done\n" * 9,
        ):
            with self.assertRaises(ValueError):
                analyze(THERMAL.replace("while probe.temp < threshold limit 4", body + "\nwhile step < threshold limit 1"))

    def execute(self, compiled, data, before, after, error=None):
        compiler, binary = compiled
        vm, payer = LiteSVM(), Keypair()
        pid, key = Pubkey.new_unique(), Pubkey.new_unique()
        vm.add_program(pid, binary)
        vm.airdrop(payer.pubkey(), 10**9)
        vm.set_account(key, Account(10**8, before, pid))
        ix = Instruction(pid, data, [AccountMeta(key, False, True)])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        response = vm.send_transaction(tx)
        self.assertEqual(isinstance(response, FailedTransactionMetadata), error is not None, str(response))
        if error is not None:
            self.assertIn(f"Custom({error})", str(response.err()))
            self.assertEqual(before, after)
        self.assertEqual(vm.get_account(key), Account(10**8, after, pid))
        meta = response.meta() if error is not None else response
        self.assertFalse(any(meta.inner_instructions()))
        self.assertLessEqual(meta.compute_units_consumed(), static_costs(compiler)["max_instructions"])

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_thermostat(self):
        for optimize in (False, True):
            compiled = build(THERMAL, optimize)
            for start, target, step, expected, trips, error in (
                (-4, -4, 0, -4, 0, None),
                (-4, -3, 1, -3, 1, None),
                (-6, 2, 2, 2, 4, None),
                (-6, 3, 2, -6, 0, 13),
                (3, 7, 0, 3, 0, 25),
                (1, 4, -1, 1, 0, 13),
                (2**63 - 2, 2**63 - 1, 2, 2**63 - 2, 0, 11),
                (-2**63, -2**63 + 4, 1, -2**63 + 4, 4, None),
            ):
                with self.subTest(start=start, target=target, step=step, optimize=optimize):
                    self.execute(compiled, struct.pack("<qq", target, step),
                                 struct.pack("<qQ", start, 9), struct.pack("<qQ", expected, 9 + trips), error)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_euclidean_reduction(self):
        compiled = build(REDUCER)
        for a, b in (
            (0, 0), (0, 3), (24, 18), (2**124, 2**80), (2**128 - 1, 2**64 + 1),
            (2**64 - 1, 2**64), (2**127 + 13, 65537), (2**127 - 1, 2**127),
        ):
            with self.subTest(a=a, b=b):
                self.execute(compiled, u128(a) + u128(b), u128(81), u128(math.gcd(a, b)))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_all_comparisons(self):
        for op, predicate in (
            ("==", operator.eq), ("!=", operator.ne), ("<", operator.lt),
            (">", operator.gt), ("<=", operator.le), (">=", operator.ge),
        ):
            for kind in (f"{s}{n}" for s in ("i", "u") for n in (8, 16, 32, 64, 128)):
                source = f"""program compare
checked integers
input x:{kind} y:{kind}
account row mut owned seen:u64
while x {op} y limit 1
    row.seen = 1
    break
done
accept
"""
                compiled = build(source)
                width, signed = int(kind[1:]), kind[0] == "i"
                lo = -(1 << (width - 1)) if signed else 0
                hi = (1 << (width - int(signed))) - 1
                pairs = [(lo, hi), (lo, lo), (hi, lo), (0, hi), (lo, 0), (hi - 1, hi)]
                if kind in ("i64", "u128"):
                    pivot = -4 if signed else 2**64
                    pairs.extend((pivot, pivot + delta) for delta in (-1, 0, 1))
                for left, right in pairs:
                    with self.subTest(kind=kind, op=op, left=left, right=right):
                        data = b"".join(v.to_bytes(width // 8, "little", signed=signed) for v in (left, right))
                        self.execute(compiled, data, u64(0), u64(int(predicate(left, right))))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_failure_order(self):
        compiled = build(PREDICATE)
        for counter, decrement, expected, error in (
            (0, 8, 0, 11), (9, 8, 9, 26), (7, 7, 7, 11),
            (10, 9, 10, 13), (150, 9, 150, 27), (150, 8, 150, None),
        ):
            with self.subTest(counter=counter, decrement=decrement):
                self.execute(compiled, u64(decrement), u64(counter), u64(expected), error)
        explicit = PREDICATE.replace("\ndone", "\n    break\ndone")
        self.execute(build(explicit), u64(7), u64(7), u64(0))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_callee_inside_predicate(self):
        for cap in (1, 3):
            compiled = build(CALL_PREDICATE.replace("limit 3", f"limit {cap}"))
            for n in range(7):
                with self.subTest(cap=cap, n=n):
                    before = u64(n) + u64(5)
                    fails = n > cap + 2
                    after = before if fails else u64(0) + u64(5 + 2 * n)
                    self.execute(compiled, u64(2), before, after, 13 if fails else None)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_nested_calls_and_break(self):
        compiled = build(NESTED)
        for stop in range(6):
            with self.subTest(stop=stop):
                outer = stop if 1 <= stop <= 4 else 4
                self.execute(compiled, u64(stop), u64(4), u64(12 + outer * min(stop, 3)))


if __name__ == "__main__":
    unittest.main()
