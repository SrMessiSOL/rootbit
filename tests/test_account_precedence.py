"""An independent telemetry contract for local account error precedence."""

from importlib.util import find_spec
from struct import pack
import unittest
from unittest.mock import patch

from rb.compiler import Compiler
from rb.dispatch import bundle
from tools.check_bundle import check_bundle
from tools.check_writes import decode

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.system_program import ID as SYSTEM
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import (
        InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError,
    )
except ImportError:
    LiteSVM = None


SOURCE = """program telemetry
checked integers
input tag:u8 offset:u64
account observer signer
account sensor owned reading:u64
account meter mut owned total:u64
let sample:u64 = load64(sensor, offset)
meter.total = meter.total + sample
require meter.total <= 10 else 71
accept
"""
RAW = SOURCE.replace("sensor owned reading:u64", "sensor owned").replace(
    "let sample", "require sensor.size == 8 else 60\nlet sample")
REWARD = SOURCE.replace("account observer signer", """account observer signer mut
callee system "11111111111111111111111111111111"
account recipient mut""").replace("accept", """invoke(system, [write_sign(observer), write(recipient)], [u8(2), u8(0), u8(0), u8(0), u64(1)])
accept""")
OWNER, SIZE = "IllegalOwner", "InvalidAccountData"
ERRORS = {
    "owner.sensor": OWNER, "owner.meter": OWNER,
    "size.sensor": SIZE, "size.meter": SIZE, "custom.60": SIZE,
    "alias": 61, "mut.meter": 67, "signer.observer": "MissingRequiredSignature",
    "instruction": "InvalidInstructionData", "accounts": "NotEnoughAccountKeys",
}
STRICT = dict(decode_first=True, errors=ERRORS)
TAIL = dict(STRICT, compact_scan=True, long_dispatch=True, allow_extra_accounts=True,
            allow_trailing_input=True, typed_ranges=True, register_alloc=True)
WIRE = pack("<BQ", 3, 0)
CERTS = SOURCE.replace("reading:u64", "reading:u64 station:pubkey").replace(
    "let sample", """account certificates remaining lookup 8
lookup certificate = certificates[sensor.station] size 8 else 64
    require load64(certificate, 0) == 1 else 65
endlookup
let sample""")


def expanded(extra, enabled):
    errors, declarations = ERRORS.copy(), []
    for i in range(extra):
        declarations.append(f"account spare{i} owned reading:u64\n")
        errors[f"owner.spare{i}"], errors[f"size.spare{i}"] = OWNER, SIZE
    source = SOURCE.replace("let sample", "".join(declarations) + "let sample")
    return bundle([(3, source)], decode_first=True, errors=errors, owner_before_size=enabled)


class Policy(unittest.TestCase):
    def test_requires_explicit_decode_boundary(self):
        for options in (dict(owner_before_size=True), dict(decode_first=True, owner_before_size=1)):
            with self.assertRaisesRegex(ValueError, "owner_before_size requires decode_first"):
                bundle([(3, SOURCE)], **options)
        routes = [(3, SOURCE)]
        self.assertEqual(bundle(routes, **STRICT), bundle(routes, **STRICT, owner_before_size=False))

    @unittest.skipUnless(find_spec("z3"), "install z3-solver")
    def test_linked_bounds_and_lookup_count_prefix(self):
        routes = [(3, SOURCE)]
        for options in (STRICT, TAIL):
            image = bundle(routes, **options, owner_before_size=True)
            check_bundle(routes, image, reads=True, **options, owner_before_size=True)
        routes = [(3, CERTS)]
        options = dict(STRICT, owner_before_size=True, typed_ranges=True, register_alloc=True)
        image = bundle(routes, **options)
        handler, = check_bundle(routes, image, reads=True, **options)["handlers"]
        self.assertEqual(handler["lookups"][0]["capacity"], 8)
        # The arity limit is still inspected directly. PID address formation falls
        # outside this proof and must match the original link recipe.
        code = decode(image)[handler["start"]:][:handler["size"]]
        address = code.index((0x0f, 5, 3, 0, 0))
        self.assertNotIn((0x7b, 10, 3, -8, 0), code[:address])
        for offset, mask, message in ((2*8+4, 1, "unexpected instruction"),
                                      (address*8+1, 16, "image differs from link recipe")):
            changed = bytearray(image)
            changed[120 + handler["start"]*8 + offset] ^= mask
            with self.assertRaisesRegex(ValueError, message):
                check_bundle(routes, bytes(changed), reads=True, **options)

    def test_no_code_for_identical_errors_or_unsized_reads(self):
        same = dict(STRICT, errors={**ERRORS, "size.sensor": OWNER, "size.meter": OWNER})
        prefix = SOURCE.replace("owned ", "owned prefix ")
        for source, options in ((SOURCE, same), (prefix, same),
                                (RAW, dict(STRICT, errors={**ERRORS, "size.meter": OWNER}))):
            routes = [(3, source)]
            self.assertEqual(bundle(routes, **options),
                             bundle(routes, **options, owner_before_size=True))


@unittest.skipIf(LiteSVM is None, "solders required")
class OnChainPrecedence(unittest.TestCase):
    def submit(self, image, error, *, sensor_size=8, meter_size=8, foreign=None,
               writable=True, signed=True, alias=False, incomplete=False, first=False,
               tail=False, data=WIRE, reward=None, extra=0):
        vm = LiteSVM()
        payer, observer = [Keypair.from_seed(bytes([i]) * 32) for i in (181, 182)]
        pid, sensor, meter, good, unused = [Pubkey.from_bytes(bytes([i]) * 32)
                                            for i in range(183, 188)]
        vm.add_program(pid, image)
        owner = bytearray(bytes(pid))
        if foreign is not None:
            owner[foreign] ^= 1
        for key in (payer.pubkey(), observer.pubkey(), unused):
            vm.set_account(key, Account(10**8, b"", SYSTEM))
        for key, size, value in ((sensor, sensor_size, 5), (meter, meter_size, 3), (good, 8, 5)):
            if size is not None:
                payload = pack("<Q", value)[:size].ljust(size, b"\0")
                authority = Pubkey.from_bytes(bytes(owner)) if key == sensor else pid
                vm.set_account(key, Account(10**8, payload, authority))
        roles = [AccountMeta(observer.pubkey(), signed, reward is not None),
                 AccountMeta(observer.pubkey() if alias else sensor, False, False)]
        if reward is not None:
            roles[1:1] = [AccountMeta(SYSTEM, False, False), AccountMeta(unused, False, reward)]
        if not incomplete:
            roles.append(AccountMeta(meter, False, writable))
        spares = [Pubkey.from_bytes(bytes([20+i]) * 32) for i in range(extra)]
        for key in spares:
            vm.set_account(key, Account(10**8, bytes(8), pid))
            roles.append(AccountMeta(key, False, False))
        if tail:
            roles.extend([AccountMeta(unused, False, False), roles[0]])
            data += b"\0" * 9
        instructions = []
        if first:
            instructions.append(Instruction(pid, WIRE, [roles[0], AccountMeta(good, False, False), roles[2]]))
        instructions.append(Instruction(pid, data, roles))
        signers = [payer, observer] if signed else [payer]
        tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(), signers, vm.latest_blockhash())
        before = {k: vm.get_account(k) for k in (observer.pubkey(), sensor, meter, good, unused, *spares)}
        receipt = vm.send_transaction(tx)
        failed = isinstance(receipt, FailedTransactionMetadata)
        if error is None:
            self.assertFalse(failed, receipt)
            before[meter] = Account(10**8, pack("<Q", 8), pid)
            if reward:
                before[observer.pubkey()] = Account(10**8-1, b"", SYSTEM)
                before[unused] = Account(10**8+1, b"", SYSTEM)
        else:
            self.assertTrue(failed)
            expected = (InstructionErrorCustom(error) if type(error) is int
                        else getattr(InstructionErrorFieldless, error))
            self.assertEqual(receipt.err(), TransactionErrorInstructionError(int(first), expected))
        meta = receipt.meta() if failed else receipt
        self.assertEqual(sum(map(len, meta.inner_instructions())), int(bool(reward) and not failed))
        self.assertEqual(vm.get_balance(payer.pubkey()), 10**8 - meta.fee())
        self.assertEqual({k: vm.get_account(k) for k in before}, before)
        return meta.compute_units_consumed()

    def test_conflict_is_local_to_the_current_record(self):
        for enabled in (False, True):
            conflict = OWNER if enabled else SIZE
            image = bundle([(3, SOURCE)], **STRICT, owner_before_size=enabled)
            cases = [
                (None, {}), (conflict, dict(sensor_size=None)),
                (conflict, dict(meter_size=None)), (conflict, dict(sensor_size=None, first=True)),
                (SIZE, dict(sensor_size=7)), (SIZE, dict(meter_size=9)),
                (OWNER, dict(foreign=31)), (67, dict(foreign=31, writable=False)),
                (67, dict(meter_size=None, writable=False)),
                (conflict, dict(sensor_size=None, writable=False)),
                (61, dict(alias=True, writable=False)),
                ("MissingRequiredSignature", dict(sensor_size=None, signed=False)),
                ("NotEnoughAccountKeys", dict(sensor_size=None, incomplete=True)),
                ("InvalidInstructionData", dict(sensor_size=None, data=WIRE[:-1])),
            ]
            for word in range(4):
                cases.append((conflict, dict(sensor_size=(0, 7, 9, 17)[word], foreign=word*8+7)))
            for expected, arguments in cases:
                with self.subTest(enabled=enabled, **arguments):
                    self.submit(image, expected, **arguments)

    def test_short_prefix_conflicts_and_longer_records(self):
        for role in ("sensor", "meter"):
            declaration = "sensor owned" if role == "sensor" else "meter mut owned"
            source = SOURCE.replace(declaration, declaration + " prefix")
            for enabled in (False, True):
                image = bundle([(3, source)], **STRICT, owner_before_size=enabled)
                self.submit(image, OWNER if enabled else SIZE, **{role + "_size": None})
                self.submit(image, SIZE, **{role + "_size": 7})
                if role == "sensor":
                    self.submit(image, None, sensor_size=17)
                    self.submit(image, OWNER, sensor_size=17, foreign=30)

    def test_raw_size_check_runs_too_late(self):
        raw = bundle([(3, RAW)], **STRICT)
        self.submit(raw, OWNER, sensor_size=None)
        self.submit(raw, 67, sensor_size=None, writable=False)

    def test_tail_and_distinct_custom_mappings(self):
        errors = {**ERRORS, "owner.meter": 0, "size.meter": 78}
        image = bundle([(3, SOURCE)], **dict(TAIL, errors=errors), owner_before_size=True)
        self.submit(image, None, tail=True)
        self.submit(image, OWNER, tail=True, sensor_size=None)
        self.submit(image, SIZE, tail=True, sensor_size=0)
        self.submit(image, 0, tail=True, meter_size=None)
        self.submit(image, 78, tail=True, meter_size=17)

    def test_wire_length_survives_exact_extensible_and_long_dispatch(self):
        # A correctly owned short record distinguishes the real PID from
        # the bytes at a fixed offset into an extended instruction.
        for keep_width in (False, True):
            for long_dispatch in (False, True):
                options = dict(STRICT, typed_ranges=keep_width, register_alloc=True,
                               long_dispatch=long_dispatch, allow_trailing_input=True,
                               owner_before_size=True)
                image = bundle([(3, SOURCE)], **options)
                with patch.object(Compiler, "wire_live", return_value=False):
                    fallback = bundle([(3, SOURCE)], **options)
                self.assertLess(len(image), len(fallback))
                for suffix in (b"", b"x", bytes(range(97))):
                    for status, size in ((None, 8), (SIZE, 7), (OWNER, None)):
                        args = dict(data=WIRE + suffix, sensor_size=size)
                        self.assertLess(self.submit(image, status, **args),
                                        self.submit(fallback, status, **args))

    def test_lookup_layout_and_multiple_error_paths(self):
        certs = bundle([(3, CERTS)], **STRICT, owner_before_size=True)
        self.submit(certs, OWNER, sensor_size=None)
        self.submit(certs, SIZE, sensor_size=39)
        self.submit(certs, 64, sensor_size=40)
        # One cold path can reuse the inputs. The second encounters the
        # first block's register definitions and must retain the save.
        options = dict(STRICT, errors={**ERRORS, "owner.meter": 84})
        image = bundle([(3, SOURCE)], **options, owner_before_size=True)
        self.submit(image, OWNER, sensor_size=None)
        self.submit(image, 84, meter_size=None)
        self.submit(image, SIZE, meter_size=9)

    def test_static_callee_and_cpi_permissions(self):
        # The callee check overwrites r3 before the invalid sensor is reached.
        for enabled in (False, True):
            image = bundle([(3, REWARD)], **STRICT, owner_before_size=enabled)
            if enabled:
                with patch.object(Compiler, "wire_live", return_value=False):
                    self.assertEqual(image, bundle([(3, REWARD)], **STRICT, owner_before_size=True))
            self.submit(image, None, reward=True)
            self.submit(image, 4, reward=False)
            self.submit(image, 4, reward=False, sensor_size=None)
            self.submit(image, OWNER if enabled else SIZE, reward=True, sensor_size=None)

    def test_failure_path_is_shared_across_equal_mappings(self):
        costs = []
        for extra in (0, 5, 29):
            old, new = (expanded(extra, flag) for flag in (False, True))
            success = self.submit(new, None, extra=extra) - self.submit(old, None, extra=extra)
            reject = (self.submit(new, OWNER, extra=extra, sensor_size=None)
                      - self.submit(old, SIZE, extra=extra, sensor_size=None))
            costs.append((len(new)-len(old), success, reject))
        self.assertEqual(costs, [(112, 0, 4)] * 3)
        with self.assertRaisesRegex(ValueError, "at most 32 accounts"):
            expanded(30, True)
