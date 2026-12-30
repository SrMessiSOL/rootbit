"""Both ELFs must commit floor(x*y/(d+e)) exactly, or reject before confirmation.

A zero denominator or quotient >= 2**128 fails with 11. A later failure
rolls back the entire transaction. Fees survive either failure. No CPI.
Run python -B -m tests.test_quotient_prefix --out quotient-prefix.json for CI.
"""
import argparse
from hashlib import sha256
from importlib.metadata import version
from importlib.util import find_spec
import json
import os
from pathlib import Path
import platform
from random import Random
import unittest

from rb.dispatch import bundle


OPTS = dict(typed_ranges=True, register_alloc=True, compact_math=True)
SEED = 11841
M = (1 << 128) - 1
REBATE = """program rebate
checked integers
input tag:u8 units:u128 rate:u128 scale:u128 confirm:u8
account ledger signer mut owned revision:u64 amount:u128
ledger.revision = ledger.revision + 1
ledger.amount = mul_div_floor(units, rate, scale)
require confirm == 1 else 711
accept
"""
POOL = """program pool_quote
checked integers
input tag:u8 shares:u128 value:u128 liquid:u128 confirm:u8
account pool signer mut owned debt:u128 quote:u128
pool.quote = mul_div_floor(shares, value, liquid, pool.debt)
require confirm == 1 else 712
accept
"""
PROGRAMS = {3: REBATE, 4: POOL}


def cases(tag):
    # (label, extra denominator term from the account, instructions)
    good = (7, 11, 3, 1)
    yield "fraction", 0, [good]
    yield "zero product", 0, [(0, M, 1, 1)]
    yield "below one", 0, [(M - 1, 1, M, 1)]
    yield "zero denominator", 0, [(M, M, 0, 1)]
    yield "zero over zero", 0, [(0, 0, 0, 0)]
    yield "maximum product", 0, [(M, M, M, 1)]
    yield "overflow by one", 0, [(M, M, M - 1, 1)]
    yield "overflow high half", 0, [(M, M, 1, 1)]
    yield "exact overflow", 0, [(1 << 64, 1 << 64, 1, 1)]
    yield "late rollback", 0, [(M, M, M, 0)]
    yield "second arithmetic first", 0, [good, (7, 1, 0, 0)]
    yield "second late failure", 0, [good, (2, 3, 4, 0)]
    for width in (32, 64, 96, 128):
        # Keep the product wide even when the quotient is small. A test
        # that ignores the discarded high limbs can skip a nonzero digit.
        extra = (1 << 96) - 1 if tag == 4 else 0
        for delta in (-1, 0, 1):
            q = (1 << width) + delta
            if q <= M:
                yield f"q{width}{delta:+}", extra, [(q, M, M - extra, 1)]
        yield f"borrow{width}", 0, [((1 << width) - 1, M - 1, M, 1)]
    if tag == 4:
        yield "low denominator zero", M, [(M, M, 0, 1)]
        yield "carry into bit 128", 1, [(M, M, M, 1)]
        yield "largest denominator", M, [(M, M, M, 1)]
        yield "carry quotient zero", M, [(1, M, 1, 1)]
        yield "carry low quotient", 1, [(1 << 32, M, M, 1)]
        # P=2^224, D=2^128+1. One shift leaves R=2^128.
        # The top limb alone prevents the second shift. The quotient
        # must be 2^96-1 even though all the next low digits are zero.
        yield "carry after one skip", 2, [(1 << 112, 1 << 112, M, 1)]
    rng = Random(SEED + tag)
    for i in range(24):
        x, y, d, e = (rng.getrandbits(rng.choice((31, 63, 95, 127, 128))) for _ in range(4))
        yield f"sample{i}", e if tag == 4 else 0, [(x, y, d, 1)]


def word(n):
    return n.to_bytes(16, "little")


def oracle(tag, extra, calls):
    prefix = (17).to_bytes(8, "little") if tag == 3 else word(extra)
    before = prefix + word(99)
    for i, (x, y, d, confirm) in enumerate(calls):
        den = d + extra
        if not den or (q := x * y // den) > M:
            return before, before, (i, 11)
        if not confirm:
            return before, before, (i, 708 + tag)
    if tag == 3:
        prefix = (17 + len(calls)).to_bytes(8, "little")
    return before, prefix + word(q), None


class QuotientPrefix(unittest.TestCase):
    def test_policy(self):
        for flags in ({"skip_quotient_zeros": True},
                      {"skip_quotient_zeros": 1, "typed_ranges": True}):
            with self.assertRaisesRegex(ValueError, "quotient zeros"):
                bundle([(3, REBATE)], **flags)

    def test_default_off(self):
        for tag, source in PROGRAMS.items():
            routes = [(tag, source)]
            self.assertEqual(bundle(routes, **OPTS),
                             bundle(routes, skip_quotient_zeros=False, **OPTS))

    def replay(self, tag, image, rows):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        vm = LiteSVM().with_transaction_history(0)
        pid = Pubkey.from_bytes(bytes([51]) * 32)
        payer, state = [Keypair.from_seed(bytes([n]) * 32) for n in (52, 53)]
        vm.add_program(pid, image)
        results = []
        for name, extra, calls in rows:
            before, after, error = oracle(tag, extra, calls)
            vm.set_account(state.pubkey(), Account(10**8, before, pid))
            vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
            wires = [bytes([tag]) + word(x) + word(y) + word(d) + bytes([confirm])
                     for x, y, d, confirm in calls]
            metas = [AccountMeta(state.pubkey(), True, True)]
            ixs = [Instruction(pid, data, metas) for data in wires]
            tx = Transaction.new_signed_with_payer(ixs, payer.pubkey(), [payer, state],
                                                  vm.latest_blockhash())
            tx.verify()
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            self.assertEqual(failed, error is not None, name)
            if failed:
                self.assertEqual(result.err(), TransactionErrorInstructionError(
                    error[0], InstructionErrorCustom(error[1])), name)
            meta = result.meta() if failed else result
            self.assertEqual(meta.fee(), 10000, name)
            self.assertEqual(vm.get_account(payer.pubkey()),
                             Account(10**9 - 10000, b"", Pubkey.default()), name)
            self.assertFalse(any(meta.inner_instructions()), name)
            self.assertFalse(meta.return_data().data, name)
            self.assertEqual(vm.get_account(state.pubkey()), Account(10**8, after, pid),
                             f"wrong state {name}")
            results.append(dict(name=name, tx_sha256=sha256(bytes(tx)).hexdigest(),
                                messages=[data.hex() for data in wires], before=before.hex(),
                                after=after.hex(), error=error, fee=meta.fee(),
                                cu=meta.compute_units_consumed()))
        return results

    @unittest.skipUnless(find_spec("solders"), "requires signed LiteSVM")
    def test_shared_wrong_value(self):
        # Both profiles would agree on floor(7*7/3) instead of floor(7*11/3).
        wrong = REBATE.replace("units, rate, scale", "units, units, scale")
        for flag in (False, True):
            image = bundle([(3, wrong)], skip_quotient_zeros=flag, **OPTS)
            with self.assertRaisesRegex(AssertionError, "wrong state fraction"):
                self.replay(3, image, [next(cases(3))])

    def compare(self, tag, source):
        images = [bundle([(tag, source)], skip_quotient_zeros=flag, **OPTS)
                  for flag in (False, True)]
        self.assertNotEqual(*images, "eligible alternate lowering had no effect")
        control, candidate = [self.replay(tag, image, cases(tag)) for image in images]
        for base, test in zip(control, candidate, strict=True):
            old, new = base.pop("cu"), test.pop("cu")
            self.assertEqual(base, test)
            base.update(control_cu=old, candidate_cu=new, delta=new-old)
        totals = {}
        for group, failed in (("accept", False), ("reject", True)):
            rows = [r for r in control if bool(r["error"]) == failed]
            totals[group] = dict(count=len(rows), control_cu=sum(r["control_cu"] for r in rows),
                                 candidate_cu=sum(r["candidate_cu"] for r in rows),
                                 faster=sum(r["delta"] < 0 for r in rows),
                                 slower=sum(r["delta"] > 0 for r in rows),
                                 equal=sum(r["delta"] == 0 for r in rows))
        return dict(source_sha256=sha256(source.encode()).hexdigest(), tag=tag,
                    images=[dict(skip_quotient_zeros=flag, bytes=len(image),
                                 sha256=sha256(image).hexdigest())
                            for flag, image in zip((False, True), images)],
                    cases=control, totals=totals)

    @unittest.skipUnless(find_spec("solders"), "requires signed LiteSVM")
    def test_exact_quotients(self):
        for tag, source in PROGRAMS.items():
            with self.subTest(operands=tag):
                self.compare(tag, source)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not find_spec("solders"):
        parser.error("evidence requires solders with LiteSVM")
    check = QuotientPrefix()
    check.test_default_off()
    check.test_shared_wrong_value()
    report = dict(revision=os.getenv("HARNESS", os.getenv("GITHUB_SHA")), options=OPTS, seed=SEED,
                  python=platform.python_version(), solders=version("solders"),
                  shared_wrong_value_rejected=True, programs={})
    for tag, source in PROGRAMS.items():
        name = source.splitlines()[0].split()[1]
        data = report["programs"][name] = check.compare(tag, source)
        print(name, [x["bytes"] for x in data["images"]], json.dumps(data["totals"], sort_keys=True))
        for r in data["cases"]:
            if r["name"] in ("q32-1", "q32+0", "q64-1", "q64+0", "q96-1", "q96+0",
                             "maximum product", "carry low quotient", "zero denominator",
                             "carry after one skip"):
                print(name, r["name"], r["control_cu"], r["candidate_cu"])
        # Group successful single calls by independently computed output
        # width to keep the cost of a failed prefix test visible.
        for low, high in ((0, 32), (33, 64), (65, 96), (97, 128)):
            rows = [r for r in data["cases"] if r["error"] is None and len(r["messages"]) == 1
                    and low <= int.from_bytes(bytes.fromhex(r["after"])[-16:], "little").bit_length() <= high]
            assert rows
            print(name, "quotient bits", low, high, "count", len(rows),
                  "CU delta range", min(r["delta"] for r in rows), max(r["delta"] for r in rows))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
