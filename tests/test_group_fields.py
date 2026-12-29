"""Ordered member and dynamic clear frames on independent telemetry programs."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb.checks.check_bundle import _Layout, check_bundle
from rb.checks.check_fields import inspect_fields
from rb.checks.check_lookup import inspect_lookups
from rb.checks.check_writes import decode, entrances
from rb.dispatch import bundle


SENSORS = """program readings
checked integers
input selector:u8
account meter mut owned count:u64
account sensors remaining group 3 sensor owned reading:u64 status:u8 endmark:u8
for i in 0..len(sensors)
    sensor.reading = i
done
meter.count = len(sensors)
for j in 0..len(sensors)
    if sensor.reading == 0
        sensor.status = 1
    end
done
require selector != 12 else 51
accept
"""
CLEAR = """program reset
checked integers
input selector:u8
account meter mut owned prefix count:u64
meter.count = 2
zero_tail(meter)
accept
"""
BLOCK = """program reset_window
checked integers
input selector:u8
account meter mut owned prefix count:u64
meter.count = 0
for i in 0..3
    store64(tail(meter), i * 8, 0)
done
accept
"""
OPTS = dict(decode_first=True, typed_ranges=True, register_alloc=True, compact_predicates=True,
            word_proofs=True, tail_zero=True)


def review(routes, image):
    return check_bundle(routes, image, reads=True, fixed_regions=True, direct_fields=True,
                        **OPTS)["handlers"]


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class GroupFields(unittest.TestCase):
    def test_exact_field_and_pass_independent_of_capacity(self):
        sizes = []
        for cap in (3, 16, 253):
            source = SENSORS.replace("group 3", f"group {cap}")
            routes = [(7, source)]
            image = bundle(routes, **OPTS)
            sizes.append(len(image))
            handler, = review(routes, image)
            first, second = handler["group_passes"]
            self.assertEqual((first["validate"], second["validate"]), (True, False))
            reading, count, status = handler["direct_fields"]
            self.assertNotIn("binding", count)
            for item, scope, off, width in ((reading, first, 0, 8), (status, second, 8, 1)):
                self.assertEqual((item["group"], item["account"]), ("sensors", "sensor"))
                self.assertEqual((item["offset"], item["width"]), (off, width))
                self.assertEqual(item["binding"], scope["binding"])
                self.assertTrue(all(scope["binding"] < pc < scope["latch"] for pc in item["pcs"]))
        self.assertEqual(len(set(sizes)), 1)

    def test_scope_and_layout_must_match_the_same_lexical_pass(self):
        trace = _Layout(reads=True, fixed_regions=True)
        image = bundle([(7, SENSORS)], _trace=trace, **OPTS)
        code = decode(image)
        incoming = entrances(code)
        c, _, _, typed = trace.handlers[SENSORS]
        placement = trace.layout[SENSORS]
        passes = inspect_lookups(c, code, incoming, **placement)

        def inspect(source=SENSORS, scopes=passes):
            return inspect_fields(source, typed, c, code, incoming, [], passes=scopes, **placement)

        inspect()
        with self.assertRaisesRegex(ValueError, "wrong group write pass"):
            inspect(scopes=passes[::-1])
        with self.assertRaisesRegex(ValueError, "missing verified group pass"):
            inspect(scopes=passes[:1])
        for replacement in ("group 4 sensor", "group 3 sample"):
            with self.assertRaisesRegex(ValueError, "unexpected group field layout"):
                inspect(SENSORS.replace("group 3 sensor", replacement))
        with self.assertRaisesRegex(ValueError, "fixed assignment target drift"):
            inspect(SENSORS.replace("status:u8 endmark:u8", "endmark:u8 status:u8"))

    def test_changed_member_reload_and_neighbor_fail_before_image_identity(self):
        routes = [(7, SENSORS)]
        image = bundle(routes, **OPTS)
        handler, = review(routes, image)
        code = decode(image)
        status = handler["direct_fields"][-1]
        store, = status["pcs"]
        reg = code[store][1]
        slot = code[status["binding"]][3]
        reload = next(pc for pc in range(store-1, status["binding"], -1)
                      if code[pc] == (0x79, reg, 10, slot, 0))
        for pc, error in ((store, "unexpected fixed store"),
                          (reload, "pointer reload|scalar account base")):
            changed = bytearray(image)
            changed[120+pc*8+2] ^= 1
            with self.assertRaisesRegex(ValueError, error):
                review(routes, bytes(changed))

    def test_tail_clear_and_every_word_or_call_of_bounded_window(self):
        routes = [(8, CLEAR), (9, BLOCK), (10, BLOCK.replace("0..3", "0..80"))]
        image = bundle(routes, **OPTS)
        handlers = review(routes, image)
        clear, small, large = [h["sites"][0] for h in handlers]
        self.assertEqual(clear["kind"], "clear")
        self.assertEqual((len(small["stores"]), small["memset"]), (3, False))
        self.assertEqual((len(large["stores"]), large["memset"]), (1, True))
        self.assertTrue(all(len(h["direct_fields"]) == 1 for h in handlers))
        for pc in [clear["pc"], *small["stores"], large["pc"]]:
            changed = bytearray(image)
            changed[120+pc*8+4] ^= 1
            with self.assertRaises(ValueError) as error:
                review(routes, bytes(changed))
            self.assertNotIn("image differs", str(error.exception))

    def test_missing_or_duplicate_clear_effect_rejected(self):
        for source in (CLEAR, BLOCK, BLOCK.replace("0..3", "0..80")):
            routes = [(8, source)]
            trace = _Layout(reads=True, fixed_regions=True)
            image = bundle(routes, _trace=trace, **OPTS)
            code = decode(image)
            c, _, _, typed = trace.handlers[source]
            site, = review(routes, image)[0]["sites"]
            for claimed, error in (([], "unclaimed linked store"),
                                   ([site, site], "duplicate or displaced dynamic write")):
                with self.assertRaisesRegex(ValueError, error):
                    inspect_fields(source, typed, c, code, entrances(code), claimed,
                                   **trace.layout[source])

    @unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
    def test_update_only_first_status_and_roll_back_both_passes(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        def measure(cap):
            source = SENSORS.replace("group 3", f"group {cap}")
            routes = [(7, source), (12, source)]
            image = bundle(routes, **OPTS)
            review(routes, image)
            costs = []
            for selector in (7, 12):
                vm, payer, pid = LiteSVM(), Keypair(), Pubkey.new_unique()
                vm.add_program(pid, image)
                vm.airdrop(payer.pubkey(), 10**9)
                keys = [Pubkey.new_unique() for _ in range(4)]
                before = [pack("<Q", 90)] + [pack("<QBB", 11, 7, i+5) for i in range(3)]
                for key, data in zip(keys, before):
                    vm.set_account(key, Account(10**8, data, pid))
                ix = Instruction(pid, bytes([selector]), [AccountMeta(k, False, True) for k in keys])
                tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
                result = vm.send_transaction(tx)
                self.assertEqual(isinstance(result, FailedTransactionMetadata), selector == 12, result)
                meta = result.meta() if selector == 12 else result
                costs.append(meta.compute_units_consumed())
                expected = [pack("<Q", 3)] + [pack("<QBB", i, 1 if i == 0 else 7, i+5) for i in range(3)]
                if selector == 12:
                    self.assertIn("51", str(result.err()))
                    expected = before
                self.assertEqual([vm.get_account(key).data for key in keys], expected)
            return len(image), tuple(costs)

        self.assertEqual(len({measure(cap) for cap in (3, 16, 253)}), 1)
