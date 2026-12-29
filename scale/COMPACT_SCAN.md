# Decode-first account scan

## Contract

When a program selects an instruction before validating its roles, the dispatcher must
find the instruction after the serialized accounts. Walk the same ABI records once.
Keep the account count, program input pointer, decoded width, selector, first error
and account effects unchanged. Never read a length from a duplicate. Continue to
check aliases, signatures, writability, sizes and owners in the selected handler.
Keep the default executable byte stable. Reject the option for accounts-first decoding.

The language needs no new declaration. Compare `bundle(routes, decode_first=True)`
with the same call plus `compact_scan=True`. A candidate should not increase the ELF
or any sampled CU count. Measure distinct and repeated accounts separately, including
zero accounts, wrong selectors, bad lengths, wrong arity and late rollback.

## Why this can save work

After the count check, `r5` starts in [0, 255]. The initial zero check skips the
body. Each iteration consumes exactly one account and decrements a positive count.
The conditional back edge therefore needs at most 254 taken branches. At the head
of every iteration `r3` points to the next ABI record. A duplicate advances by
eight bytes. A full record advances by `(length + 10343) & -8`, including the
aligned data and runtime padding. This assumes Solana's serialized input, as in
the original scan. Neither path changes `r1` or `r2`. The first fallthrough with
zero remaining entries points at the instruction length.

Use the full record as the straight-line path. A duplicate pays for one jump
instead of a second loop test. The dispatcher's separate alias error exit is
unreachable in decode-first mode because only handlers reject aliases there.
The accounts-first decoder still needs that exit. The scan cannot infer that a
role is authorized or that two accounts are distinct.

## Measurements and limits

For `F` full records and `D` duplicate markers the emitted prefix through
the end of the scan costs `6 + 10F + 6D` instructions before this change
and `6 + 8F + 6D` with the option enabled. Removing the unused exit saves
16 bytes or 24 for a two-word status literal. Even a large program only
has one dispatcher. This has a small effect on deployment size.

The [reproduction commands](matrix/README.md) use the pinned LiteSVM.
The default control keeps its original hash. The additional measurements
compare otherwise identical recipes with sufficient compute.

| Sample | Control bytes | Scan bytes | Observed cost |
| --- | ---: | ---: | --- |
| Four-account TransferChecked with compact arithmetic | 4,416 | 4,400 | 8 CU saved per instruction, including failed transfers |
| Packed transfer with store bounds | 1,600 | 1,584 | 2 CU saved at either capacity |
| Packed fee transfer with store bounds | 2,928 | 2,912 | 2 CU saved at either capacity |
| Pinned Core subset | 174,648 | 174,632 | 865 histories cheaper and one unchanged among 866 measured |

The Core diagnostic observes the original link arguments and signed case
inputs in the pinned Python harness. The control executes with its original
hash assertions. The candidate is linked afresh, its handlers and shared
code must be byte-identical after relocation, and the linked checks run
again. Each candidate case is compared against Lean using the same oracle.
The 830 strict matches save 9,502 CU in aggregate. The 36 error differences
remain visible and the three unsupported trade histories have a separate
outcome check. This does not establish equivalence under compute exhaustion.

## Decision

Keep the scan experimental. The scope is independent of the arithmetic
representation or register allocator. Test any combined candidate against
the same signed histories, both alone and with the scan, before changing
defaults. Require per-case costs, unchanged receipts, linked verification,
reproducible builds, independent review and owner approval. Keep production
and beta deployments outside this experiment.
