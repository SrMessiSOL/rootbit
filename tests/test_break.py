"""Checked loop exits, scoped control flow and independent LiteSVM programs."""

import struct
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.language import Program
from rb.profile import analyze as costs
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


SEARCH = """program first_match
checked integers
input target:u64
account book mut owned used:u64 items:u64[used<=8] first:u64
book.first = 99
for i in 0..len(book.items)
    if book.items[i] == target
        book.first = i
        break
    end
    require book.items[i] != 255 else 71
done
require target != 42 else 72
accept
"""

# Exiting the helper does not skip the rest of the caller's loop.
TRIANGLE = """program row_total
checked integers
fn cells(width:u64) -> u64
    var total:u64 = 0
    for j in 0..5
        if j < width
            total = total + 1
        else
            break
        end
    done
    return total
endfn
input stop:u64
account row mut owned count:u64
for i in 0..8
    if i == stop
        break
    end
    row.count = row.count + cells(i)
done
accept
"""

DYNAMIC = """program count_window
checked integers
input size:u64 stop:u64
account row mut owned count:u64
for i in 0..size limit 16
    row.count = row.count + 1
    if i == stop
        break
    end
    require i != 9 else 73
done
row.count = row.count + 10
accept
"""


class CheckedBreak(unittest.TestCase):
    def test_contract(self):
        blob, typed = ir.encode_typed(TRIANGLE)
        self.assertEqual(blob[:5], ir.EXTENDED + bytes([ir.CHECKED | ir.LOOP_BREAK]))
        self.assertEqual(ir.decode(blob).count(["break"]), 2)
        self.assertEqual(sum(s.op == "break" for s in typed.analysis.entry.statements), 1)
        fn = typed.analysis.functions[0]
        self.assertEqual(sum(s.op == "break" for s in fn.statements), 1)
        plain = ir.encode(TRIANGLE.replace("break", "require 1 == 1"))
        self.assertEqual(plain[4], ir.CHECKED)
        for wrong in (
            blob[:4] + bytes([ir.CHECKED]) + blob[5:],
            blob[:4] + bytes([ir.LOOP_BREAK]) + blob[5:],
            plain[:4] + blob[4:5] + plain[5:],
            ir.MAGIC + blob[5:],
        ):
            with self.subTest(prefix=wrong[:5]), self.assertRaises(ValueError):
                ir.decode(wrong)
        # Cannot reinterpret a scalar declaration's operands as a break.
        marker = struct.pack("<BIHHB", ir.HEADS.index("break"), 999, 1, 0, 0)
        with self.assertRaisesRegex(ValueError, "loop terminator"):
            ir.decode(blob + marker + bytes(2))
        with self.assertRaises(ValueError):
            Compiler(Program(blob)).build(verify_all=True)

    def test_source_scope(self):
        for source in (
            DYNAMIC.replace("accept", "break\naccept"),
            DYNAMIC.replace("break", "break 2"),
            DYNAMIC.replace("done", "done\nrequire i == 1"),
            DYNAMIC.replace("done", "end"),
            DYNAMIC.replace("limit 16", "limit 65536"),
            TRIANGLE.replace("    return total", "    break\n    return total"),
            TRIANGLE.replace("    for j in 0..5", "    break\n    for j in 0..5"),
            SEARCH.replace("input", "account unused prefix data:u64\naccount rest remaining readonly 3\ninput"),
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                analyze(source, strict=False)
        unchecked = "program old\nfor i in 0..3\nbreak\ndone\naccept\n"
        for native in (True, False):
            with self.assertRaises(ValueError):
                ir.encode(unchecked, native_loops=native)

    def test_physical_scope(self):
        # Physical IR can arrive without source analysis.
        for body in (
            "break", "for k in 0..2\ndone\nbreak",
            "for k in 0..2\nif k == 0\nbreak\ndone\nend",
            "if n == 1\nfor k in 0..2\nbreak\nend\ndone",
        ):
            physical = f"program example\ninput n:u64\nlet __rbi_marker = 0\n{body}\naccept"
            with self.subTest(body=body), self.assertRaises(ValueError):
                with patch("rb.numeric.lower", return_value=(physical, {})):
                    compile_program(ir.encode("placeholder"))

    def execute(self, compiler, values, before, after, code=None):
        program, key, payer = Pubkey.new_unique(), Pubkey.new_unique(), Keypair()
        vm = LiteSVM()
        vm.add_program(program, compiler[0])
        vm.airdrop(payer.pubkey(), 10**9)
        def pack(seq):
            return struct.pack("<" + "Q" * len(seq), *seq)
        vm.set_account(key, Account(10**8, pack(before), program))
        ix = Instruction(program, pack(values), [AccountMeta(key, False, True)])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        self.assertEqual(isinstance(result, FailedTransactionMetadata), code is not None)
        if code is not None:
            self.assertIn(f"Custom({code})", str(result.err()))
        self.assertEqual(vm.get_account(key), Account(10**8, pack(after), program))
        meta = result.meta() if code else result
        return meta.compute_units_consumed()

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_search_first_match_and_rollback(self):
        for optimize in (True, False):
            compiler = compile_program(ir.encode(SEARCH), optimize=optimize)
            items = (2, 6, 6, 42, 8, 255, 7, 0)
            for size, target, first, code in (
                (0, 2, 99, None), (1, 2, 0, None), (2, 6, 1, None),
                (3, 6, 1, None), (4, 8, 99, None), (8, 8, 4, None),
                (8, 255, 5, None), (8, 7, 80, 71), (8, 42, 80, 72),
            ):
                with self.subTest(optimize=optimize, size=size, target=target):
                    self.execute(compiler, [target], [size, *items, 80], [size, *items, first], code)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_function_exit_and_fixed_nested_latches(self):
        for optimize in (True, False):
            c = Compiler(Program(ir.encode(TRIANGLE)), optimize=optimize)
            compiler = c.build()
            self.assertEqual(sorted(c.repeat_bounds.values()), [4, 7])
            maximum = costs(c)["max_instructions"]
            observed = []
            for stop in range(10):
                expected = 11 + sum(min(i, 5) for i in range(min(stop, 8)))
                observed.append(self.execute(compiler, [stop], [11], [expected]))
            self.assertLess(observed[0], observed[-1])
            self.assertLessEqual(max(observed), maximum)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_dynamic_guard_and_first_failure(self):
        compiler = compile_program(ir.encode(DYNAMIC))
        for size, stop, total, code in (
            (0, 0, 10, None), (1, 0, 11, None), (6, 6, 16, None),
            (16, 5, 16, None), (16, 9, 20, None), (16, 10, 0, 73),
            (17, 0, 0, 13),
        ):
            with self.subTest(size=size, stop=stop):
                self.execute(compiler, [size, stop], [0], [total], code)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_fixed_multiple_exits(self):
        source = DYNAMIC.replace("0..size limit 16", "0..8").replace(
            "    require i != 9 else 73",
            "    row.count = row.count + 4\n    break\n    require i == 42 else 73",
        )
        compiler = compile_program(ir.encode(source))
        self.execute(compiler, [0, 0], [0], [11])
        self.execute(compiler, [0, 8], [0], [15])

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_join_with_stack_reuse(self):
        # Make the scalar allocator recycle slots without reducing the bound.
        body = "    var x:u64 = i\n" + "    x = x + 1\n" * 270
        body += "    row.count = row.count + x\n    if i == stop"
        source = DYNAMIC.replace("    if i == stop", body)
        c = Compiler(Program(ir.encode(source)))
        compiler = c.build()
        self.assertTrue(c.slot_reuse)
        self.execute(compiler, [4, 1], [0], [553])
        self.execute(compiler, [0, 0], [0], [10])


if __name__ == "__main__":
    unittest.main()
