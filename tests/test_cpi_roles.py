"""Ordered signer reuse and full treasury transactions against SPL Token."""
import ast
from importlib.util import find_spec
from pathlib import Path
from struct import pack
import unittest

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.dispatch import bundle
from rb.language import Program, SPL
from rb.semantics import analyze
from tools.check_bundle import check_bundle

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError
except ImportError:
    LiteSVM = None


SOURCE = (Path(ir.__file__).parents[1] / "scale/treasury.root").read_text()
ROLES = "write(reserve), read(mint), write(wallet), sign_again(reserve)"
SEEDS = '["reserve", ledger.key, explicit_bump(ledger.bump)]'
LATE = SOURCE.replace(f"pda reserve = {SEEDS}\n", "").replace(
    "sign_again(reserve)", f"sign_with(reserve, {SEEDS})")


class Permissions(unittest.TestCase):
    def test_pda_syscall_argument_count(self):
        for explicit in (True, False):
            source = SOURCE if explicit else SOURCE.replace(", explicit_bump(ledger.bump)", "")
            blob = ir.encode(source)
            for optimized in (True, False):
                _, asm = compile_program(blob, optimize=optimized)
                rows = asm.splitlines()
                call = "sol_create_program_address" if explicit else "sol_try_find_program_address"
                index = next(i for i, row in enumerate(rows) if row.endswith("call " + call))
                last_arg = 4 if explicit and optimized else 5
                self.assertIn(f"r{last_arg} +=", rows[index - 1])

    def test_interface_callee_with_bounded_loop(self):
        source = """program threshold
checked integers
input amount:u64
account mint mint_any spl
callee spl token_interface
let count:u8 = mint.decimals
var total:u64 = 1
for i in 0..count limit 40
    total = total * 3
done
require amount >= total
accept
"""
        compile_program(ir.encode(source))

    def test_utf8_seed_round_trip_and_byte_limit(self):
        seed = "\U0001f511" * 8
        self.assertEqual(len(seed.encode()), 32)
        for source in (SOURCE, LATE):
            blob = ir.encode(source.replace('"reserve"', f'"{seed}"'))
            program = Program(blob)
            if program.pdas:
                literal = program.pdas[0][2][0]
            else:
                call = [row[1] for _, row in program.body if row[0] == "invoke"][-1]
                literal = call.args[1].elts[-1].args[1].elts[0]
            self.assertEqual(literal.value, seed)
            compile_program(blob)
            with self.assertRaisesRegex(ValueError, "seed"):
                compile_program(ir.encode(source.replace('"reserve"', f'"{seed}x"')))

    def test_order_and_origin(self):
        deposit, redeem = analyze(SOURCE).invocations
        self.assertEqual(deposit.metas[-1], ("manager", False, "transaction"))
        self.assertEqual(redeem.metas, (("reserve", True, "none"), ("mint", False, "none"),
                                      ("wallet", True, "none"), ("reserve", False, "pda")))
        self.assertEqual(analyze(LATE).invocations[-1].metas[-1], ("reserve", False, "invoke_signed"))

    def test_check_source_and_backend_independently(self):
        for roles in ("sign_again(reserve)", "sign_again(reserve), write(reserve)",
                      "write(reserve), sign(reserve)", "read(reserve), sign_again(reserve)",
                      "write_sign(reserve), sign_again(reserve)",
                      "write(wallet), sign_again(wallet)", "write(spl), sign_again(spl)",
                      ROLES + ", sign_again(reserve)", ROLES + ", read(reserve)"):
            with self.subTest(roles=roles):
                with self.assertRaises(ValueError):
                    analyze(SOURCE.replace(ROLES, roles))
                p = Program(ir.encode(SOURCE))
                call = [row[1] for _, row in p.body if row[0] == "invoke"][-1]
                call.args[1] = ast.parse(f"[{roles}]", mode="eval").body
                with self.assertRaises(ValueError):
                    Compiler(p, True).build()

    def test_no_implicit_authority(self):
        for change in (
                SOURCE.replace('["reserve"', f'[program_id("{SPL}"), "reserve"'),
                SOURCE.replace("reserve mut token", "reserve token"),
                SOURCE.replace("ledger.bump", "ledger.next"),
                SOURCE.replace("ledger.bump", "ledger.is_signer"),
                SOURCE.replace("bump:u8", "bump:i8"),
                SOURCE.replace("ledger.bump", "manager.key"),
                SOURCE.replace("sign_again(reserve)", "sign_again(reserve), signers(rest)")
                      .replace("pda reserve", "account rest remaining signers 2\npda reserve")):
            with self.assertRaises(ValueError):
                compile_program(ir.encode(change))

    def test_entry_bump_requires_a_declared_byte_input_or_owned_byte(self):
        # A later local named decimals is a byte but is unavailable at entry.
        for value in ("amount", "126", "missing", "ledger.bump + 1", "decimals"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "input_u8"):
                analyze(SOURCE.replace("ledger.bump", value))
        for value in ("tag", "ledger.bump"):
            text = SOURCE.replace("ledger.bump", value)
            analyze(text)
            compile_program(ir.encode(text))

    def test_call_local_seed_contract(self):
        for change in (
                LATE.replace("sign_with(", "sign(manager), sign_with("),
                LATE.replace("reserve mut token", "reserve mut signer token"),
                LATE.replace("ledger.bump", "ledger.next"),
                LATE.replace("ledger.bump", "ledger.is_writable"),
                LATE.replace("ledger.bump", "wallet.is_signer"),
                LATE.replace("bump:u8", "bump:i8"),
                LATE.replace(SEEDS, '["reserve", ledger.key]'),
                LATE.replace(SEEDS, '["reserve", ledger.mint, explicit_bump(ledger.bump)]'),
                LATE.replace(SEEDS, f'[program_id("{SPL}"), explicit_bump(ledger.bump)]'),
                LATE.replace("require ledger.kind", f"pda reserve = {SEEDS}\nrequire ledger.kind"),
                LATE.replace("sign_with(reserve,", "sign_with(mint,")):
            with self.assertRaises(ValueError):
                analyze(change)
        # Bypass the source checker and exercise the decoded IR checks.
        for replacement in ("sign(manager)", f"sign_with(wallet, {SEEDS})"):
            p = Program(ir.encode(LATE))
            call = [row[1] for _, row in p.body if row[0] == "invoke"][-1]
            call.args[1].elts.append(ast.parse(replacement, mode="eval").body)
            with self.assertRaisesRegex(ValueError, "one fixed signer"):
                Compiler(p, True).build()


@unittest.skipIf(LiteSVM is None, "solders required")
class Treasury(unittest.TestCase):
    def setUp(self):
        self.vm = LiteSVM().with_transaction_history(0)
        self.payer, self.manager, self.other = [Keypair.from_seed(bytes([i])*32) for i in (1, 2, 3)]
        self.program, self.ledger, self.wallet, self.mint = [
            Pubkey.from_bytes(bytes([i])*32) for i in (4, 5, 6, 7)]
        self.spl = Pubkey.from_string(SPL)
        self.reserve, self.bump = Pubkey.find_program_address(
            [b"reserve", bytes(self.ledger)], self.program)
        self.vm.airdrop(self.payer.pubkey(), 10**9)
        for signer in (self.manager, self.other):
            self.vm.airdrop(signer.pubkey(), 10**7)
        self.install()

    def install(self, *, bump=None, decimals=6, slots=2, suffix=b""):
        self.header = bytes([1, self.bump if bump is None else bump, decimals]) + bytes(
            self.manager.pubkey()) + bytes(self.mint) + bytes(self.reserve)
        state = self.header + pack("<Q", 0) + bytes([0xaa]) * (16 * slots) + suffix
        self.vm.set_account(self.ledger, Account(10**7, state, self.program))
        self.vm.set_account(self.mint, Account(10**7, bytes(36) + pack("<QBB", 100, 6, 1)
                                              + bytes(36), self.spl))
        for key, owner, balance in ((self.reserve, self.reserve, 20),
                                    (self.wallet, self.manager.pubkey(), 80)):
            data = bytes(self.mint) + bytes(owner) + pack("<Q", balance) + bytes(36) + b"\1" + bytes(56)
            self.vm.set_account(key, Account(10**7, data, self.spl))

    def send(self, tag, amount, *, manager=None, signed=True, writable=True,
             error=False, calls=1, outer=None, custom=None):
        manager = manager or self.manager
        accounts = [AccountMeta(manager.pubkey(), signed, False),
                    AccountMeta(self.ledger, False, True), AccountMeta(self.reserve, outer is not None, writable),
                    AccountMeta(self.wallet, False, True), AccountMeta(self.mint, False, False),
                    AccountMeta(self.spl, False, False)]
        ix = Instruction(self.program, pack("<BQ", tag, amount), accounts)
        signers = [self.payer, manager] if signed else [self.payer]
        if outer:
            signers.append(outer)
        tx = Transaction.new_signed_with_payer([ix], self.payer.pubkey(), signers, self.vm.latest_blockhash())
        before = [self.vm.get_account(a.pubkey) for a in accounts]
        result = self.vm.send_transaction(tx)
        self.assertEqual(isinstance(result, FailedTransactionMetadata), error, str(result))
        meta = result.meta() if error else result
        inner = [x for group in meta.inner_instructions() for x in group]
        self.assertEqual(len(inner), calls)
        for item in inner:
            self.assertEqual(item.stack_height(), 2)
            call = item.instruction()
            keys = tx.message.account_keys
            self.assertEqual(keys[call.program_id_index], self.spl)
            self.assertEqual([keys[i] for i in call.accounts],
                             [self.reserve, self.mint, self.wallet, self.reserve] if tag == 1 else
                             [self.wallet, self.mint, self.reserve, manager.pubkey()])
            self.assertEqual(call.data, pack("<BQB", 12, amount, self.header[2]))
        if error:
            self.assertEqual(before, [self.vm.get_account(a.pubkey) for a in accounts])
        if custom is not None:
            self.assertEqual(result.err(), TransactionErrorInstructionError(0, InstructionErrorCustom(custom)))
        if outer:
            self.assertIn("Custom(10)", str(result.err()))
        return meta.compute_units_consumed()

    def test_round_trip_and_full_journal(self):
        optimized = dict(outline=True, repeats=True, typed_ranges=True, register_alloc=True)
        for source, options in ((SOURCE, {}), (SOURCE, optimized), (LATE, {}), (LATE, optimized)):
            routes = [(0, source), (1, source)]
            image = bundle(routes, **options)
            if find_spec("z3"):
                report = check_bundle(routes, image, **options)
                sites = report["handlers"][0]["sites"]
                self.assertEqual([(s["kind"], s["account"], s["header"]) for s in sites],
                                 [("word", "ledger", 107)] * 2)
            self.vm.add_program(self.program, image)
            self.install()
            snapshot = [self.vm.get_account(k) for k in (self.reserve, self.wallet)]
            self.send(0, 25)
            self.assertEqual(self.vm.get_account(self.ledger).data,
                             self.header + pack("<QQQ", 1, 20, 45) + bytes([0xaa])*16)
            self.send(1, 25)
            self.assertEqual(self.vm.get_account(self.ledger).data,
                             self.header + pack("<5Q", 2, 20, 45, 45, 20))
            self.assertEqual(snapshot, [self.vm.get_account(k) for k in (self.reserve, self.wallet)])
            self.send(1, 1, error=True, calls=0)

    def test_failed_calls_restore_all_accounts(self):
        for source in (SOURCE, LATE):
            self.vm.add_program(self.program, bundle([(0, source), (1, source)]))
            self.install()
            for options in (dict(manager=self.other), dict(signed=False), dict(writable=False)):
                self.send(1, 1, **options, error=True, calls=0)
            for layout in (dict(bump=self.bump ^ 1), dict(slots=0), dict(suffix=b"x")):
                self.install(**layout)
                self.send(1, 1, error=True, calls=0)
            self.install(decimals=5)
            self.send(1, 1, error=True)

    def test_outer_signature_cannot_substitute_for_derivation(self):
        self.vm.add_program(self.program, bundle([(0, LATE), (1, LATE)]))
        self.reserve = self.other.pubkey()
        self.install()
        self.send(1, 1, outer=self.other, error=True, calls=0)
        self.send(1, 1, error=True, calls=0)

    def test_entry_bump_is_snapshotted(self):
        changed = SOURCE.replace("invoke(spl, [write(reserve)", "ledger.bump = 0\n    invoke(spl, [write(reserve)")
        self.assertNotEqual(self.bump, 0)
        self.vm.add_program(self.program, bundle([(1, changed)]))
        self.send(1, 5)
        self.assertEqual(self.vm.get_account(self.ledger).data[1], 0)

    def test_checked_bump_survives_two_signed_calls_and_late_failure(self):
        self.assertNotEqual(self.bump, 0)
        transfer = next(line for line in SOURCE.splitlines() if "sign_again(reserve)" in line)
        changed = SOURCE.replace(transfer, f"    ledger.bump = 0\n{transfer}\n{transfer}")
        for ordered in (False, True):
            source = changed
            if ordered:
                source = changed.replace("require amount > 0", "validate_pda reserve\nrequire amount > 0")
            for optimized, inline in ((False, False), (True, False), (True, True)):
                with self.subTest(ordered=ordered, optimized=optimized, inline=inline):
                    image, _ = compile_program(
                        ir.encode(source), optimize=optimized, typed_ranges=optimized,
                        register_alloc=optimized, private_spills=optimized, field_ranges=optimized,
                        inline_bump=inline)
                    self.vm.add_program(self.program, image)
                    self.install()
                    self.send(1, 3, calls=2)
                    self.assertEqual(self.vm.get_account(self.ledger).data[1], 0)
                    for key, balance in ((self.reserve, 14), (self.wallet, 86)):
                        self.assertEqual(self.vm.get_account(key).data[64:72], pack("<Q", balance))
                    # The first transfer of 12 succeeds. The second sees only
                    # 8 left. Both the journal and the first debit must revert.
                    self.install()
                    self.send(1, 12, calls=2, error=True, custom=1)
