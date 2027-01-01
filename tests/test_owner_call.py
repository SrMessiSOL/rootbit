"""An independent sensor program tests the owner-bound callback ABI."""

import ast
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.checks.check_reads import retained_base
from rb.compiler import Compiler, compile_program
from rb.dispatch import bundle
from rb.language import Program


SOURCE = """program sample
checked integers
input tag:u8 used:u64 reading:u64
account registry mut owned selected:pubkey total:u64
account provider
account meter mut prefix answer:u64
let old:u64 = meter.answer
invoke(owner_program(provider, meter, registry.selected), [write(meter), read(registry)], [prefix_words(used, reading, old)])
require meter.answer != old else 38
registry.total = meter.answer + reading
accept
"""

CALLEE = """program sensor
checked integers
input value:u64
account meter mut owned grow answer:u64 checksum:u64
account registry
require meter.is_signer == 0 else 40
require registry.is_writable == 0 else 41
require registry.is_signer == 0 else 42
meter.answer = value
meter.checksum = 99
accept
"""


class OwnerCall(unittest.TestCase):
    def test_reply_only_is_explicit_and_scoped(self):
        from unittest.mock import patch
        from rb import owner_call
        routes = [(1, SOURCE)]
        flags = dict(decode_first=True, register_alloc=True, typed_ranges=True)
        policy = {SOURCE: ("provider", "meter")}
        with patch.object(owner_call, "check_owner", wraps=owner_call.check_owner) as guard:
            ordinary = bundle(routes, **flags)
            self.assertEqual(guard.call_count, 2)
            guard.reset_mock()
            reply = bundle(routes, owner_replies=policy, **flags)
            self.assertEqual(guard.call_count, 1)
            self.assertNotEqual(ordinary, reply)
        self.assertEqual(ordinary, bundle(routes, owner_replies={}, **flags))
        for bad in (True, {SOURCE: True}, {SOURCE: ("provider", "registry")},
                    {SOURCE: ("meter", "provider")}, {"unknown": ("provider", "meter")}):
            with self.subTest(policy=bad), self.assertRaises(ValueError):
                bundle(routes, owner_replies=bad, **flags)
        with self.assertRaises(ValueError):
            bundle(routes + [(2, SOURCE)], owner_replies=policy, **flags)

    def test_invalid_roles(self):
        for old, new in (
            ("write(meter)", "sign(meter)"),
            ("read(registry)", "write(registry)"),
            ("read(registry)", "sign(registry)"),
            ("read(registry)", "read(provider)"),
            ("read(registry)", "read(meter)"),
            ("registry.selected", "registry.owner"),
            ("registry.selected", "registry.total"),
            ("mut prefix", "mut owned prefix"),
            ("mut prefix", "mut signer prefix"),
            ("provider\n", "provider mut\n"),
            ("used:u64", "used:u8"),
            ("used, reading, old", "used"),
            ("used, reading, old", "used, reading + 1"),
            ("reading, old)]", "reading, old), u64(0)]"),
            ("owner_program(provider, meter, registry.selected)", "provider"),
            ("registry.total =", "meter.answer ="),
        ):
            with self.subTest(new=new), self.assertRaises(ValueError):
                compile_program(ir.encode(SOURCE.replace(old, new)))

    def test_decoded_roles(self):
        for node in ("write_sign(meter)", "write(registry)", "sign_with(meter, [])"):
            p = Program(ir.encode(SOURCE))
            call, = (row[1] for _, row in p.body if row[0] == "invoke")
            call.args[1].elts[0] = ast.parse(node, mode="eval").body
            with self.subTest(node=node), self.assertRaises(ValueError):
                Compiler(p).build()

    def test_no_callback_with_member(self):
        body = SOURCE.replace("let old:", "account samples remaining group 8 item owned sample:u64\nlet old:")
        call = next(line for line in body.splitlines() if line.startswith("invoke"))
        loop = "for i in 0..len(samples)\nitem.sample = 1\ndone\n"
        for expr in (call.replace("read(registry)", "read(item)"),
                     call.replace("registry.selected", "item.sample")):
            with self.assertRaises(ValueError):
                compile_program(ir.encode(body.replace(call, loop+expr)))
        with self.assertRaises(ValueError):
            compile_program(ir.encode(body.replace(call, loop.replace("item.sample = 1", call))))

    def test_retained_prefix_path(self):
        base = (0x79, 5, 10, -40, 0)
        nop = (0xbf, 4, 5, 0, 0)
        self.assertEqual(retained_base([base, nop], {}, 0, 2, -40), 0)
        for middle in ((0x85, 0, 0, 0, 0), (0x7b, 10, 2, -40, 0),
                       (0x73, 10, 2, -33, 0), (0xbf, 5, 4, 0, 0)):
            with self.subTest(middle=middle), self.assertRaises(ValueError):
                retained_base([base, middle], {}, 0, 2, -40)
        with self.assertRaises(ValueError):
            retained_base([base, nop], {1: [3]}, 0, 2, -40)

    @unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
    def test_resume_and_rollback(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        pid, provider, registry, meter = (Pubkey.new_unique() for _ in range(4))
        rent = 10**8
        payer = Keypair()
        for caller in (compile_program(ir.encode(SOURCE), False)[0],
                       bundle([(1, SOURCE)], decode_first=True, register_alloc=True, typed_ranges=True)):
            vm = LiteSVM().with_transaction_history(0)
            vm.add_program(pid, caller)
            vm.add_program(provider, compile_program(ir.encode(CALLEE))[0])
            vm.airdrop(payer.pubkey(), rent)
            metas = [AccountMeta(k, False, k != provider) for k in (registry, provider, meter)]
            for n, reading, chosen, owner, called, ok in (
                (1, 7, meter, provider, True, True),
                (1, 0, meter, provider, True, False),
                (3, 7, meter, provider, False, False),
                (1, 7, registry, provider, False, False),
                (1, 7, meter, registry, False, False),
            ):
                old_state = Account(rent, bytes(chosen)+bytes(8), pid)
                old_meter = Account(rent, bytes(8), owner)
                vm.set_account(registry, old_state)
                vm.set_account(meter, old_meter)
                ix = Instruction(pid, pack("<BQQ", 1, n, reading), metas)
                tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
                outcome = vm.send_transaction(tx)
                self.assertEqual(isinstance(outcome, FailedTransactionMetadata), not ok, outcome)
                meta = outcome if ok else outcome.meta()
                self.assertEqual(sum(map(len, meta.inner_instructions())), int(called))
                if ok:
                    self.assertEqual(vm.get_account(registry).data, bytes(meter)+pack("<Q", 14))
                    self.assertEqual(vm.get_account(meter).data, pack("<QQ", 7, 99))
                else:
                    self.assertEqual(vm.get_account(registry), old_state)
                    self.assertEqual(vm.get_account(meter), old_meter)
