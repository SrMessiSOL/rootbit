"""Suffix zeroing must preserve declared data, neighboring accounts and ordering."""

from unittest.mock import patch
import unittest

from rb import ir, profile, verify
from rb.compiler import Compiler, compile_program
from rb.language import Program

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


JOURNAL = """program journal
checked integers
input next:u64
account log mut owned prefix kind:u8 seq:u64
account guard owned flag:u64
if log.kind == 0
    zero_tail(log)
end
log.seq = next
require next != 42 else 91
require guard.flag == 17 else 92
accept
"""

# The suffix is the fifth account, requiring the compiler to reload its pointer.
SENSOR = """program sensor
checked integers
input change:u64
account control owned step:u64
account a owned id:u64
account b owned id:u64
account c owned id:u64
account samples mut owned prefix temperature:i16 count:u32 total:u128
let old:u128 = samples.total
zero_tail(samples)
samples.total = old + u128(control.step) * u128(change)
samples.count = 0
accept
"""


class Tail(unittest.TestCase):
    def test_model_and_capabilities(self):
        raw, typed = ir.encode_typed(JOURNAL)
        self.assertEqual(raw[:5], ir.EXTENDED + bytes([ir.CHECKED | ir.ZERO_TAIL]))
        self.assertIn("log", typed.analysis.entry.writes)
        clear = [s for s in typed.analysis.entry.statements if s.op == "zero_tail"]
        self.assertEqual([(s.line, s.target) for s in clear], [(7, "log")])
        plain = ir.encode(JOURNAL.replace("zero_tail(log)", "log.seq = 5"))
        self.assertEqual(plain[4], ir.CHECKED)
        for broken in (
            raw[:4] + bytes([ir.CHECKED]) + raw[5:],
            raw[:4] + bytes([ir.ZERO_TAIL]) + raw[5:],
            ir.MAGIC + raw[5:],
            plain[:4] + raw[4:5] + plain[5:],
        ):
            with self.assertRaises(ValueError):
                ir.decode(broken)
        with self.assertRaisesRegex(ValueError, "zero_tail verification"):
            verify.paths(Program(raw))
        compiler = Compiler(Program(raw))
        compiler.build()
        report = profile.analyze(compiler)
        self.assertEqual([c for s in report["sections"] for c in s["syscalls"]], ["memset"])
        with self.assertRaisesRegex(ValueError, "allowance"):
            profile.enforce_budget(compiler, 10**6)

    def test_semantic_rejections(self):
        for start, invalid in [
            ("mut owned prefix", "mut grow"),
            ("mut owned prefix", "owned grow"),
            ("mut owned prefix", "mut owned grow prefix"),
            ("mut owned prefix", "mut prefix"),
            ("mut owned prefix", "owned prefix"),
            ("mut owned prefix", "mut owned"),
            ("zero_tail(log)", "zero_tail(log, 5)"),
            ("zero_tail(log)", "zero_tail(log.seq)"),
            ("zero_tail(log)", "zero_tail(missing)"),
            ("zero_tail(log)", "zero_tail(guard)"),
            ("zero_tail(log)", "for i in 0..2\nzero_tail(log)\ndone"),
            ("zero_tail(log)", "zero_tail(log)\nvalidate_pda log"),
            ("checked integers\n", ""),
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compile_program(ir.encode(JOURNAL.replace(start, invalid)))
        with self.assertRaisesRegex(ValueError, "effect during record view"):
            ir.encode("""program journal
checked integers
record Cell item:u64
account row mut owned prefix cells:opaque8
view pos = row.cells[0] as Cell
    zero_tail(row)
endview
accept
""")
        with self.assertRaisesRegex(ValueError, "final operation"):
            compile_program(ir.encode("""program test
checked integers
account log mut owned prefix item:u64
callee service "11111111111111111111111111111111"
invoke(service, [write(log)], [u8(0)])
zero_tail(log)
accept
"""))

    def test_recheck_physical_ir(self):
        for flags in ("mut owned", "prefix owned", "prefix mut"):
            text = f"""program sealed
account row {flags} item:u64
let __rbi_marker = 0
__rbi_zero_tail row
accept"""
            with patch("rb.numeric.lower", return_value=(text, {})):
                blob = ir.encode("placeholder")
            with self.subTest(flags=flags), self.assertRaisesRegex(ValueError, "writable owned prefix"):
                compile_program(blob)

    def test_grow_rules(self):
        journal = JOURNAL.replace("owned prefix", "owned grow")
        raw, typed = ir.encode_typed(journal)
        self.assertEqual(raw[:5], ir.EXTENDED + bytes([ir.CHECKED | ir.ZERO_TAIL]))
        self.assertIn("log", typed.analysis.entry.writes)
        with self.assertRaisesRegex(ValueError, "zero_tail verification"):
            verify.paths(Program(raw))
        for invalid in ("mut grow", "owned grow", "mut owned grow prefix"):
            physical = f"""program sealed
account row {invalid} item:u64
let __rbi_marker = 0
__rbi_zero_tail row
accept"""
            with patch("rb.numeric.lower", return_value=(physical, {})):
                blob = ir.encode("placeholder")
            with self.subTest(flags=invalid), self.assertRaises(ValueError):
                compile_program(blob)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_grow_vm(self):
        source = JOURNAL.replace("owned prefix", "owned grow")
        for optimize in (True, False):
            elf = compile_program(ir.encode(source), optimize=optimize)[0]
            old = compile_program(ir.encode(source.replace("zero_tail(log)", "log.seq = 5")),
                                  optimize=optimize)[0]
            for length in (0, 1, 7, 8, 9, 10, 16, 17, 18, 266, 10249, 65546):
                with self.subTest(length=length, optimize=optimize):
                    dirty = (b"\0" + b"\xa5" * length)[:length]
                    header = b"\0" + (9).to_bytes(8, "little")
                    self.execute(elf, 9, dirty, header + bytes(max(0, length - 9)))
                    self.execute(old, 9, dirty, header + dirty[9:])
                    self.execute(elf, 42, dirty, dirty, reason="Custom(91)")
            busy = b"\1" + bytes(8) + b"unchanged"
            self.execute(elf, 9, busy, b"\1" + (9).to_bytes(8, "little") + busy[9:])
            self.execute(elf, 9, b"", b"", writable=False, reason="Custom(4)")
            self.execute(elf, 9, b"", b"", foreign=True, reason="Custom(9)")

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_vm(self):
        for optimize in (True, False):
            journal = compile_program(ir.encode(JOURNAL), optimize=optimize)[0]
            sensor = compile_program(ir.encode(SENSOR), optimize=optimize)[0]
            for size in (0, 1, 7, 8, 9, 35, 257, 10240, 65537):
                tail = bytes([163]) * size
                with self.subTest(size=size, optimize=optimize):
                    for mode in (0, 1):
                        before = bytes([mode]) + (101).to_bytes(8, "little") + tail
                        after = bytes([mode]) + (9).to_bytes(8, "little") + (tail if mode else bytes(size))
                        self.execute(journal, 9, before, after)
                    prefix = (-7).to_bytes(2, "little", signed=True)
                    before = prefix + (100).to_bytes(4, "little") + (10**27).to_bytes(16, "little")
                    after = prefix + bytes(4) + (10**27 + 17 * 3).to_bytes(16, "little")
                    self.execute(sensor, 3, before + tail, after + bytes(size), position=4)
            initial = bytes(9) + b"original"
            self.execute(journal, 42, initial, initial, reason="Custom(91)")
            self.execute(journal, 7, initial, initial, writable=False, reason="Custom(4)")
            self.execute(journal, 7, initial, initial, foreign=True, reason="Custom(9)")
            self.execute(journal, 7, initial[:8], initial[:8], reason="Custom(6)")

    def execute(self, elf, arg, before, after, position=0, writable=True, foreign=False, reason=None):
        program = Pubkey.new_unique()
        keys = [Pubkey.new_unique() for _ in range(5 if position else 2)]
        payer = Keypair()
        owner = Pubkey.new_unique() if foreign else program
        vm = LiteSVM()
        vm.add_program(program, elf)
        vm.airdrop(payer.pubkey(), 10**9)
        neighbor = Account(10**9, (17).to_bytes(8, "little"), program)
        for i, key in enumerate(keys):
            vm.set_account(key, Account(10**9, before, owner) if i == position else neighbor)
        ix = Instruction(program, arg.to_bytes(8, "little"),
                         [AccountMeta(k, False, writable and i == position) for i, k in enumerate(keys)])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        self.assertEqual(isinstance(result, FailedTransactionMetadata), reason is not None, str(result))
        if reason:
            self.assertIn(reason, str(result.err()))
        for i, key in enumerate(keys):
            self.assertEqual(vm.get_account(key), Account(10**9, after, owner) if i == position else neighbor)
