"""The first false guard must rule out *all* work in the suffix."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from test_compact_families import LiteSVM, execute, word
from test_native_words import METER, TOP, capacity


SEARCH = """program route
checked integers
input tag:u8 target:u8
account ledger signer mut owned prefix found:u64
var place:u64 = 1000
for i in 0..1000
    if place == 1000
        let code:u64 = load8(ledger, 8 + i)
        if code != 0
            if code == u64(target)
                place = i
                ledger.found = i
                require target != 255 else 703
            end
        end
    end
done
require place < 1000 else 704
accept
"""
GROUP = """program batch
checked integers
input tag:u8
account ledger signer mut owned prefix total:u64
account rows remaining group 3 row owned target:u16
for j in 0..len(rows)
    var place:u64 = 8
    for i in 0..8
        if place == 8
            if load8(ledger, 8 + i) == u64(row.target)
                place = i
            end
        end
    done
    require place < 8 else 710
    ledger.total = ledger.total + place
done
accept
"""
OPTIONS = dict(typed_ranges=True, register_alloc=True, compact_math=True, word_proofs=True)


def images(source):
    blob = ir.encode(source)
    return [compile_program(blob, prefix_loops=flag, **OPTIONS)[0] for flag in (False, True)]


class Conditions(unittest.TestCase):
    def test_explicit_policy_and_limit(self):
        for options in (dict(prefix_loops=True), dict(typed_ranges=True, prefix_loops=1)):
            with self.assertRaisesRegex(ValueError, "prefix loops"):
                compile_program(ir.encode(METER), **options)
            with self.assertRaisesRegex(ValueError, "prefix loops"):
                bundle([(3, SEARCH)], **options)
        plain = ir.encode(METER)
        self.assertEqual(compile_program(plain, False, **OPTIONS),
                         compile_program(plain, False, prefix_loops=True, **OPTIONS))
        self.assertEqual(list(map(len, images(capacity(65535)))), list(map(len, images(METER))))
        with self.assertRaisesRegex(ValueError, "loop bound"):
            images(capacity(65536))

    def test_ineligible_guards_retain_original_code(self):
        for src in (
            METER.replace("i < count", "i == 2"),
            METER.replace("i < count", "i > count"),
            METER.replace("i < count", "i < state.stamp"),
            METER.replace("for i", "var n:u64 = count\nfor i").replace("i < count", "i < n"),
            METER.replace("    if i", "    state.stamp = i\n    if i"),
            METER.replace("done", "    state.stamp = i\ndone"),
            METER.replace("    end", "    else\n        state.stamp = i\n    end"),
            METER.replace("0..4", "0..count limit 4"),
        ):
            with self.subTest(source=src):
                control, candidate = images(src)
                self.assertEqual(control, candidate)


@unittest.skipIf(LiteSVM is None, "install solders")
class SignedPrefixes(unittest.TestCase):
    def compare(self, pair, data, initial, expected, saved):
        self.assertEqual(len(pair[0]), len(pair[1]))
        (old, before), (new, after) = [execute(image, data, initial) for image in pair]
        self.assertEqual(new, old)
        if type(expected) is int:
            self.assertIn(f"Custom({expected})", new[0])
            self.assertEqual(new[1], initial)
        else:
            self.assertEqual(new[:2], (None, expected))
        if saved:
            self.assertLess(after, before)
        else:
            self.assertEqual(after, before)

    def test_capacity_vs_work_and_first_error(self):
        initial = bytes(range(24))
        for n in (4, 1000):
            pair = images(capacity(n))
            for period, count, want, saved in (
                (0, 0, initial, True), (7, 1, word(TOP//7) + pack("<Q", 0), True),
                (7, n, word(TOP//7) + pack("<Q", n-1), False),
                (0, 1, 11, False), (7, n+1, 713, False), (2**32+1, n+1, 712, False),
            ):
                self.compare(pair, word(TOP)+pack("<QQ", period, count), initial, want, saved)
        # A snapshot with no upper-bound rejection must retain the cap.
        src = METER.replace("require count <= 4 else 713", "let n:u64 = count").replace("i < count", "i < n")
        pair = images(src)
        for count in (2, 2**64-1):
            self.compare(pair, word(TOP)+pack("<QQ", 7, count), initial,
                         word(TOP//7)+pack("<Q", min(count, 4)-1), count < 4)

    def test_first_match_after_holes_and_late_failure(self):
        for n in (4, 1000):
            src = SEARCH.replace("1000", str(n))
            for compact in (False, True):
                pair = [bundle([(3, src)], decode_first=True, compact_predicates=compact,
                               prefix_loops=flag, **OPTIONS) for flag in (False, True)]
                for slots, target, pos, error in (
                    (bytes(n), 0, None, 704), (b"\1"+bytes(n-2)+b"\1", 1, 0, None),
                    (bytes(n-1)+b"\1", 1, n-1, None), (b"\0\0\2"+bytes(n-3), 2, 2, None),
                    (b"\0\xff"+bytes(n-2), 255, None, 703),
                    (b"\0\2", 2, 1, None), (b"\0\2", 3, None, 13),
                ):
                    expected = error if error else pack("<Q", pos)+slots
                    self.compare(pair, bytes([3, target]), b"\xab"*8+slots, expected,
                                 pos is not None and pos < n-1)

    def test_budget_exhaustion_is_a_distinct_outcome(self):
        data, initial = word(TOP)+pack("<QQ", 7, 0), bytes(range(24))
        (old, before), (new, after) = [execute(im, data, initial) for im in images(capacity(65535))]
        self.assertIn("ProgramFailedToComplete", old[0])
        self.assertEqual((before, old[1]), (200000, initial))
        self.assertEqual(new[:2], (None, initial))
        self.assertLess(after, before)

    @unittest.skipUnless(find_spec("z3"), "install z3-solver")
    def test_inner_exit_cannot_skip_a_later_account(self):
        from test_compact_families import (Account, AccountMeta, FailedTransactionMetadata,
                                           Instruction, Keypair, Pubkey, Transaction)
        from tools.check_bundle import check_bundle

        routes = [(3, GROUP)]
        payer, ledger = [Keypair.from_seed(bytes([k])*32) for k in (33, 34)]
        program, a, b = [Pubkey.from_bytes(bytes([k])*32) for k in (35, 36, 37)]
        metas = [AccountMeta(k, k == ledger.pubkey(), True) for k in (ledger.pubkey(), a, b)]
        ix = Instruction(program, b"\3", metas)
        initial = pack("<Q", 41)+bytes(range(8))
        controls = {}
        for prefix, packed in ((False, False), (True, False), (False, True), (True, True)):
            opts = dict(typed_ranges=True, register_alloc=True, decode_first=True,
                        compact_predicates=True, prefix_loops=prefix, packed_loads=packed)
            image = bundle(routes, **opts)
            report = check_bundle(routes, image, reads=True, **opts)["handlers"][0]
            self.assertTrue(report["group_passes"][0]["validate"])
            self.assertEqual(report["scalar_reads"][0]["kind"], "guarded")
            for last, error in ((b"\6\0", None), (b"\2", 6), (b"\x82\0", 710)):
                vm = LiteSVM()
                vm.add_program(program, image)
                vm.airdrop(payer.pubkey(), 10**9)
                for key, data in ((ledger.pubkey(), initial), (a, b"\1\0"), (b, last)):
                    vm.set_account(key, Account(10**8, data, program))
                tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer, ledger], vm.latest_blockhash())
                result = vm.send_transaction(tx)
                self.assertEqual(isinstance(result, FailedTransactionMetadata), bool(error))
                if error:
                    self.assertIn(f"Custom({error})", str(result.err()))
                self.assertEqual(vm.get_account(a).data, b"\1\0")
                self.assertEqual(vm.get_account(b).data, last)
                self.assertEqual(vm.get_account(ledger.pubkey()).data,
                                 initial if error else pack("<Q", 48)+bytes(range(8)))
                cu = (result.meta() if error else result).compute_units_consumed()
                if prefix or packed:
                    self.assertLess(cu, controls[last])
                else:
                    controls[last] = cu
