"""One parcel depot binary must handle different numbers of packed lockers."""

import struct
import unittest

from rb import ir
from rb.compiler import compile_program

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ModuleNotFoundError:
    LiteSVM = None


DEPOT = """program delivery
checked integers
record Parcel serial:u64 grams:u64 zone:u16 status:u8
input position:u64 serial:u64 grams:u64 zone:u16
account depot mut owned prefix branch:u32 revision:u64 paused:u8
account policy owned branch:u32 max_grams:u64
require depot.branch == policy.branch else 71
require depot.paused == 0 else 72
var chosen:u64 = position
view mut locker = tail(depot)[chosen] as Parcel
    chosen = 0
    require locker.status == 0 else 73
    locker.serial = serial
    locker.grams = grams
    locker.zone = zone
    locker.status = 1
endview
depot.revision = depot.revision + 1
view receipt = tail(depot)[position] as Parcel
    require receipt.serial == serial else 74
    require receipt.grams == grams else 74
    require receipt.zone == zone else 74
    require receipt.status == 1 else 74
endview
require grams <= policy.max_grams else 75
accept
"""

STAMP = """program stamp
checked integers
input offset:u64 value:u64
account depot mut owned prefix branch:u32 revision:u64 paused:u8
account policy owned branch:u32 max_grams:u64
store64(tail(depot), offset, value)
require load64(depot, offset + 13) == value else 76
accept
"""

INSPECT = """program inspect
checked integers
record Parcel serial:u64 grams:u64 zone:u16 status:u8
input position:u64
account depot owned prefix branch:u32 revision:u64 paused:u8
account policy owned branch:u32 max_grams:u64
view locker = tail(depot)[position] as Parcel
endview
accept
"""

MAX = 2**64 - 1
HEADER = struct.Struct("<IQB")
ROW = struct.Struct("<QQHB")
SITE = 0x2811419
POLICY = struct.pack("<IQ", SITE, 3000)


def compile_source(source, optimize=True):
    blob, model = ir.encode_typed(source)
    if not model.analysis.entry:
        raise AssertionError("expected a typed entry")
    return compile_program(blob, optimize=optimize)[0]


class TailRules(unittest.TestCase):
    def test_intrinsic_names_are_legal_scalar_indices(self):
        # The binding is a number. Only calls read account bytes.
        for name in ("key_at", "key_matches"):
            for region in ("depot.samples", "tail(depot)"):
                program = INSPECT.replace("position", name).replace("tail(depot)", region)
                if region == "depot.samples":
                    program = program.replace("paused:u8", "paused:u8 samples:opaque38")
                with self.subTest(name=name, region=region):
                    compile_source(program)
                    compile_source(program.replace(f"[{name}]", f"[({name}) + 0]"))
                    for call in (f"{name}(depot, 13, policy)", f"(({name}))((depot), 13, policy)"):
                        with self.assertRaisesRegex(ValueError, "capture byte offsets"):
                            compile_source(program.replace(f"[{name}]", f"[1 + {call}]"))

    def test_embedded_keys_respect_mutable_views(self):
        for predicate in ("key_at", "key_matches"):
            read = f"{predicate}(depot, 13, policy)"
            for body in (read, f"({predicate})((depot), 13, policy)"):
                with self.subTest(body=body), self.assertRaisesRegex(ValueError, "raw access"):
                    compile_source(DEPOT.replace("chosen = 0", f"require {body} == 1"))
            with self.assertRaisesRegex(ValueError, "capture byte offsets"):
                compile_source(DEPOT.replace("[chosen]", f"[{read}]"))
            # Reading another account or using the borrowed account's address is allowed.
            other = f"{predicate}(policy, 0, depot)"
            compile_source(DEPOT.replace("chosen = 0", f"require {other} == 1"))

    def test_rejected_sources(self):
        for source in (STAMP, DEPOT):
            for flags in ("owned prefix", "mut prefix", "mut owned"):
                with self.subTest(flags=flags, source=source.splitlines()[0]), self.assertRaises(ValueError):
                    compile_source(source.replace("mut owned prefix", flags))
            for target in ("tail(missing)", "tail(depot, policy)", "tail(depot.revision)"):
                with self.subTest(target=target), self.assertRaises(ValueError):
                    compile_source(source.replace("tail(depot)", target))
            with self.assertRaises(ValueError):
                compile_source(source.replace("branch:u32 revision:u64 paused:u8", ""))
        for body in (
            "store64(tail(depot), 0, 0)",
            "let x:u64 = load64(depot, 0)",
            "view other = tail(depot)[0] as Parcel\nendview",
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                compile_source(DEPOT.replace("chosen = 0", body))
        with self.assertRaises(ValueError):
            compile_source(DEPOT.replace("view mut locker", "view locker"))


@unittest.skipIf(LiteSVM is None, "solders required")
class TailVM(unittest.TestCase):
    def run_ix(self, elf, message, before, expected, *, writable=True, foreign=False, code=None):
        vm = LiteSVM()
        program, depot, policy = (Pubkey.new_unique() for _ in range(3))
        owner = Pubkey.new_unique() if foreign else program
        payer = Keypair()
        vm.add_program(program, elf)
        vm.airdrop(payer.pubkey(), 10**9)
        neighbor = Account(10**9, POLICY, program)
        vm.set_account(depot, Account(10**9, before, owner))
        vm.set_account(policy, neighbor)
        ix = Instruction(program, message, [
            AccountMeta(depot, False, writable), AccountMeta(policy, False, False)
        ])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        self.assertEqual(isinstance(result, FailedTransactionMetadata), expected is None, str(result))
        if code is not None:
            self.assertIn(f"Custom({code})", str(result.err()))
        self.assertEqual(vm.get_account(depot), Account(10**9, before if expected is None else expected, owner))
        self.assertEqual(vm.get_account(policy), neighbor)

    def test_delivery(self):
        for optimize in (True, False):
            elf = compile_source(DEPOT, optimize)
            for count, index in ((1, 0), (3, 0), (3, 1), (3, 2), (3451, 3450)):
                # Each locker is dirty, including the empty destination's old payload.
                body = ROW.pack(17, 42, 512, 0) * count
                before = HEADER.pack(SITE, 4, 0) + body
                start = ROW.size * index
                after = (HEADER.pack(SITE, 5, 0) + body[:start] + ROW.pack(MAX, 3000, 65535, 1)
                         + body[start + ROW.size:])
                message = struct.pack("<QQQH", index, MAX, 3000, 65535)
                with self.subTest(optimize=optimize, count=count, index=index):
                    self.run_ix(elf, message, before, after)
                    self.run_ix(elf, message, after, None, code=73)
                    heavy = struct.pack("<QQQH", index, MAX, 3001, 65535)
                    self.run_ix(elf, heavy, before, None, code=75)
                    self.run_ix(elf, message, HEADER.pack(SITE, MAX, 0) + body, None)

    def test_records_require_complete_suffix(self):
        head = HEADER.pack(SITE, 4, 0)
        record = ROW.pack(1, 2, 3, 0)
        for source in (DEPOT, INSPECT):
            elf = compile_source(source)
            extra = struct.pack("<QQH", 88, 900, 7) if source == DEPOT else b""
            for body, index in (
                (b"", 0), (record[:-1], 0), (record + b"x", 0),
                (record * 2, 2), (record, 2**32), (record, MAX // ROW.size + 1), (record, MAX),
            ):
                with self.subTest(index=index, length=len(body), source=source.splitlines()[0]):
                    self.run_ix(elf, struct.pack("<Q", index) + extra, head + body, None,
                                writable=source == DEPOT)
        inspect = compile_source(INSPECT)
        self.run_ix(inspect, bytes(8), head + record, head + record, writable=False)
        self.run_ix(inspect, bytes(8), head[:-1], None, writable=False)
        constant = compile_source(INSPECT.replace("[position]", "[0]"))
        self.run_ix(constant, bytes(8), head + record, head + record, writable=False)
        self.run_ix(constant, bytes(8), head, None, writable=False)
        self.run_ix(constant, bytes(8), head + record + b"x", None, writable=False)

    def test_raw_window_and_permissions(self):
        head = HEADER.pack(SITE, 4, 0)
        for layout in ("prefix", "grow"):
            elf = compile_source(STAMP.replace("owned prefix", "owned " + layout))
            for size, offset in ((8, 0), (9, 1), (19, 3), (19, 11), (65537, 65529)):
                body = b"\xa5" * size
                after = head + body[:offset] + bytes(range(8)) + body[offset + 8:]
                self.run_ix(elf, struct.pack("<Q", offset) + bytes(range(8)), head + body, after)
            for size, offset in ((0, 0), (7, 0), (8, 1), (19, 12), (19, 2**32), (19, MAX)):
                self.run_ix(elf, struct.pack("<QQ", offset, 7), head + bytes(size), None)
            self.run_ix(elf, bytes(16), head[:3], None)
            self.run_ix(elf, bytes(16), head + bytes(8), None, foreign=True, code=9)
            self.run_ix(elf, bytes(16), head + bytes(8), None, writable=False, code=4)

    def test_explicit_tail_field(self):
        fixed = STAMP.replace("paused:u8", "paused:u8 tail:opaque8").replace("tail(depot)", "depot.tail")
        elf = compile_source(fixed)
        head = HEADER.pack(SITE, 4, 0)
        before = head + bytes(8) + b"untouched"
        self.run_ix(elf, struct.pack("<QQ", 0, MAX), before, head + b"\xff" * 8 + b"untouched")
        self.run_ix(elf, struct.pack("<QQ", 1, MAX), before, None)
        # An explicit name occupies the declared eight bytes. The suffix starts after them.
        both = STAMP.replace("paused:u8", "paused:u8 tail:opaque8").replace("offset + 13", "offset + 21")
        self.run_ix(compile_source(both), struct.pack("<QQ", 1, MAX), before,
                    head + bytes(8) + b"u" + b"\xff" * 8)

    def test_wide_member_on_grow(self):
        elf = compile_source("""program trace
checked integers
record Trace prefix_byte:u8 identifier:u128
input index:u64 value:u128
account depot mut owned grow version:u8
account policy owned branch:u32 max_grams:u64
view mut row = tail(depot)[index] as Trace
    row.identifier = value
endview
view check_row = tail(depot)[index] as Trace
    require check_row.identifier == value else 77
endview
accept
""")
        payload = struct.pack("<QQQ", 1, MAX, 2**63 + 1)
        before = bytes(range(35))
        self.run_ix(elf, payload, before, before[:19] + payload[8:])
        self.run_ix(elf, payload, before[:-1], None)
        self.run_ix(elf, payload, b"", None)
