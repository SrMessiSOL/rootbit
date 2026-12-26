# Checked integers in Rootbit v4

Experimental scope on experiment/v4-scale, based on v4.0.0. No release change.

## Behavior first

A settlement must preserve negative positions and reject an unrepresentable
result even if an outer division would bring it back in range. A sensor must
compare signed readings correctly after calibration. A royalty payment must
retain the remainder and reject invalid basis points before multiplying.
A bounded series of adjustments must leave the input account unchanged if
even its last addition fails. The transaction payer still pays the fee.

## Source and decisions

```
program settlement
checked integers
input price:u64 size:i64 divisor:u32
account trade signer mut owned pnl:i128
let delta:i128 = i128(price) * i128(size) / i128(divisor)
trade.pnl = trade.pnl + delta
accept
```

The first settlement attempt failed on an unknown i128 local. Extending
unsigned storage alone would give the wrong order for negatives and lose
overflow at narrow intermediate widths. Use exact-width expressions and
explicit checked conversions instead. See [language rules](../LANGUAGE.md).

* Reduce signed arithmetic to magnitude and sign with canonical zero. Compare
  high limbs first in significance. Subtraction changes the effective sign
  without first negating MIN. Reuse v4 unsigned limb operations, multiplication
  and division. Reject the two MIN and -1 division/remainder cases even though
  a mathematical remainder of zero fits.
* Serialize little endian in two's complement. A 16/32-bit field uses 2/4
  bytes, a 128-bit field two u64 limbs. Snapshot operands before assignments.
  The source metadata dictionary records integerFields. RBB retains physical
  operations. The internal __rbi_marker local selects checked guards and
  disables straight-line optimization. This is a transitional representation.
  A proper typed IR would remove reliance on this marker.
* Existing unannotated legacy programs keep their lowering. The compiler
  reserves __rbi_marker. Typed source also reserves __rbi_ and __rb17.
  Ignore comments when detecting the mode. Implicit mixed types, out-of-range
  literals, unsupported operators and verification requests must fail.
* One general path for all programs. No source names, hashes, program constants
  or instruction offsets select an optimization.

## Evidence

Rust checked operations and TryFrom provide the expected values for 170
compiled kernels. Seed 735 plus explicit boundaries, cross-limb carry,
signed extremes and zero. 3,369 LiteSVM transactions, 2,282 successes and
1,087 expected arithmetic failures. Check exact account bytes, status,
owner, funds, payer fees and the static instruction estimate for these
syscall-free examples. See [matrix](evidence/integers.csv).

Four separately specified programs use Python integer expectations, seed 414.
Check byte equality across the compiler API, CLI, --no-specialize and RBB.
[Transaction results](evidence/integer-programs.csv) include 283 successful
calls and 117 expected rejections. Peak CU includes rejection paths.

| Program | Accepted / 100 | ELF bytes | Peak CU | Static estimate |
| --- | ---: | ---: | ---: | ---: |
| [Settlement](settlement.root) | 64 | 6616 | 578 | 1698 |
| [Temperature](temperature.root) | 83 | 2656 | 257 | 270 |
| [Royalty](royalty.root) | 60 | 3856 | 374 | 2548 |
| [Offset](offset.root) | 76 | 2328 | 5645 | 6836 |

Offset case 3 starts at i64::MAX - 2 and adds 1 three times. Two writes
succeed before error 11. LiteSVM reports the original bytes. Limit violations
return 13 and excessive basis points return 31. These are internal programs,
not independent external audits. CU and size are observations, not targets.

## Reproduction

Use the [scale setup](README.md), Python 3.11+, solders 0.29.0, rustc,
and the existing Compare checkout at 80333d1685449a56c0e81159550e44ff50b4bd6e
for the transaction runner and Rust oracle. The historical regression also
requires the archived scale-v0 baseline. Run from the repository root.

    python -m unittest discover -s tests -p test_integers.py
    python scale/run_numbers.py ../compare ../numeric-reg
    python scale/run_integer_programs.py ../compare ../numeric-reg
    python scale/regress.py ../compare ../scale-v0 ../numeric-reg
    python scale/native.py ../compare ../numeric-reg
    python scale/run_collections.py ../compare ../numeric-reg

The matrix emits numbers.csv. The program runner emits integer-programs.csv.
All 16 prior programs retained their ELF hashes and all 1,614 + 216 archived
rows matched. Native loops matched 132 cases and collections 350. Rust and
Anchor baselines were reused. These runs do not establish relative speed.

## Limitations and next decision

This is a scalar frontend pass, not a general typed bytecode or proof.
The expanded operations can increase CU, code size and compiler resource
use. Offset is already the most expensive of these four examples despite
its small ELF. Keep this path experimental. Test composition with arrays,
slices, structured data, CPI and generated clients before making it default.
Physical fields still surface in tooling. Explicit verification is rejected.
The new source path has expression, expansion and existing backend limits.
No bitwise or shift semantics are promised for these typed expressions.
A passing finite corpus cannot establish equivalence for all 128-bit inputs.
The next test should combine multiple signed fields in a collection, then
repeat on a second application without program-specific rules.

## Compatibility log

The first implementation detected new field types automatically. This caused
two failures in test_semantics (test_cli and test_diagnostics). In particular
an old source containing input n:u32 silently switched modes instead of
returning RB203. Require the checked integers directive for every new program.
The existing nine semantics tests now pass without changing their fixtures.
The three integer tests cover comment neutrality, mode selection, unsupported
proofs, implicit conversions, bad literals and unsupported expressions.

Final LF checkout run with test dependencies, python -m unittest discover
-s tests -v. 123 of 124 passed. test_style.Style.test_roundtrip could not
create its symbolic link on Windows (WinError 1314), also recorded in
COLLECTIONS.md before this change. No tests skipped or relaxed. The rerun
after changing mode selection reproduced both numeric CSV files exactly.
