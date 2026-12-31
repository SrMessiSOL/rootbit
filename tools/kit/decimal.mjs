/** Independent Node stdio client. Never route a Rootbit u64 through Number. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { readFileSync } from 'node:fs'
import { createInterface } from 'node:readline'

function decimal(value) {
  assert.equal(typeof value, 'string')
  assert.match(value, /^(0|[1-9]\d{0,19})$/)
  const n = BigInt(value)
  assert(n <= 0xffffffffffffffffn)
  return String(n)
}

function balances(accounts) {
  return Object.fromEntries(Object.entries(accounts).map(([role, entry]) =>
    [role, { value: decimal(entry.value) }]))
}

const fixtures = JSON.parse(readFileSync(0, 'utf8'))
assert(Array.isArray(fixtures) && fixtures.length)
const [, , python, cli] = process.argv
const child = spawn(python, ['-B', cli, 'mcp'], { stdio: ['pipe', 'pipe', 'inherit'] })
const closed = once(child, 'close')
const lines = createInterface({ input: child.stdout, crlfDelay: Infinity })[Symbol.asyncIterator]()
let sequence = 0

async function request(method, params) {
  const id = method.startsWith('notifications/') ? undefined : ++sequence
  child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n')
  if (id === undefined) return
  for (;;) {
    const line = await lines.next()
    assert(!line.done, 'MCP closed before responding to ' + method)
    const packet = JSON.parse(line.value)
    if (packet.method?.startsWith('notifications/')) continue
    assert.equal(packet.id, id)
    assert(!packet.error && packet.result, JSON.stringify(packet.error))
    return packet.result
  }
}

const timeout = setTimeout(() => child.kill('SIGKILL'), 90_000)
try {
  const init = await request('initialize', { protocolVersion: '2025-11-25', capabilities: {},
    clientInfo: { name: 'rootbit-decimal-ci', version: '1.0' } })
  assert(init.capabilities.tools)
  await request('notifications/initialized', {})
  for (const { source, instructions, accounts, expected } of fixtures) {
    const result = await request('tools/call', {
      name: 'rootbit_simulate_batch',
      arguments: { source, profile: 'experimental', field_encoding: 'decimal', accounts: balances(accounts),
        instructions: instructions.map(({ amount }) => ({ amount: decimal(amount) })) },
    })
    const receipt = result.structuredContent
    assert(!result.isError && receipt?.ok, JSON.stringify(result.content))
    assert.equal(receipt.build_manifest.elf_sha256, expected.elf_sha256)
    assert.deepEqual(balances(receipt.accounts), expected.accounts)
    for (const key of ['accounts', 'status', 'failed_index', 'transaction_sha256', 'fee',
                       'compute_units', 'count', 'elf_sha256']) {
      assert(Object.hasOwn(expected, key))
      assert.deepEqual(receipt[key], expected[key], key)
    }
  }
  child.stdin.end()
  const [code] = await closed
  assert.equal(code, 0)
  console.log(JSON.stringify({ cases: fixtures.length }))
} finally {
  clearTimeout(timeout)
  if (child.exitCode === null && child.signalCode === null) child.kill()
  await closed
}
