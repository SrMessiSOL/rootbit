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


def logged(text):
    return (text.replace("checked integers", "checked integers\nrecord Note sample:u64 flag:u8")
            .replace("var sum:", "account log mut owned prefix rev:u8\nvar sum:")
            .replace("accept", "view mut n = tail(log)[offset] as Note\nn.flag = 1\nendview\naccept"))


@unittest.skipUnless(find_spec("z3"), "install z3-solver for linked write frames")
class BundleFrames(unittest.TestCase):
    def test_repeated_arithmetic_retains_write(self):
        from test_outline import calibration
        text = calibration("u128").replace("owned value", "owned prefix value")
        text = text.replace("accept", "store64(tail(sensor), 0, scale)\naccept")
        routes = [(1, text)]
        options = dict(outline=True, repeats=True)
        image = bundle(routes, **options)
        handler, = check_bundle(routes, image, **options)["handlers"]
        self.assertTrue(handler["outlined"])
        site, = handler["sites"]
        self.assertEqual(site["kind"], "word")
        damaged = bytearray(image)
        damaged[120 + 8 * site["pc"]] ^= 1
        with self.assertRaises(ValueError):
            check_bundle(routes, bytes(damaged), **options)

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
        routes = [(7, logged(ADD)), (8, REMOVE)]
        image = bundle(routes, outline=True)
        first, second = check_bundle(routes, image, records=True, outline=True)["handlers"]
        self.assertTrue(first["outlined"] and second["outlined"])
        field, = first["assignments"]
        self.assertEqual(field["pcs"], [first["sites"][-1]["pc"]])
        # The shared suffix used to split a write. Both narrower stores
        # must now stay in their callers without losing the shared loop.
        split = [(7, logged(ADD)), (8, logged(REMOVE))]
        small = bundle(split, outline=True)
        self.assertLess(len(small), len(bundle(split)))
        linked = check_bundle(split, small, records=True, outline=True)
        for handler in linked["handlers"]:
            self.assertTrue(handler["outlined"])
            self.assertEqual(len(handler["sites"]), 2)
            self.assertEqual(handler["assignments"][0]["pcs"], [handler["sites"][1]["pc"]])

        # Recreate the old optimizer's incomplete retained map. Checking
        # the final bytes must still fail independently of the optimizer.
        from rb import outline
        describe = outline.describe

        def ignore_boundaries(c):
            with patch.object(c, "write_sections", []):
                return describe(c)

        with patch.object(outline, "describe", ignore_boundaries):
            broken = bundle(split, outline=True)
            with self.assertRaisesRegex(ValueError, "write split"):
                check_bundle(split, broken, records=True, outline=True)

    def test_sections_after_slot_reuse_and_load_forwarding(self):
        increments = "\n".join(f"let s{i}:u64 = s{i-1} + 1" for i in range(1, 541))
        def many(text):
            return logged(text).replace("var sum:u64 = 0",
                                        f"let s0:u64 = 0\n{increments}\nvar sum:u64 = s540 - 540")
        routes = [(3, many(ADD)), (4, many(REMOVE))]
        image = bundle(routes, outline=True)
        handlers = check_bundle(routes, image, outline=True, records=True)["handlers"]
        self.assertLess(len(image), len(bundle(routes)))
        for h in handlers:
            self.assertTrue(h["outlined"])
            self.assertEqual(len(h["sites"]), 2)
            self.assertEqual(h["assignments"][0]["pcs"], [h["sites"][1]["pc"]])

    def test_clear_and_signed_record_around_a_shared_loop(self):
        def sample(text):
            return (text.replace("checked integers", "checked integers\nrecord Reading value:i128")
                    .replace("var sum:", "account log mut owned prefix rev:u8\nzero_tail(log)\nvar sum:")
                    .replace("accept", "view mut r = tail(log)[offset] as Reading\nr.value = 0 - i128(amount)\nendview\naccept"))

        routes = [(1, sample(ADD)), (2, sample(REMOVE))]
        image = bundle(routes, outline=True, long_dispatch=True)
        self.assertLess(len(image), len(bundle(routes, long_dispatch=True)))
        handlers = check_bundle(routes, image, outline=True, long_dispatch=True, records=True)["handlers"]
        for h in handlers:
            self.assertTrue(h["outlined"])
            self.assertEqual([s["kind"] for s in h["sites"]], ["clear", "word", "word", "word"])
            self.assertEqual(h["assignments"][0]["pcs"], [s["pc"] for s in h["sites"][-2:]])

    @unittest.skipUnless(find_spec("solders"), "install solders for linked execution")
    def test_shared_loop_keeps_store_and_late_rollback(self):
        from struct import pack
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        program, gate, log = [Pubkey.from_bytes(bytes([i]) * 32) for i in (21, 22, 23)]
        payer = Keypair.from_seed(bytes([24]) * 32)
        routes = [(7, logged(ADD)), (8, logged(REMOVE))]
        originals = (pack("<7Q", 1, 2, 3, 4, 5, 6, 50) + b"A" * 16, b"B" * 19)
        accounts = [AccountMeta(key, False, True) for key in (gate, log)]
        for shared in (False, True):
            image = bundle(routes, outline=shared, long_dispatch=True)
            for tag, total in ((7, 23), (8, 19)):
                for offset in (0, 8, 9):
                    vm = LiteSVM()
                    vm.add_program(program, image)
                    vm.airdrop(payer.pubkey(), 10**9)
                    for key, initial in zip((gate, log), originals):
                        vm.set_account(key, Account(10**8, initial, program))
                    ix = Instruction(program, pack("<BQQ", tag, offset, 2), accounts)
                    tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
                    result = vm.send_transaction(tx)
                    after = tuple(vm.get_account(key).data for key in (gate, log))
                    if offset:
                        # At 8 the gate write fits, then the log update
                        # fails. At 9 the first write already fails.
                        self.assertIsInstance(result, FailedTransactionMetadata)
                        self.assertEqual(after, originals)
                    else:
                        self.assertNotIsInstance(result, FailedTransactionMetadata)
                        self.assertEqual(after, (originals[0][:48] + pack("<QQ", total, total) + b"A"*8,
                                                 b"B"*9 + b"\x01" + b"B"*9))


if __name__ == "__main__":
    unittest.main()
