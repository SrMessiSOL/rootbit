/** The bridge sees only public accounts. Signing stays inside the demo bank. */
import { readFileSync } from 'node:fs'
import { instructions } from './build/index.ts'
import { kitInstruction } from '../vault/client/adapter.ts'

type Request = {
  action: keyof typeof instructions
  program: string
  accounts: { actor: string; venue: string; ticket: string }
  revision: string
}

const calls: Request[] = JSON.parse(readFileSync(0, 'utf8'))
const encoded = calls.map(({ action, program, accounts, revision }) => {
  const wire = instructions[action](program, accounts, { revision: BigInt(revision) })
  const ix = kitInstruction(wire)
  return {
    program: ix.programAddress,
    accounts: ix.accounts.map(({ address, role }) => [address, role]),
    data: Buffer.from(ix.data).toString('hex'),
  }
})
console.log(JSON.stringify(encoded))
