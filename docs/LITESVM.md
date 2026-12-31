# Run project transactions in LiteSVM

Use the archive produced by this branch or the matching checkout. Start with
the installed preview CLI in its Python 3.13 virtual environment. From the
extracted directory install the optional pinned VM package.

~~~sh
python -m pip install --only-binary=:all: --require-hashes -r requirements.txt -r tools/security/litesvm.lock
rootbit template vault demo_vault
cd demo_vault
rootbit test
~~~

Each token template comes with a small transaction suite. In the archive
you can also run `rootbit test --vm litesvm` from `vault` or `airdrop`.
These linked programs have several instructions and start with an empty PDA.
The template uses a single handler and preloaded state. Both paths build
the current source in memory with the unified profile. The CLI prints the
ELF digest, outcome, CPI count, compute and fee for each run.

The CLI selects `tests/litesvm.json` automatically when the project has
no `tests/cases.json`. If both exist, use `--vm litesvm` for the VM suite.
All keys are deterministic, public test fixtures. The VM never contacts an
RPC endpoint. Never send assets to a fixture address.

## Write a suite

Use the vault fixture as a starting point. Each test run creates a fresh
bank. The transactions within a run share committed state.

* `keys` lists disposable system accounts that can sign. A separate payer
  covers fees. `mints` maps classic SPL mint names to the initial supply.
* `pdas` maps each address name to its ordered seeds. An integer encodes
  a little-endian u64, a string encodes UTF-8, and `"@maker"` inserts a
  previously defined public key. The VM derives the canonical address.
* `tokens` maps a name to `[mint, authority, raw_amount]`. Append `"ata"`
  to derive the associated address. These initialized accounts exist at
  the start. The fixture author supplies consistent initial balances.
* `owned` preloads a program account by name using the same packed fields
  as PDA seeds. Omit an account here when an instruction will create it.
* `transactions` lists named groups of `calls`. Each call takes named
  `args`, an optional linked `handler`, and an optional `accounts` map
  from ABI role to fixture name. Public key arguments use plain names.
  Unsigned integer arguments support 8, 16, 32 and 64 bits. Use `unsigned`
  to omit a signer role for a rejection case.

A minimal transaction after the example vault deposit looks like this.

~~~json
{
  "name": "withdraw twice rolls back",
  "calls": [
    {"handler": "withdraw", "args": {"id": 7, "amount": 50}},
    {"handler": "withdraw", "args": {"id": 7, "amount": 50}}
  ],
  "expect": {},
  "error": [1, 7004]
}
~~~

The second instruction fails after the first succeeds. `error` specifies
the zero-based instruction index and custom code. The complete transaction
must roll back. Only the payer fee may change. On success `expect` lists
all changed accounts using a raw SPL balance, packed program data or
`null` for a closed account. Set `rent` to the system account paying or
recovering rent. Other declared accounts must remain byte-for-byte equal.
Optional `slot` sets the clock slot and Unix timestamp for that transaction.
Optional `cpi` checks the ordered list of inner target programs (`system`
and `spl`). It does not compare instruction payloads.

This fixture format covers classic SPL and system calls, direct program
accounts and distinct instruction roles. Token-2022, arbitrary external
program setup and unrestricted account layouts need a separate harness.

## Replay a failure

`rootbit test --vm litesvm --through 3` starts from a new bank and replays
the first three transactions. This includes earlier deposits and grants.
Numbers for `--through` start at one. Instruction indexes in `error` start
at zero. Only the complete run checks the later transactions.

A state mismatch identifies the changed account and reports the expected
and observed SPL balance, metadata or first differing byte. For example,
change the expected wallet balance in the vault's first transaction to 21
and run `rootbit test --through 1`. The deposited amount leaves 20. Restore
the original fixture before taking new measurements.

## Keep validation codes stable for an existing client

In a linked project add an optional `errors` object next to `profile`
and `handlers` in `Rootbit.bundle.json`. For example, in the linked vault
add the following property to the existing object.

~~~json
{
  "errors": {"accounts": 3005, "signer.maker": 3010, "pda.state": 2006}
}
~~~

This maps an account-count error, a missing maker signature and the
state PDA check. The other supported names are `instruction` and
`mut.<role>` for a writable role. A mapping applies to all handlers
declaring that check. Use positive integer codes through 2147483647.
The CLI rejects an unknown check or a role without that validation.
Explicit application errors, checks inside other programs, and multiple
simultaneous failures require their own compatibility tests.

Build again with `rootbit bundle -o mapped` and inspect `mapped/manifest.json`.
The names and numbers become part of the manifest and may change the ELF.
`rootbit test` uses the same map and compiles the current source in memory.
Update affected rejection cases to expect the new codes.

With explicit `TAG=FILE.root` routes, use `--error-map errors.json` with the
object of names and codes alone. For the MCP tool `rootbit_bundle`, send
that object in `errors`. Neither mode changes the compiler profile.
