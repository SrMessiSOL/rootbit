/** Public fixtures for disposable offline banks only. Never fund these addresses. */
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  AccountRole, blockhash, createKeyPairFromPrivateKeyBytes, getAddressDecoder,
  getAddressFromPublicKey, getBase64EncodedWireTransaction, isSignerRole,
  isWritableRole, signTransaction,
} from '@solana/kit'
import { compileLegacy } from './adapter.ts'
import { vaultClient } from './vault.ts'

const fixture = (n: number) => new Uint8Array(32).fill(n)
const payerKey = await createKeyPairFromPrivateKeyBytes(fixture(81))
const makerKey = await createKeyPairFromPrivateKeyBytes(fixture(82))
const payer = await getAddressFromPublicKey(payerKey.publicKey)
const maker = await getAddressFromPublicKey(makerKey.publicKey)
const mint = getAddressDecoder().decode(fixture(83))
const program = getAddressDecoder().decode(fixture(92))
const vault = await vaultClient(program, maker, mint, 7n)

const deposit = await vault.open(100n)
const partial = vault.withdraw(25n)
const drain = vault.withdraw(75n)
const close = vault.close()
type Batch = readonly (typeof deposit)[number][]

function preview() {
  const lifetime = { blockhash: blockhash(getAddressDecoder().decode(fixture(95))), lastValidBlockHeight: 0n }
  console.log('Offline instruction preview. No transactions submitted.')
  console.log({ maker, mint, state: vault.state, wallet: vault.wallet, custody: vault.custody })
  function show(label: string, steps: Batch) {
    const tx = compileLegacy(payer, lifetime, steps)
    const bytes = steps.map(step => Buffer.from(step.data).toString('hex'))
    console.log(label, tx.messageBytes.length, 'message bytes', bytes)
  }
  show('Deposit 100', deposit)
  show('Withdraw 25', [partial])
  show('Withdraw 75', [drain])
  show('Close', [close])
}

// Sign only this fixed sequence for the disposable LiteSVM bank.
async function transactions(hash: string) {
  const lifetime = { blockhash: blockhash(hash), lastValidBlockHeight: 150n }
  async function sign(label: string, steps: Batch, withMaker = true) {
    const tx = compileLegacy(payer, lifetime, steps)
    const signed = await signTransaction(withMaker ? [payerKey, makerKey] : [payerKey], tx)
    return {
      label, transaction: getBase64EncodedWireTransaction(signed),
      instructions: steps.map(ix => ({
        programId: ix.programAddress,
        keys: ix.accounts.map(({ address: pubkey, role }) => ({
          pubkey, isSigner: isSignerRole(role), isWritable: isWritableRole(role),
        })),
        data: Buffer.from(ix.data).toString('hex'),
      })),
    }
  }
  await assert.rejects(vault.open(0n), /positive/)
  assert.throws(() => vault.withdraw(0n), /positive/)
  assert.throws(() => vault.withdraw(1n << 64n), RangeError)
  // Bypass the generated maker privilege only for the rejection control.
  const step = vault.withdraw(1n)
  const unsigned = {
    ...step, accounts: step.accounts.map(key => key.address === maker
      ? { address: maker, role: AccountRole.READONLY as const } : key),
  }
  const supply = (1n << 60n) + 38n
  return [
    await sign('insufficient funds', await vault.open(supply + 1n)),
    await sign('deposit', deposit),
    await sign('partial withdrawal', [partial]),
    await sign('overdraw', [vault.withdraw(76n)]),
    await sign('missing maker', [unsigned], false),
    await sign('rollback', [vault.withdraw(15n), vault.withdraw(61n)]),
    await sign('drain', [drain]),
    await sign('close', [close]),
  ]
}

function readBalances() {
  const rows: { address: string; owner: string; data: string }[] = JSON.parse(readFileSync(0, 'utf8'))
  return rows.map(row => {
    const account = { ...row, data: Buffer.from(row.data, 'base64') }
    assert.throws(() => vault.remaining({ ...account, owner: maker }), /owner/)
    assert.throws(() => vault.remaining({ ...account, address: mint }), /address/)
    assert.throws(() => vault.remaining({ ...account, data: account.data.subarray(1) }), RangeError)
    const wrong = Buffer.from(account.data)
    wrong[0] ^= 1
    assert.throws(() => vault.remaining({ ...account, data: wrong }), /custody/)
    return vault.remaining(account).toString()
  })
}

const [, , mode, hash] = process.argv
if (!mode) preview()
else if (mode === '--wire' && hash) console.log(JSON.stringify(await transactions(hash)))
else if (mode === '--read') console.log(JSON.stringify(readBalances()))
else throw new Error('Use node demo.ts for the offline example')
