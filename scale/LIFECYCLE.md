# Matched settlement

Require exact token deltas, failure rollback, matching CPI counts and correct authority for both directions, with one ABI across independent builds. Test in local VMs only. Preserve earlier evidence. Reject unsupported fee configurations explicitly.

## What is measured

Manual partial port of SPL Token Swap at 264ca72de06b0c2b45c0b15d298000fe3f82db2e. Compare one ELF per language with three handlers: constant-product swaps both ways, proportional deposit and proportional withdrawal. Identical custom instruction format (including a direction byte), local LiteSVM, prefunded synthetic v1 pool, classic SPL Token and canonical pool authority. Rust uses Solana crates, Anchor adds derived Accounts checks on top of the same Rust implementation. Both compile extracted upstream curve functions with pinned hashes. These are controls we authored, not a deployed binary or an idiomatic Anchor #[program] build. Neither host signatures nor CU were measured on mainnet.

| ELF | bytes | swap median CU (8 successes) | first deposit | withdrawal |
|---|---:|---:|---:|---:|
| Rootbit | 38608 | 5101.5 | 6085 | 5999 |
| Rust | 54696 | 8835 | 11259 | 11116 |
| Anchor | 98488 | 8948 | 11374 | 11232 |

20 directed swaps plus 8 lifecycle steps per implementation. 84 executions. Each sequence shares state within one VM, with explicit destination fixture changes for frozen/overflow tests. Rejections preserve relevant accounts. The failed second transfer leaves the first debit rolled back. All economic expectations and CPI counts matched. In both directions frozen destinations returned Rootbit custom 7 versus InvalidAccountData from both controls. Keep raw statuses. No claim of full trace equivalence. Samples share a single PDA and a small range of amounts. Account validation and Rust SDK CPI overhead differ. Do not advertise these numbers as language rankings.

### Outstanding protocol work

No permissionless initialization or validation of every initialization invariant. No LP owner fee mint, host fee split, nonzero withdrawal fees, single-sided liquidity, other curves, Token-2022 fees, general delegates, production ABI/IDL or exact upstream errors. Pool fixtures are trusted where initialization would normally establish invariants. Real deployments and audit are out of scope for these results. The next decision is to implement full account lifecycle and reconcile fee accounting against original instructions before optimizing more.

### General language decisions and failures

* Expanded checked chains beyond two transfers for fixed-layout classic SPL operations including MintTo and Burn. Rebuild descriptors across typed calls. Unknown effects remain terminal. Tested second-leg failure and resumption. This does not generalize to arbitrary CPI effects.
* Shared pool declarations and validation live in two fixed fragments consumed by the fixture builder. Deposit and withdrawal share one handler. This removes source duplication only. No claim of cross-handler machine-code deduplication. Expanded sources are written to the output directory.
* Mixed record arrays use strided byte fields for 4..64 flat records of integers up to 64 bits and at most 1024 bytes. The initial two-element byte expansion enlarged Rate Limit from 23128 to 34792 B, so smaller mixed arrays retain the existing branch lowering. The threshold is heuristic, not an optimal cost model. Final Rate Limit 23272 B, Timelock 15192 B. The remaining size increase is recorded.
* Skip long division when a two-word divisor exceeds its dividend and return zero high remainder for a one-word divisor. The 552-case packed kernel shrank in median successful CU from 2417 to 2029 but grew from 15280 to 15616 B. Rust 1150 CU, Anchor 1564 CU. Across 1656 rows 335 improved and no CU increased. Earlier 1928 transition rows and 384 dispatch rows retained outcomes and CU. 3369 numeric probes across ten types passed. Targeted tests only.
* Runner failures included a shadowed fee key, an indentation error after extracting the runner, and a failed edit to add a generated Anchor check. Fixed these and verified both validation calls exist in generated source. The toolchain emits entrypoint cfg warnings.
* Independent check: Meteora SDK d495a3238c740ad40cee668d126efde19a769b8c, commons/src/extensions/lb_pair.rs, compute_fee and compute_fee_from_amount. Test both ceiling formulas on 300 packed mixed-record scenarios including invalid modes/rates and bounds. The rate is supplied, not derived from volatility. Separately replayed nine SDK scenarios against 0.12.0 and 0.13.1 with the existing Compare tool. CPI/log changes are recorded. This is not a full DLMM port or direct fee parity with the deployed program.

## Repeat

Follow PORTS.md and PROTOCOL.md for tools, upstream files and baseline builds. Run without Python -O. Use the following instead of the old standalone settlement build. No live RPC required.

```powershell
python scale/build_live.py ../port-out
python scale/run_pool.py ../port-out
python scale/run_settlement.py ../port-out
python scale/run_fees.py ../compare ../port-out
python scale/check_indexed.py ../compare ../port-out
python scale/run_numbers.py ../compare ../pools-reg
python scale/check_live.py ../port-out
python ../compare/experiments/rootbit_compare/dlmm.py ../dlmm-clean ../dlmm-fresh
```

See evidence/lifecycle for raw CSV files and DLMM summary. The previous snapshot is retained for regression comparison. No production readiness percentage is inferred.
