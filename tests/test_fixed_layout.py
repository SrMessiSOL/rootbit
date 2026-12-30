"""Independent fixed-account layout and receipt checks."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.fixed_layout import plan
from rb.sbpf import Assembler, FP, LOG64


PAIR = """program move
checked integers
input amount:u64
account left signer mut owned balance:u64
account right mut owned balance:u64
left.balance = left.balance - amount
right.balance = right.balance + amount
accept
"""

METER = """program meter
checked integers
input score:u64
account sensor signer mut owned value:u64 status:u8
require sensor.status == 1 else 378
require score >= sensor.value else 379
sensor.value = score
accept
"""

OPTS = dict(compact_math=True, typed_ranges=True, register_alloc=True, word_proofs=True)
MAX = (1 << 64) - 1


class LayoutPolicy(unittest.TestCase):
    def test_cli_opt_in(self):
        from pathlib import Path
        import subprocess
        import sys
        from tempfile import TemporaryDirectory

        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as folder:
            src = Path(folder) / "movement.root"
            dst = Path(folder) / "movement.so"
            src.write_text(PAIR, encoding="utf-8")
            args = [sys.executable, str(root / "rootbit.py"), "build", str(src),
                    "--fixed-layout", "-o", str(dst)]
            bad = subprocess.run(args, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"--optimize-checked", bad.stderr + bad.stdout)
            self.assertFalse(dst.exists())
            subprocess.run([*args, "--optimize-checked"], check=True)
            expected = compile_program(ir.encode(PAIR), compact_math=True,
                                       typed_ranges=True, register_alloc=True, fixed_layout=True)[0]
            self.assertEqual(dst.read_bytes(), expected)

    def test_policy(self):
        blob = ir.encode(PAIR)
        self.assertEqual(compile_program(blob, **OPTS),
                         compile_program(blob, **OPTS, fixed_layout=False))
        for opts in [dict(fixed_layout=True), dict(**OPTS, fixed_layout=1),
                     dict(**OPTS, fixed_layout=True, optimize=False)]:
            with self.assertRaisesRegex(ValueError, "fixed layout"):
                compile_program(blob, **opts)

    def test_no_partial_rewrite(self):
        for case in ("call", "partial", "escape", "unknown", "alias", "join", "loop",
                     "cursor", "offset", "unmapped", "predicate", "indirect"):
            c = Assembler()
            c.alu("+", 1, 8)
            c.mov(6, 1)
            c.store(FP, -8, 1)
            c.mark("again")
            if case == "call":
                c.syscall(LOG64)
            if case == "partial":
                c.store(FP, -8, 3, 1)
            if case == "escape":
                c.store(6, 8, 1)
            if case == "unknown":
                c.emit(0x8d)
            if case == "alias":
                c.mov(5, FP)
            if case == "join":
                c.branch("==", 2, 0, "next")
                c.alu("+", 6, 8)
                c.mark("next")
            if case == "loop":
                c.jump("again")
            if case == "cursor":
                c.mov(1, 3)
            if case == "offset":
                c.load(2, 6, 32760)
            if case == "unmapped":
                c.jump("missing")
            if case == "predicate":
                c.branch("==", 2, 6, c.error(8), reg=True)
            if case == "indirect":
                c.load(2, 5, 8)
            c.load(2, 6, 0)
            self.assertIsNone(plan(c.insns, set(c.failures.values()), c.labels), case)

    def test_ordinary_fixed_only(self):
        for source in [METER.replace("owned value", "owned prefix value"),
                       PAIR.replace("account right", "account a owned x:u64\n"
                                    "account b owned y:u64\naccount right")]:
            blob = ir.encode(source)
            self.assertEqual(compile_program(blob, **OPTS),
                             compile_program(blob, **OPTS, fixed_layout=True))

    def test_displacement_boundary(self):
        c = Assembler()
        c.alu("+", 1, 8)
        c.load(2, 1, 32759)
        skip, changed = plan(c.insns, set(), {})
        self.assertEqual(skip, {0})
        self.assertEqual(changed[1][:5], (0x79, 2, 1, 32767, 0))

    def test_stack_overwrite_invalidates_old_pointer(self):
        c = Assembler()
        c.store(FP, -8, 1)
        c.store(FP, -8, 4)
        c.load(5, FP, -8)
        c.load(2, 5)
        self.assertIsNone(plan(c.insns, set(), {}))


def word(n):
    return pack("<Q", n)


def vectors(pair):
    # label, initial data, messages, expected data on success, first error
    if pair:
        for left, right, n in [(15, 9, 4), (MAX, 0, MAX), (4, MAX, 0),
                               (4, MAX, 1), (3, 0, 4)]:
            valid = n <= left and n + right <= MAX
            initial = [word(left), word(right)]
            final = [word(left-n), word(right+n)] if valid else initial
            yield f"{left}-{right}-{n}", initial, [word(n)], final, None if valid else (0, 11)
        data = [word(7), word(2)]
        yield "late", data, [word(4), word(5)], data, (1, 11)
        yield "duplicate", data, [b""], data, (0, 2)
        yield "bad-first", [b"", word(7)], [b""], [b"", word(7)], (0, 6)
        yield "missing", data, [b""], data, (0, 1)
        yield "short", data, [b""], data, (0, 8)
        yield "signer", data, [b""], data, (0, 3)
        yield "readonly", data, [b""], data, (0, 4)
        yield "owner", data, [word(1)], data, (0, 9)
    else:
        for status, n in [(1, 8), (1, 7), (1, MAX), (1, 2), (0, 2), (255, 7)]:
            initial = [word(7) + bytes([status])]
            code = 378 if status != 1 else 379 if n < 7 else None
            final = initial if code else [word(n) + b"\x01"]
            yield f"{status}-{n}", initial, [word(n)], final, (0, code) if code else None
        data = [word(7) + b"\x01"]
        yield "late", data, [word(9), word(8)], data, (1, 379)
        yield "short", data, [word(9)[:-1]], data, (0, 8)
        yield "extra-byte", [data[0]+b"x"], [b""], [data[0]+b"x"], (0, 6)


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class LayoutVM(unittest.TestCase):
    def run_case(self, image, case):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        name, initial, messages, final, error = case
        payer, signer = [Keypair.from_seed(bytes([n])*32) for n in (45, 46)]
        program, other = [Pubkey.from_bytes(bytes([n])*32) for n in (47, 48)]
        keys = [signer.pubkey(), other][:len(initial)]
        owners = [other if name == "owner" else program, program]
        vm = LiteSVM()
        vm.add_program(program, image)
        vm.airdrop(payer.pubkey(), 10**9)
        for i, key in enumerate(keys):
            vm.set_account(key, Account(10**8, initial[i], owners[i]))
        signed = name != "signer"
        metas = [AccountMeta(key, i == 0 and signed, i == 0 or name != "readonly")
                 for i, key in enumerate(keys)]
        if name == "duplicate":
            metas[1] = metas[0]
        if name == "missing":
            metas.pop()
        calls = [Instruction(program, data, metas) for data in messages]
        parties = [payer, signer] if signed else [payer]
        tx = Transaction.new_signed_with_payer(calls, payer.pubkey(), parties, vm.latest_blockhash())
        tx.verify()
        receipt = vm.send_transaction(tx)
        failed = isinstance(receipt, FailedTransactionMetadata)
        self.assertEqual(failed, error is not None, name)
        if failed:
            self.assertEqual(receipt.err(), TransactionErrorInstructionError(
                error[0], InstructionErrorCustom(error[1])), name)
        meta = receipt.meta() if failed else receipt
        self.assertEqual(meta.fee(), 5000 * len(parties))
        self.assertEqual(vm.get_balance(payer.pubkey()), 10**9 - meta.fee())
        self.assertFalse(any(meta.inner_instructions()))
        self.assertFalse(meta.return_data().data)
        for i, key in enumerate(keys):
            self.assertEqual(vm.get_account(key), Account(10**8, final[i], owners[i]), name)
        return bytes(tx), meta.compute_units_consumed()

    def test_against_oracle(self):
        for source in PAIR, METER:
            blob = ir.encode(source)
            images = [compile_program(blob, **OPTS, fixed_layout=x)[0] for x in (False, True)]
            self.assertLess(len(images[1]), len(images[0]))
            for case in vectors(source == PAIR):
                with self.subTest(program=source.splitlines()[0], case=case[0]):
                    (base, cu), (test, after) = [self.run_case(im, case) for im in images]
                    self.assertEqual(base, test)
                    self.assertLessEqual(after, cu)
                    if case[-1] is None:
                        self.assertLess(after, cu)

    def test_oracle_detects_shared_wrong_output(self):
        wrong = METER.replace("sensor.value = score", "sensor.value = 0")
        for enabled in (False, True):
            image = compile_program(ir.encode(wrong), **OPTS, fixed_layout=enabled)[0]
            with self.assertRaisesRegex(AssertionError, "1-8"):
                self.run_case(image, next(vectors(False)))
