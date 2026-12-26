"""Packed records, lexical access and exact account bytes."""

from __future__ import annotations

import unittest
from rb import ir
from rb.compiler import compile_program
from rb.record_views import expand
from rb.semantics import analyze

try:
    from solders.litesvm import LiteSVM
    from solders.instruction import AccountMeta, Instruction
    from solders.pubkey import Pubkey
    from solders.keypair import Keypair
    from solders.account import Account
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ModuleNotFoundError:
    LiteSVM = None


def sample(body):
    return (
        """program journal
checked integers
record Entry sequence:u32 value:u128 observed:u64 flags:u16 status:u8
input idx:u64
account data mut owned prefix header:u64 records:opaque62 footer:u64
"""
        + body
        + "\naccept\n"
    )


def binary(source):
    blob, model = ir.encode_typed(source)
    assert model.analysis.entry
    return compile_program(blob)[0]


class Views(unittest.TestCase):
    def test_keep_old_source(self):
        src = "program old\nchecked integers\nlet record:u64 = 0\nvar view:u64 = record\nview = 1\naccept\n"
        self.assertEqual(expand(src), src)

    def test_shared_nested_loans(self):
        src = sample("""view a = data.records[0] as Entry
view b = data.records[idx] as Entry
let x:u128 = a.value + b.value
endview
endview
require x > 0""")
        self.assertIsNotNone(analyze(src).entry)
        binary(src)

    def test_field_name_is_not_a_loan(self):
        src = """program ledger
checked integers
record Snapshot close:u64
account source owned mut header:u64 records:opaque8
view header = source.records[0] as Snapshot
let before:u64 = source.header
require header.close == before
endview
accept
"""
        binary(src)

    def test_invalid_loans(self):
        read = "view d = data.records[idx] as Entry\n"
        mut = "view mut d = data.records[idx] as Entry\n"
        for body in (
            read + "d.value = 0\nendview",
            read + "let x:u64 = d.value\nendview",
            read + "let x = d.missing\nendview",
            read + "require is_zero(d.observed..sequence) == 1\nendview",
            read + "endview\nlet x = d.value",
            read + "if idx == 1\nendview\nend",
            "if idx == 1\n" + read + "else\nendview\nend",
            read + "invoke(callee,[write(data)],[])\nendview",
            read + "store64(data.records, 0, 0)\nendview",
            mut + "let x = load64(data, idx)\nendview",
            mut + "let x = load8(data, idx)\nendview",
            mut + "let x = load16(data, idx)\nendview",
            mut + "let x = load32(data, idx)\nendview",
            mut + "let x = (load64)(( (data) ), idx)\nendview",
            read + "view mut other = data.records[1] as Entry\nendview\nendview",
            mut + "view other = data.records[1] as Entry\nendview\nendview",
            read + "let d:u64 = 2\nendview",
            read.replace("view d", "view data") + "endview",
            read.replace("view d", "view idx") + "endview",
            read + "let x = 0",
            "endview",
            "let rbpackedtmp33:u64 = 4\n" + read + "endview",
            read + "endview\nlet x = rbpackedtmp6",
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                analyze(sample(body))

    def test_invalid_layout(self):
        src = sample("view mut item = data.records[0] as Entry\nitem.observed = 0\nendview")
        for old, new in (
            ("opaque62", "opaque61"),
            ("opaque62", "u64"),
            ("sequence:u32", "sequence:u32 sequence:u32"),
            ("sequence:u32", "sequence:Other"),
            ("mut owned", "owned"),
            ("mut owned", "mut"),
        ):
            with self.subTest(change=new), self.assertRaises(ValueError):
                analyze(src.replace(old, new))


@unittest.skipIf(LiteSVM is None, "solders required")
class Memory(unittest.TestCase):
    def run_one(self, elf, data, index, expected):
        vm = LiteSVM()
        program, region = Pubkey.new_unique(), Pubkey.new_unique()
        payer = Keypair()
        vm.add_program(program, elf)
        vm.airdrop(payer.pubkey(), 10**9)
        vm.set_account(region, Account(10**9, data, program))
        ix = Instruction(program, index.to_bytes(8, "little"), [AccountMeta(region, False, True)])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        self.assertEqual(
            isinstance(result, FailedTransactionMetadata), expected is None, str(result)
        )
        self.assertEqual(
            vm.get_account(region), Account(10**9, data if expected is None else expected, program)
        )

    def test_index_checked_even_without_reads(self):
        elf = binary(sample("view entry = data.records[idx] as Entry\nendview"))
        self.run_one(elf, bytes(78), 2, None)

    def test_exact_bytes(self):
        elf = binary(
            sample("""var n:u64 = idx
view mut item = data.records[n] as Entry
n = 0
item.sequence = item.sequence + 1
item.value = item.value + 1
item.observed = item.observed + 1
item.flags = item.flags + 1
item.status = item.status + 1
endview""")
        )
        data = bytes(range(82))
        for i in (0, 1):
            expected = bytearray(data)
            for delta in (0, 4, 20, 28, 30):
                expected[8 + 31 * i + delta] += 1
            self.run_one(elf, data, i, bytes(expected))
        for i in (2, 2**64 - 1):
            self.run_one(elf, data, i, None)
        self.run_one(elf, data[:77], 0, None)
        self.run_one(elf, data[:69] + b"\xff" + data[70:], 1, None)

    def test_disjoint_regions(self):
        elf = binary("""program transfer
checked integers
record Packed value:u64
input index:u64
account source mut owned left:opaque16 untouched:u8 right:opaque16
view mut a = source.left[index] as Packed
view mut b = source.right[index] as Packed
b.value = b.value + a.value
a.value = 0
endview
endview
accept
""")
        self.run_one(
            elf,
            bytes([3]) + bytes(15) + b"Z" + bytes([4]) + bytes(15),
            0,
            bytes(16) + b"Z" + bytes([7]) + bytes(15),
        )

    def test_narrow_bit_patterns(self):
        import random

        rng = random.Random(1028)
        elf = binary("""program narrow
checked integers
record Entry first:u8 next:u16 before:u8 last:u32
input value:u64
account data mut owned span:opaque8
view mut item = data.span[0] as Entry
item.first = u8(value % 256)
item.next = u16(value / 256 % 65536)
item.before = u8(value / 16777216 % 256)
item.last = u32(value / 4294967296)
endview
accept
""")
        for value in [0, 2**64 - 1, *(rng.getrandbits(64) for _ in range(32))]:
            self.run_one(elf, rng.randbytes(8), value, value.to_bytes(8, "little"))

    def test_domain_196(self):
        elf = binary("""program external
checked integers
record Domain number:u32 source_id:u64 bound:u128 extra:opaque168
input idx:u64
account portfolio mut owned header:opaque2660 domains:opaque6272 rest:opaque487
view mut d = portfolio.domains[idx] as Domain
require is_zero(d) == 1
require is_zero(d.number..bound) == 1
require is_zero(d.extra) == 1
d.number = 4294967295
d.source_id = 1
d.bound = 340282366920938463463374607431768211455
endview
accept
""")
        data = bytes(9419)
        for i in (0, 15, 31):
            off = 2660 + i * 196
            expected = (
                data[:off]
                + bytes([255]) * 4
                + (1).to_bytes(8, "little")
                + bytes([255]) * 16
                + data[off + 28 :]
            )
            self.run_one(elf, data, i, expected)
        self.run_one(elf, data, 32, None)
