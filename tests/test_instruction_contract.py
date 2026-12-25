"""The expected account roles and integer bytes are independent of the adapter."""
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest

from experiments.contracts.adapter import emit, fields, generate
from experiments.contracts.example import HEADER, OPS, consent
from rb import ir
from rb.compiler import compile_program

STUB = """
import {instruction} from './client.mjs';
class PublicKey {
  constructor(value) { this.value = value; }
  toBase58() { return this.value; }
}
class TransactionInstruction {
  constructor(fields) { Object.assign(this, fields); }
}
const web3 = {PublicKey, TransactionInstruction};
"""


def node(bundle, script):
    with tempfile.TemporaryDirectory() as tmp:
        emit(tmp, *bundle)
        return json.loads(subprocess.check_output(
            ["node", "--input-type=module"], input=STUB + script, cwd=tmp, text=True))


class Contracts(unittest.TestCase):
    def test_invalid_contracts(self):
        for extra in [(0, [], "accept"), (3, ["ghost"], "accept"),
                      (256, [], "accept"), (3, ["delegate", "delegate"], "accept")]:
            with self.assertRaises(ValueError):
                generate(HEADER, {}, dict(OPS, extra=extra))
        with self.assertRaises(ValueError):
            generate(HEADER, {"x": "u24"}, OPS)

    @unittest.skipUnless(shutil.which("node") and importlib.util.find_spec("solders"), "requires Node and solders")
    def test_integer_bytes(self):
        widths = [8, 16, 32, 64, 128]
        inputs = {f"{s}{w}": f"{s}{w}" for s in "ui" for w in widths}
        parts = [pair for n, t in inputs.items() for pair in fields(n, t)]
        header = "program integers\nerror BadAction = 211\naccount record mut owned " + " ".join(
            f"{n}:{t}" for n, t in parts)
        body = "\n".join(f"record.{n} = {n}" for n, _ in parts)
        bundle = generate(header, inputs, {"write": (7, [], body)})
        cases = []
        for kind in inputs:
            bits = int(kind[1:])
            bound = 1 << (bits - int(kind.startswith("i")))
            low = -bound if kind.startswith("i") else 0
            for value in [low - 1, low, 0, bound - 1, bound]:
                cases.append((kind, str(value), low <= value < bound))
        result = node(bundle, """
const values = Object.fromEntries(%s.map(k => [k, 0n]));
function encode(args) {
  return [...instruction(web3, 10, {record: 0}, "write", args).data];
}
const out = %s.map(([k, v]) => {
  try { return encode({...values, [k]: BigInt(v)}); }
  catch (e) { if (e instanceof RangeError) return null; throw e; }
});
try { encode({...values, u64: 2 ** 53}); throw Error("unsafe number accepted"); }
catch (e) { if (!(e instanceof TypeError)) throw e; }
console.log(JSON.stringify(out));
""" % (json.dumps(list(inputs)), json.dumps(cases)))
        self.assertEqual(len(cases), len(result))
        for (name, value, valid), data in zip(cases, result):
            if not valid:
                self.assertIsNone(data)
                continue
            payload = b"".join((int(value) if k == name else 0).to_bytes(
                int(k[1:]) // 8, "little", signed=k.startswith("i")) for k in inputs)
            self.assertEqual(bytes(data), bytes([7]) + payload)
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        for optimize in (False, True):
            vm = LiteSVM()
            pid, record = Pubkey.new_unique(), Pubkey.new_unique()
            payer = Keypair()
            vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
            vm.add_program(pid, compile_program(ir.encode(bundle[0]), optimize)[0])
            for data in result:
                if data is None:
                    continue
                vm.expire_blockhash()
                vm.set_account(record, Account(10**7, bytes([0xa5]) * 62, pid))
                ix = Instruction(pid, bytes(data), [AccountMeta(record, False, True)])
                tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
                receipt = vm.send_transaction(tx)
                self.assertNotIsInstance(receipt, FailedTransactionMetadata, str(receipt))
                self.assertEqual(vm.get_account(record), Account(10**7, bytes(data[1:]), pid))

    @unittest.skipUnless(shutil.which("node") and importlib.util.find_spec("solders"), "requires Node and solders")
    def test_generated_permissions(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        plans = node(consent(), """
const roles = {counter: 0, controller: 1, delegate: 2};
console.log(JSON.stringify(["grant", "increment", "revoke"].map(name => {
  const ix = instruction(web3, 3, roles, name);
  return [[...ix.data], ix.keys.map(k => [k.pubkey.value, k.isSigner, k.isWritable])];
})));
""")
        self.assertEqual(len(plans), 3)
        for optimize in (False, True):
            vm = LiteSVM()
            pid, record = Pubkey.new_unique(), Pubkey.new_unique()
            vm.add_program(pid, compile_program(ir.encode(consent()[0]), optimize)[0])
            payer, owner, delegate = Keypair(), Keypair(), Keypair()
            roles = [record, owner.pubkey(), delegate.pubkey()]
            wallets = {k.pubkey(): k for k in (owner, delegate)}
            for key in [payer.pubkey(), *wallets]:
                vm.set_account(key, Account(10**9, b"", Pubkey.default()))
            initial = bytes(owner.pubkey()) + bytes(41)
            vm.set_account(record, Account(10**7, initial, pid))
            expected = [(0, {1, 2}, 1, 0), (2, {2}, 1, 1), (1, {1}, 0, 1)]
            for (data, keys), (tag, required, enabled, value) in zip(plans, expected):
                self.assertEqual(data, [tag])
                self.assertEqual(keys, [[i, i in required, i == 0] for i in range(3)])
                for missing in [*sorted(required), None]:
                    before = vm.get_account(record)
                    metas = [AccountMeta(roles[i], s and i != missing, w) for i, s, w in keys]
                    signers = [wallets[m.pubkey] for m in metas if m.is_signer]
                    ix = Instruction(pid, bytes(data), metas)
                    tx = Transaction.new_signed_with_payer(
                        [ix], payer.pubkey(), [payer, *signers], vm.latest_blockhash())
                    receipt = vm.send_transaction(tx)
                    if missing is not None:
                        self.assertIsInstance(receipt, FailedTransactionMetadata)
                        self.assertEqual(json.loads(receipt.err().to_json()), [0, 212])
                        self.assertEqual(vm.get_account(record), before)
                    else:
                        self.assertNotIsInstance(receipt, FailedTransactionMetadata)
                        state = bytes(owner.pubkey()) + bytes(delegate.pubkey()) + bytes([enabled]) + value.to_bytes(8, "little")
                        self.assertEqual(vm.get_account(record), Account(10**7, state, pid))
