# Validating an explicit PDA bump

[The compiler](../rb/compiler.py) offers `inline_bump=True` in
`compile_program` and `bundle`. The default still uses the address syscall.
Source, input ABI, permissions and signer seed list stay unchanged.

- **OnlyIf**. Use this option only for an optimized, checked local PDA with
  an explicit bump. The ordinary seed checks and at most 15 preceding
  seeds apply. Canonical search, another program ID, member derivations,
  signing-only seeds and frames already at 3,000 bytes use their original paths.
- **Works**. Given sufficient compute and stack, every valid supplied
  bump must work, including a noncanonical one. The source declaration
  is responsible for deciding whether noncanonical addresses are allowed.
- **Effect**. Require the same address, first failure, writes, fees, signer
  snapshot and rollback as with the ordinary syscall. A failed derivation
  and a valid derivation with a mismatched key are separate errors. Map
  them via `seeds.<role>` and `pda.<role>` respectively.

The fast path reuses the existing address construction for canonical PDA
search but tries exactly one supplied byte. The runtime SHA-256 call takes
the seed slices, bump, current program ID and domain marker in order.
Require a successful hash and the runtime's off-curve response from
`sol_curve_validate_point`. Compare all 32 bytes of the result to the
account key before signing. The last two slices are for hashing only.
They never enter the signer seed count. See the
[Solana description](https://solana.com/developers/docs/core/pda/pda-derivation).
This keeps the address validation cost separate from invoking System.

## Evidence and limits

The [byte sweep](../tests/test_inline_bump.py) compares all 256 supplied
bytes for one independent receipt layout against the SDK and the default
syscall. Valid addresses additionally exercise a different key and a
rejection after a write. [Treasury](../tests/test_cpi_roles.py) changes
the stored bump after validation and checks two successive signed calls,
including a failed second debit. These are runtime observations, not a
proof for every seed, every stack size or every VM.

| Signed Foundation case | Default CU | Inline CU | ELF change |
| --- | ---: | ---: | ---: |
| One page creation, Native or Pinocchio wire subset | 2,985 | 1,810 | +176 B each |
| Rent vault debit, supplied bump | 1,781 | 590 | +176 B |
| Rent vault debit, canonical search | 1,776 | 1,776 | 0 B |

Across 17 paired paths, 24 of 140 cases use fewer CU, 116 tie, and three
ELFs grow by 528 bytes in total. The [profile comparison](foundation/PAIRS.md)
also replays the 60 excluded probes. Keep the option experimental.
A larger handler may exceed resource limits, and behavior near compute
exhaustion can differ. No new instructions are required from developers.
