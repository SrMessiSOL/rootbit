"""Optional real web3.js transport check, using only ephemeral local accounts."""
import base64
import json
from pathlib import Path
import subprocess
import sys

from solders.account import Account
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata

from rb import ir
from rb.compiler import compile_program
from .adapter import emit
from .example import consent

JS = """
import * as w from '@solana/web3.js';
import {instruction} from './client.mjs';
const [payer, controller, delegate, counter] = Array.from({length: 4}, () => w.Keypair.generate());
const accounts = {counter: counter.publicKey, controller: controller.publicKey, delegate: delegate.publicKey};
const txs = ['grant', 'increment', 'revoke'].map(name => {
  const ix = instruction(w, process.argv[2], accounts, name);
  const tx = new w.Transaction({feePayer: payer.publicKey, recentBlockhash: process.argv[3]}).add(ix);
  const required = [controller, delegate].filter(k =>
    ix.keys.some(m => m.isSigner && m.pubkey.equals(k.publicKey)));
  tx.sign(payer, ...required);
  return tx.serialize().toString('base64');
});
console.log(JSON.stringify({txs, keys: [payer, controller, delegate, counter].map(k => k.publicKey.toBase58())}));
"""


def check(folder, optimize):
    vm = LiteSVM()
    pid = Pubkey.new_unique()
    vm.add_program(pid, compile_program(ir.encode((folder / 'program.root').read_text()), optimize)[0])
    data = json.loads(subprocess.check_output(
        ['node', '--input-type=module', '-', str(pid), str(vm.latest_blockhash())],
        input=JS, cwd=folder, text=True))
    payer, controller, delegate, counter = map(Pubkey.from_string, data['keys'])
    for key in (payer, controller, delegate):
        vm.set_account(key, Account(10**9, b'', Pubkey.default()))
    vm.set_account(counter, Account(10**7, bytes(controller) + bytes(41), pid))
    for tx, (active, count) in zip(data['txs'], [(1, 0), (1, 1), (0, 1)], strict=True):
        receipt = vm.send_transaction(Transaction.from_bytes(base64.b64decode(tx)))
        if isinstance(receipt, FailedTransactionMetadata):
            raise RuntimeError(str(receipt))
        expected = bytes(controller) + bytes(delegate) + bytes([active]) + count.to_bytes(8, 'little')
        if vm.get_account(counter) != Account(10**7, expected, pid):
            raise ValueError("unexpected counter state")
    print(f"Three web3.js transactions passed with optimize={optimize}")


if __name__ == '__main__':
    destination = Path(sys.argv[1])
    emit(destination, *consent())
    for optimized in (False, True):
        check(destination, optimized)
