"""Independent frame controls on linked irrigation programs."""

from hashlib import sha256
from importlib.util import find_spec
from struct import pack_into
import unittest
from unittest.mock import patch

from rb.dispatch import bundle
from tools.check_bundle import check_bundle


CHANNEL = """program channel
checked integers
input tag:u8 offset:u64 amount:u64
account gate mut owned prefix levels:u64[6] total:u64
var sum:u64 = 0
for row in 0..2
    for column in 0..3
        let level:u64 = gate.levels[row * 3 + column]
        require level <= 100 else 41
        if level > 0
            sum = sum + level
            require sum <= gate.total else 42
        end
    done
done
require amount > 0 else 43
{operation}
store64(tail(gate), offset, next_total)
gate.total = next_total
accept
"""

CLEAR = """program flush
checked integers
input tag:u8
account tank mut owned prefix volume:u64
zero_tail(tank)
accept
"""

ADD = CHANNEL.format(operation="let next_total:u64 = sum + amount")
REMOVE = CHANNEL.format(operation="let next_total:u64 = sum - amount")
ROUTES = [(1, ADD), (2, REMOVE), (3, CLEAR), (4, ADD)]


@unittest.skipUnless(find_spec("z3"), "install z3-solver for linked write frames")
class BundleFrames(unittest.TestCase):
    def test_handler_calls_target_only_entries(self):
        from struct import unpack_from
        for outline in (True, False):
            options = dict(long_dispatch=True, decode_first=True, outline=outline)
            image = bundle(ROUTES, **options)
            report = check_bundle(ROUTES, image, **options)
            first = report["handlers"][0]["start"]
            for i, handler in enumerate(report["handlers"]):
                at = first - 2 * len(report["handlers"]) + 2 * i
                pos = 120 + at * 8
                self.assertEqual(image[pos:pos+4], bytes([0x85, 0x10, 0, 0]))
                self.assertEqual(image[pos+8:pos+16], bytes([0x95]) + bytes(7))
                self.assertEqual(at + 1 + unpack_from("<i", image, pos+4)[0], handler["start"])
                damaged = bytearray(image)
                pack_into("<i", damaged, pos+4, handler["sites"][0]["pc"] - at - 1)
                with self.assertRaisesRegex(ValueError, "external jump"):
                    check_bundle(ROUTES, bytes(damaged), **options)

    def test_same_selector_and_account_count(self):
        routes = [(7, CLEAR), (7, ADD)]
        options = dict(decode_first=True, wire_variants=True, outline=True)
        image = bundle(routes, **options)
        handlers = check_bundle(routes, image, **options)["handlers"]
        self.assertEqual([h["selectors"] for h in handlers], [[7], [7]])
        self.assertEqual([h["sites"][0]["kind"] for h in handlers], ["clear", "word"])
        self.assertLess(handlers[0]["sites"][0]["pc"], handlers[1]["start"])
        with self.assertRaisesRegex(ValueError, "ambiguous selector wire size"):
            check_bundle(routes, image, decode_first=True)

    def test_relocation_and_multiple_tags(self):
        for outline in (True, False):
            options = dict(outline=outline, decode_first=True, allow_extra_accounts=True)
            image = bundle(ROUTES, **options)
            report = check_bundle(ROUTES, image, **options)
            self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
            handlers = report["handlers"]
            self.assertEqual([h["selectors"] for h in handlers], [[1, 4], [2], [3]])
            self.assertEqual([h["outlined"] for h in handlers], [outline, outline, False])
            for handler, opcode in zip(handlers, (0x7b, 0x7b, 0x85)):
                site, = handler["sites"]
                pc = site["pc"]
                self.assertLessEqual(handler["start"], pc)
                self.assertLess(pc, handler["start"] + handler["size"])
                self.assertEqual(image[120+8*pc], opcode)
                damaged = bytearray(image)
                damaged[120+8*pc+(2 if opcode == 0x7b else 4)] ^= 1
                with self.assertRaisesRegex(ValueError, "unproved|unexpected instruction"):
                    check_bundle(ROUTES, bytes(damaged), **options)

    def test_outside_entry_into_a_guarded_store(self):
        image = bundle(ROUTES)
        pc = check_bundle(ROUTES, image)["handlers"][1]["sites"][0]["pc"]
        for opcode, regs, off, imm in ((5, 0, pc-1, 0), (0x85, 0x10, 0, pc-1)):
            modified = bytearray(image)
            pack_into("<BBhi", modified, 120, opcode, regs, off, imm)
            with self.assertRaisesRegex(ValueError, "external jump"):
                check_bundle(ROUTES, bytes(modified))

    def test_wrong_recipe_and_empty_inventory(self):
        with self.assertRaisesRegex(ValueError, "differs from link recipe"):
            check_bundle([(8, CLEAR)], bundle([(9, CLEAR)]))
        fixed = [(1, CLEAR.replace("zero_tail(tank)", "tank.volume = 0"))]
        with self.assertRaisesRegex(ValueError, "no dynamic"):
            check_bundle(fixed, bundle(fixed))

    def test_two_arity_variants(self):
        extra = CLEAR.replace("zero_tail(tank)", "account observer signer\nzero_tail(tank)")
        routes = [(7, CLEAR), (7, extra)]
        handlers = check_bundle(routes, bundle(routes))["handlers"]
        self.assertEqual(len(handlers), 2)
        self.assertNotEqual(handlers[0]["sites"][0]["pc"], handlers[1]["sites"][0]["pc"])

    def test_linked_record_words(self):
        log = """program logbook
checked integers
record Sample index:u8 reading:i128 state:u16
input tag:u8 offset:u64 value:i128
account book mut owned prefix version:u8
view mut sample = tail(book)[offset] as Sample
    sample.reading = value
    sample.state = 2
endview
accept
"""
        routes = [(1, CLEAR), (2, log)]
        image = bundle(routes, outline=True)
        handler = check_bundle(routes, image, records=True, outline=True)["handlers"][1]
        self.assertEqual([a["field"] for a in handler["assignments"]], ["reading", "state"])
        words = [pc for a in handler["assignments"] for pc in a["pcs"]]
        self.assertEqual(len(words), 3)
        self.assertEqual(words, [s["pc"] for s in handler["sites"]])
        # Dropping all effects of the second handler must not turn the
        # first handler's successful clear into evidence for both.
        from rb import ir
        original = ir.encode_typed

        def drop(text, **options):
            if text == log:
                text = text.split("view mut")[0] + "accept\n"
            return original(text, **options)

        with patch.object(ir, "encode_typed", drop):
            damaged = bundle(routes)
            with self.assertRaises(ValueError):
                check_bundle(routes, damaged, records=True)

    def test_narrow_record_after_shared_code(self):
        def augment(text):
            return (text.replace("checked integers", "checked integers\nrecord Note sample:u64 flag:u8")
                    .replace("var sum:", "account log mut owned prefix rev:u8\nvar sum:")
                    .replace("accept", "view mut n = tail(log)[offset] as Note\nn.flag = 1\nendview\naccept"))

        routes = [(7, augment(ADD)), (8, REMOVE)]
        image = bundle(routes, outline=True)
        first, second = check_bundle(routes, image, records=True, outline=True)["handlers"]
        self.assertTrue(first["outlined"] and second["outlined"])
        field, = first["assignments"]
        self.assertEqual(field["pcs"], [first["sites"][-1]["pc"]])
        # Sharing a second identical suffix can move part of the write
        # into a helper. The current verifier must refuse that layout.
        split = [(7, augment(ADD)), (8, augment(REMOVE))]
        with self.assertRaisesRegex(ValueError, "write split"):
            check_bundle(split, bundle(split, outline=True), records=True, outline=True)


if __name__ == "__main__":
    unittest.main()
