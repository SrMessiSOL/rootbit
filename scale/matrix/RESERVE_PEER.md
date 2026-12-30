# Reserve ledger comparison

Replay the [reserve ledger](LENDING.md) with the same signed transactions,
initial accounts and rational oracle. The existing 22 histories cover 48
transactions, including multi-instruction rollback. Match the first error,
instruction index, account contents and metadata, fees and absence of calls,
return data and program logs. Compare successful and rejected CU separately.

The [GitHub Actions workflow](../../.github/workflows/reserve-peer.yml) uses
the harness head and compiler `5ed6346e2b94e39e344d87d6368cab38aa481890`
in separate checkouts. Dispatch it on the harness revision to repeat the
comparison. It builds the Rust peer twice with Anza v1.59, compares the
stripped ELF bytes and records revisions, tools, flags, hashes and per-case
results. The combined and scalar profiles differ only in scalar
cleanup. The two wrong-store controls exercise the same oracle on both.

The first run on 8e530ff4 measured 3,995,050 CU in the scalar profile
and 332,220 CU in Rust over 48 transactions. Keep those two profiles and
separately measure wide ratios, compact ratios, both together, and both
with the path, quotient and field bounds enabled. Record all regressions
and options. The additional profiles measure tuning sensitivity without
changing the scalar cleanup gate.

The Rust peer uses the aligned loader ABI with a selector-zero 34-byte
payload, a 48-byte reserve, a variable-length book and a separate signer.
Its direct entrypoint keeps the decoded role pointers. Both floor divisions
operate on full 64-by-128-bit products. The debt sum retains bit 129.
The implementation uses single-word division when both operands fit and
skips an upper quotient limb only when it is proved zero. These choices
affect cost. The comparison measures these implementations on this corpus.

The oracle assumes a valid loader buffer and conserved balances. Rootbit
and Rust additionally check intermediate rate overflow and supply underflow.
The last-share debt check agrees with the oracle under those assumptions.
The histories do not cover every malformed account or arithmetic input.
Rootbit's linked record checks cover selected accesses only. They do not
certify the Rust ELF. The model excludes interest accrual and token transfers.
