# RootScript compatibility

The two upstream examples must produce their checked-in Rootbit source byte for
byte and compile to ELF with the checkout under test. Changing the Memo
instruction name or removing write access from the transfer destination must
produce the corresponding RootScript diagnostic with no generated output.

For Anchor, the runner fetches [Raydium's unmodified CPMM IDL](https://github.com/raydium-io/raydium-idl/blob/e7e0c96fe77bcf6a020b84a44c47a722aac8e359/raydium_cpmm/raydium_cp_swap.json)
and verifies the Git blob ID. A caller passes all 13 named accounts to
`swap_base_input` in reverse order. The generated CPI must restore the IDL
order, read/write/signer modes, eight discriminator bytes and both u64
arguments. Removing the payer's signer flag must produce a diagnostic.
The caller must compile to ELF. No pool, token routing, PDA derivation,
account aliasing or live swap is exercised.

Run on a disposable GitHub Actions Linux runner with Python 3.12 or 3.13,
the hash-pinned packages from `tools/security/litesvm.lock`, Git and Rust
1.98.1 installed through rustup. Run from the repository root.

```sh
OUT_DIR="$RUNNER_TEMP/results" bash interop/rootscript/run.sh
```

The script fetches [RootScript at 9382af7](https://github.com/glowiedev/RootScript/tree/9382af790561475514d5990e9f9c47eecccf2fb0)
and builds its CLI with the upstream lockfile. The examples use Codama IDLs.
The signed LiteSVM replay executes the generated SPL transfer ELF against
SPL Token starting at balances 7 and 5. Transfers of 3 and 3 then 4 must
succeed. Zero must fail before CPI with status 13. An overdraft of 8 or 6
then 2 must fail at the overdrawing instruction with SPL error 1. The latter
must roll back the first transfer. Check nested instruction data, account
order, both token accounts, authority and payer, including the fee on failure.

`rootscript.json` records revisions, versions, hashes and case results. Memo
and the Raydium caller are compile-only. The three fixtures and three
diagnostics leave editor integrations, deployment, other instructions and
formal equivalence outside the claim.
