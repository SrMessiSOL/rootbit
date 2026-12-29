# What transfers to Solana?

This is a qualitative reading of primary documentation and implementation repositories. It compares mechanisms, not performance or ecosystem adoption. No cross-chain contracts were compiled or benchmarked for this study. The references are living documents. Pin actual toolchains and runtime feature sets before running experiments.

## One question across execution models

A user consumes a quota. Which state may change, who authorized that change, and what happens if a downstream call fails? An answer that depends on an implicit contract storage namespace will not directly describe an instruction receiving several independently owned accounts.

### Solidity • separate locations and lifetimes

[Documentation](https://docs.soliditylang.org/en/latest/introduction-to-smart-contracts.html) · [implementation](https://github.com/ethereum/solidity)

Storage survives calls, memory is temporary, and calldata represents input. Location changes how developers reason about access and copying. Rootbit should distinguish immutable instruction input, local values and borrowed account views. The useful analogy ends at the storage boundary. A Solana invocation can see two names for one backing account. An update through either name changes the same data. Test passing the same key as source and destination before promising distinct mutable views.

### Vyper • make work inspectable

[Control structures](https://docs.vyperlang.org/en/latest/control-structures.html) · [implementation](https://github.com/vyperlang/vyper)

A runtime range can carry a constant bound. A bound that is too small can cause failure. For a batch of recipients, reject an excessive count before processing any item. Never silently truncate the batch. A local iteration bound says little about an external invocation's cost. For nested loops, require an explicit worst-case path analysis before reporting a compute limit.

### Move • separate value operations from external authority

[Move abilities and Sui objects](https://move-book.com/storage/key-ability/) · [Aptos resources](https://aptos.dev/network/blockchain/resources) · [historical implementation](https://github.com/move-language/move)

Abilities restrict operations such as copying and discarding. Sui objects and Aptos account storage illustrate different uses of Move. Rootbit can restrict duplication of a mutable view or a signing capability. Copying a public key must remain cheap and must never reproduce that capability. Linear use of a local value alone cannot show that two runtime account positions are distinct. Compare duplicate keys, especially when only one position requests write access.

### Cairo • specify the boundary where a claim holds

[Sierra](https://www.starknet.io/cairo-book/appendix-09-sierra.html) · [implementation](https://github.com/starkware-libs/cairo)

Cairo introduces an intermediate contract representation before assembly generation. Rootbit can use a typed transition model to make error edges and state effects inspectable. Solana does not check a Rootbit proof as part of ordinary program execution. Any claim about emitted code needs a separate argument linking the artifact to the model. Mutate an emitted field index while leaving the source unchanged and check which evidence actually catches it.

### Clarity • constrain the language deliberately

[Decidability](https://docs.stacks.co/learn/clarity/decidability) · [types](https://docs.stacks.co/reference/clarity/types) · [implementation](https://github.com/stacks-network/stacks-core)

Clarity limits expressiveness and exposes response types. A small Rootbit core can make fallible operations visible and exclude unbounded recursion initially. This simplifies local reasoning but can raise the cost of migrating data-dependent algorithms. Compare a bounded scan with a resumable scan. The latter needs a durable cursor and rules for state changes between transactions. Do not infer whole-transaction decidability from local restrictions.

### Aiken • design handlers around the host

[Validators](https://aiken-lang.org/language-tour/validators) · [implementation](https://github.com/aiken-lang/aiken)

Validator purposes determine handler inputs. A spending validator must consider whether a datum is present. For Rootbit, distinguish loading initialized state from creating state. The same byte length is insufficient to justify either operation. Cardano's transaction validation model does not directly capture a Solana program that writes data then invokes another program. Trace both the pre-call write and the state visible on return.

### Sway • expose effects in interfaces

[Storage example](https://docs.fuel.network/docs/sway-by-example-lib/hello-sway/) · [storage guide](https://docs.fuel.network/guides/intro-to-sway/contract-storage/) · [implementation](https://github.com/FuelLabs/sway)

Storage annotations make read and write requirements inspectable at a function boundary. For Solana, scope effects to particular accounts and distinguish direct data writes from permission to pass an account writable to another program. A helper may write no local state yet permit an external token transfer. Review the transitive effects of that helper, including signer forwarding.

### Soroban • additional comparison, a Rust SDK

[Authorization](https://developers.stellar.org/docs/learn/fundamentals/contract-development/authorization) · [implementation](https://github.com/stellar/rs-soroban-sdk)

Soroban makes authorization an explicit application concern. It is a useful control case for asking what a library can deliver without a new source language. Rootbit should distinguish a signer being present from that signer being authorized for this operation. Do not assume Stellar's authorization mechanism is available on Solana. Test a valid signature from the wrong authority.

## Solana controls the decision

[Account modification rules](https://solana.com/developers/docs/core/accounts/modification-rules) · [CPI privilege rules](https://solana.com/developers/docs/core/cpi/cpi-execution) · [PDA model](https://solana.com/developers/docs/core/pda) · [Anchor constraints](https://www.anchor-lang.com/docs/references/account-constraints)

Anchor already expresses signer, address, owner, seed and relationship checks. A different spelling alone is weak justification for a language. Compare against an idiomatic Anchor implementation on the same ABI. The strongest hypothesis worth testing is whether account identity, borrowing across CPI and explicit effects can work together across functions with fewer hidden assumptions. If a library or a linter delivers comparable diagnostics and behavior at lower migration cost, narrow the language investment.

## Conflicts to resolve

| Tension | Initial choice | What could overturn it |
| --- | --- | --- |
| Vyper bounds vs general algorithms | Explicit bounds for the first profile | A useful workload that cannot reasonably supply one |
| Move restrictions vs dynamic account lists | Static checks plus equality checks at entry | A migration needing a safe alias-aware operation |
| Sway effects vs concise APIs | Explicit public ceilings, inferred local effects | Reviews show repeated declarations go stale |
| Cairo-style intermediate boundary vs implementation cost | Specify semantics before serialization | Two consumers demonstrate an interchange need |
| Solidity-like familiarity vs Solana visibility | Require named account roles | User tests show the same checks remain visible with inference |
