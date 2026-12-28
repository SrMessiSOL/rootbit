# Single-instruction comparison and remaining catalog coverage

The pinned checkout built 86 distinct reference ELFs. These are local LiteSVM execution fixtures. A built reference does not imply a complete Rootbit port.

## One instruction per transaction

Cells are transaction CU / signed bytes. Each successful sample uses the same account state and amount across the compared implementations. Two-decimal mints are shown. Six-decimal and failure cases are in once-results.json. The 111 runs include previous versions and references.

| Workload | Rootbit two instructions | Rootbit one instruction | Pinocchio |
|---|---:|---:|---:|
| default_account_state | 8223 / 479 | 8118 / 464 | 8418 / 465 |
| interest_bearing | 8585 / 479 | 8480 / 464 | 8664 / 465 |
| mint_close_authority | 6182 / 511 | 6077 / 496 | 6269 / 466 |
| multiple | 8214 / 511 | 8109 / 496 | 8292 / 466 |
| non_transferable | 6051 / 479 | 5946 / 464 | 6126 / 465 |
| permanent_delegate | 6098 / 511 | 5993 / 496 | 6181 / 466 |
| transfer_fee | 8820 / 487 | 8715 / 472 | 9077 / 465 |
| immutable_owner | - | 5725 / 496 | 5739 / 464 |
| memo_transfer | - | 6100 / 496 | 6104 / 463 |
| refund | 10446 / 457 | 7129 / 441 | 7213 / 432 |

## Stripped program sizes

| Workload | Two instructions | One instruction | Pinocchio |
|---|---:|---:|---:|
| Seven mint routes | 15008 | 21632 | 17320 |
| Two account routes | - | 6408 | 17320 |
| Escrow refund | 6800 | 4576 | 19864 |

The two Rootbit bundles for mints and accounts are separate deployments. Pinocchio includes all nine operations together. Its escrow program also supports other instructions. Binary size is not normalized for surface area.

Checked System CreateAccount now supports a bounded constant allocation followed by a pinned Token-2022 setup call. Rootbit checks the resulting data length and owner and reloads the dynamic length for CPI. Examples opt into this sequence explicitly. Rootbit receives role keys and the fee cap as inputs. Pinocchio calculates the fee cap on chain.

Refund validates the live token balance before CloseAccount and requires zero lamports and zero data length after it, then retires the same authorized PDA. close_denied requires a successful token transfer followed by a failed close and exact rollback. The two-instruction baseline also remains available.

## Additional paths

| Topic and operation | Rootbit CU | Reference CU | Scope |
|---|---:|---:|---|
| Rate limit, initialize | 21083 | pinocchio 19610 | Two buckets and ATA. Rootbit creates the ATA in a separate instruction. |
| Timelock, cancel | 3180 | pinocchio 184 | Rootbit additionally validates the proposal PDA using an input index. |
| Token group pointer | 7514 | anchor 55035 | Self-authorized group pointer initialization. |
| On-chain mint metadata | 9307 | anchor 19269 | Fixed field lengths. Rootbit uses a second Token-2022 instruction. |
| World Cup, lock | 125 | pinocchio 1354 | State transition only. Pinocchio emits a self-CPI event. |
| Gacha, settled fee withdrawal | 4699 | pinocchio 6095 | Preserves rent and pending pulls. Rootbit omits the event CPI. |
| Pyth, read price | 249 | anchor 9541 | Synthetic full and partial updates. Numeric fields logged as raw words. Anchor also logs the feed ID. No price-consumption policy. |

## Additional interoperability checks, excluded from performance comparisons

* cNFT Burn, cNFT Vault and Cutils. Twelve traces with two proof accounts and two nonce values compare the invoked program, ordered account keys and exact payload against Anchor, including downstream error propagation. Rootbit uses an additional checked asset PDA in Verify. A success/error observer replaces Bubblegum and SPL Compression. No real proof, ownership transition, downstream privileges or burn is established.
* BN254 and BLS12-381. Two valid G2 additions using the public generator constants return byte-identical output to Pinocchio. Both short messages are rejected with different error codes. The experiment links an SDK syscall adapter to a checked Rootbit entry point. It is not a general curve API in the language.
* Migration. Two fixed three-signer examples execute the original Pinocchio multisig verifiers both directly and through Rootbit CPI adapters. The exact payload is checked. This tests interoperability, not a replacement verifier or an independent performance comparison. Groth16 and Poseidon variants are only built.

## Reproduction

Use the pinned setup in README.md. From this directory, with a clean disposable upstream checkout, build all reference projects. The vector generator uses only published test inputs. Never reuse the example keys.

    python build.py basics/ tokens/ security/ games/ compression/ oracles/ cryptography/
    npm install --prefix ./artifacts/vectors --no-audit --no-fund --ignore-scripts @noble/curves@2.2.0
    node vector.mjs > artifacts/vector.hex
    python once.py
    python more_cases.py
    python price_cases.py
    python compressed.py
    python curve_cases.py
    python migration.py
    python single_report.py

Use assertions-enabled Python. Do not add overlapping run counts to the previous suites. See reference-hashes.json for the exact local build inventory.
