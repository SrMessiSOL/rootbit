# State transition migration experiment

Owner-directed branch work. C07 and C08 remain open. Before implementation,
define a refillable two-bucket state machine with signed time, fractional
carry, saturation and atomic failure. Separately exercise a timelock through
proposal, delay change, execution, rent checks and cancellation. Compare
the same state bytes and errors with Rust and Anchor before interpreting CU.
Do not count a host clock input, symbolic accounts or balances as live CPIs.

## Scope and decision

Manual ports of [Solana Foundation examples](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4/security).
These are multi-instruction teaching programs, not production protocols.
The first tests fractional u128 accounting, two constraints and SPL withdrawal.
The second independently tests a different workflow, authority, signed delay,
permissionless execution, cancellation and rent. Both need PDA creation.
Do not turn these fixtures into compiler options. These tests do not demonstrate
automatic porting, full instruction equivalence or suitability for Percolator.

## Two different measurements

1. Common interface. rate_limit.root and timelock.root isolate state transitions.
Rust and Anchor adapters share the Rust transition, so they are not independent
mathematical oracles. run_ports.py separately models expected results in Python.
144 + 338 scenarios, four builds, 1,928 executions including errors and rollback.
Successful medians below use 57 and 96 cases per build. Each cell is ELF bytes / CU.

| Kernel | Rootbit expanded | Rootbit native | Rust | Anchor |
|---|---:|---:|---:|---:|
| Rate | 13912 / 1107 | 14088 / 1135 | 8712 / 706 | 56824 / 1118 |
| Timelock | 5816 / 186 | 5944 / 186 | 2048 / 80 | 50856 / 482 |

Neither leaf saved space or CU. Keep calls explicit. Record array access
dispatch grows with capacity. Investigate general indexed addressing and measure
before changing defaults. The small Rate difference versus Anchor is not a
general advantage.

2. Original instruction handlers. Compiled upstream Rust/Pinocchio and Anchor
sources unchanged in isolated manifests, resolving workspace dependencies,
dropping dev dependencies and using our release profile and locks. This is
not an upstream release build. LiteSVM, fresh state per case, eight deterministic
admin keys (17..24), separate fee payer, 16 scenarios x 3 builds x 8 = 384.
CU medians for successes. Ranges and all failures are in evidence/originals.csv.

| Case | Rust/Pinocchio | Anchor | Rootbit | Rootbit ELF bytes |
|---|---:|---:|---:|---:|
| Rate 10 initialize | 21164 | 34304 | 22960 | 6048 |
| Rate 0 withdraw | 4358 | 12248 | 8504 | 16632 |
| Timelock 10 initialize | 4506 | 8153 | 4410 | 3568 |
| Timelock 12 propose withdrawal | 3312 | 8773 | 3031 | 4992 |
| Timelock 13 propose delay | 3267 | 8367 | 3042 | 4992 |
| Timelock 0 execute withdrawal | 573 | 4457 | 3367 | 4416 |
| Timelock 4 execute delay | 355 | 3777 | 3331 | 4416 |
| Timelock 5 cancel | 223 | 2564 | 3191 | 2048 |

Original full ELF bytes are 22312 / 207088 for Rate and 17776 / 206064
for Timelock (Pinocchio / Anchor). Rootbit loads a separate entry point under
the same test program address in isolated VMs. Repeated sizes denote shared
handlers. Neither summing them nor citing the smallest is a deploy comparison.
Next gate is a single dispatcher per program and sequential transactions under
one ID, including malformed account and permission tests. Never swap an ELF in
a production workflow to emulate dispatch.

Rejections in Rate are over limit (1), zero (2), failing SPL debit (3) and
invalid capacity (11). Timelock rejects early execution (1), wrong destination
(2), insufficient rent reserve (3) and invalid delay (11). Assert relevant
state bytes, balance deltas, status and payer fees. This is not full trace
equivalence. Original errors are interpreted per implementation, including
Anchor's offset and unchanged downstream SPL error. Rootbit uses compact
state, explicit sysvars, a nonce for proposal validation and an extra destination
placeholder for delay changes. PDA search and extra checks affect CU. Rootbit
withdrawal spans 5504..11504 CU. Do not remove validation to win a benchmark.

## Failures and tradeoffs

- A native call initially overwrote the input pointer in r0. A second bucket
  exposed the bug. Restore the pointer and isolate leaf error labels. Check
  argument lifetime, arithmetic failures and emitted local calls.
- Debit during refill could report a limit before a malformed second window.
  Validate/refill both before debiting. Include zero amount, competing errors
  and maximum delay. Check rollback after an external transfer fails.
- Requiring owned state before creation prevented initialization. Use a
  bounded fresh lifecycle, post-CPI checks and the same primitive for both
  programs. Reject early access, duplicate creation and conditional creation.
  External derivation may validate an ATA but must not grant signer rights.
- The unit rent multiplier, fixed account layouts, legacy token mint and
  separate instructions limit compatibility. No prefunded PDA path. No
  portable proof of safety or verified source-to-ELF translation here.
- Cargo's offline cache lacked six dependencies. vendor_ports.py checks
  upstream lock hashes. Unused patches in the smaller program are expected.
  Locked rebuild produced the same hashes locally. This is not a clean-machine test.
- Regression runs matched 1830 historical rows, 132 loop, 350 collection,
  400 integer application and 332 composition cases. The numerical driver
  passed all ten types. LF suite 131/132 passed, test_style.Style.test_roundtrip
  hit Windows symlink permission 1314. After additional PDA guards the focused
  suite passed 5/5 and both comparison drivers passed again.

## Reproduction

Use Python 3.12+, solders 0.29.0, the existing scale environment and local
SrMessiSOL/rootbit checkout 80333d1685449a56c0e81159550e44ff50b4bd6e at
../compare. Use a clean output directory. Requires curl, Cargo with cached
registry dependencies, 1.89.0-sbpf-solana-v1.52 and platform-tools v1.52.
Vendor fetch needs network. Commands from repository root in PowerShell.

```powershell
git clone https://github.com/solana-foundation/program-examples ../port-src
git -C ../port-src checkout --detach dbda10716155e8a00ca2023d8660c32035bf17c4
python scale/vendor_ports.py ../port-src ../port-out
python scale/build_ports.py ../port-out
python scale/build_upstream.py ../port-src ../port-out
foreach ($n in 'withdraw','execute','cancel','init_rate','init_timelock','propose') {
    python rootbit.py scale/$n.root -o ../port-out/$n.so
    if ($LASTEXITCODE) { throw $n }
}
python scale/run_upstream.py ../port-out
python scale/run_ports.py ../compare ../port-out
python scale/summarize_ports.py ../port-out
python -m unittest discover -s tests -p test_blocks_checked.py
```

Compare regenerated CSV files against scale/evidence. ports.csv records the
native and expanded modes, not a ranking. See the manifest for files present
on disk. The expanded control is built in memory.
