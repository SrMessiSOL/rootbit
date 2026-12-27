"""Independent checks of scoped, typed trailing accounts and late rejection."""
from importlib.util import find_spec
from struct import pack, pack_into
import unittest

from rb import ir
from rb.dispatch import bundle
from rb.language import Program
from rb.compiler import Compiler
from tools.check_bundle import check_bundle


QUOTE = """program feed
checked integers
struct Quote value:u64 active:u8
input tag:u8
account order mut owned asset:pubkey result:u64
account quotes remaining lookup 12
lookup q = quotes[order.asset] as Quote else 54
    require q.active == 1 else 55
    order.result = q.value
endlookup
accept
"""
CERTS = """program certs
checked integers
input tag:u8 offset:u64
account book mut owned result:u64 data:opaque64
account rows remaining lookup 248
for i in 0..2
    lookup row = rows[load_key(book, offset + 32 * i)] size 40 else 54
        require load8(row, 32) == 1 else 55
        book.result = book.result + 1
    endlookup
done
accept
"""
OPTIONS = dict(typed_ranges=True, register_alloc=True, decode_first=True,
               errors={"duplicate.rows": 81, "duplicate.quotes": 82,
                       "owner.rows": "IllegalOwner", "size.rows": "InvalidAccountData"})


class Lookup(unittest.TestCase):
    def test_permissions_and_scopes(self):
        for bad in (
            QUOTE.replace("order.result = q.value", "q.value = 2"),
            QUOTE.replace("accept", "require q.active == 1 else 77\naccept"),
            QUOTE.replace("lookup q", "lookup order"),
            QUOTE.replace("remaining lookup", "remaining readonly"),
            QUOTE.replace("order.asset", "order.result"),
            QUOTE.replace("as Quote", "as Missing"),
            QUOTE.replace("value:u64", "value:i64"),
            QUOTE.replace("endlookup", "if tag == 1\nendlookup\nend"),
            QUOTE.replace("endlookup", "endlookup\nendlookup"),
            QUOTE.replace("endlookup", "invoke(spl, [read(q)], [u8(0)])\nendlookup"),
            CERTS.replace("248", "255"), CERTS.replace("size 40", "size 0"),
            CERTS.replace("else 54", "else 0"),
            CERTS.replace("book, offset", "rows, offset"),
            CERTS.replace("load_key", "load64"),
        ):
            with self.subTest(source=bad), self.assertRaises(ValueError):
                bundle([(0, bad)], **OPTIONS)
        with self.assertRaisesRegex(ValueError, "decode_first"):
            bundle([(0, QUOTE)])
        with self.assertRaisesRegex(ValueError, "decode_first"):
            bundle([(0, QUOTE), (0, CERTS)], **OPTIONS)

    def test_ir_and_link(self):
        for text in (QUOTE, CERTS):
            raw = ir.encode(text)
            self.assertTrue(ir.header(raw)[1] & ir.LOOKUP)
            broken = bytearray(raw)
            broken[5] ^= ir.LOOKUP >> 8
            with self.assertRaises(ValueError):
                Program(bytes(broken))
            p = Program(raw)
            row = next(w for _, w in p.body if w[0] == "__rbi_lookup")
            row[6] = "8" if text == QUOTE else "0"
            with self.assertRaises(ValueError):
                Compiler(p).build()

    @unittest.skipUnless(find_spec("z3"), "install z3-solver")
    def test_scoped_load_provenance(self):
        from tools.check_writes import decode

        program = CERTS.replace("book.result = book.result + 1", """require load64(row, 8) == 0 else 89
        require load64(row, 16) == 0 else 90
        book.result = book.result + 1""")
        routes = [(5, program)]
        image = bundle(routes, **OPTIONS)
        report = check_bundle(routes, image, reads=True, **OPTIONS)
        handler, = report["handlers"]
        site, = handler["lookups"]
        reads = handler["scalar_reads"]
        self.assertEqual(len(reads), 3)
        self.assertEqual({r["base_pc"] for r in reads}, {site["end"]})
        self.assertLess(reads[-1]["pc"], site["scope_end"])
        slot = decode(image)[site["end"]][3]
        for pc, word, reason in (
            (0, (0x05, 0, site["end"]-1, 0), "external jump into lookup body"),
            (site["end"], (0x79, 0xa5, slot-8, 0), "unproved scalar account base"),
            (site["end"]+2, (0x73, 0x2a, slot+7, 0), "overwritten lookup binding"),
            (site["end"]+2, (0xb7, 5, 0, 0), "unproved scalar account base"),
        ):
            damaged = bytearray(image)
            pack_into("<BBhi", damaged, 120+8*pc, *word)
            with self.subTest(word=word), self.assertRaisesRegex(ValueError, reason):
                check_bundle(routes, bytes(damaged), reads=True, **OPTIONS)

    @unittest.skipUnless(find_spec("z3"), "install z3-solver")
    def test_final_checks(self):
        routes = [(3, QUOTE), (5, CERTS)]
        for alloc in (False, True):
            opts = dict(OPTIONS, register_alloc=alloc, long_dispatch=True)
            image = bundle(routes, **opts)
            report = check_bundle(routes, image, reads=True, **opts)
            quote, cert = report["handlers"]
            self.assertEqual(quote["lookups"][0]["size"], 9)
            self.assertEqual(cert["scalar_reads"][0]["kind"], "prefix")
            site, = cert["lookups"]
            self.assertEqual(site["capacity"], 248)
            for pc in (site["pc"]+2, site["loop"]+3, site["loop"]+11, site["loop"]+16,
                       site["loop"]+21, site["end"]-5, site["end"]-2, site["end"]-1):
                damaged = bytearray(image)
                damaged[120 + pc*8 + 1] ^= 1
                with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                    check_bundle(routes, bytes(damaged), reads=True, **opts)
            damaged = bytearray(image)
            pack_into("<BBhi", damaged, 120, 0x05, 0, site["loop"]-1, 0)
            with self.assertRaisesRegex(ValueError, "external jump into lookup"):
                check_bundle(routes, bytes(damaged), **opts)
        one = [(0, QUOTE.replace("lookup 12", "lookup 1"))]
        check_bundle(one, bundle(one, **OPTIONS), **OPTIONS)


@unittest.skipUnless(find_spec("solders"), "install solders")
class SignedLookup(unittest.TestCase):
    def setUp(self):
        from solders.keypair import Keypair
        from solders.pubkey import Pubkey
        self.payer = Keypair.from_seed(bytes([71]) * 32)
        self.program, self.book, self.a, self.b = [Pubkey.from_bytes(bytes([n])*32)
                                                  for n in (72, 73, 74, 75)]
        self.noise = [Pubkey.from_bytes(bytes(self.a)[:24] + bytes([i])*8) for i in range(1, 22)]
        self.routes = [(3, QUOTE), (5, CERTS)]
        self.image = bundle(self.routes, **OPTIONS)

    def execute(self, image, before, message, tail, records, expected, error=None):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.litesvm import LiteSVM
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        vm = LiteSVM()
        vm.add_program(self.program, image)
        payer = self.payer
        vm.airdrop(payer.pubkey(), 10**9)
        vm.set_account(self.book, Account(10**8, before, self.program))
        for key in set(tail):
            data, owner = records.get(key, (b"X"*3, self.a))
            vm.set_account(key, Account(10**8, data, owner))
        immutable = {k: vm.get_account(k) for k in tail}
        metas = [AccountMeta(self.book, False, True)]
        metas.extend(AccountMeta(k, False, False) for k in tail)
        ix = Instruction(self.program, message, metas)
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        self.assertEqual(failed, error is not None, str(result))
        if failed:
            self.assertIn(error, str(result.err()))
        self.assertEqual(vm.get_account(self.book).data, expected)
        self.assertEqual({k: vm.get_account(k) for k in tail}, immutable)
        return (result.meta() if failed else result).compute_units_consumed()

    def test_typed_quote(self):
        old = bytes(self.a) + pack("<Q", 0)
        new = bytes(self.a) + pack("<Q", 800)
        valid = {self.a: (pack("<QB", 800, 1), self.program)}
        other = self.noise[0]
        for tail, err in (([], "Custom(54)"), ([other], "Custom(54)"),
                          ([other, self.a], None), ([self.a, self.a], None),
                          ([other, other, self.a], "Custom(82)")):
            self.execute(self.image, old, bytes([3]), tail, valid, old if err else new, err)
        rejected = {self.a: (pack("<QB", 800, 0), self.program)}
        self.execute(self.image, old, bytes([3]), [self.a], rejected, old, "Custom(55)")

    @unittest.skipUnless(find_spec("z3"), "install z3-solver")
    def test_certificate_history(self):
        from scale.collections.workshop import measure

        results = measure()
        for key in ("control", "optimized"):
            receipts = results[key]["receipts"]
            self.assertEqual([r["error"] for r in receipts], [
                (0, 74), None, None, (1, 74), (0, 73), None, (0, 74), None, (1, 72), None])
            self.assertEqual(receipts[-1]["state"], ((3, 4), 3, 6))

    def test_key_field_and_skipped_lookup(self):
        program = QUOTE.replace("value:u64", "asset:pubkey value:u64").replace(
            "require q.active", "require q.asset == order.asset else 56\n    require q.active")
        program = program.replace("lookup q", "if order.result == 0\nlookup q").replace(
            "endlookup", "endlookup\nend")
        image = bundle([(3, program)], **OPTIONS)
        old = bytes(self.a) + pack("<Q", 0)
        new = bytes(self.a) + pack("<Q", 800)
        for key, err in ((self.a, None), (self.noise[0], "Custom(56)")):
            valid = {self.a: (bytes(key) + pack("<QB", 800, 1), self.program)}
            self.execute(image, old, bytes([3]), [self.a], valid, old if err else new, err)
        self.execute(image, new, bytes([3]), [self.b, self.b], {}, new)
        self.execute(image, old, bytes([3]), self.noise[:13], {}, old, "Custom(1)")

    def test_repeated_lookup_and_rollback(self):
        keys = bytes(self.a) + bytes(self.b)
        old, new = pack("<Q", 0)+keys, pack("<Q", 2)+keys
        valid = {k: (bytes(32)+pack("<Q", 1), self.program) for k in (self.a, self.b)}
        for offset, tail, records, error in (
            (8, [self.b, self.a], valid, None),
            (8, [*self.noise, self.a, self.b], valid, None),
            (8, [self.a], valid, "Custom(54)"),
            (8, [self.a, self.a, self.b], valid, "Custom(81)"),
            (8, [self.a, self.b, self.a], valid, None),
            (8, [self.a, self.b], {**valid, self.b: (b"X", self.a)}, "IllegalOwner"),
            (8, [self.a, self.b], {**valid, self.b: (bytes(39), self.program)}, "InvalidAccountData"),
            (8, [self.a, self.b], {**valid, self.b: (bytes(40), self.program)}, "Custom(55)"),
            (41, [], valid, "Custom(13)"), ((1<<64)-1, [], valid, "Custom(13)"),
        ):
            with self.subTest(offset=offset, error=error):
                self.execute(self.image, old, pack("<BQ", 5, offset), tail, records,
                             old if error else new, error)

    def test_late_success_in_nested_budget(self):
        from rb.profile import analyze, enforce_budget

        keys = bytes(self.a)*2
        old, new = pack("<Q", 0)+keys, pack("<Q", 2)+keys
        records = {self.a: (bytes(32)+pack("<Q", 1), self.program)}
        for capacity in (1, 4, 8, 12, 16):
            with self.subTest(capacity=capacity):
                compiler = Compiler(Program(ir.encode(CERTS.replace("248", str(capacity)))))
                image, _ = compiler.build()
                report = analyze(compiler)
                self.assertFalse(any(s["syscalls"] for s in report["sections"]))
                units = self.execute(image, old, pack("<BQ", 5, 8),
                                     self.noise[:capacity-1]+[self.a], records, new)
                self.assertGreaterEqual(report["max_instructions"], units)
                with self.assertRaisesRegex(ValueError, "exceeds budget"):
                    enforce_budget(compiler, units-1)
