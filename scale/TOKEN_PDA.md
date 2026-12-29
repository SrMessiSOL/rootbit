# Prefunded token accounts and external CPI writes

## Promises

**OnlyIf** A writable signer can sponsor a classic token account at a
canonical PDA of this program. The destination must be writable, owned by
System and have zero data. A successful write privilege delegated to a
terminal transfer must have been granted by the runtime.

**Works** Given an initialized classic mint, enough funds, compute and the
unit-multiplier rent schedule, an empty or prefunded address can become
a 165-byte token account for the specified authority. A funded address
must not require the sponsor to pay twice.

**Effect** The sponsor pays only the rent shortfall. System allocates
and assigns the PDA. InitializeAccount3 binds the mint and authority.
Failure aborts the transaction before the success event, including any
local writes made before CPI. Solana charges transaction fees separately.

## API

```text
account sponsor mut signer
callee sys "11111111111111111111111111111111"
account beneficiary
account asset metadata:opaque82
account wallet mut
callee classic "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
pda wallet = ["gift", beneficiary.key, asset.key]
create_pda(sponsor, wallet, sys, classic, asset, beneficiary)
accept
```

The four-argument form creates program-owned storage and requires an
unfunded address. The six-argument form creates SPL storage and permits
an existing balance. Its only permitted continuation is an optional
log64 of captured scalars followed by accept. The authority may be the
PDA itself. The address is derived once from literal and account-key
seeds before checking privileges. Data reads require validated layouts.
Each CPI builds fresh account infos using the current length and owner.
This matters because the two System CPIs change those values.

This first version supports ordinary roles, exactly the two pinned
callees, one local PDA, and a fixed read-only 82-byte mint. The compiler
rejects additional account effects, aliased roles, Token-2022, explicit
bumps and variable seeds. Rent comes from the VM. The checked model
rejects non-unit multipliers and a product that would overflow u64.

## Optional transfer error policy

`bundle(routes, decode_first=True, runtime_cpi_writes={source: ("left", "right")})`
asks Solana to enforce these writable privileges at the terminal
TransferChecked. Omission retains entry checks. The emitter always
requests writable CPI metas. A read-only role can therefore produce
PrivilegeEscalation after prior checks or a prior validation error.
The policy changes error order and execution cost. It never authorizes
a local write to a selected account.

The linker checks the typed effects and decoded IR. Only plain external
roles with no layout, local writes or alias are eligible. A single
unconditional classic TransferChecked must dominate every successful
exit. An authority using sign_with may be the source itself. Programs
using other CPI shapes keep the default checks.

## Evidence and limits

Run `python -m unittest discover -s tests -p test_token_pda.py` and
`python -m unittest discover -s tests -p test_cpi_writes.py` with solders.
The sponsored wallet exercises a different beneficiary and a non-default
rent rate. Receipt settlement checks success, read-only operands, a
preceding rejection and rollback of a local receipt. These executions
test the runtime contract. They do not prove the external programs or
guarantee success across all VM feature sets and CU limits.
