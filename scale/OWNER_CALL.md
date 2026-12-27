# Calling the owner of a stored external account

Use checked integer programs for this form. A registry can select an
external data account and call its owner without passing signer privileges.

```text
program sample
checked integers
input tag:u8 reading:u64
account registry mut owned selected:pubkey total:u64
account provider
account meter mut prefix answer:u64
let old:u64 = meter.answer
invoke(owner_program(provider, meter, registry.selected), [write(meter), read(registry)], [u64(reading)])
require meter.answer != old else 38
registry.total = meter.answer
accept
```

* **OnlyIf**. The selected key must be a field of an owned account and match
  the external prefix account. Its owner must equal the provider program.
  Self invocation and both SPL Token program IDs are excluded. Exactly one
  account can be forwarded as writable. The remaining roles must use
  `read`. No signer, PDA seed, alias, fresh account or group member can be
  forwarded as a signer or another writer. The call must be outside loops.
* **Works**. A successful call rechecks the writer's owner, the returned C
  account length against the serialized length and the minimum declared
  prefix before resuming. Growth is supported. Optional final
  `prefix_words(count, word0, word1)` appends exactly `count` little-endian
  u64 words after the fixed payload. All arguments must be u64 names. A
  capacity of 1 through 64 is permitted. Count above capacity rejects
  before the syscall. A zero count sends only the fixed payload.
* **Effect**. Only the selected external context receives a writable
  meta. Complete passes over caller-owned groups may surround that
  invocation because the callee cannot access the group members. An error
  after CPI still fails the transaction. The application must authenticate
  the registry, control changes to its selector, and check protocol-specific
  reply contents, freshness, balances and authorization. Ownership does
  not attest to the external program's behavior.

Run `python -m unittest discover -s tests -p test_owner_call.py -v` with
LiteSVM available. The independent sensor program exercises successful
growth, pre-call rejection, failed postconditions and rollback. The linked
scalar-read check also requires any retained prefix pointer to be dominated
by the correct stack reload, without intervening calls or alternate entries.
These are executable checks of the stated cases, not a proof of all CPI
behaviors.
