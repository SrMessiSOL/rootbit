"""Repair-shop dispatch contract, disconnected from protocol replays."""

from hashlib import sha256
from struct import pack
import unittest

from rb.dispatch import bundle

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.system_program import ID as SYSTEM
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


FINISH = """program complete
checked integers
input tag:u8 count:u64
account tech signer
account shop mut owned done:u64 quota:u64
shop.done = shop.done + count
require shop.done <= shop.quota else 72
accept
"""
SET = """program change
checked integers
input tag:u8 limit:u8
account shop signer mut owned done:u64 quota:u64
shop.quota = u64(limit)
accept
"""
ACK = FINISH.replace("program complete", "program receipt").replace(
    "shop.done =", "account receipt alias shop\nshop.done ="
)
ROUTES = [(11, FINISH), (12, SET), (13, ACK)]
ERR = {
    "instruction": "InvalidInstructionData",
    "accounts": "NotEnoughAccountKeys",
    "alias": 61, "signer.tech": 62, "mut.shop": 63,
    "owner.shop": "IncorrectProgramId", "size.shop": 65, "signer.shop": 66,
}
JOB = pack("<BQ", 11, 2)
QUOTA = bytes([12, 17])
RECEIPT = pack("<BQ", 13, 2)


class DispatchEnvelope(unittest.TestCase):
    def test_compact_scan_policy(self):
        with self.assertRaisesRegex(ValueError, "compact scan"):
            bundle(ROUTES, compact_scan=True)
        with self.assertRaisesRegex(ValueError, "compact scan"):
            bundle(ROUTES, decode_first=True, compact_scan=1)
        self.assertEqual(bundle(ROUTES, decode_first=True),
                         bundle(ROUTES, decode_first=True, compact_scan=False))
        for alias, saved in ((61, 16), (0, 24), ("IllegalOwner", 24)):
            options = dict(decode_first=True, errors={**ERR, "alias": alias})
            self.assertEqual(len(bundle(ROUTES, **options))
                             - len(bundle(ROUTES, compact_scan=True, **options)), saved)

    def test_local_error_contract(self):
        for name in ("mut.missing", "mut.tech", "signer.shop", "alias.tech.shop", "alias.shop.missing"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                bundle(ROUTES, decode_first=True, handler_errors={FINISH: {name: 71}})
        self.assertEqual(bundle(ROUTES), bundle(ROUTES, handler_errors={}, long_dispatch=False))
        for options in (dict(long_dispatch=1), dict(handler_errors={SET: {"custom.72": -1}}),
                        dict(handler_errors={FINISH + " ": {"custom.72": 71}}),
                        dict(handler_errors={FINISH: {"alias": 71}}),
                        dict(handler_errors={FINISH: {"accounts": 71}})):
            with self.subTest(options=options), self.assertRaises(ValueError):
                bundle(ROUTES, **options)

    def test_invalid_role_pair(self):
        for previous in ("shop", "unknown", "tech.other", ""):
            with self.assertRaisesRegex(ValueError, "alias pair"):
                bundle(ROUTES, decode_first=True, errors={"alias.shop." + previous: 71})
        with self.assertRaisesRegex(ValueError, "decode_first"):
            bundle(ROUTES, errors={"alias.shop.tech": 71})

    def test_trailing_policy_contract(self):
        for options in (dict(trailing_inputs=FINISH), dict(trailing_inputs={FINISH}),
                        dict(trailing_inputs={FINISH}, decode_first=True, wire_variants=True),
                        dict(trailing_inputs={SET}, decode_first=True, allow_trailing_input=True),
                        dict(trailing_inputs={"missing"}, decode_first=True),
                        dict(errors={"target.shop": "IncorrectProgramId"})):
            with self.subTest(options=options), self.assertRaises(ValueError):
                bundle(ROUTES, **options)
        with self.assertRaisesRegex(ValueError, "ambiguous trailing"):
            bundle([(11, FINISH), (11, ACK)], decode_first=True, trailing_inputs={FINISH})

    def test_timestamp_types(self):
        for declaration in ("let when:u64 = clock_unix_timestamp()",
                            "let when:i64 = clock_unix_timestamp(0)"):
            with self.assertRaisesRegex(ValueError, "expected entry clock_unix_timestamp"):
                bundle([(11, FINISH.replace("accept", declaration + "\naccept"))])

    def test_exact_variant_contract(self):
        self.assertEqual(bundle(ROUTES, decode_first=True),
                         bundle(ROUTES, decode_first=True, wire_variants=True))
        for options in (dict(wire_variants=True), dict(wire_variants=1, decode_first=True),
                        dict(wire_variants=True, decode_first=True, allow_trailing_input=True)):
            with self.assertRaisesRegex(ValueError, "exact input sizes"):
                bundle(ROUTES, **options)
        with self.assertRaisesRegex(ValueError, "ambiguous selector and arity"):
            bundle([(11, FINISH), (11, SET), (11, FINISH.replace("complete", "again"))],
                   decode_first=True, wire_variants=True)

    def test_options(self):
        self.assertEqual(bundle(ROUTES), bundle(ROUTES, decode_first=False, allow_extra_accounts=False))
        for options in (
            {"decode_first": 1}, {"decode_first": "yes"}, {"allow_extra_accounts": True},
            {"decode_first": True, "allow_extra_accounts": 1},
            {"errors": {"accounts": "NotAnError"}},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                bundle(ROUTES, **options)

    def test_frozen_default_bytes(self):
        # Compare only options that existed in C12, before named envelope errors.
        errors = {key: value for key, value in ERR.items() if key not in ("instruction", "accounts")}
        digest = sha256(bundle(ROUTES, errors=errors)).hexdigest()
        self.assertEqual(digest, "2a8ad179851c3a7c8ca73cae7c5dbfd4938486cb904491abbb5d791703576dd9")

    def test_ambiguity(self):
        for routes in (
            [(11, FINISH), (11, SET)], [((12, 17), SET)], [(11, FINISH), (11, FINISH)],
        ):
            with self.subTest(tags=[tag for tag, _ in routes]), self.assertRaises(ValueError):
                bundle(routes, decode_first=True)
        variadic = FINISH.replace("shop.done =", "account rest remaining readonly 3\nshop.done =")
        with self.assertRaisesRegex(ValueError, "fixed declared accounts"):
            bundle([(11, variadic)], decode_first=True)


@unittest.skipIf(LiteSVM is None, "solders required")
class OnChainEnvelope(unittest.TestCase):
    def test_immutable_width_survives_tags_and_variants(self):
        from test_compact_families import execute
        short = SET
        wide = SET.replace("limit:u8", "limit:u64").replace("u64(limit)", "limit")
        routes = [(1, short), (5, short), (5, wide), (9, wide)]
        builds = [bundle(routes, decode_first=True, wire_variants=True, typed_ranges=t)
                  for t in (False, True)]
        self.assertLess(len(builds[1]), len(builds[0]))
        initial = pack("<QQ", 19, 7)
        for data, valid in ((b"", False), (bytes([10]), False), (bytes([1, 8]), True),
                            (bytes([5, 8]), True), (bytes([5, 8, 0]), False),
                            (pack("<BQ", 5, 8), True), (pack("<BQ", 9, 8), True),
                            (bytes([9, 8]), False)):
            (old, cu), (new, after) = [execute(image, data, initial) for image in builds]
            self.assertEqual(old, new)
            self.assertEqual(new[0] is None, valid)
            self.assertEqual(new[1], pack("<QQ", 19, 8) if valid else initial)
            self.assertLessEqual(after, cu)
            if data and data[0] in (1, 5, 9):
                self.assertLess(after, cu)

    def test_distant_reports(self):
        # Distinct departments use the same report layout, with their own
        # codes. Crossing 32K instructions forces a real long call.
        update = "shop.done = shop.done + count"
        reports = [FINISH.replace("program complete", f"program station{i}").replace(
            update, "\n".join([update] * 96)) for i in range(44)]
        routes = [(i + 30, s) for i, s in enumerate(reports)] + [(11, FINISH), (11, ACK)]
        with self.assertRaisesRegex(ValueError, "signed 16-bit reach"):
            bundle(routes, decode_first=True)
        local = {reports[0]: {"custom.72": 0}, ACK: {"custom.72": 71}}
        code = bundle(routes, decode_first=True, long_dispatch=True, handler_errors=local,
                      errors={**ERR, "custom.72": 70})
        self.assertGreater(len(code), 120 + 32768 * 8)
        self.check_call(code, pack("<BQ", 30, 1), "TS", 0)
        self.check_call(code, pack("<BQ", 73, 1), "TS", 70)
        self.check_call(code, JOB, "TS")
        self.check_call(code, JOB, "TSS")
        self.check_call(code, pack("<BQ", 11, 9), "TS", 70)
        self.check_call(code, pack("<BQ", 11, 9), "TSS", 71)
        self.check_call(code, JOB, "TSX", 61)
        self.check_call(code, JOB[:-1], "", "InvalidInstructionData")

    def test_depot_timestamp(self):
        from solders.clock import Clock
        stamp = """program depot
checked integers
input tag:u8 hint:i64
account receipt mut owned slot:u64 received:i64
receipt.received = clock_unix_timestamp()
receipt.slot = clock_slot()
require receipt.received == clock_unix_timestamp() else 74
accept
"""
        for include_slot in (True, False):
            handler = stamp if include_slot else stamp.replace("receipt.slot = clock_slot()", "")
            code = bundle([(1, handler)])
            self.assertEqual(code[120::8].count(0x85), 1)
            for when in (-(1 << 63), -1, 0, 1738265400, (1 << 63) - 1):
                pid, key = (Pubkey.from_bytes(bytes([i]) * 32) for i in (151, 152))
                payer = Keypair.from_seed(bytes([153]) * 32)
                vm = LiteSVM()
                vm.add_program(pid, code)
                vm.set_clock(Clock(811, 91, 12, 94, when))
                vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))
                vm.set_account(key, Account(10**8, bytes(16), pid))
                ix = Instruction(pid, pack("<Bq", 1, 557), [AccountMeta(key, False, True)])
                tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
                result = vm.send_transaction(tx)
                self.assertNotIsInstance(result, FailedTransactionMetadata)
                self.assertEqual(vm.get_account(key).data, pack("<Qq", 811 if include_slot else 0, when))

    @classmethod
    def setUpClass(cls):
        cls.legacy = bundle(ROUTES, errors=ERR)
        cls.strict = bundle(ROUTES, errors=ERR, decode_first=True)
        cls.extra = bundle(ROUTES, errors=ERR, decode_first=True, allow_extra_accounts=True)
        cls.trailing = bundle(ROUTES, errors=ERR, decode_first=True, allow_trailing_input=True)
        cls.legacy_trailing = bundle(ROUTES, errors=ERR, allow_trailing_input=True)
        cls.both = bundle(ROUTES, errors=ERR, decode_first=True, allow_extra_accounts=True,
                          allow_trailing_input=True)

    def check_call(self, code, message, roles, error=None, *, expected=(5, 10), flags=""):
        # T technician, S shop, X/Y untouched odd-sized trailing accounts.
        with self.subTest(data=message, roles=roles, flags=flags, size=len(code)):
            vm = LiteSVM()
            pid = Pubkey.from_bytes(bytes([170]) * 32)
            payer, tech, shop = [Keypair.from_seed(bytes([i]) * 32) for i in (161, 162, 163)]
            keys = {"S": shop.pubkey(), "T": tech.pubkey(),
                    "X": Pubkey.from_bytes(bytes([164]) * 32), "Y": Pubkey.from_bytes(bytes([165]) * 32)}
            vm.add_program(pid, code)
            amount = 10**8
            vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))
            owner = SYSTEM if "foreign" in flags else pid
            data = b"wrong" if "size" in flags else pack("<QQ", 3, 10)
            before = {"T": Account(amount, b"", SYSTEM), "S": Account(amount, data, owner),
                      "X": Account(amount, b"odd", pid), "Y": Account(amount, bytes(19), pid)}
            for role, account in before.items():
                vm.set_account(keys[role], account)
            signers = [payer]
            if "unsigned" not in flags:
                if "T" in roles:
                    signers.append(tech)
                if roles.startswith("S"):
                    signers.append(shop)
            signed = {s.pubkey() for s in signers}
            metas = [
                AccountMeta(keys[r], keys[r] in signed, r == "S" and "readonly" not in flags)
                for r in roles
            ]
            tx = Transaction.new_signed_with_payer(
                [Instruction(pid, message, metas)], payer.pubkey(), signers, vm.latest_blockhash(),
            )
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            meta = result.meta() if failed else result
            self.assertEqual(vm.get_account(payer.pubkey()).lamports, 10**9 - meta.fee())
            self.assertFalse(any(meta.inner_instructions()))
            if error is None:
                self.assertFalse(failed, str(result.err()) if failed else "")
                before["S"] = Account(amount, pack("<QQ", *expected), pid)
            else:
                self.assertTrue(failed)
                reason = f"Custom({error})" if isinstance(error, int) else error
                self.assertIn(reason, str(result.err()))
            for role, account in before.items():
                self.assertEqual(vm.get_account(keys[role]), account)
            return meta.compute_units_consumed()

    def test_compact_scan_cost_and_precedence(self):
        # Count distinct records separately from duplicate ABI words.
        for ranged, long in ((False, False), (True, True)):
            options = dict(decode_first=True, typed_ranges=ranged, long_dispatch=long,
                           errors={**ERR, "alias.shop.tech": 71}, allow_extra_accounts=True)
            images = [bundle(ROUTES, compact_scan=use, **options) for use in (False, True)]
            self.assertLess(len(images[1]), len(images[0]))
            for data, roles, error, flags in (
                    (b"", "", "InvalidInstructionData", ""),
                    (JOB, "", "NotEnoughAccountKeys", ""),
                    (JOB, "T", "NotEnoughAccountKeys", ""),
                    (JOB, "TS", None, ""),
                    (JOB, "TSXYX", None, ""),
                    (RECEIPT, "TSSXYXT", None, ""),
                    (JOB, "TT", 71, ""),
                    (RECEIPT, "TST", 61, ""),
                    (JOB[:-1], "TT", "InvalidInstructionData", ""),
                    (b"\xff" + JOB[1:], "TSXX", "InvalidInstructionData", "unsigned"),
                    (JOB, "TSXY", 62, "unsigned"),
                    (JOB, "TS", 63, "readonly"),
                    (JOB, "TS", 65, "size"),
                    (JOB, "TS", "IncorrectProgramId", "foreign"),
                    (pack("<BQ", 11, 9), "TSX", 72, "")):
                with self.subTest(ranged=ranged, data=data, roles=roles, flags=flags):
                    old, new = (self.check_call(im, data, roles, error, flags=flags)
                                for im in images)
                    self.assertEqual(old - new, 2 * len(set(roles)))

    def test_separate_trailing_inputs(self):
        code = bundle(ROUTES, decode_first=True, errors=ERR, trailing_inputs={FINISH})
        self.check_call(code, JOB + b"extra", "TS")
        self.check_call(code, JOB[:-1], "TS", "InvalidInstructionData")
        self.check_call(code, pack("<BB", 12, 8) + b"x", "S", "InvalidInstructionData")
        self.check_call(code, JOB + b"extra", "TS", "IncorrectProgramId", flags="foreign")

    def test_arity_selects_a_minimum_width(self):
        rules = dict(ERR, extra_accounts="InvalidArgument")
        for ranges in (False, True):
            code = bundle([(11, FINISH), (11, SET)], decode_first=True, errors=rules,
                          typed_ranges=ranges, trailing_inputs={FINISH, SET})
            self.check_call(code, JOB, "S", expected=(3, 2))
            self.check_call(code, JOB + b"more", "TS")
            self.check_call(code, JOB[:2], "TS", "InvalidInstructionData", flags="foreign")
            self.check_call(code, JOB[:1], "TSX", "InvalidArgument")
            self.check_call(code, JOB[:1], "", "NotEnoughAccountKeys")
            self.check_call(code, b"", "", "InvalidInstructionData")
        other = SET.replace("change", "change2")
        with self.assertRaisesRegex(ValueError, "ambiguous selector and arity"):
            bundle([(11, SET), (11, other)], decode_first=True, trailing_inputs={SET, other})
        with self.assertRaisesRegex(ValueError, "ambiguous trailing"):
            bundle([(11, SET), (11, FINISH)], decode_first=True, allow_extra_accounts=True,
                   trailing_inputs={SET, FINISH})

    def test_separate_excess_and_standard_statuses(self):
        rules = dict(ERR, extra_accounts="InvalidArgument")
        rules.update({"signer.tech": "MissingRequiredSignature",
                      "custom.72": "AccountAlreadyInitialized"})
        code = bundle(ROUTES, decode_first=True, errors=rules)
        self.check_call(code, JOB, "T", "NotEnoughAccountKeys")
        self.check_call(code, JOB, "TSX", "InvalidArgument")
        self.check_call(code, JOB[:-1], "TSX", "InvalidInstructionData")
        self.check_call(code, JOB, "TS", "MissingRequiredSignature", flags="unsigned")
        self.check_call(code, pack("<BQ", 11, 8), "TS", "AccountAlreadyInitialized")
        secondary = bundle(ROUTES, decode_first=True,
                           errors=dict(rules, **{"custom.72": "AccountNotRentExempt"}))
        self.check_call(secondary, pack("<BQ", 11, 8), "TS", "AccountNotRentExempt")
        self.check_call(code, JOB, "TS")
        for opt in ({}, {"decode_first": True, "allow_extra_accounts": True}):
            with self.assertRaisesRegex(ValueError, "extra_accounts"):
                bundle(ROUTES, errors=rules, **opt)

    def test_default_order_and_opt_in(self):
        self.check_call(self.legacy, JOB, "TS")
        self.check_call(self.legacy, JOB[:-1], "TS", 62, flags="unsigned")
        self.check_call(self.legacy, JOB + b"x", "TS", "InvalidInstructionData")
        self.check_call(self.legacy, JOB, "TSXY", 1)
        self.check_call(self.legacy, JOB, "", 1)
        self.check_call(self.legacy_trailing, JOB + b"x", "TS")
        self.check_call(self.legacy_trailing, JOB + b"x", "TSXY", 1)
        self.check_call(self.strict, JOB, "TS")
        self.check_call(self.strict, QUOTA, "S", expected=(3, 17))
        self.check_call(self.strict, JOB, "TSX", "NotEnoughAccountKeys")
        self.check_call(self.strict, QUOTA, "SX", "NotEnoughAccountKeys")
        self.check_call(self.extra, JOB + b"x", "TS", "InvalidInstructionData")
        self.check_call(self.trailing, JOB + b"x", "TS")
        self.check_call(self.trailing, JOB, "TSX", "NotEnoughAccountKeys")
        self.check_call(self.both, QUOTA + b"trailer", "SXXY", expected=(3, 17))
        self.check_call(self.both, JOB + b"trailer", "TSXYTXS")
        self.check_call(self.both, JOB[:-1], "TSXY", "InvalidInstructionData")

    def test_decode_precedes_arity_and_permissions(self):
        for code in self.strict, self.extra:
            for msg in (b"", b"\xff", JOB[:-1], JOB + b"+", QUOTA[:1], QUOTA + b"x"):
                for roles in ("", "T", "TS", "TT", "TSX"):
                    self.check_call(code, msg, roles, "InvalidInstructionData",
                                    flags="unsigned readonly foreign size")
            for msg, roles in ((JOB, ""), (JOB, "T"), (QUOTA, ""), (RECEIPT, "TS")):
                self.check_call(code, msg, roles, "NotEnoughAccountKeys", flags="unsigned")
            for msg, roles, reason in ((JOB, "TS", 62), (QUOTA, "S", 66)):
                self.check_call(code, msg, roles, reason, flags="unsigned readonly foreign size")
                self.check_call(code, msg, roles, 63, flags="readonly foreign size")
                self.check_call(code, msg, roles, 65, flags="foreign size")
                self.check_call(code, msg, roles, "IncorrectProgramId", flags="foreign")

    def test_optional_receipt_dispatch(self):
        # A trailing account cannot bypass the more specific receipt validation.
        receipt = ACK.replace("shop.done + count", "shop.done + count + 1")
        for variants in ([(11, FINISH), (11, receipt)], [(11, receipt), (11, FINISH)]):
            for extra in (False, True):
                code = bundle(variants, errors=ERR, decode_first=True, allow_extra_accounts=extra)
                self.check_call(code, JOB, "TS")
                self.check_call(code, JOB, "TSS", expected=(6, 10))
                self.check_call(code, JOB, "TSX", 61)
                self.check_call(code, JOB, "T", "NotEnoughAccountKeys")
                self.check_call(code, JOB[:-1], "T", "InvalidInstructionData")
                if extra:
                    self.check_call(code, JOB, "TSSX", expected=(6, 10))
                    self.check_call(code, JOB, "TSXY", 61)
                else:
                    self.check_call(code, JOB, "TSSX", "NotEnoughAccountKeys")
        with self.assertRaisesRegex(ValueError, "ambiguous selector and arity"):
            bundle([(11, FINISH), (11, FINISH.replace("complete", "second"))], decode_first=True)

    def test_wire_variants(self):
        compact = FINISH.replace("count:u64", "count:u8").replace(
            "shop.done + count", "shop.done + u64(count) + 1")
        routes = [(11, compact), (11, ACK), (11, FINISH), (12, SET)]
        short = bytes([11, 2])
        for order in (routes, routes[::-1]):
            for extra in (True, False):
                code = bundle(order, decode_first=True, wire_variants=True,
                              allow_extra_accounts=extra, errors=ERR)
                self.check_call(code, short, "TS", expected=(6, 10))
                self.check_call(code, JOB, "TS")
                self.check_call(code, JOB, "TSS")
                self.check_call(code, JOB, "TSX", 61)
                self.check_call(code, QUOTA, "S", expected=(3, 17))
                self.check_call(code, short, "T", "NotEnoughAccountKeys")
                self.check_call(code, short, "TS", 62, flags="unsigned")
                self.check_call(code, bytes([11, 7]), "TS", 72)
                if extra:
                    self.check_call(code, short, "TSX", expected=(6, 10))
                else:
                    self.check_call(code, short, "TSX", "NotEnoughAccountKeys")
                for width in (0, 1, 3, 8, 10):
                    self.check_call(code, (JOB + b"+")[:width], "", "InvalidInstructionData")

    def test_role_pair_error(self):
        code = bundle(ROUTES, decode_first=True, errors={**ERR, "alias.shop.tech": 71})
        self.check_call(code, JOB, "TT", 71)
        self.check_call(code, JOB, "TS")
        self.check_call(code, RECEIPT, "TTT", 71)
        self.check_call(code, RECEIPT, "TST", 61)
        self.check_call(code, RECEIPT, "TSS")
        self.check_call(code, JOB[:-1], "TT", "InvalidInstructionData")

    def test_handler_permissions_do_not_leak_between_operations(self):
        local = {FINISH: {"mut.shop": 82, "signer.tech": 83, "alias.shop.tech": 84}}
        for global_errors, other_alias in ((ERR, 61), ({**ERR, "alias.shop.tech": 85}, 85)):
            code = bundle(ROUTES, decode_first=True, errors=global_errors, handler_errors=local)
            self.check_call(code, JOB, "TS", 82, flags="readonly")
            self.check_call(code, JOB, "TS", 83, flags="unsigned")
            self.check_call(code, JOB, "TT", 84)
            self.check_call(code, RECEIPT, "TSS", 63, flags="readonly")
            self.check_call(code, RECEIPT, "TSS", 62, flags="unsigned")
            self.check_call(code, RECEIPT, "TTT", other_alias)
            self.check_call(code, JOB, "TS")
            self.check_call(code, RECEIPT, "TSS")

    def test_tail_and_aliases(self):
        for code in self.strict, self.extra:
            self.check_call(code, JOB, "TT", 61)
            self.check_call(code, RECEIPT, "TSS")
            self.check_call(code, RECEIPT, "TST", 61)
            self.check_call(code, RECEIPT, "TSX", 61)
        for tail in ("T", "S", "X", "XX", "XY", "XTYXYS", "YXSX"):
            self.check_call(self.extra, JOB, "TS" + tail)
            self.check_call(self.extra, RECEIPT, "TSS" + tail)
            self.check_call(self.extra, QUOTA, "S" + tail, expected=(3, 17))
        self.check_call(self.extra, JOB, "TTS", 61)
        self.check_call(self.extra, RECEIPT, "TSXS", 61)
        self.check_call(self.extra, JOB, "TSS", 62, flags="unsigned")
        self.check_call(self.extra, JOB, "TSX", 63, flags="readonly")
        self.check_call(self.extra, pack("<BQ", 11, 9), "TSYX", 72)


if __name__ == "__main__":
    unittest.main()
