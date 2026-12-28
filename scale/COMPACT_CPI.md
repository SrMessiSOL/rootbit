# Adjacent CPI descriptors

The experimental `compact_cpi=True` option applies to optimized checked
programs and bundles. The source and instruction format stay unchanged.

**OnlyIf.** Retain descriptor addresses only between immediately adjacent
calls already admitted by the fixed-layout chain checker. Require the
same pinned target, exact ordered accounts, privileges and frame offsets.
Exclude aliases, remaining accounts, owner-bound calls and PDA signers.
Re-evaluate payload expressions and reread dynamic account lengths.

**Works.** Every accepted call sequence must still perform each invocation
in order with sufficient compute. The option must not admit a previously
unsupported chain. A failed invocation must prevent later invocations.

**Effect.** Preserve ordered inner instructions, data, fees, first errors,
complete modeled account state and rollback. Solana account pointers
refer to live balances, owners and data. These values are never cached.
An account key may be copied to several payload fields from one load
within a single call because keys cannot be mutated by payload expressions.
No copy is carried over to the next payload.

The Solana C ABI and the accepted callees preserving their layouts are
assumptions. This experiment does not establish equivalence at the compute
limit or for arbitrary invocation targets.

## Why the caller can keep these slots

The [emitter](../rb/compiler.py) checks all forwarded roles, signer
privileges and data types on every call. The [frame check](../rb/cpi_frame.py)
requires consecutive body indices and the same instruction, metadata and
account-info addresses. After the first successful call, only a reload of
the instruction input pointer is allowed before the next frame. A different
account, signer, writable flag, slot or intervening store forces a rebuild.
The compiler reserves the original frame for each call. Payloads and
temporaries occupy separate space below the retained slots. It writes
the new data pointer and byte count even for equal-width payloads.
The fixed-chain check still rejects unsupported callees and shapes.

## Paired measurements

The [replay](../tests/test_compact_cpi.py) uses the same signed mint
transactions, independently modeled final accounts, fees, first errors,
failure indices and complete CPI traces on both Rootbit builds. It runs
the 90 [adapted mint inputs](foundation/TOKEN22.md) with sufficient compute.
These are Rootbit-to-Rootbit comparisons. A separate initialization
instruction still allocates the mint. No peer runs enter these totals.

| Program or metric | Ordinary | Compact |
| --- | ---: | ---: |
| Chained mint ELF, bytes | 18,000 | 16,064 |
| Chained mint plus prefunded initialization ELF, bytes | 20,952 | 19,016 |
| 36 successful transactions, total CU | 261,253 | 260,281 |
| 54 rejected transactions, total CU | 147,118 | 146,622 |
| Two System transfers, ELF bytes | 1,624 | 1,336 |
| Both transfers commit, CU | 2,366 | 2,330 |
| Second transfer fails and both roll back, CU | 2,363 | 2,327 |
| Missing payer signature before either transfer, CU | 10 | 10 |

Both mint bundles shrink by 1,936 bytes. Of 90 inputs, 54 cost less and
36 tie. The ordinary split mint bundle is still smaller at 14,728 bytes.
Neither initialization policy nor signed message sizes change.
The independent System example uses a single instruction and two distinct
transfer amounts. The second failure exercises the reused descriptor itself.
The option stays experimental.

```sh
python -B -m unittest discover -s tests -p test_compact_cpi.py
PYTHONPATH=tests python -B -m test_compact_cpi
```
