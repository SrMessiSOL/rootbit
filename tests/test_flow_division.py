"""Compare frame, flow and operand reuse on signed u128 division.

Each successful instruction must commit the Python integer model's exact
bytes. A rejection must retain the full initial account and the two-signature
fee, including when the version was written before the failing division.
"""
from collections import Counter
from hashlib import sha256
import json
from random import Random
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from test_bounded_division import CHARGE, INVOICE, MAX, OPTIONS, TOP
from test_compact_families import LiteSVM, execute, word


CONTROL = dict(OPTIONS, frame_registers=True, source_reuse=True, frame_values=True)
FLOW = dict(CONTROL, flow_values=True)
PROFILES = (CONTROL, FLOW, dict(FLOW, operand_reuse=True))


def charge_cases(bound):
    # The guard on period precedes division. A failed division precedes the
    # late revision guard even when both would reject the same transaction.
    rng = Random(197 + bound)
    cases = [(x, d, 2) for x in (0, MAX, 1 << 64, TOP) for d in (0, 1, bound-1, bound)]
    cases.extend([((bound << 64)-1, bound, 2), (TOP, bound+1, 9),
                  (TOP, 0, 9), (TOP, bound, 9)])
    cases.extend((rng.getrandbits(128), rng.randrange(1, bound), 3) for _ in range(8))
    for amount, period, revision in cases:
        initial = pack("<QB", period, 1) + word(7) + word(8)
        error = 752 if period > bound else 11 if not period else 753 if revision == 9 else None
        expected = initial
        if error is None:
            units, dust = divmod(amount, period)
            expected = pack("<QB", period, revision) + word(units) + word(dust)
        yield word(amount) + bytes([revision]), initial, error, expected


def invoice_cases(unit):
    initial = pack("<Q", 17) + word(31)
    # The two failure boundaries are narrowing to u64 and adding in u128.
    for amount in (0, 1, unit-1, unit, unit+1, 1 << 71, MAX*unit-1, MAX*unit,
                   MAX*unit+1, TOP-unit+1, TOP-unit+2, TOP):
        whole, residue = divmod(amount, unit)
        fee = whole + (residue != 0)
        error = 11 if amount > TOP-(unit-1) or fee > MAX else None
        expected = initial if error else pack("<Q", fee) + word(residue)
        yield word(amount), initial, error, expected


@unittest.skipIf(LiteSVM is None, "solders required")
class FlowDivision(unittest.TestCase):
    def check_receipt(self, receipt, error, expected):
        failure, data, fee, _ = receipt
        if error is None:
            self.assertIsNone(failure)
        else:
            self.assertIn(f"Custom({error})", failure or "")
        self.assertEqual(fee, 10_000)
        self.assertEqual(data, expected, "wrong committed bytes")

    def compare(self, name, source, cases):
        blob = ir.encode(source)
        self.assertEqual(blob, ir.encode(source))
        images = [compile_program(blob, **opts)[0] for opts in PROFILES]
        for image, opts in zip(images, PROFILES, strict=True):
            self.assertEqual(image, compile_program(blob, **opts)[0])
        pairs = []
        for base, trial in zip(images, images[1:]):
            self.assertLessEqual(len(trial), len(base), name)
            totals = Counter(builds=1, base_bytes=len(base), test_bytes=len(trial),
                             smaller=int(len(trial) < len(base)))
            pairs.append(dict(totals=totals, costs=[],
                              elf_sha256=[sha256(x).hexdigest() for x in (base, trial)]))
        receipts = []
        for message, initial, error, expected in cases:
            label = (name, message.hex(), initial.hex())
            results = [execute(image, message, initial) for image in images]
            receipt = results[0][0]
            self.check_receipt(receipt, error, expected)
            for pair, (a, old), (b, new) in zip(pairs, results[:-1], results[1:], strict=True):
                self.assertEqual(a, b, label)  # Includes the complete signed transaction.
                self.assertGreater(new, 0, label)
                self.assertLessEqual(new, old, label)
                pair["totals"].update(cases=1, accepted=int(error is None), rejected=int(error is not None),
                                      cheaper=int(new < old), base_cu=old, test_cu=new)
                pair["costs"].append((error, old, new))
            receipts.append(dict(tx_sha256=sha256(receipt[3]).hexdigest(), fee=receipt[2],
                                 before=initial.hex(), after=receipt[1].hex(), error=error))
        if __name__ == "__main__":
            print(name, json.dumps(pairs[0]))
            print("operand-" + name, json.dumps(dict(**pairs[1], receipts=receipts,
                  source_sha256=sha256(source.encode()).hexdigest(), ir_sha256=sha256(blob).hexdigest())))
        return pairs

    def test_signed_division(self):
        total, operand = Counter(), Counter()

        def add(name, source, cases):
            previous, current = self.compare(name, source, cases)
            total.update(previous["totals"])
            operand.update(current["totals"])

        for bits in (32, 42, 48, 56, 60, 62):
            bound = 1 << bits
            source = CHARGE.replace(str(1 << 42), str(bound))
            add(f"charge-{bits}", source, charge_cases(bound))
        for unit in (10000, 10**18):
            source = INVOICE.replace("9999", str(unit-1)).replace("10000", str(unit))
            add(f"invoice-{unit}", source, invoice_cases(unit))
        for counts in (total, operand):
            self.assertEqual((counts["cases"], counts["accepted"], counts["rejected"]), (192, 142, 50))
        self.assertEqual((operand["base_bytes"], operand["base_cu"]), (11304, 31319))
        if __name__ == "__main__":
            print("flow_division", json.dumps(total, sort_keys=True), flush=True)
            print("operand_division", json.dumps(operand, sort_keys=True), flush=True)

    def test_all_profiles_reject_shared_wrong_remainder(self):
        # Identical signed receipts alone would miss this wrong program.
        wrong = ir.encode(INVOICE.replace("amount % 10000", "amount / 10000"))
        for opts in PROFILES:
            image = compile_program(wrong, **opts)[0]
            receipt, _ = execute(image, word(10002), bytes(24))
            with self.assertRaisesRegex(AssertionError, "wrong committed bytes"):
                self.check_receipt(receipt, None, pack("<Q", 2) + word(2))


if __name__ == "__main__":
    if LiteSVM is None or not __debug__:
        raise SystemExit("Signed division checks require LiteSVM and assertions")
    unittest.main()
