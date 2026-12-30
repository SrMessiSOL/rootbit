"""Independent checked-integer receipts for the two opt-in compiler passes.

Reservation requires an authorized signer, adequate capacity and a valid
mode. Mode 0 takes the requested amount. Mode 1 leaves that amount free.
Meter credits a complete interval after verifying an interior checkpoint.
Debit happens after credit, so even a net-zero credit/debit may overflow.
Both operations use checked u64 and discard all writes on any rejection.
No CPI or return data. Only the payer pays the signature fee.

Run from the compiler checkout with PYTHONPATH=. and
python -B tests/test_combined_scalar.py to print the full replay as JSON.
"""

from hashlib import sha256
from importlib.util import find_spec
import json
from random import Random
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program


MAX = (1 << 64) - 1
SEED = 30261
OPTS = dict(compact_math=True, register_alloc=True, typed_ranges=True,
            private_spills=True, word_proofs=True, path_bounds=True,
            bounded_ratios=True, compact_ratios=True, field_ranges=True,
            wide_ratio=True)
PROFILES = dict(base=(False, False), scalar=(True, False),
                relational=(False, True), both=(True, True))

RESERVE = """program reserve
checked integers
input capacity:u64 amount:u64 mode:u64 charge:u64
account desk signer mut owned used:u64 paid:u64
let occupied:u64 = desk.used
require occupied <= capacity else 841
let space:u64 = capacity - occupied
require amount <= space else 842
var take:u64 = amount
if mode == 1
    let complement:u64 = space - amount
    take = complement
end
desk.used = occupied + take
require mode <= 1 else 843
desk.paid = desk.paid + charge
accept
"""

METER = """program meter
checked integers
input start:u64 checkpoint:u64 finish:u64 debit:u64
account logbook signer mut owned duration:u64 total:u64
require start <= checkpoint else 851
require checkpoint <= finish else 852
let first:u64 = checkpoint - start
let second:u64 = finish - checkpoint
logbook.duration = first + second
logbook.total = logbook.total + logbook.duration
require debit <= logbook.total else 853
logbook.total = logbook.total - debit
accept
"""


def programs():
    yield "reservation", RESERVE, reserve
    yield "meter", METER, meter
    # Equivalent declaration and scope changes. The same oracle must work.
    alternative = RESERVE.replace("var take:u64 = amount", "var take:u64 = 0")
    alternative = alternative.replace("take = complement\nend",
                                      "take = complement\nelse\n    take = amount\nend")
    yield "explicit_else", alternative, reserve
    reordered = METER.replace("let first:u64 = checkpoint - start\n", "")
    reordered = reordered.replace("logbook.duration = first + second",
                                  "let part:u64 = checkpoint - start\nlogbook.duration = second + part")
    yield "reordered", reordered, meter


def reserve(state, args):
    used, paid = state
    cap, amount, mode, fee = args
    if used > cap:
        return 841, state
    if used + amount > cap:
        return 842, state
    if mode > 1:
        return 843, state
    if paid + fee > MAX:
        return 11, state
    return None, (cap - amount if mode else used + amount, paid + fee)


def meter(state, args):
    _, total = state
    start, checkpoint, finish, debit = args
    if start > checkpoint:
        return 851, state
    if checkpoint > finish:
        return 852, state
    duration = finish - start
    if total + duration > MAX:
        return 11, state
    if total + duration < debit:
        return 853, state
    return None, (duration, total + duration - debit)


def cases(model):
    # The first success is also a witness for the deliberately wrong source.
    if model is reserve:
        first = (13, 4, 0, 2)
        late = (19, 3, 2, MAX)
        directed = [
            ((1, 2), (13, 4, 1, 2)), ((1, 2), (0, MAX, 2, MAX)),
            ((MAX, 0), (MAX, 1, 2, 0)), ((MAX, MAX), (MAX, 0, 1, 0)),
            ((0, 0), (MAX, 0, 1, MAX)), ((1, MAX), (11, 1, 0, 1)),
        ]
    else:
        first = (1, 4, 9, 1)
        late = (1, 2, 3, MAX)
        directed = [
            ((1, 0), (0, MAX, MAX, MAX)), ((1, MAX), (0, 0, 1, 1)),
            ((1, 2), (MAX, 4, 2, MAX)), ((1, 0), (0, 1, 0, MAX)),
            ((1, MAX), (MAX, MAX, MAX, MAX)), ((1, 0), (0, 1, 2, 3)),
        ]
    yield (1, 2), [first], True
    yield (1, 2), [first, first], True
    yield (1, 2), [first, late], True
    yield (1, 2), [first], False
    for state, args in directed:
        yield state, [args], True
    rng = Random(SEED)
    for n in range(48):
        a, b, c = sorted(rng.getrandbits(64) for _ in range(3))
        value = rng.getrandbits(64)
        if model is reserve:
            state = (a, value)
            args = (c, b - a, n % 2, [0, 1, MAX, MAX - value][n % 4])
        else:
            state = (b, value)
            args = (a, b, c, [0, value, MAX, 1][n % 4])
        yield state, [args], True


def compile_image(src, flags):
    scalar, relational = flags
    return compile_program(ir.encode(src), **OPTS, scalar_cleanup=scalar,
                           relational_bounds=relational)[0]


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires LiteSVM and Z3")
class CombinedScalar(unittest.TestCase):
    def replay(self, image, model, rows):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        pid = Pubkey.from_bytes(bytes([111]) * 32)
        payer = Keypair.from_seed(bytes([112]) * 32)
        desk = Keypair.from_seed(bytes([113]) * 32)
        vm = LiteSVM().with_transaction_history(0)
        vm.add_program(pid, image)
        outcomes = []
        for before, calls, signed in rows:
            expected, failure = before, None
            for i, args in enumerate(calls):
                code, expected = model(expected, args) if signed else (3, before)
                if code is not None:
                    failure, expected = (i, code), before
                    break
            vm.set_account(desk.pubkey(), Account(10**8, pack("<2Q", *before), pid))
            vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
            metas = [AccountMeta(desk.pubkey(), signed, True)]
            messages = [Instruction(pid, pack("<4Q", *args), metas) for args in calls]
            keys = [payer, desk] if signed else [payer]
            tx = Transaction.new_signed_with_payer(messages, payer.pubkey(), keys, vm.latest_blockhash())
            tx.verify()
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            meta = result.meta() if failed else result
            context = (model.__name__, before, calls, signed)
            self.assertEqual(failed, failure is not None, context)
            if failed:
                idx, code = failure
                self.assertEqual(result.err(), TransactionErrorInstructionError(
                    idx, InstructionErrorCustom(code)), context)
            self.assertEqual(vm.get_account(desk.pubkey()),
                             Account(10**8, pack("<2Q", *expected), pid),
                             f"account effect {context}")
            self.assertFalse(any(meta.inner_instructions()), context)
            self.assertFalse(meta.return_data().data, context)
            fee = len(keys) * 5000
            self.assertEqual(meta.fee(), fee, context)
            self.assertEqual(vm.get_account(payer.pubkey()),
                             Account(10**9 - fee, b"", Pubkey.default()), context)
            outcomes.append(dict(tx=sha256(bytes(tx)).hexdigest(), before=before,
                                 after=expected, error=failure, fee=fee,
                                 calls=calls, cu=meta.compute_units_consumed()))
        return outcomes

    def test_combined(self):
        for label, source, model in programs():
            rows = list(cases(model))
            profiles = {}
            for name, flags in PROFILES.items():
                with self.subTest(program=label, profile=name):
                    image = compile_image(source, flags)
                    receipts = self.replay(image, model, rows)
                    if name != "base" and "base" in profiles:
                        for old, new in zip(profiles["base"]["cases"], receipts, strict=True):
                            self.assertEqual(new["tx"], old["tx"])
                            self.assertLessEqual(new["cu"], old["cu"], new)
                    profiles[name] = dict(elf_bytes=len(image), elf_sha256=sha256(image).hexdigest(),
                                          flags=flags, cases=receipts)
            if len(profiles) == len(PROFILES):
                self.assertLess(profiles["both"]["elf_bytes"], profiles["scalar"]["elf_bytes"])
                if __name__ == "__main__":
                    print(json.dumps(dict(program=label, seed=SEED, options=OPTS,
                                          source_sha256=sha256(source.encode()).hexdigest(),
                                          profiles=profiles)))

    def test_shared_wrong_effect_detected(self):
        wrong = RESERVE.replace("desk.used = occupied + take", "desk.used = take")
        for name, flags in PROFILES.items():
            with self.subTest(profile=name):
                image = compile_image(wrong, flags)
                with self.assertRaisesRegex(AssertionError, "account effect"):
                    self.replay(image, reserve, [next(cases(reserve))])


if __name__ == "__main__":
    unittest.main()
