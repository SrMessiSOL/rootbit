"""Signed transactions with manually encoded account layouts."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rb import ir
from rb.compiler import compile_program

HAS_VM = importlib.util.find_spec("solders") is not None
if HAS_VM:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.system_program import create_account, CreateAccountParams
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

ROOT = Path("examples/accounts")


@unittest.skipUnless(HAS_VM, "install solders==0.29.0")
class AccountLifecycle(unittest.TestCase):
    def start(self, program, optimize):
        self.vm = LiteSVM()
        self.pid = Pubkey.new_unique()
        source = (ROOT / (program + ".root")).read_text()
        self.vm.add_program(self.pid, compile_program(ir.encode(source), optimize)[0])
        self.payer = self.wallet()

    def wallet(self):
        key = Keypair()
        self.vm.set_account(key.pubkey(), Account(10**9, b"", Pubkey.default()))
        return key

    def send(self, instructions, signers, status=0):
        self.vm.expire_blockhash()
        tx = Transaction.new_signed_with_payer(
            instructions, self.payer.pubkey(), [self.payer, *signers], self.vm.latest_blockhash())
        result = self.vm.send_transaction(tx)
        if status:
            self.assertIsInstance(result, FailedTransactionMetadata)
            self.assertEqual(json.loads(result.err().to_json()), [0, status])
        else:
            self.assertNotIsInstance(result, FailedTransactionMetadata, str(result))

    def test_reuse(self):
        for optimized in (False, True):
            self.start("deposit", optimized)
            record = Keypair()
            key = record.pubkey()
            first, second = self.wallet(), self.wallet()
            deposit = 10**7

            def apply(action, receiver, status=0):
                keys = [key, first.pubkey(), second.pubkey()]
                before = [self.vm.get_account(k) for k in keys]
                ix = Instruction(self.pid, bytes([action]), [
                    AccountMeta(key, True, True), AccountMeta(receiver.pubkey(), True, True)])
                self.send([ix], [record, receiver], status)
                if status:
                    self.assertEqual([self.vm.get_account(k) for k in keys], before)

            for owner, other in [(first, second), (second, first)]:
                create = create_account(CreateAccountParams(
                    from_pubkey=self.payer.pubkey(), to_pubkey=key,
                    lamports=deposit, space=33, owner=self.pid))
                self.send([create], [record])
                self.assertEqual(self.vm.get_account(key).data, bytes(33))
                apply(1, owner, 201)
                apply(0, owner)
                self.assertEqual(self.vm.get_account(key).data, b"\x01" + bytes(owner.pubkey()))
                apply(0, other, 200)
                apply(1, other, 202)
                before = self.vm.get_balance(owner.pubkey())
                apply(1, owner)
                self.assertEqual(self.vm.get_balance(owner.pubkey()), before + deposit)
                self.assertIsNone(self.vm.get_account(key))

    def test_role_aliases(self):
        for optimized in (False, True):
            self.start("grant", optimized)
            actor = self.wallet()
            key = actor.pubkey()
            counter = Pubkey.new_unique()
            initial = Account(10**7, bytes(key) + bytes(41), self.pid)
            self.vm.set_account(counter, initial)
            # Read/read and write/read duplicate roles are both rejected.
            for candidate in (key, counter):
                ix = Instruction(self.pid, bytes([0]), [
                    AccountMeta(counter, False, True), AccountMeta(key, True, False),
                    AccountMeta(candidate, False, False)])
                self.send([ix], [actor], 2)
                self.assertEqual(self.vm.get_account(counter), initial)

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_grant_against_rust(self):
        requests = [(2, 1), (0, 0), (2, 1), (2, 2), (1, 1), (0, 1),
                    (1, 0), (2, 1), (0, 0), (2, 1), (3, 0)]
        with tempfile.TemporaryDirectory() as tmp:
            exe = str(Path(tmp) / "policy.exe")
            subprocess.run(["rustc", "--edition=2021", str(ROOT / "policy.rs"), "-o", exe], check=True)
            rows = subprocess.check_output(
                [exe, *(f"{a},{who}" for a, who in requests)], text=True).splitlines()
        self.assertEqual(len(rows), len(requests))
        for optimized in (False, True):
            self.start("grant", optimized)
            wallets = [self.wallet() for _ in range(3)]
            controller, delegate, observer = [w.pubkey() for w in wallets]
            counter = Pubkey.new_unique()
            self.vm.set_account(counter, Account(10**7, bytes(controller) + bytes(41), self.pid))
            for (action, who), row in zip(requests, rows):
                status, assigned, enabled, count = map(int, row.split())
                actor = wallets[who]
                candidate = delegate if who == 0 else controller
                ix = Instruction(self.pid, bytes([action]), [
                    AccountMeta(counter, False, True), AccountMeta(actor.pubkey(), True, False),
                    AccountMeta(candidate, False, False)])
                self.send([ix], [actor], status)
                data = (bytes(controller) + (bytes(delegate) if assigned else bytes(32))
                        + bytes([enabled]) + count.to_bytes(8, "little"))
                self.assertEqual(self.vm.get_account(counter), Account(10**7, data, self.pid))
                for key in (controller, delegate, observer):
                    self.assertEqual(self.vm.get_account(key), Account(10**9, b"", Pubkey.default()))

    def test_consent(self):
        for optimize in (False, True):
            self.start("consent", optimize)
            owner, first, second = self.wallet(), self.wallet(), self.wallet()
            counter = Pubkey.new_unique()

            def state(candidate, enabled, count):
                data = bytes(owner.pubkey()) + bytes(candidate.pubkey()) + bytes([enabled]) + count.to_bytes(8, "little")
                return Account(10**7, data, self.pid)

            def apply(op, controller, delegate, mask, status, expected):
                with self.subTest(optimize=optimize, op=op, mask=mask, status=status):
                    roles = [controller, delegate]
                    metas = [AccountMeta(counter, False, True)]
                    signers = []
                    for bit, role in enumerate(roles):
                        signed = bool(mask & (1 << bit))
                        metas.append(AccountMeta(role.pubkey(), signed, False))
                        if signed:
                            signers.append(role)
                    self.send([Instruction(self.pid, bytes([op]), metas)], signers, status)
                    self.assertEqual(self.vm.get_account(counter), expected)
                    for wallet in (owner, first, second):
                        self.assertEqual(self.vm.get_account(wallet.pubkey()), Account(10**9, b"", Pubkey.default()))

            initial = state(first, 1, 8)
            # Bit 0 is the controller and bit 1 the delegate.
            for op, required, after in [(0, 3, state(second, 1, 8)),
                                        (1, 1, state(first, 0, 8)),
                                        (2, 2, state(first, 1, 9))]:
                for mask in range(4):
                    self.vm.set_account(counter, initial)
                    ok = mask & required == required
                    apply(op, owner, second if op == 0 else first, mask,
                          0 if ok else 212, after if ok else initial)

            self.vm.set_account(counter, initial)
            apply(0, first, second, 3, 213, initial)
            apply(1, second, first, 1, 213, initial)
            apply(3, owner, first, 3, 211, initial)
            apply(0, owner, second, 3, 0, state(second, 1, 8))
            apply(2, owner, first, 2, 213, state(second, 1, 8))
            apply(2, owner, second, 2, 0, state(second, 1, 9))
            apply(1, owner, second, 1, 0, state(second, 0, 9))
            apply(2, owner, second, 2, 213, state(second, 0, 9))

    @unittest.skipUnless(shutil.which("node"), "requires node")
    def test_client_signer_coverage(self):
        # Exercise the generated JS constructor. Only web3 value containers are stubbed.
        from rb import client
        from rb.language import Program
        source = (ROOT / "consent.root").read_text()
        js = client.sdk(client.interface(Program(ir.encode(source))))
        js += """
class PublicKey {
  constructor(value) { this.value = value; }
  toBase58() { return this.value; }
}
class TransactionInstruction {
  constructor(fields) { Object.assign(this, fields); }
}
const web3 = {PublicKey, TransactionInstruction};
const roles = {counter: 0, controller: 1, delegate: 2};
console.log(JSON.stringify([0, 2, 1].map(action => {
  const tx = instruction(web3, 3, roles, {action});
  return {data: [...tx.data], keys: tx.keys.map(k =>
    [k.pubkey.value, k.isSigner, k.isWritable])};
})));
"""
        plans = json.loads(subprocess.check_output(
            ["node", "--input-type=module"], input=js, text=True))
        self.assertEqual(len(plans), 3)
        self.start("consent", True)
        record = Pubkey.new_unique()
        owner, delegate = self.wallet(), self.wallet()
        keys = [record, owner.pubkey(), delegate.pubkey()]
        roles = {owner.pubkey(): owner, delegate.pubkey(): delegate}

        def state(enabled, count):
            data = bytes(keys[1]) + bytes(keys[2]) + bytes([enabled]) + count.to_bytes(8, "little")
            return Account(10**7, data, self.pid)

        self.vm.set_account(record, state(0, 0))
        for plan, (op, required, expected) in zip(plans, [
            (0, {1, 2}, state(1, 0)), (2, {2}, state(1, 1)), (1, {1}, state(0, 1))
        ]):
            self.assertEqual(plan["data"], [op])
            self.assertEqual([(i, w) for i, _, w in plan["keys"]], [(0, True), (1, False), (2, False)])
            requested = {i for i, signer, _ in plan["keys"] if signer}
            # Accept a future correct client. Reject partial or excessive permissions.
            self.assertIn(requested, (set(), required))
            for signers in ([requested, required] if requested != required else [required]):
                metas = [AccountMeta(keys[i], i in signers, w) for i, _, w in plan["keys"]]
                ix = Instruction(self.pid, bytes(plan["data"]), metas)
                before = self.vm.get_account(record)
                self.send([ix], [roles[keys[i]] for i in sorted(signers)], 0 if signers == required else 212)
                self.assertEqual(self.vm.get_account(record), expected if signers == required else before)
