"""Check user-visible guard order and signed CPI bytes after typed lowering."""
import unittest
from importlib.util import find_spec
from struct import pack

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle


class GuardEvidence(unittest.TestCase):
    def test_changed_temporary_invalidates_guard_boundary(self):
        from rb.header_guards import writable_boundary
        from rb.language import Program
        src = """program screen
checked integers
input tag:u8 n:u64
account meter mut owned total:u64
require n / 2 < 100 else 21
meter.total = n
accept
"""
        blob, typed = ir.encode_typed(src, compact_predicates=True)
        self.assertEqual(writable_boundary(Program(blob), typed), len(typed.guard_prefix) - 1)
        altered, _ = ir.encode_typed(src.replace("n / 2", "tag / 2"), compact_predicates=True)
        with self.assertRaisesRegex(ValueError, "mismatched writable guard expression"):
            writable_boundary(Program(altered), typed)


@unittest.skipUnless(find_spec("solders"), "signed LiteSVM required")
class CheckedBoundaries(unittest.TestCase):
    def test_internal_checks_do_not_consume_source_guards(self):
        from scale.foundation import extra as e
        source = (e.HERE / "extra_counter.root").read_text(encoding="utf8")
        controls = {c.name: c for c in e.cases("counter")}
        for predicate in ("u8(state.count) == 0", "state.count / 2 == 0"):
            src = source.replace("wire64(0) == 2394699388735197707", predicate)
            image = bundle([(11, src)], writable_after_guards=True, errors={"mut.state": 2000},
                           **e.OPTIONS)
            for name in ("readonly and wrong discriminator", "readonly", "initial"):
                case = controls[name]
                with self.subTest(predicate=predicate, name=name):
                    e.replay(image, case, e.signed(case), case.error)

    def test_permissions_still_precede_checks_in_the_first_non_guard(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from scale.foundation import extra as e
        src = """program reserve
checked integers
input tag:u8 amount:u64
account vault mut owned balance:u64
require u8(vault.balance) > 0 else 31
require amount != 0 else 32
let small = u8(amount)
vault.balance = vault.balance + u64(small)
accept
"""
        image = bundle([(5, src)], writable_after_guards=True, errors={"mut.vault": 41},
                       **e.OPTIONS)

        def vault(v):
            return {e.STATE: Account(e.CASH, pack("<Q", v), e.CORE_ID)}

        for balance, amount, writable, error in (
            (256, 0, False, 11), (0, 0, False, 31), (1, 0, False, 32),
            (1, 256, False, 41), (1, 256, True, 11), (1, 3, True, None),
        ):
            with self.subTest(balance=balance, amount=amount, writable=writable):
                ix = Instruction(e.CORE_ID, pack("<BQ", 5, amount), [AccountMeta(e.STATE, False, writable)])
                case = e.Case("reserve", vault(balance), [ix],
                              {} if error else vault(balance + amount), error)
                e.replay(image, case, e.signed(case), error)

    def test_digest_fields_read_the_same_local_as_the_direct_payload(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from scale.foundation import extra as e
        # The known digest of 32 zero bytes distinguishes the local from nonce=1.
        digest = bytes.fromhex("290decd9548b62a8d60345a988386fc84ba6bc95484008f6362f93160ef3e563")
        ix = Instruction(e.CORE_ID, pack("<Q", 1),
                         [AccountMeta(e.FUND, True, False), AccountMeta(e.SYSTEM, False, False)])
        payload = bytes([254]) + digest + bytes(8)
        case = e.Case("digest", {e.FUND: Account(e.CASH, b"", e.SYSTEM)}, [ix], {},
                      "InvalidInstructionData", inner=((0, 2, e.SYSTEM, (e.FUND,), payload),))
        for decl in ("let current = nonce - 1", "var current:u64 = nonce\ncurrent = current - 1"):
            src = f"""program forward
checked integers
input nonce:u64
account authority signer
callee target "11111111111111111111111111111111"
{decl}
invoke(target,[sign(authority)],[u8(254),keccak256([u64(current),u64(0),u64(current),u64(0)]),u64(current)])
accept
"""
            with self.assertRaises(ValueError):
                ir.encode(src.replace("u64(current)", "u8(current)", 1))
            for compact in (False, True):
                with self.subTest(declaration=decl, compact=compact):
                    image = compile_program(ir.encode(src), compact_cpi=compact)[0]
                    e.replay(image, case, e.signed(case), case.error)

    def test_digest_reads_narrow_locals_in_order_after_assignment(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from scale.foundation import extra as e
        src = """program label
checked integers
input middle:u8
account sender signer
callee system "11111111111111111111111111111111"
let first = middle - 1
var last:u8 = middle
last = last + 1
invoke(system,[sign(sender)],[u8(254),keccak256([u8(first),u8(middle),u8(last)]),u8(last)])
accept
"""
        image = compile_program(ir.encode(src))[0]
        # The published Keccak-256("abc") vector in test_cpi_fields.
        digest = bytes.fromhex("4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45")
        for value, error in ((98, "InvalidInstructionData"), (0, 11), (255, 11)):
            ix = Instruction(e.CORE_ID, bytes([value]),
                             [AccountMeta(e.FUND, True, False), AccountMeta(e.SYSTEM, False, False)])
            inner = ((0, 2, e.SYSTEM, (e.FUND,), bytes([254]) + digest + b"c"),) if value == 98 else ()
            case = e.Case("label", {e.FUND: Account(e.CASH, b"", e.SYSTEM)}, [ix], {}, error, inner=inner)
            e.replay(image, case, e.signed(case), error)
