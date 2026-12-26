# Deferred account data checks

## Behavior specified before implementation

Normal `mut` requires a writable account at entry, even on an unchanged
assignment or a failing path. Keep that contract. For instructions which
depend on Solana's final account comparison, a programmer should explicitly
declare the following alternative.

    account row mut owned runtime_data count:u64

Check the account order, layout, owner and signature exactly as before.
Run the handler even when the writable flag is false. Solana must decide
whether the final account data changed. An unchanged result may succeed,
a real read-only change must fail with the VM error and roll back, and an
earlier application rejection must retain its identity. Never map the VM
error to a custom return code. Keep the client requesting write permission.

Restrict the first implementation to checked, fixed-layout owned data.
Forbid aliases, CPI, account creation, resize, close, lamport transfers,
groups and unsupported effect verification. Prevent older readers from
silently changing the contract. Test both action orders and an unrelated
journal with a write followed by restoration of the original value.

The frozen v4 parser at 27d0844 rejected this new declaration with
`line 3: expected fields such as amount:u64`. The previous two-instruction
replay reproduced all three differences in C11. Keep the 166 cases and
the old default behavior as controls. No change to C07/C08 release gates.

## General rule and safety boundary

The source account role records both write intent and deferred enforcement.
`mut` stays mandatory. Only `runtime_data` defers the check for the marked
account. Other writable roles still require that privilege on entry. The
runtime can reject a real change after the program returns. Read-only
callers may therefore pay for the full handler. Prefer ordinary `mut` when
an immediate guard is part of the contract. A signer check or other
application-level authority check is a separate requirement.

The source analysis and binary reader require a checked handler with
plain accounts. The marked account has a fixed nonempty layout and must
be owned by the executing program. The compiler retains all original account,
length, signer and ownership checks except the marked account's entry
writability guard. Invocations, creation, close, lamports, growth, token
interfaces, aliases and groups are out of scope. The program builder
rejects these constructs when reading physical IR even if no source was
available. Contract verification for this policy is explicitly unsupported.
No program name, selector or application-specific return mapping takes
part in the rule.

The first iteration emitted the local flag into client ABI 1.0 and broke
the strict versus deferred client comparison. Preserve the client flags
`mut` and `owned`, with `writable=true`. Byte layout, signer requirements and
the requested privileges are unchanged. This decision only covers clients
that request the declared privileges. Programs and clients relying on the
precise read-only failure must review this explicit source-level change.
The initial shared flag scanner also missed a disallowed token modifier
preceding the new flag in analysis. Reusing the entire modifier vocabulary
fixed that negative test. A field or account named `runtime_data` retains
its historical meaning.

RB 7.0 bit 3 marks this contract and requires bit 0. Reject missing,
spurious and unchecked declarations. Bit 2 may coexist for ordered PDA
checks. Both revised instruction binaries were rejected by the reader
extracted from 27d0844 with `unsupported IR capabilities`. The plain client
descriptions of both old and new instructions were identical. See
[the format policy](../../VERSIONING.md).

## Results and limitations

| Cohort | Tag | Pairs | Both accepted | Both rejected | Mismatch | Upstream success CU | v4 success CU |
|---|---:|---:|---:|---:|---:|---:|---:|
| Unchanged | 14 | 93 | 68 | 25 | 0 | 1550-1551 | 307-311 |
| Unchanged | 1 | 73 | 65 | 8 | 0 | 894 | 115 |
| Read-only | 14 | 91 | 1 | 90 | 0 | 1551 | 311 |
| Read-only | 1 | 73 | 1 | 72 | 0 | 895 | 115 |

The independent suite reruns 163 originally writable inputs with their
destination read-only and adds one unchanged owner assignment. Of these
164 pairs, 131 returned the VM's `ReadonlyDataModified`, 31 failed earlier,
and two unchanged writes succeeded. The same comparison checks signed
message bytes, exact errors, account bytes, fees and absence of inner
instructions. These are local LiteSVM observations under solders 0.29.0.
Different loader or memory models require validation on their own terms.
The full SPL protocol, other account arrangements, logs and exhaustive
error precedence remain outside this comparison.

A separate journal exercises 23 VM transactions, including unchanged
writes, write then restore, early application rejection after a write,
strict default checks, signer, owner, length, alias and other writable
account checks. The frozen baseline still fails at 86/93. The prior
development version replayed from the 27d0844 archive still fails at
163/166. No gate has been loosened.

[Build inputs, commands and hashes](README.md). Run these additional
checks from the same repository root with solders and Z3 installed.

    python -m unittest discover -s tests -p test_runtime_data.py
    python -m unittest discover -s tests -p test_ordered_validation.py
    python -m unittest discover -s tests -p 'test_ir*.py'
    python -I scale/second_frozen/test_assignment.py
