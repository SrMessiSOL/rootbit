# Dispatch with a compact account scan

Use `bundle(routes, **SCAN_DISPATCH)` to reproduce the #129 baseline from
`rb.build_profile`. This profile decodes the selector and input width before
validating account roles. The accounts-first API keeps its existing error
order and remains the default. The two modes can return different errors
when more than one part of a request is invalid.

The #130 `ARITY_DISPATCH` mapping additionally shares the exact
instruction width and reuses the verified account count where applicable.
The current experimental `DISPATCH` mapping adds `wire_seeds` and `cpi_slots`
to that profile without changing the selector or account scan.
See the [three-program comparison](../../examples/custody/README.md).

## Which branch changes

The optional `arity_fallthrough=True` requires `compact_scan=True` and
`operand_reuse=True`. Only the last selector in dispatch order qualifies,
and only with one fixed handler. Counted messages, multiple alternatives
and variable account groups retain their original selection code.

For an exact layout the final comparison branches to the handler when the
account count matches. With extra accounts enabled it branches when the
count is at least the minimum. Both comparisons invert the original failure
condition. The failure path falls directly into the shared account-count
error exit. A separate excess-account test still runs first when configured.
An unknown selector skips that exit and reaches the invalid-instruction
exit. The handler sees unchanged registers.

This removes one eight-byte jump from a qualifying dispatcher. Each call
that reaches the last handler saves one instruction, including calls that
subsequently reject. Earlier routes and decoder failures pay the same
instruction count for this change.

## What CI measures

[The comparison](scan_profile.py) records seven builds for each of two
programs. The first two reproduce the historical accounts-first controls
from #127 and #128. The other five share the same decode-first ABI.

| Build | Compact scan | Operand reuse | Final branch |
| --- | --- | --- | --- |
| decode | off | off | off |
| scan | on | off | off |
| operand | off | on | off |
| combined | on | on | off |
| candidate | on | on | on |

Each build replays 74 signed cases per program against independent integer
models. The oracle must also reject a deliberately incorrect state write.
The report retains signed transaction digests, account bytes, failure
indices, fees, per-case CU, IR and ELF hashes. Each additional optimization
must keep or reduce every program's size and each transaction's cost.
No savings are attributed across the two different ABIs.

[The unit tests](../../tests/test_scan_profile.py) also cover reordered
selectors, indirect handler entry through local call stubs, duplicate
accounts, trailing bytes and conflicting failures. The sampled programs
do not establish a universal savings rate.

The [Actions workflow](../../.github/workflows/sdk-proof-mcp.yml) runs the
following checks and saves `scan.json`.

```sh
export PYTHONPATH="$PWD:$PWD/tests"
python -B -m unittest -v tests.test_dispatch_envelope tests.test_scan_profile
python -B -u -m scale.matrix.scan_profile --out "$RUNNER_TEMP/scan.json"
```
