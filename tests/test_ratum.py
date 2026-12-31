"""Reproduce #4 using an unchanged withdrawal and separate opt-in policies."""
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from struct import pack
import unittest

from rb.compiler import Compiler, compile_program
from rb.equiv import compare, validate
from rb.ir import encode
from rb.language import Program
from rb.verify import VerificationError


HERE = Path(__file__).resolve().parents[1] / "interop" / "ratum"
WITHDRAW = (HERE / "ratum_withdraw.root").read_text()
BIND = (HERE / "bind.root").read_text()
ORDERED = (HERE / "ordered_withdraw.root").read_text()
IX = 3627458478094960983
KIND = 3616443609480708434
MAX = 2**64 - 1

# Both halves of this discriminator have bit 31 set. No CPI, PDA or clock.
JOURNAL = """program journal
input tag:u64
account editor signer
account page mut owned author:pubkey published:u8
ensures page.published == 1
require tag == 18446744073709551615
require page.author == editor.key
page.published = 1
accept
"""


def build(source):
    blob = encode(source)
    compiler = Compiler(Program(blob))
    image, _ = compiler.build(verify_all=True)
    return blob, compiler, image


class Translation(unittest.TestCase):
    def test_withdraw_and_unrelated_guard(self):
        for source, count, tokens in [(WITHDRAW, 9, ["src", "dst"]), (JOURNAL, 1, [])]:
            with self.subTest(program=source.splitlines()[0]):
                blob, compiler, image = build(source)
                self.assertEqual(compiler.verification["status"], "proved")
                self.assertEqual(len(compiler.verification["properties"]), count)
                report = compare(blob, compiler, image)
                for phase in ("before", "after"):
                    self.assertEqual(report[phase]["status"], "proved")
                    self.assertEqual(report[phase]["token_balance_checks"], tokens)
                    self.assertEqual(report[phase]["pda_sequence_checked"], bool(tokens))
                self.assertEqual(report["after"]["elf_sha256"], sha256(image).hexdigest())

    def test_reject_changed_wide_guards(self):
        for source, constants in [(WITHDRAW, (IX, KIND)), (JOURNAL, (MAX,))]:
            blob, compiler, image = build(source)
            for value in constants:
                pc, = [i for i, (op, _, _, _, low, _) in enumerate(compiler.insns)
                       if op == 0x18 and low == value & 0xffffffff
                       and compiler.insns[i + 1][4] == value >> 32]
                # Low and high immediate, then invalid continuation metadata.
                for offset, reason in [(4, "counterexample"), (12, "counterexample"),
                                       (8, "invalid wide constant")]:
                    with self.subTest(value=value, offset=offset):
                        changed = bytearray(image)
                        changed[120 + pc * 8 + offset] ^= 1
                        with self.assertRaisesRegex(ValueError, reason):
                            validate(blob, compiler, bytes(changed))

    def test_key_bindings_at_ir(self):
        _, compiler, _ = build(BIND)
        self.assertEqual(len(compiler.verification["properties"]), 5)
        with self.assertRaises(VerificationError):
            build(BIND.replace("\nvault.authority = authority.key", "\nvault.authority = src.key"))


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class SignedVault(unittest.TestCase):
    def test_binding(self):
        _, _, image = build(BIND)
        self.exercise(image, "bind", None)
        self.exercise(image, "rebind", 13)

    def test_signed_spl_transfer(self):
        _, _, canonical = build(WITHDRAW)
        stored, assembly = compile_program(encode(ORDERED))
        self.assertIn("call sol_create_program_address", assembly)
        self.assertNotIn("call sol_try_find_program_address", assembly)
        for policy, image in [("canonical", canonical), ("stored", stored)]:
            for mode, error in [
                ("success", None), ("no signature", 3), ("instruction", 13), ("type", 13),
                ("authority", 13), ("source", 13), ("locked", 13), ("mint", 13),
                ("zero", 13), ("overdraw", 13), ("overflow", 13), ("address", 10),
                ("bump", 10 if policy == "stored" else None),
                ("address and lock", 13 if policy == "stored" else 10),
            ]:
                with self.subTest(policy=policy, mode=mode):
                    self.exercise(image, mode, error)

    def exercise(self, image, mode, error):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.token import ID as token
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        vm = LiteSVM()
        pid, src, dst, mint, other = [Pubkey.from_bytes(bytes([n]) * 32) for n in range(31, 36)]
        payer, signer = [Keypair.from_seed(bytes([n]) * 32) for n in (41, 42)]
        authority = signer.pubkey()
        vault, bump = Pubkey.find_program_address([b"vault", bytes(authority), bytes(src)], pid)
        if "address" in mode:
            vault = other
        vm.add_program(pid, image)
        funds = 10**8
        for key in [payer.pubkey(), authority]:
            vm.set_account(key, Account(funds, b"", Pubkey.default()))
        bind = mode in ("bind", "rebind")
        slot = vm.get_clock().slot
        unlock = slot + int(mode in ("locked", "address and lock"))

        def wallet(owner, amount, asset=mint):
            data = bytes(asset) + bytes(owner) + pack("<Q", amount) + bytes(36) + b"\x01" + bytes(56)
            return Account(funds, data, token)

        def record(tag, owner, source, when, stored):
            return Account(funds, pack("<Q32s32sQB", tag, bytes(owner), bytes(source), when, stored), pid)

        initial = record(KIND ^ int(mode == "type"), other if mode == "authority" else authority,
                         dst if mode == "source" else src, unlock, bump ^ int(mode == "bump"))
        if mode == "bind":
            initial = Account(funds, bytes(80) + bytes([bump]), pid)
        vm.set_account(vault, initial)
        vm.set_account(src, wallet(vault, 50))
        vm.set_account(dst, wallet(authority, MAX if mode == "overflow" else 5,
                                   other if mode == "mint" else mint))

        signed = mode != "no signature"
        metas = [AccountMeta(authority, signed, False), AccountMeta(vault, False, bind),
                 AccountMeta(src, False, not bind)]
        if bind:
            data = pack("<Q", 177)
        else:
            clock = Pubkey.from_string("SysvarC1ock11111111111111111111111111111111")
            metas.extend([AccountMeta(dst, False, True), AccountMeta(clock, False, False),
                          AccountMeta(token, False, False)])
            data = pack("<QQ", IX ^ int(mode == "instruction"), {"zero": 0, "overdraw": 51}.get(mode, 10))
        signers = [payer, signer] if signed else [payer]
        tx = Transaction.new_signed_with_payer([Instruction(pid, data, metas)], payer.pubkey(), signers,
                                              vm.latest_blockhash())
        expected = {key: vm.get_account(key) for key in tx.message.account_keys}
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        self.assertEqual(failed, error is not None, str(result))
        if failed:
            self.assertEqual(result.err(), TransactionErrorInstructionError(0, InstructionErrorCustom(error)))
        receipt = result.meta() if failed else result
        self.assertEqual(receipt.fee(), 5000 * len(signers))
        expected[payer.pubkey()] = Account(funds - receipt.fee(), b"", Pubkey.default())
        if not failed and bind:
            expected[vault] = record(KIND, authority, src, 177, bump)
        if not failed and not bind:
            expected[src] = wallet(vault, 40)
            expected[dst] = wallet(authority, 15)
        self.assertEqual({key: vm.get_account(key) for key in expected}, expected)
        calls = [entry.instruction() for group in receipt.inner_instructions() for entry in group]
        self.assertEqual([bytes(call.data) for call in calls], [] if failed or bind else [pack("<BQ", 3, 10)])
        for call in calls:
            self.assertEqual(tx.message.account_keys[call.program_id_index], token)
            self.assertEqual([tx.message.account_keys[i] for i in call.accounts], [src, dst, vault])
