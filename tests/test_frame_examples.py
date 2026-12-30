"""Signed independent account transitions for the frame-register experiment.

Deposits mint floor(amount*supply/cash) against the old balances. Rewards
transfer floor(grant*weight/(weight+other)) between two u64 counters.
Any failure reverts both fields and every earlier instruction, retaining fees.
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
from tools.profile_elf import profile


BASE = dict(typed_ranges=True, compact_math=True, register_alloc=True,
            scalar_cleanup=True, compact_words=True, word_quotients=True)
PROFILES = {"compact": BASE, "frame": dict(BASE, frame_registers=True)}
MAX = (1 << 128) - 1
U64 = (1 << 64) - 1
SEED = 112030
DEPOSIT = """program vault_deposit
checked integers
input tag:u8 amount:u128 minimum:u128
account vault signer mut owned cash:u128 supply:u128
require amount > 0 else 801
let minted:u128 = mul_div_floor(amount, vault.supply, vault.cash)
vault.cash = vault.cash + amount
vault.supply = vault.supply + minted
require minted >= minimum else 802
accept
"""
PAYOUT = """program weighted_payout
checked integers
input tag:u8 grant:u64 weight:u128 other:u128 cushion:u64
account rewards signer mut owned released:u64 budget:u64
require grant > 0 else 811
let paid:u64 = u64(mul_div_floor(u128(grant), weight, weight, other))
rewards.released = rewards.released + paid
rewards.budget = rewards.budget - paid
require rewards.budget >= cushion else 812
accept
"""


def deposit(cash, supply, amount, minimum):
    if not amount:
        return 801
    if not cash:
        return 11
    minted = amount * supply // cash
    if max(cash + amount, supply + minted) > MAX:
        return 11
    return 802 if minted < minimum else (cash + amount, supply + minted)


def payout(released, budget, grant, weight, other, cushion):
    if not grant:
        return 811
    if not weight + other:
        return 11
    paid = grant * weight // (weight + other)
    if released + paid > U64 or paid > budget:
        return 11
    return 812 if budget - paid < cushion else (released + paid, budget - paid)


# Name, initial account fields, ordered instruction arguments.
DEPOSITS = [
    ("rounded", (11, 7), [(9, 5)]),
    ("wide", (1 << 124, 1 << 111), [(1 << 101, 1 << 88)]),
    ("two deposits", (11, 7), [(9, 5), (8, 4)]),
    ("minimum", (11, 7), [(9, 6)]),
    ("late rollback", (11, 7), [(9, 5), (8, 5)]),
    ("early before zero divisor", (0, MAX), [(0, MAX)]),
    ("zero divisor", (0, MAX), [(1, MAX)]),
    ("cash overflow", (MAX, 2), [(1, 1)]),
    ("supply overflow after cash write", (1, MAX), [(1, MAX)]),
    ("quotient overflow", (1, MAX), [(2, 1)]),
]
PAYOUTS = [
    ("rounded", (1, 90), [(11, 3, 4, 86)]),
    ("129-bit sum", (0, U64), [(U64, MAX, MAX, 0)]),
    ("full weight", (0, U64), [(U64, MAX, 0, 0)]),
    ("zero weight", (U64, 0), [(U64, 0, MAX, 0)]),
    ("two payouts", (1, 90), [(11, 3, 4, 86), (5, 2, 1, 83)]),
    ("late rollback", (1, 90), [(11, 3, 4, 86), (5, 2, 1, 84)]),
    ("early before zero weights", (0, 5), [(0, 0, 0, 0)]),
    ("zero weights", (0, 5), [(1, 0, 0, 0)]),
    ("released overflow", (U64, 5), [(1, 1, 0, 0)]),
    ("budget underflow after write", (0, 2), [(11, 3, 4, 0)]),
]


def samples(tag):
    rng = Random(SEED + tag)
    for i in range(64):
        if tag == 7:
            # Keep the issuance affordable while varying the operand widths.
            cash = rng.getrandbits(rng.choice((32, 64, 124))) + 1
            supply = rng.getrandbits(120)
            amount = rng.randint(1, cash)
            threshold = amount * supply // cash + int(i % 4 == 0)
            yield f"issuance {i}", (cash, supply), [(amount, threshold)]
        else:
            weight, other = rng.getrandbits(128), rng.getrandbits(128)
            grant = rng.getrandbits(63) + 1
            left = U64 - grant * weight // (weight + other)
            threshold = min(U64, left + int(i % 4 == 0))
            yield f"payout {i}", (rng.getrandbits(63), U64), [(grant, weight, other, threshold)]


def encode(values, widths):
    return b"".join(v.to_bytes(w, "little") for v, w in zip(values, widths, strict=True))


class FrameExamples(unittest.TestCase):
    def replay(self, image, tag, step, widths, rows):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        pid = Pubkey.from_bytes(bytes([70 + tag]) * 32)
        payer, state = [Keypair.from_seed(bytes([i]) * 32) for i in (73, 74)]
        vm = LiteSVM().with_transaction_history(0)
        vm.add_program(pid, image)
        results = []
        for name, initial, calls in rows:
            current, error = initial, None
            for index, args in enumerate(calls):
                current = step(*current, *args)
                if isinstance(current, int):
                    error = (index, current)
                    current = initial
                    break
            before, after = [encode(fields, (widths[0],) * 2) for fields in (initial, current)]
            vm.set_account(state.pubkey(), Account(10**8, before, pid))
            vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
            wires = [bytes([tag]) + encode(args, widths) for args in calls]
            ixs = [Instruction(pid, wire, [AccountMeta(state.pubkey(), True, True)]) for wire in wires]
            tx = Transaction.new_signed_with_payer(ixs, payer.pubkey(), [payer, state], vm.latest_blockhash())
            tx.verify()
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            self.assertEqual(failed, error is not None, name)
            if failed:
                self.assertEqual(result.err(), TransactionErrorInstructionError(
                    error[0], InstructionErrorCustom(error[1])), name)
            meta = result.meta() if failed else result
            self.assertEqual(meta.fee(), 10000, name)
            self.assertEqual(vm.get_account(payer.pubkey()), Account(10**9-10000, b"", Pubkey.default()), name)
            self.assertFalse(any(meta.inner_instructions()), name)
            self.assertFalse(meta.return_data().data, name)
            self.assertEqual(vm.get_account(state.pubkey()), Account(10**8, after, pid), f"wrong state {name}")
            results.append(dict(name=name, tx_sha256=sha256(bytes(tx)).hexdigest(),
                                messages=[w.hex() for w in wires], before=before.hex(), after=after.hex(),
                                error=error, fee=meta.fee(), cu=meta.compute_units_consumed()))
        return results

    def compare(self, tag, source, wrong, step, widths, rows):
        rows = rows + list(samples(tag))
        builds, receipts = {}, []
        self.assertNotEqual(wrong, source)
        for key, options in PROFILES.items():
            image = bundle([(tag, source)], **options)
            self.assertEqual(image, bundle([(tag, source)], **options))
            builds[key] = profile(image)
            receipts.append(self.replay(image, tag, step, widths, rows))
            control = bundle([(tag, wrong)], **options)
            with self.assertRaisesRegex(AssertionError, "wrong state rounded"):
                self.replay(control, tag, step, widths, rows[:1])
        self.assertLess(builds["frame"]["elf_bytes"], builds["compact"]["elf_bytes"])
        self.assertLess(builds["frame"]["stack_bytes"], builds["compact"]["stack_bytes"])
        faster = 0
        for a, b in zip(*receipts, strict=True):
            old, new = a.pop("cu"), b.pop("cu")
            self.assertEqual(a, b, a["name"])
            self.assertLessEqual(new, old, a["name"])
            a.update(compact_cu=old, frame_cu=new, delta=new-old)
            faster += new < old
        return dict(source_sha256=sha256(source.encode()).hexdigest(), builds=builds,
                    faster=faster, tied=len(rows)-faster, cases=receipts[0])

    def examples(self):
        return dict(vault_deposit=self.compare(7, DEPOSIT, DEPOSIT.replace("+ minted", "+ amount"),
                                               deposit, (16, 16), DEPOSITS),
                    weighted_payout=self.compare(8, PAYOUT, PAYOUT.replace("+ paid", "+ grant"),
                                                 payout, (8, 16, 16, 8), PAYOUTS))

    @unittest.skipUnless(find_spec("solders"), "requires signed LiteSVM")
    def test_independent_examples(self):
        self.examples()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = dict(compiler=os.getenv("HARNESS") or os.getenv("GITHUB_SHA"),
                  reference="b0e1e9a772fa62a34f39b87c7a6af96d5c03802a", python=platform.python_version(),
                  solders=version("solders"), options=PROFILES, negative_controls=4, seed=SEED,
                  programs=FrameExamples().examples())
    for name, info in report["programs"].items():
        sizes = [b["elf_bytes"] for b in info["builds"].values()]
        costs = [sum(r[k] for r in info["cases"]) for k in ("compact_cu", "frame_cu")]
        print(name, "ELF bytes", *sizes, "CU", *costs, "faster", info["faster"], "tied", info["tied"])
        print(name, "direct frame bytes", *(b["stack_bytes"] for b in info["builds"].values()))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
