# Frozen experiment at 395b131

SPL Token Lending 0.2.0 from 264ca72de06b0c2b45c0b15d298000fe3f82db2e. Start with Reserve deposit and redemption, comparing original methods and normalized state. Preserve the 10^18 scaled exchange rate, floor twice, use the actual initial ratio of one despite a conflicting comment, and roll back on failure. The fixture uses a signer-owned test account, not the protocol ABI. It excludes token CPIs, obligations, liquidation, oracles and interest. A passing fixture cannot count as a migrated protocol.

Frozen compile failed on line 6 with expected integer type. Wide locals were unavailable. No ELF.

## Post-freeze decisions and failures

Frozen commit 22f630b contains the initial source and no compiler change. The candidate compiled the same source after general support for 256-bit locals, temporary limbs, nested arithmetic and checked casts. Original Rust Reserve methods built on the host with no-entrypoint and an isolated locked graph. The native runner initially raced compilation, then emitted a withdrawal diagnostic on stdout. Wait for the build and remove just that known diagnostic before requiring one answer per case.

The first compiled ELF exhausted 200,000 CU for a deposit of 100 into 100 available with a supply of 50. Shift away whole zero words in any large dividend, then perform bounded restoring division over the remaining width. Same 96 cases now match 78 successes and 18 failures. Compare available amount, supply, output and unchanged borrowed amount on success, transaction rollback on rejection. Rust host errors are collapsed to rejection. Rootbit arithmetic error is 11. This is not error-code or instruction-level equivalence. The normalized ELF is 77,696 bytes and consumed 2,775 to 176,865 CU. No Rust CU comparison is possible from this host oracle. Upstream uses U192 intermediates and a bounded rate. The draft uses u256 without enforcing every intermediate bound and is unsuitable for production.

The independent wide ledger dropped from 121,645 to 91,852 CU for signed large operands and from 121,571 to 91,778 for unsigned. Worst sampled signed remainder rose from 132,546 to 132,855. The extra alignment work costs CU when all limbs are populated. Keep both controls. Existing arithmetic and cast replays passed. A nested record method, a free function and indexed updates passed 48 checks across twelve widths, including bounds and overflow rollback. This does not establish arbitrary composition. Mixed narrow and wide method parameters, general comparisons, all slices, deeply nested calls and proofs remain open.

## Stateless Asks

Same SPL tree as CONTINUATION.md. One linked 24,048-byte experimental binary. Original 108,952 bytes covers more paths. Do not infer a size advantage. Explicit bump input uses the runtime create_program_address syscall. Previously only canonical bumps worked. An initial alternate bump generator caught the wrong solders exception. The current harness tries valid alternatives. Explicit alias declarations require the exact earlier account index and cannot be used as independent capabilities. Native SOL payments pin the mint and the system program. Both signer lamports after fees and recipient balances are checked.

The original 12 SPL cases, three alternative bumps, 15 SOL settlements and four SPL creator examples matched error, state and inner instructions. In one successful token example, Rust used 36,610 CU and Rootbit used 19,327. A bad allowance used 14,027 and 17,000 respectively. The first royalty draft failed because expression rendering used single quotes in a key literal. Fixed literal validation and encoding. Variable-length metadata fields use checked offset reads, owner and key checks. Zero fee must skip the creator CPI. The current draft handles a single creator paid by the taker in SPL. It does not validate all Borsh or UTF-8 constraints.

The broader replay intentionally exits nonzero. Three additional upstream successes are rejected. No creator (11 accounts) collides with the native layout and returns custom 4. Two creators (15 accounts) have no handler and return custom 1. A single SOL creator (13 accounts) collides with the SPL royalty layout and returns custom 2. Not covered are maker-paid royalties, duplicate creator accounts, arbitrary creator counts and combined validation failures. Another handler per count would repeat the earlier code-size mistake. A general solution needs typed conditional account groups, bounded heterogeneous iteration and optional CPI effects. A read-only or writable homogeneous tail does not suffice.

## Interface checks

The original tail only forwarded signers. Read-only and writable modes now forward bounded accounts with explicit permissions. The first receiver failed on is_writable metadata, now exposed with is_signer. Sixteen runtime checks include missing write permission, privilege reduction and excessive count. Mismatched tail modes are rejected at compile time.

The symbolic runner decodes emitted sBPF fragments for counts, aligned cursor movement, flags and two-program address selection. The first solver query was too large. A direct simplification also failed to establish the alignment identity. Split it into a separate solver obligation. 65 checks passed for capacities 1 through 16, three modes, a fixed nine-account prefix and a program-key check. Assumes valid loader memory, bounded data lengths and full records. Does not prove CPI serialization, full ELF, owner binding, application logic or aliases. Unsupported dynamic entry proofs remain rejected.

Token Upgrade, hook, module, indexed, original Swap, pool, settlement and live regression runners passed. The protocol and compiler tests use local data only.

## Reproduce

Use CONTINUATION.md prerequisites, Z3 4.13.4, cached Rust crates and a native Rust toolchain. Run from branch root without Python optimization. Both protocol sources come from the same pinned checkout. The last command deliberately reports the three mismatches.

```sh
python scale/build_lending.py ../solana-program-library-264ca72de06b0c2b45c0b15d298000fe3f82db2e/token-lending/program ../port-out
python scale/check_reserve.py ../compare ../port-out
python scale/check_long.py ../compare ../port-out
python scale/check_quad.py ../compare ../port-out
python scale/check_records.py ../compare ../port-out
python scale/check_tails.py ../port-out
python scale/prove_interfaces.py
python scale/build_upgrade.py ../solana-program-library-264ca72de06b0c2b45c0b15d298000fe3f82db2e/stateless-asks/program ../port-out
python scale/check_asks.py ../port-out
```

LF archive discovery with native-deps passed 132/133. Windows symlink creation in test_style.test_roundtrip remains blocked as in the baseline. Separate protocol replay failures are not part of that count.
