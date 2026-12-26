"""Differential checked arithmetic across a real sBPF call boundary."""
import random
from struct import iter_unpack
import unittest
from rb import ir
from rb.compiler import Compiler
from rb.language import Program

try:
    from solders.account import Account
    from solders.instruction import Instruction, AccountMeta
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


def program(t, op, nested=False):
    helper = f"native fn combine(x:{t}, y:{t}) -> {t} = x {op} y"
    if nested:
        helper += f"\nnative fn apply(x:{t}, y:{t}) -> {t} = combine(x, y) + x"
    return f"""program measured
checked integers
input tag:u8 a:{t} b:{t}
account data mut owned result:{t} version:u64
{helper}
data.version = data.version + 1
data.result = {'apply' if nested else 'combine'}(a, b)
require tag == 1 else 91
accept
"""


def calculate(t, op, a, b, nested):
    high = 1 << (127 if t == "i128" else 128)
    low = -high if t == "i128" else 0
    if op in "/%":
        if b == 0 or (a == low and b == -1):
            return None
        q = abs(a) // abs(b) * (-1 if (a < 0) != (b < 0) else 1)
        result = q if op == "/" else a - b * q
    else:
        result = {"+": a + b, "-": a - b, "*": a * b}[op]
    if not low <= result < high:
        return None
    if nested:
        result += a
    return result if low <= result < high else None


def run(binary, data, before):
    vm = LiteSVM()
    pid, record = (Pubkey.from_bytes(bytes([k])*32) for k in (31, 32))
    wallet = Keypair.from_seed(bytes([11])*32)
    vm.add_program(pid, binary)
    vm.airdrop(wallet.pubkey(), 10**9)
    vm.set_account(record, Account(10**8, before, pid))
    ix = Instruction(pid, data, [AccountMeta(record, False, True)])
    tx = Transaction.new_signed_with_payer([ix], wallet.pubkey(), [wallet], vm.latest_blockhash())
    res = vm.send_transaction(tx)
    err = str(res.err()) if isinstance(res, FailedTransactionMetadata) else None
    meta = res.meta() if err else res
    return err, vm.get_account(record).data, meta.fee(), meta.inner_instructions()


def encode(n, size=16):
    return n.to_bytes(size, "little", signed=n < 0)


class WideCalls(unittest.TestCase):
    def test_contract(self):
        src = program("u128", "*", True)
        blob = ir.encode(src)
        self.assertEqual(blob[4], ir.WIDE_CALLS | ir.CHECKED)
        simple = ir.encode(src.replace("native ", ""))
        for candidate in (blob, simple):
            with self.assertRaisesRegex(ValueError, "wide call"):
                ir.decode(candidate[:4] + bytes([candidate[4] ^ ir.WIDE_CALLS]) + candidate[5:])
        for bad in (src.replace("x:u128", "x:u64"), src.replace("y:u128", "y:u128,z:u128"),
                    src.replace("x * y", "apply(x,y)"), src.replace("x * y", "data.result"),
                    src.replace("x * y", "x + " + str(1 << 128))):
            with self.assertRaises(ValueError):
                ir.encode(bad)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_arithmetic(self):
        rand = random.Random(1772)
        for t in ("u128", "i128"):
            high = 1 << (127 if t == "i128" else 128)
            low = -high if t == "i128" else 0
            pairs = [(low, low), (0, 0), (high-1, 1), (high-1, 3), (low, 1), (low, high-1),
                     (1 << 64, 1 << 64), (1 << 93, 13), ((1 << 64)-1, 1), (10, 2)]
            pairs += [(rand.randrange(low, high), rand.randrange(low, high)) for _ in range(5)]
            if low:
                pairs += [(low, -1), (-17, 5), (17, -5), (-1, -1), (low, 2), (low, -7)]
            for op in "+-*/%":
                for opt in (True, False):
                    src = program(t, op, nested=opt)
                    binary = Compiler(Program(ir.encode(src)), optimize=opt).build()[0]
                    inline = Compiler(Program(ir.encode(src.replace("native ", ""))), optimize=opt).build()[0]
                    calls = sum(opcode == 0x85 and regs == 16 for opcode, regs, _, _ in
                                iter_unpack("<BBhi", binary[120:]))
                    self.assertEqual(calls, 2 if opt else 1)
                    for a, b in pairs:
                        with self.subTest(t=t, op=op, opt=opt, a=a, b=b):
                            raw = bytes([1]) + encode(a) + encode(b)
                            before = encode(19) + encode(4, 8)
                            expected = calculate(t, op, a, b, opt)
                            observed = run(binary, raw, before)
                            self.assertEqual(observed, run(inline, raw, before))
                            if expected is None:
                                self.assertIn("Custom(11)", observed[0])
                                self.assertEqual(observed[1], before)
                            else:
                                self.assertIsNone(observed[0])
                                self.assertEqual(observed[1], encode(expected) + encode(5, 8))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_signs_literals_and_rollback(self):
        low = -(1 << 127)
        for expr, expected in (
            ("-x", (None, 0, -1)),
            ("x + -1", (None, -1, 0)),
            (str(low), (low, low, low)),
            ("-(-x)", (None, 0, 1)),
            (f"x + {1 << 96}", tuple(x + (1 << 96) for x in (low, 0, 1))),
        ):
            src = program("i128", "+").replace("x + y", expr)
            compiled = [Compiler(Program(ir.encode(s))).build()[0]
                        for s in (src, src.replace("native ", ""))]
            for x, val in zip((low, 0, 1), expected):
                for tag in (0, 1):
                    with self.subTest(expr=expr, x=x, tag=tag):
                        raw, before = bytes([tag]) + encode(x) + encode(0), encode(8) + encode(3, 8)
                        a, b = (run(e, raw, before) for e in compiled)
                        self.assertEqual(a, b)
                        if val is None or tag == 0:
                            self.assertIn("Custom(11)" if val is None else "Custom(91)", a[0])
                            self.assertEqual(a[1], before)
                        else:
                            self.assertIsNone(a[0])
                            self.assertEqual(a[1], encode(val) + encode(4, 8))

    def test_pure_local_before_validation(self):
        src = program("u128", "+").replace(
            "data.version = data.version + 1",
            'pda data = ["receipt"]\nlet sum1:u128 = combine(a,b)\nvalidate_pda data'
        ).replace("data.result = combine(a, b)", "data.result = sum1")
        for code in (src, src.replace("native ", "")):
            self.assertTrue(Compiler(Program(ir.encode(code))).build()[0])
            with self.assertRaises(ValueError):
                ir.encode(code.replace("validate_pda data\ndata.result = sum1",
                                       "data.result = sum1\nvalidate_pda data"))
