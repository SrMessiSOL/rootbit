"""A proven store may omit only a redundant field-window test.

Keep the original index guard, arithmetic errors, failure order, fees and
account bytes. In particular a second instruction that fails after a write
rolls back both accounts. A full-width or masked write may save work only
where the linked checker binds an actual proof to the store. Vary capacity
independently of one, two and eight instructions. Compare each signed case
against the existing checked build and the same byte-level oracle.
"""

from hashlib import sha256
from importlib.util import find_spec
import json
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle
import test_fixed_record_vm as records
import test_fixed_wide_vm as wide


def replay_wide(image, capacity):
    before = bytes((i * 41 + 1) % 256 for i in range(1 + 41 * capacity))
    replay = wide.FixedWideReplay().replay
    costs = {"success": {}, "rejected": {}}
    for label, calls in wide.history(capacity):
        outcome = "success" if all(slot < capacity for slot, _, _ in calls) else "rejected"
        costs[outcome][label] = replay(image, before, calls)
    return costs


def summary(image, costs):
    return dict(elf_bytes=len(image), sha256=sha256(image).hexdigest(), cu=costs)


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires LiteSVM and Z3")
class ProvenStoreReplay(unittest.TestCase):
    def measure(self, sources, capacity, kind, options):
        image = bundle(sources, **options)
        report = check_bundle(sources, image, records=True, fixed_regions=True, **options)
        self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
        self.assertEqual(sorted(h["selectors"] for h in report["handlers"]), [[tag] for tag, _ in sources])
        proofs = 0
        for handler in report["handlers"]:
            sites = handler["sites"]
            members = handler["assignments"]
            self.assertEqual([pc for a in members for pc in a["pcs"]], [s["pc"] for s in sites])
            self.assertEqual(len(sites), 7 if kind == "wide" else 1)
            self.assertEqual({a["capacity"] for a in members}, {capacity})
            proofs += sum(site.get("proof") is not None for site in sites)
        receipts = None
        if kind == "records":
            costs, receipts = records.FixedRecordTransactions().replay(image, capacity)
            self.assertEqual((len(costs["success"]), len(costs["rejected"])), (7, 9))
        else:
            costs = replay_wide(image, capacity)
            self.assertEqual((len(costs["success"]), len(costs["rejected"])), (3, 3))
        return image, costs, receipts, proofs

    def compare(self, kind, capacity, registers):
        options = dict(typed_ranges=True, register_alloc=registers, decode_first=True)
        if kind == "records":
            sources = records.routes(capacity)
        else:
            sources = [(3, wide.CUES.format(extent=capacity * 41))]
            options["compact_math"] = True
        baseline, before, txs, original = self.measure(sources, capacity, kind, options)
        self.assertEqual(original, 0)
        candidate, after, replayed, proofs = self.measure(
            sources, capacity, kind, dict(options, store_bounds=True))
        if kind == "records":
            self.assertEqual(txs, replayed)
            self.assertEqual(proofs, 2)
        if proofs:
            self.assertLess(len(candidate), len(baseline))
        else:
            self.assertEqual(candidate, baseline)
            self.assertEqual(after, before)
        for group, costs in before.items():
            updated = after[group]
            self.assertEqual(costs.keys(), updated.keys())
            for label, cu in costs.items():
                if group == "success" and proofs:
                    self.assertLess(updated[label], cu, label)
                else:
                    self.assertLessEqual(updated[label], cu, label)
        if __name__ == "__main__":
            print(json.dumps(dict(kind=kind, rows=capacity, register_alloc=registers,
                                  proofs=proofs, baseline=summary(baseline, before),
                                  candidate=summary(candidate, after))))
        return proofs, len(baseline), before, len(candidate), after

    def test_signed_writes_across_capacities(self):
        # Strides of 17 and 16 cross the short displacement boundary at different capacities.
        for kind, capacities in (("records", (2, 1923, 2042, 4096)), ("wide", (2, 4096))):
            for registers in (False, True):
                control = None
                for capacity in capacities:
                    with self.subTest(kind=kind, rows=capacity, registers=registers):
                        measures = self.compare(kind, capacity, registers)
                        if control is None:
                            control = measures
                        self.assertEqual(measures, control)


if __name__ == "__main__":
    unittest.main()
