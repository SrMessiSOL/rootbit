# Frozen compiler migration

Baseline d2949c3. SPL Token Upgrade is independent of AMM arithmetic. Its complete instruction set consists of Exchange. Require burning the original balance with checked decimals, transferring the same nominal quantity from a PDA escrow and full transaction rollback on rejection. Compare supplies, token data and CPI payloads to upstream, including delegates, multisig and both token programs. First attempt uses unchanged compiler.

## Frozen result

No rb changes relative to d2949c3. Unchanged upstream 0.1.1 source built to 60432 bytes. Exchange under checked integers failed at escrow.balance (token2022 metadata missing). A classic-only variant with an explicit packed replacement mint reached line 53 then rejected BurnChecked followed by TransferChecked. Neither produced an ELF. Native import and variadic signer declarations are unavailable. No specialized lowering, manual assembly or workaround is counted as successful migration.
## After the freeze

The upstream reference is solana-labs/solana-program-library at 264ca72de06b0c2b45c0b15d298000fe3f82db2e, token-upgrade/program. Frozen source and build recipe are in 4f34231. The first attempt produced no executable. Changes after that commit are language experiments. No compiler branch selects this program, its seeds, its input data or a benchmark hash.

Exchange should take a checked token interface and a variable list of signers. Today run_upgrade.handler instead expands exchange.root into four pinned program pairs and twelve account counts each. The exported handler is the input to bundle. Compiling exchange.root by itself does not reproduce these results. A single runtime-polymorphic deployment remains open. Generating source in Python is a measurement workaround, not the intended authoring interface.

### Differential results

In a fresh local LiteSVM per execution, 288 matched pairs, 156 successes and 132 rejections. Each of four profiles runs 24 scenarios at 1, 23456 and 2^40 units. The harness compares the returned error, all non-payer instruction accounts and serialized inner instructions. Success additionally requires exact burn, escrow debit, destination credit and supply reduction. Failures require rollback. It excludes payer fees, logs, program storage, compute use and return data from equality. Addresses and decimals are mostly fixed. Classic-only extended cases repeat the plain layout. These are observations over fixtures.

| Old / new | ELF bytes with 0–11 extra accounts | Normal CU | Upstream CU |
|---|---:|---:|---:|
| SPL / SPL | 63,584 | 4,120 | 8,744 |
| SPL / 2022 | 67,776 | 5,838 | 10,579 |
| 2022 / SPL | 68,448 | 5,414 | 10,144 |
| 2022 / 2022 | 65,792 | 7,076 | 11,671 |

Normal CU here uses one unit and owner signature. Upstream is one 60,432-byte program covering both token interfaces. Every expanded profile is larger. Source generation repeats validation and CPI setup. Sharing identical native functions does not remove duplicated inline code.

### Narrow controls

For SPL to Token-2022 with owner or delegate and no extra accounts, check_controls replays eight scenarios at three amounts per implementation. All 96 comparisons matched. CU is the median of three normal successes. The common Rust body borrows raw account data. The Anchor variant adds derived Accounts validation under a raw entrypoint. It is not an idiomatic full Anchor deployment. Pinocchio uses AccountView and the crate's checked token CPIs.

| Control | ELF bytes | CU |
|---|---:|---:|
| Rust borrowed fields | 24,688 | 10,561 |
| Anchor account validation | 65,528 | 10,595 |
| Pinocchio | 15,784 | 7,036 |
| Rootbit one route | 5,016 | 5,836 |

The observed gap shrinks to 1,200 CU against Pinocchio. Identical inner instructions constrain the comparison, but differences in validation, account parsing, entrypoint, CPI construction and logging remain confounders. A compiler-only speedup has not been isolated. These controls do not accept arbitrary token programs or multisig.

### Failures and general decisions

* The typed frontend lacked Token-2022 base fields. Expose balance, token keys, supply and decimals. Only ImmutableOwner was exercised as an extension. Hooks, transfer fees, privileged delegates, malformed TLVs, arbitrary trailing data, aliasing and combined-error ordering remain unproven.
* Permit checked burn followed by checked transfer for pinned token programs. Keep extension-capable transfers terminal. Snapshot quantity before invoking burn. SPL enforces delegation and multisig. Test insufficient allowance, missing second signer and 2-of-N for N up to 11. This does not model all signer arrangements.
* Frozen destination initially returned Custom(7) before burn instead of Custom(17) during the second CPI. Explicit allow_frozen accepts initialized or frozen token state and lets SPL enforce the transfer rule. Default checks remain strict. Map named IllegalOwner and InsufficientFunds errors without changing default ABI numbers. Test each wrong owner separately. Classic replacement mints need an explicit owner check.
* The first harness wrongly compared the fee payer to its pre-transaction balance. Exclude it from state rollback. An early generated mint guard preceded declarations and was moved into the body. Pinocchio's offline dependency resolution required solana-address 2.10.0. Build warnings for Solana macro cfg values remain.
* Reuse locked use imports for native declarations. Intern byte-identical native sections and relocate local calls. Three handlers with nested calls dropped from 2,936 to 2,408 bytes. Nine paired executions matched values, overflow and CU. Distinct code with the same name stays separate. No general common-subexpression or cross-frame sharing claim.
* u256 and i256 currently support checked scalar field sums and differences using four little-endian limbs. Run 840 Python integer oracle comparisons plus four two-write ledger cases including rollback on the second write. Reject unsupported products, division and remainder. Conversion, ordering, locals, arrays, composition and proof support are pending. No protocol in this study requires 256-bit math.
* Replayed prior SPL Token Swap suites, pool, settlement, live and indexed checks. Future acceptance requires one source and one binary for both token families, bounded remaining accounts reused on a second protocol, more independent account layouts and extension behavior. Do not optimize the generated handler copies specifically.

### Reproduction from the branch root

Use Python 3.13 with solders 0.29, the compare checkout used by measure.py, Solana platform tools v1.52, Cargo's populated offline cache and the existing vendor_ports dependency directory under ../port-out/vendor. The commands assume a trusted checkout of the pinned upstream tree. This is an offline replay with cached dependencies. It has not been tested on a clean machine.

```sh
python scale/build_upgrade.py ../solana-program-library-264ca72de06b0c2b45c0b15d298000fe3f82db2e/token-upgrade/program ../port-out
python scale/build_controls.py ../port-out
python scale/run_upgrade.py ../port-out
python scale/check_controls.py ../port-out
python scale/check_modules.py ../compare ../port-out
python scale/check_quad.py ../compare ../port-out
python -m unittest discover -s tests
```

The replay writes ../port-out/upgrade.csv with both CU measurements and state and CPI equality flags. Never use optimized Python that strips assertions.

### Regression environment

Windows discovery ran 133 tests with three failures, five errors and one skip. The worktree contained CRLF fixtures with byte-sensitive digests and the active Python environment lacked jsonschema. Replayed all six affected modules (test_abi10, test_c08, test_consolidation, test_dx13, test_ir61, test_style) from Git archives with core.autocrlf=false and native-deps on PYTHONPATH, for both 4f34231 and the candidate. Each returned 19 passes out of 20. The remaining test_style roundtrip needs symlink privileges unavailable here (WinError 1314). No test or expected digest was relaxed. The full suite has not been demonstrated green.
