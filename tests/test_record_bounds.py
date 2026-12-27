"""Compare the opt-in record path with ordinary checked execution."""
from importlib.util import find_spec
from struct import pack, pack_into
import unittest

from rb.dispatch import bundle
from rb.compiler import Compiler
from rb.language import Program
from rb import ir
from rb.profile import analyze, enforce_budget
from tools.check_bundle import check_bundle


METER = """program meter_log
checked integers
input tag:u8
account book mut owned total:u64 records:opaque48
var total:u64 = 0
for i in 0..4
    let base:u64 = 8 + i * 12
    if load32(book, base) == 1
        total = total + load64(book, base + 4)
    end
done
book.total = total
accept
"""
LAB = """program lab
checked integers
input tag:u8
account book mut owned prefix flags:opaque7 count:u64
var total:u64 = 0
for i in 0..7
    require load8(book, i) <= 1 else 71
    total = total + load8(book, i)
done
book.count = total
accept
"""
RATES = """program rates
checked integers
input tag:u8
account destination mut owned a:u64 b:u64
account order owned asset:pubkey other:pubkey
account rates remaining lookup 8
lookup q = rates[order.asset] size 16 else 80
    destination.a = load64(q, 0)
endlookup
lookup r = rates[order.asset] size 16 else 81
    destination.b = load64(r, 8)
endlookup
accept
"""
POLICY = dict(decode_first=True, typed_ranges=True, register_alloc=True)
PREFIX = METER.replace("owned total:u64 records:opaque48", "owned prefix total:u64").replace(
    "var total", "require data_len(book) == 56 else 85\nvar total")


def build(source, **overrides):
    routes = [(3, source)]
    opts = dict(POLICY, record_bounds=True)
    opts.update(overrides)
    binary = bundle(routes, **opts)
    report = check_bundle(routes, binary, reads=True, **opts)
    return binary, report["handlers"][0]


@unittest.skipUnless(find_spec("z3"), "install z3-solver")
class Bounds(unittest.TestCase):
    def test_length_dominates_every_use(self):
        image, handler = build(PREFIX)
        reads = handler["scalar_reads"]
        self.assertEqual([r["induction"]["extent"] for r in reads], [56, 56])
        for source in (PREFIX.replace("== 56", "== 55"),
                       PREFIX.replace("require data_len(book) == 56 else 85",
                                      "if tag == 1\n    require data_len(book) == 56 else 85\nend")):
            _, h = build(source)
            self.assertEqual(h["scalar_reads"][-1]["kind"], "guarded")
        corrupt = bytearray(image)
        pack_into("<BBhi", corrupt, 120, 0x05, 0, reads[0]["induction"]["loop"]-3, 0)
        with self.assertRaisesRegex(ValueError, "bypass of length guard"):
            check_bundle([(3, PREFIX)], bytes(corrupt), reads=True, record_bounds=True, **POLICY)

    def test_guard_and_endpoint(self):
        for source in (METER, LAB):
            for registers in (True, False):
                before, old = build(source, record_bounds=False, register_alloc=registers)
                after, new = build(source, register_alloc=registers)
                self.assertLess(len(after), len(before))
                self.assertEqual([s["kind"] for s in old["scalar_reads"]], ["guarded"]*2)
                self.assertEqual([s["kind"] for s in new["scalar_reads"]], ["record"]*2)
        last = new["scalar_reads"][-1]["induction"]
        self.assertEqual((last["count"], last["stride"], last["offset"]), (7, 1, 0))
        for other in (METER.replace("opaque48", "opaque47"),
                      METER.replace("let base", "var base"),
                      METER.replace("0..4", "0..5"),
                      METER.replace("i * 12", "i * 18446744073709551615"),
                      METER.replace("i * 12", "i * book.total")):
            with self.subTest(source=other):
                _, h = build(other)
                self.assertEqual(h["scalar_reads"][-1]["kind"], "guarded")

    def test_instruction_integrity(self):
        image, h = build(METER)
        read = h["scalar_reads"][-1]
        pos = read["induction"]
        for pc in (pos["loop"]-2, pos["loop"]-1, pos["latch"], pos["latch"]+1,
                   pos["latch"]+2, pos["latch"]+3, read["start"], read["start"]+1,
                   read["pc"]-1, read["pc"]):
            damaged = bytearray(image)
            damaged[120+pc*8+1] ^= 1
            with self.subTest(pc=pc), self.assertRaisesRegex(ValueError, "unexpected instruction"):
                check_bundle([(3, METER)], bytes(damaged), reads=True, record_bounds=True, **POLICY)
        damaged = bytearray(image)
        pack_into("<BBhi", damaged, 120, 0x05, 0, read["start"]-1, 0)
        with self.assertRaisesRegex(ValueError, "external jump into record loop"):
            check_bundle([(3, METER)], bytes(damaged), reads=True, record_bounds=True, **POLICY)

    def test_reuse_and_barriers(self):
        first, old = build(RATES, record_bounds=False)
        second, new = build(RATES)
        self.assertLess(len(second), len(first))
        self.assertEqual(new["lookups"][1]["reused"], "q")
        for program in (
            RATES.replace("order owned", "order mut owned"),
            RATES.replace("r = rates[order.asset]", "r = rates[order.other]"),
            RATES.replace("16 else 81", "24 else 81"),
            RATES.replace("endlookup\nlookup", "endlookup\nrequire tag == 3 else 85\nlookup"),
        ):
            _, h = build(program)
            self.assertNotIn("reused", h["lookups"][1])
        pc = new["lookups"][1]["pc"]
        damaged = bytearray(second)
        damaged[120+pc*8+2] ^= 8
        with self.assertRaisesRegex(ValueError, "unexpected instruction"):
            check_bundle([(3, RATES)], bytes(damaged), reads=True, record_bounds=True, **POLICY)

    def test_syscall_profile(self):
        code = """program stamp
checked integers
input tag:u8
account book mut owned last:u64
let slot:u64 = clock_slot()
book.last = slot
log64(tag, slot, 0, 0, 0)
accept
"""
        compiler = Compiler(Program(ir.encode(code)))
        compiler.build()
        self.assertEqual([s for section in analyze(compiler)["sections"] for s in section["syscalls"]],
                         ["get_clock_sysvar", "log_64"])
        with self.assertRaisesRegex(ValueError, "external-cu"):
            enforce_budget(compiler, 1000000)


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "install solders and z3-solver")
class SignedRecords(unittest.TestCase):
    def compare(self, source, inputs, expected, error=None):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        program = Pubkey.from_bytes(bytes([93])*32)
        keys = [Pubkey.from_bytes(bytes([11+i])*32) for i in range(len(inputs))]
        payer = Keypair.from_seed(bytes([96])*32)
        results = []
        for optimize in (False, True):
            image, _ = build(source, record_bounds=optimize)
            vm = LiteSVM()
            vm.add_program(program, image)
            vm.airdrop(payer.pubkey(), 10**9)
            for key, data in zip(keys, inputs):
                vm.set_account(key, Account(10**8, data, program))
            metas = [AccountMeta(k, False, i == 0) for i, k in enumerate(keys)]
            ix = Instruction(program, bytes([3]), metas)
            tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            self.assertEqual(failed, error is not None, str(result))
            status = str(result.err()) if failed else ""
            if error:
                self.assertIn(error, status)
            self.assertEqual([vm.get_account(k).data for k in keys], [expected, *inputs[1:]])
            results.append((status, (result.meta() if failed else result).compute_units_consumed()))
        self.assertEqual(results[0][0], results[1][0])
        self.assertLessEqual(results[1][1], results[0][1])
        return results

    def test_last_record_and_rejection(self):
        rows = pack("<IQ", 0, 100)*3 + pack("<IQ", 1, 42)
        for source in (METER, PREFIX):
            self.compare(source, [bytes(8)+rows], pack("<Q", 42)+rows)
        short = bytes(8)+rows[:-1]
        self.compare(PREFIX, [short], short, "Custom(85)")
        flags = bytes([1])*7
        self.compare(LAB, [flags+bytes(8)], flags+pack("<Q", 7))
        bad = flags[:-1]+bytes([2])+bytes(8)
        self.compare(LAB, [bad], bad, "Custom(71)")

    def test_repeated_lookup_and_late_rollback(self):
        order = bytes([14])*32 + bytes([15])*32
        row = pack("<QQ", 23, 51)
        inputs = [bytes(16), order, bytes(16), row]
        self.compare(RATES, inputs, row)
        self.compare(RATES, inputs[:-1], inputs[0], "Custom(80)")
        other = RATES.replace("r = rates[order.asset]", "r = rates[order.other]")
        self.compare(other, inputs, inputs[0], "Custom(81)")
