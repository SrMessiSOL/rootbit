# Production protocol experiment

Historical figures from 5515aee. See [current matched settlement](LIFECYCLE.md) for the expanded protocol and new evidence.

Define the observable contract first. Use SPL Token Swap's constant product curve with two minimum-one fees. A trade must preserve xy, round the destination up, recompute actual input, honor minimum output and roll back failures. Keep protocol decisions in source. Compare identical packed transitions before considering full settlement. Separately require two earlier ports to dispatch all operations without replacing the loaded ELF. No specializations.

## Findings and decision

This is a partial manual port of the historical [SPL Token Swap](https://github.com/solana-labs/solana-program-library/tree/264ca72de06b0c2b45c0b15d298000fe3f82db2e/token-swap/program) constant product path. No deployed binary was attested or replayed. Do not infer production compatibility or benchmark leadership.

| Same packed transition | ELF bytes | Successful CU min / median / max |
|---|---:|---:|
| Rust | 10384 | 691 / 1150 / 2108 |
| Anchor | 59208 | 1114 / 1564 / 2521 |
| Rootbit | 15280 | 751 / 2417 / 6757 |

552 cases per build, 124 accepted and 428 rejected. All 1656 LiteSVM executions matched a Python integer oracle for status, complete state and rollback with account metadata and fee checks. The deterministic corpus stresses boundaries, not realistic frequency. Rust and Anchor use the same exact pinned upstream swap, fee and ceiling functions extracted by hash, with our own identical packed adapter. Anchor adds Accounts validation. Custom errors 6000..6004 are the harness contract, not upstream ABI errors. Input quantities are u64 and arithmetic uses u128. A first hand-transcribed Rust control was replaced with the extracted code. First pass missed the valid disabled fee 0/0. Added 72 cases after reading validate_fraction and reran. Avoid extrapolating from the original 480.

settle_swap.root is a separate 19336-byte Rootbit experiment. It consumes 324-byte v1 state, legacy SPL token accounts, canonical authority, A to B only, trader-owned source, zero owner fee, two CPIs. In the local VM, 1000 spent returned 1976 for 5013 CU. Four rejection probes preserved token accounts, then a trade spent 100 and received 193 for 5015 CU. Frozen and synthetic overflow fixtures change destination state between probes. No real chain transactions. These costs have no equivalent Rust/Anchor settlement control yet. Missing reverse routing, LP fee minting, delegation, other curves, deposit, withdrawal, initialization and complete upstream account/error equivalence. Avoid treating a partial instruction as a protocol migration.

## Language changes and failed assumptions

- The linker walks distinct aligned accounts, checks count, tag length and selector and leaves per-handler validation intact. Original tuple labels were incompatible with the assembler. Use generated labels and reject unsupported ELF layouts. Identical sources share a body. Walk and handler parse are duplicated, so this favors simplicity over optimal CU. Rate Limit 23128 B vs Pinocchio 22312 and Anchor 207088. Timelock 15192 vs 17776 and 206064. Dispatch replay matched 384 cases, plus separate persistent Rootbit flows. Rate Limit liquidity is seeded after creation. Timelock rejects early execution, then executes, proposes again and cancels. No ELF replacement. Prior 1928 kernel rows unchanged.
- Mutable fixed records of u64 members use one bounded strided span with checked accesses. Two, sixteen and sixty-four entries yielded 2584 B each. Mixed layouts retain expansion. Calls may refer to earlier native u64 arithmetic functions with 1..4 parameters and depth up to eight. Reverse emission avoids unresolved sites. No recursion, general block ABI or borrow checker. A second three-field stock program checks nested subtraction and rollback. The test initially supplied bytes instead of text to the encoder, fixed in the runner.
- Computed transfer amounts initially failed type checking. Lower exact-width CPI locals to their bound scalar names. First transfer counter incorrectly assumed a textual log. Count actual token invocations. Frozen destination fails before CPI. A synthetic impossible global supply with a maxed destination unexpectedly succeeded locally, so check destination capacity explicitly before either transfer. This does not establish a live network bug. No demonstrated second-leg failure rollback here.
- No hash, address, fixture or protocol predicate selects compiler optimization. Hash checks refer only to upstream build inputs. The most important next test is a matched settlement adapter and full lifecycle replay. Profile wide division independently across multiple programs before changing it. Consolidate the duplicated curve source before widening the settlement surface.

## Repeat

Use the dependencies in PORTS.md including original example builds in ../port-out. Download raw upstream sources without line-ending conversion. Commands in PowerShell from repo root.

```powershell
$base='https://raw.githubusercontent.com/solana-labs/solana-program-library/264ca72de06b0c2b45c0b15d298000fe3f82db2e'
foreach ($n in 'constant_product','calculator','fees') { curl.exe -fsSL "$base/token-swap/program/src/curve/$n.rs" -o "../$n.rs" }
curl.exe -fsSL "$base/libraries/math/src/checked_ceil_div.rs" -o ../ceil.rs
python scale/build_ports.py ../port-out swap
python rootbit.py scale/swap.root -o ../port-out/swap.so
python scale/build_live.py ../port-out
python scale/run_pool.py ../port-out
python scale/run_swap.py ../compare ../port-out
python scale/run_settlement.py ../port-out
python scale/build_dispatch.py ../port-out
python scale/run_upstream.py ../port-out --bundle
python scale/run_sequence.py ../port-out
python scale/check_indexed.py ../compare ../port-out
python scale/run_ports.py ../compare ../port-out
python -m unittest discover -s tests -p test_blocks_checked.py
```

See evidence/swap.csv, settlement.csv, dispatch.csv and protocol-elf.csv. These are targeted runs, not a new full-suite certification.
