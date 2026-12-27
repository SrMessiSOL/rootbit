# Fixed records with a stored refund key

A rental receipt and an empty portfolio both have a beneficiary recorded when
the account was created. A caller can retire the record by signing as that
beneficiary. Merely transferring all lamports would leave data and program
ownership visible to a later instruction that funds the account again.

## Checked language boundary

```text
program release
checked integers
input tag:u8
account receipt mut owned active:u8 serial:u64 refund:pubkey
account renter mut signer
require receipt.active == 0 else 61
let saved:u64 = receipt.serial
close(receipt, renter, receipt.refund)
log64(tag, saved, 0, 0, 0)
accept
```

The third argument must be a stored public key in the fixed, writable,
program-owned source (up to 4096 bytes). Its four words must equal the
distinct writable recipient's signing key. The application chooses the
authority field and remains responsible for its initialization and all
business preconditions. The existing two-argument `close` still requires a
source signature. The PDA and prefix close operations keep their own rules.

The compiler rechecks roles, field bounds, terminal placement and preceding
effects in physical IR. The new form excludes account writes, growth and CPI
before closure. Only `accept` or a terminal `log64` followed by `accept` can
follow. Log arguments must be constants or names captured before closure.
Overflow rejects before transfer. Success clears the data, balance, length
and owner. At 256 bytes or more the new form uses a bounded memset instead
of emitting at least 32 individual stores.

## Reproduce the selector 19 experiment

Use a clean `SrMessiSOL/percolator-rootbit` checkout at
`16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c` with the pinned Core ELF for
`54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd`. Run from the Rootbit checkout
with the repository's LiteSVM and Z3 dependencies.

```sh
python -B -m unittest discover -s tests -p test_lean_close.py
python -B -m unittest discover -s tests -p test_fixed_close_effects.py
python -B -m scale.matrix.lean_close --port ../lean --out ../report
python -I -B scale/matrix/lean_scan.py --port ../lean --out ../report --scalars
```

`lean-close.json` records image and transaction hashes, initial and final
account hashes, fees, events, instruction errors, failure indices and CU.
`lean-close.md` summarizes the same run. Fresh banks execute identical signed
transactions against each image. A fixture model independently requires the
expected account contents, payer delta, rollback and exact error, including
the four known differences. Each run checks the absence of inner instructions,
empty return bytes and the expected slot event even if a later operation fails.

The initial run matched 6 commits and 35 rollbacks. Four additional rollbacks
agreed on state and differed on the first error.

| Combined faults | Rootbit | Lean |
|---|---|---|
| Recipient read-only and unsigned | MissingRequiredSignature | InvalidAccountData |
| Invalid magic and unsigned recipient | MissingRequiredSignature | Custom(100) |
| Wrong owner and trailing byte | InvalidInstructionData | IllegalOwner |
| Invalid magic and trailing byte | InvalidInstructionData | Custom(100) |

The original single-selector image was 2,248 bytes and used 538 CU on
direct close. The new source relies on the dispatcher's selector check.
With the same new source, owner-first validation and global error mappings,
the control occupies 2,208 bytes. Enabling [header guards](../HEADER_GUARDS.md)
reduces this to 1,872 bytes and resolves all four error differences.
Direct close uses 494 CU against 471 in Lean. The full Lean program has
a different scope. Both programs match on six successes and 39 rejections.

The [linked proof](../CLOSE_EFFECTS.md) checks the four key comparisons
from offset 128, credit at bytes [72,80) and clearing bytes [40,992).
Read validation covers eight active-byte reads at offset 136 with stride
96. The rental tests also exercise key changes, both clearing paths,
spilled pointers, re-funding, overflow and rollback at calibrated compute
limits. Cross-program equivalence at compute exhaustion remains open.

The combined candidate adds the route alongside the existing pinned
handlers. The report replays all original histories and the 45 close
cases against that same image. The original 50-program matrix remains
comparable across runs. No source in the pinned checkout is changed.
Core 26 allows a permissionless refund to a stored destination. The signer
requirement deliberately excludes that case.
