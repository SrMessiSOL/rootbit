# Archived community benchmark

The [v2.3 challenge](https://github.com/SrMessiSOL/rootbit/issues/1) is retired. The instructions below preserve the subsequent v2.6 reproduction method. For current experiments, consult the [matrix](scale/matrix/README.md). Each comparison belongs to its own revision, workload and runtime.

## Pick a target

* **One operation.** Improve one of the [14 financial and validator calculations](compare/full.root). Keep the shared dispatcher and all other operations in the measured ELF. Report regressions elsewhere.
* **All 14.** Reduce the arithmetic mean across 10,000 successful inputs per operation, equally weighted. Report P95, maximum, exact ELF bytes and paired wins, ties and losses.
* **Hand-tuned sBPF.** Replace or improve the current [assembly port](compare/ports/). It uses handwritten arithmetic routines and generated expression and branch expansion. Bring your own instruction scheduling and layout.
* **Signed DeFi.** Improve swap, staking, loan repayment or order fill with the same PDA checks, signatures, account changes and two SPL Token CPIs. Preserve all failure and rollback checks. See [signed measurements](compare/EXTENDED.md).

## Run a comparison

Start from [v2.6.0](https://github.com/SrMessiSOL/rootbit/tree/v2.6.0). Read the [ABI, build steps and seed policy](compare/README.md). The default replay checks reference hashes. Keep that baseline intact. For a quick finance comparison, prepare a scratch directory with the pinned vectors and your ELF in the slot for the implementation you changed. Run the commands below from the repository root with DATA pointing to an empty scratch directory and RATTLE pointing to the pinned lean-rattle checkout.

```sh
mkdir -p "$DATA/bin/c"
python3 compare/full.py "$RATTLE" > "$DATA/full.csv"
cp /path/to/your/program.so "$DATA/bin/c/full.so"
cargo +stable build --release --locked --manifest-path suite/harness/Cargo.toml --bin decisions
runner=$(realpath "${CARGO_TARGET_DIR:-suite/harness/target}/release/decisions")
(cd "$DATA" && "$runner" --full c > candidate.csv)
python3 compare/score.py "$DATA/candidate.csv"
```

Use the slot matching your ABI. The example uses C. Rattle loads kernels.so. Anchor, Quasar and TypeSOL use an eight-byte header. The harness checks the complete output account on every successful input. Follow [the review process](CONTRIBUTING.md) for third-party sources.

## What counts

Preserve inputs, outputs, rounding, checked arithmetic, account validation and rejection behavior. No precomputed answers, case detection, changed fixtures or skipped checks. Use the same LiteSVM version and settings. Report any ABI differences. Lower mean CU wins a compute comparison. Ties remain ties. Size is ranked separately. A reduced dispatcher or different workload belongs in a separate experiment.

The public corpus is for development. Before adopting a leaderboard change, rerun both versions with fresh seeds and check edge cases independently. Synthetic successes alone do not establish correctness. Report a counterexample if any port disagrees with the intended specification.

Please report security-sensitive findings privately via [SECURITY.md](SECURITY.md).
