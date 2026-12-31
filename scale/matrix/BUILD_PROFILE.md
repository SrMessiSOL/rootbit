# One experimental source profile

Given the same self-contained Rootbit program, the CLI, stdio MCP and
standalone benchmark should produce identical binary IR and ELF. Where ABI 1
applies, they should agree on the complete ABI, including account order,
signer and write privileges, and the TypeScript generated from that ABI.
The profile must never depend on program names, source paths or measurements.

## Select a profile

```sh
python -B rootbit.py program.root --profile experimental --emit so -o program.so
python -B rootbit.py program.root --profile experimental --emit json -o program.json
python -B rootbit.py program.root --profile experimental --emit idl -o program.idl
python -B rootbit.py program.root --profile experimental --emit ts -o program.ts
```

Pass the same source text and `"profile": "experimental"` to
[the MCP tools](../../tools/agent/README.md). For project sources with imports
use the expanded source. MCP never resolves arbitrary file paths.
The JSON report includes `build_manifest` with version, lowering, policy,
options and SHA-256 for the IR, ELF and ABI. The ABI digest covers CLI IDL
bytes including the trailing LF. It is null when ABI 1 cannot express the
program. A digest identifies an artifact and carries no proof by itself.

## Policy and exclusions

The [shared definition](../../rb/build_profile.py) extends the #128 standalone
policy with immutable instruction seeds and CPI descriptor reuse when
the IR records `checked integers`. Both are shared with experimental bundles.
The [custody study](../../examples/custody/README.md) isolates each change
against the exact #130 bundle profile. Other programs keep ordinary
emission and report `standard`. Existing builds without the option are
unchanged. CLI compilation policies cannot be combined with the profile.
Pre-encoded input cannot establish the source lowering and is rejected.
Bundles have a separate ABI with selectors and linker settings. Historical
controls and native loop trials retain their original options.

The benchmark rebuilds using explicit historical options and checks that
its IR and ELF agree with the shared compiler. The [Actions parity
check](../../tools/agent/check_profile.py) also uses an independent process
for each front end. It verifies the standard path and the checked matrix
against the reference configuration. The tests keep IR proof scope separate
from machine-level claims. Source verification and ordinary simulation
still reject unsupported input instead of downgrading the chosen policy.

## Certificate and dispatch evidence

Use `rootbit certify CONTRACT.promise --profile experimental --against program.so`
for a complete independent promise under the verifier's supported assumptions.
Any byte mismatch blocks the certificate. The [MCP tool](../../tools/agent/README.md)
accepts the same promise inline and requires the expected binary digest.

The [dispatch comparison](SCAN_PROFILE.md) keeps the historical account-first
entry point separate from the decode-first experiments. It measures account
scanning, operand reuse and a final branch rewrite on identical signed inputs.

## How much comes from repeated arithmetic?

The [arithmetic study](arithmetic_reuse.py) replays all 49 standalone
programs. First it gives each scalar expression a fresh identity to
disable only arithmetic reuse. It then checks whether treating reversed
operands as equal for commutative operations offers additional savings.
The runner changes only the expression key inside a temporary test
context. Both controls retain the same lowering, immediate folding,
frame policies, liveness analysis and signed inputs. Neither control
is selectable by the compiler user.

Inspect `arithmetic-reuse.json` in the frame-values artifact. Each row
checks the named image, signed receipts and CU against the original run.
The controls include repeated sums, reversed sums and reversed differences.
Report any cost increase separately. These measurements establish the
marginal effect of this pass in the current pipeline, without assuming
that every repeated sequence is safe or profitable to share.
