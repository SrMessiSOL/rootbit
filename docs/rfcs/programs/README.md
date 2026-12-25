# Five programs against N0 • design review 02

These are complete behavioral designs for five deliberately bounded applications. Each specifies creation, all permitted subsequent actions, terminal behavior where applicable, state, authority, ordering and failure cases. The notation is pseudocode. None of these files is compiler input. No program has been deployed or audited. Existing N0 rules remain unchanged.

| Program | Minimal question | What N0 can already describe on paper | First missing rule |
| --- | --- | --- | --- |
| [Counter](counter.md) | Can an authority update a record? | Increment on initialized data | Fresh state creation |
| [Vesting](vesting.md) | Who may release accrued units? | Guards and checked arithmetic | Trusted slot read and custody |
| [Escrow](escrow.md) | Can two calls settle atomically? | Ordered calls, terminal failure | Verified external token layout and scoped signing |
| [Multisig](multisig.md) | Can distinct approvals survive transactions? | Fixed arrays and individual signatures | Explicit bounded indexing and evidence across invocations |
| [AMM](amm.md) | Can swaps preserve an invariant after rounding? | Fixed-width checked arithmetic and abstract effects | Full-width intermediates and live reserve reads |

[Decision ledger](limitations.md) · [Reference calculations](calculations.md) · [Execution RFC](../0002-execution.md)

## Shared contract for reading the programs

A name followed by ! requires effective signer privilege. W means writable, R means read-only. State S is W, owned by this program and validated against its unique discriminator and version. All unmarked keys and scalar arguments are immutable values. Amounts are u64 base units, slots and identifiers u64, keys Pubkey. A declared account address parameter is checked against the supplied account. Refuse unexpected positions and suffixes. Lists below describe named roles, not a published byte ABI. Manifest order is the written order. Program identities and account schemas must be pinned before deployment.

Apply RFC 0002 entry checks, then the relationships listed for the handler, then guards in written order, then the operations. A missing signature fails role validation before an incorrect signed key fails Authority. Every named check that fails terminates execution. Propagate host errors. On any unsuccessful transaction restore application state under the host rollback rules. Success returns unit unless a value is specified. Unlisted fields are unchanged. There are no hidden administrative actions, callbacks or upgrade paths in these designs.

### Proposed host operations outside N0

**Fresh** takes creator!, payer! W, new state address W, System Program R and an instance id. Derive the canonical state PDA from a fixed program-specific domain, creator key and little-endian id. Require the expected address and a never initialized instance. Allocate, fund rent and initialize atomically. Retain terminal records to prevent reuse. A prefunded address is a separate lifecycle case, never evidence of valid initialization. The host adapter must specify safe treatment of prefunding before implementation. Payer and creator may explicitly reuse one identity, with a single resolved payer account.

**Now** reads the admitted execution slot once from the host. It is not caller data or wall-clock time. **Authority(S)** is the canonical PDA for a separate fixed vault domain and S.key under this program. A vault is a validated legacy token account controlled by Authority(S). Each instance pins its vault addresses. Provisioning requires fresh, initialized empty vaults with the expected mint and authority. Vault provisioning is an adapter obligation, not an implicit feature of N0.

**Move(m,from,to,authority,n)** is a proposed checked legacy token transfer. Every handler using Move includes the pinned executable Token Program R and applicable validated mint accounts R after its named roles. Pass only source W, mint R, destination W and required authority signer for that call. Bind mint and decimals from validated mint data. Require distinct source and destination, matching mints and the expected token-account authority. A user signs for their source. For vault debits use a scoped signer derived from S, never caller-supplied seeds. Close live views before invoking. Reload both accounts, recheck identity, mint and authority, and require exact debit and credit with checked arithmetic. A no-op transfer fails the postcondition. Do not forward S or unrelated signers.

Restrict these cases to initialized, unfrozen, non-native legacy token accounts without delegates or separate close authorities and mints with no freeze authority. Exclude Token-2022, fees, hooks and multisig token authorities. Source, destination and vault roles cannot overlap. Explicitly reuse a single read-only mint or authority role where needed. An external destination is supplied at execution and validated against the intended recipient, so an obsolete destination need not block settlement.

Vault balances may include unsolicited deposits. Do not infer entitlement from balance alone. Each design defines its surplus policy. Terminal state retains rent. Any value sent to a terminal vault can be stranded. This is an acknowledged product limitation. A rent and surplus recovery policy requires a separate design.

Host references: [PDA accounts](https://solana.com/developers/docs/core/pda/pda-accounts), [Clock](https://docs.rs/solana-sysvar/latest/solana_sysvar/clock/index.html), [checked token transfers](https://solana.com/developers/docs/tokens/basics/transfer-tokens), [CPI privileges](https://solana.com/developers/docs/core/cpi/cpi-execution).
