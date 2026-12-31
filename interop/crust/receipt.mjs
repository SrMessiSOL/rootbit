// Only load the TypeScript emitted by this checkout. Peer data is JSON.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { createHash } from 'node:crypto'

const [modulePath, manifestPath, inputPath] = process.argv.slice(2)
const { instruction, decodeInstruction, errorName, errors, idl } =
  await import(pathToFileURL(modulePath).href)
const manifest = readFileSync(manifestPath)
const inputs = JSON.parse(readFileSync(inputPath, 'utf8'))
assert.deepEqual(idl, JSON.parse(manifest))
for (const [name, code] of Object.entries(errors)) assert.equal(errorName(code), name)
assert.equal(errorName(19), undefined)

const accounts = Object.fromEntries(inputs.accounts.map(a => [a.name, a.key]))
const cases = inputs.cases.map(args => {
  const values = {amount: BigInt(args.amount), bump: args.bump, owner: Uint8Array.from(Buffer.from(args.owner, 'hex'))}
  const { data, keys } = instruction('fixture', accounts, values)
  assert.deepEqual(decodeInstruction(data), values)
  const metas = keys.map((key, i) => [
    idl.accounts[i].name, key.pubkey, key.isSigner, key.isWritable
  ])
  return {args, wire: Buffer.from(data).toString('hex'), metas}
})
const digest = createHash('sha256').update(manifest).digest('hex')
console.log(JSON.stringify({profile: idl.format, manifest: digest, errors, cases}))
