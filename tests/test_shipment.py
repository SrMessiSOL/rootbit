"""Independent linked and signed controls for ordered inventory groups."""
from importlib.util import find_spec
import json
import unittest
from unittest.mock import patch

from rb.dispatch import bundle
from scale.collections.shipment import HISTORY, OPTIONS, ROUTES, SHIP, measure, replay
from tools.check_bundle import check_bundle


@unittest.skipUnless(find_spec("z3"), "install z3-solver")
class Shipment(unittest.TestCase):
    def test_length_snapshot_is_not_a_group_pass(self):
        header = "for i in 0..len(lots)"
        for cap in (8, 9):
            loop = (f"let n:u64 = len(lots)\nfor z in 0..n limit {cap}\n"
                    "    require quantity > 1 else 91\ndone\n")
            routes = [(3, SHIP.replace(header, loop + header))]
            image = bundle(routes, **OPTIONS)
            proof = check_bundle(routes, image, reads=True, **OPTIONS)
            passes = proof["handlers"][0]["group_passes"]
            self.assertEqual([p["validate"] for p in passes], [True, False])
            if find_spec("solders"):
                history = (("quantity before foreign", [(1, (10,))], (0, 91)),
                           ("foreign after snapshot", [(2, (10,))], (0, 79)))
                with patch("scale.collections.shipment.HISTORY", history):
                    replay(image)

    def test_group_loads_use_their_own_binding(self):
        source = SHIP.replace("lot.serial > previous", "load64(lot, i) > previous")
        routes = [(3, source.replace("lot.frozen == 0", "load8(lot, 40) == 0"))]
        image = bundle(routes, **OPTIONS)
        handler = check_bundle(routes, image, reads=True, **OPTIONS)["handlers"][0]
        for read, group in zip(handler["scalar_reads"], handler["group_passes"], strict=True):
            self.assertEqual(read["account"], "lot")
            self.assertLess(group["binding"], read["base_pc"])
            self.assertLess(read["pc"], group["latch"])
            damaged = bytearray(image)
            damaged[120+8*read["base_pc"]+2] ^= 8
            with self.assertRaisesRegex(ValueError, "unproved scalar account base"):
                check_bundle(routes, bytes(damaged), reads=True, **OPTIONS)

    def test_final_pass_bindings(self):
        image = bundle(ROUTES, **OPTIONS)
        proof = check_bundle(ROUTES, image, reads=True, **OPTIONS)
        first, second = proof["handlers"][0]["group_passes"]
        self.assertTrue(first["validate"])
        self.assertFalse(second["validate"])
        self.assertLessEqual(first["end"], second["start"])
        for site in (first, second):
            self.assertEqual((site["size"], site["stride"], site["capacity"]), (41, 10384, 8))
            damaged = bytearray(image)
            damaged[120+8*site["binding"]+1] ^= 1
            with self.subTest(pass_pc=site["binding"]), self.assertRaisesRegex(
                    ValueError, "unexpected instruction"):
                check_bundle(ROUTES, bytes(damaged), reads=True, **OPTIONS)

    @unittest.skipUnless(find_spec("solders"), "install solders")
    def test_full_history(self):
        profiles = measure()
        json.dumps(profiles)
        self.assertEqual(sum(not error for _, _, error in HISTORY), 5)
        for name, validations in (("control", [True, True]), ("optimized", [True, False])):
            profile = profiles[name]
            sites = profile["proof"]["handlers"][0]["group_passes"]
            self.assertEqual([s["validate"] for s in sites], validations)
            receipts = profile["receipts"]
            self.assertEqual(len(receipts), len(HISTORY))
            previous = (500, [0]*8)
            for row, (case, _, expected) in zip(receipts, HISTORY, strict=True):
                self.assertEqual((row["case"], row["error"]), (case, expected))
                current = row["credit"], row["shipped"]
                if expected:
                    self.assertEqual(previous, current)
                previous = current
            self.assertEqual(previous, (356, [6, 5, 7, 2, 5, 2, 2, 6]))
        before, after = (dict((row["case"], row["cu"]) for row in profiles[k]["receipts"])
                         for k in ("control", "optimized"))
        self.assertLess(after["all eight"], before["all eight"])
        self.assertLess(after["last frozen"], before["last frozen"])
        self.assertEqual(after["empty"], before["empty"])
        self.assertEqual(after["foreign before duplicate"], before["foreign before duplicate"])
