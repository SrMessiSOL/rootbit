"""A fixed window must be justified by the actual preceding instructions."""

from importlib.util import find_spec
import unittest

from rb.dispatch import bundle
from test_fixed_record_vm import MILEAGE, routes
from tools.check_bundle import check_bundle
from tools.check_writes import decode, entrances, prove_offset, store_proof


@unittest.skipUnless(find_spec("z3"), "install z3-solver for write proofs")
class StoreProof(unittest.TestCase):
    def test_actual_linked_windows_and_entry_points(self):
        entries = routes(4096)
        for registers in (False, True):
            opts = dict(typed_ranges=True, store_bounds=True, register_alloc=registers,
                        decode_first=True)
            image = bundle(entries, **opts)
            report = check_bundle(entries, image, records=True, fixed_regions=True, **opts)
            code = decode(image)
            incoming = entrances(code)
            for handler in report["handlers"]:
                site, = handler["sites"]
                proof = site["proof"]
                source, address = proof["index_guard"], site["address_pc"]
                self.assertIsNone(site["guard"])
                self.assertEqual(code[source][:3], (0x35, 2, 0))
                self.assertEqual(proof["capacity"], 4096)
                self.assertEqual(proof["max_offset"], site["width"] - 8)
                self.assertLess(handler["start"], source)
                self.assertLess(source, address)
                self.assertLess(address, site["pc"])
                for position in (source+1, address):
                    other = {**incoming, position: [source-1]}
                    with self.assertRaisesRegex(ValueError, "alternate entry"):
                        store_proof(code, handler["start"], address, other, site["width"])
                with self.assertRaisesRegex(ValueError, "unproved store offset"):
                    store_proof(code, handler["start"], address, incoming, site["width"]-1)

    def test_application_comparison_is_not_the_index_guard(self):
        for comparison in ("<", "<="):
            source = MILEAGE.format(width=32).replace(
                "    entry.distance =", f"    require delta {comparison} 123 else 81\n    entry.distance =")
            entries = [(3, source)]
            for registers in (False, True):
                for status in (None, 0, "ArithmeticOverflow"):
                    errors = {} if status is None else {"custom.81": status}
                    options = dict(typed_ranges=True, register_alloc=registers, decode_first=True,
                                   errors=errors)
                    control = bundle(entries, **options)
                    image = bundle(entries, store_bounds=True, **options)
                    report = check_bundle(entries, image, fixed_regions=True, records=True,
                                          store_bounds=True, **options)
                    site, = report["handlers"][0]["sites"]
                    if status is None:
                        self.assertEqual(site["proof"]["capacity"], 2)
                        self.assertEqual(len(control) - len(image), 8)
                    else:
                        self.assertEqual(control, image)
                        self.assertNotIn("proof", site)

    def test_each_unsigned_intermediate_must_fit(self):
        self.assertEqual(prove_offset(4, ((0x27, 8),), 32), 24)
        # A final zero does not license an overflowing earlier product.
        steps = ((0x27, 1 << 30), (0x27, 1 << 30), (0x27, 0))
        with self.assertRaisesRegex(ValueError, "unproved store offset"):
            prove_offset(17, steps, 32)
        with self.assertRaisesRegex(ValueError, "invalid store domain"):
            prove_offset(0, (), 32)
