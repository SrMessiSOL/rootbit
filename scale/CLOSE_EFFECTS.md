# A checked write set for closing fixed accounts

Given a live, writable program record with a stored beneficiary, the
beneficiary signs to retire the record and receive its full balance.

```text
account receipt mut owned active:u8 serial:u64 refund:pubkey
account renter mut signer
require receipt.active == 0 else 61
close(receipt, renter, receipt.refund)
accept
```

Existing Rootbit parses this form. The dynamic close checker covers a
different contract involving a prefix, a separate authority and a
program-owned destination. Reusing it would miss ownership clearing.
Following the separation of targets, checks and effects in the
[Lean handler](https://github.com/aeyakovenko/percolator-lean/blob/54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd/Percolator/Core/Impl/ClosePortfolio.lean),
derive a local effect specification from the source. Match the typed
effect, lowered operands and final machine instructions against it.

## Contract at the effect boundary

* Assume distinct validated ABI records with correct permissions, bases
  and allocation sizes, an intact stack and sufficient compute.
* On a key mismatch or balance overflow reject before any store.
* Credit exactly eight bytes of the recipient balance with the unsigned
  sum. Zero the source owner, balance, length and fixed data. Preserve
  every other byte, including the recipient data and source key.
* Check the whole local sequence after linking. Reject split effects,
  entry into the middle of a check, wrong exits and unrecognized writes.
* Model a successful zero-valued `sol_memset_` with its declared extent.
  The syscall implementation, prior business checks, loader, VM,
  aliases and behavior at compute exhaustion are outside this local proof.
  Transaction rollback and refill are separate signed VM observations.

Use an arbitrary byte address and symbolic balances in Z3. Require
reachable credit, overflow and mismatch outcomes. Fail on unknown or
timeout. The result is scoped to the exact image and emitted close,
independent of the particular application or selector.
