# Security and review status

Rootbit 4.1 RC1 is an unaudited development tool. Do not use it with valuable assets, production keys or untrusted inputs. The [candidate review](RC1.md) covers functional tests and reproducibility. No independent security audit has been completed.

Review the [verification assumptions](verified/README.md) before relying on a proof. The trusted base includes the IR model, compiler, solver, token behavior and runtime.
## Trust boundaries

* [Explicit cleanup](scale/PUBLIC_BOUNTY.md) pays the entire record balance to any distinct writable destination when the stored byte is 1. The application must check the type, finality and absence of outstanding liabilities. Use a stored refund key when the funds belong to a specific party.

* [Fixed retirement](scale/PUBLIC_REFUND.md) transfers the full balance to a stored public key. The three-argument `close` with a bare field requires that recipient to sign. Explicit `public_refund(field)` lets any caller initiate the operation unless the program separately requires a signer. Check the record type, final state, absence of liabilities and origin of the refund key in the application. A linked write check cannot establish eligibility to close.

* Only compile trusted projects and binary IR. The binary decoder is an experimental format parser. The CLI reads local files and can overwrite its selected output. Use a disposable checkout for package and benchmark builds. The editor runs the configured compiler executable in trusted workspaces.
* The package manager accepts declaration files from disk or a pinned HTTPS registry. Check the source before adding it. The digest detects changes relative to the committed lockfile. It does not authenticate the author. Do not accept unreviewed changes to the lockfile or vendor directory.
* Creation assigns the program as owner. Signatures, funding, size and canonical program targets are checked. The client supplies rent funding. Initialization requires a signed, program-owned state account and a zero kind. Fixed closure requires the state signature or a local PDA for close_pda. The experimental [close_owned](scale/DYNAMIC_CLOSE.md) checks a signer against a stored public key, requires distinct writable program-owned accounts, transfers the full balance, clears data and retains the owner at length zero. Application code must validate the state type, authority field, retirement conditions and intended beneficiary. Later funding can keep an account alive. None of this implements an upgrade or migration policy.
* TransferChecked covers a single authority, mint, source and destination. Classic and Token-2022 owners are pinned. Extended token accounts receive base-layout and account-type checks. The compiler does not parse arbitrary TLV policies, implement transfer-hook account resolution, support multisig, or guarantee the net amount after fees.
* The new DeFi programs model an operator-signed ledger. The operator approves settlement instructions in the same transaction. The ledger does not enforce that the token instructions were included. A malicious operator can sign an inconsistent transaction. These programs must never be used for public custody. Fixed-price credit, synthetic epochs, a two-level ask book and preloaded token accounts are controlled fixtures.
* Historical benchmark keys are public deterministic test data. Never fund them. No test requires a funded wallet, network RPC endpoint or real assets.

## Independent review requested

Review binary validation, malformed layouts, arithmetic proofs at branches, register liveness, signer provenance, owner and alias checks, lamport conservation, PDA derivation, CPI privilege forwarding and Token-2022 extension behavior. Independently reproduce the benchmark oracle and evaluate rejection paths. Record the reviewed commit, toolchain, findings and remediation versions before claiming an audit.

For a public repository, enable private vulnerability reporting before announcing the release. Report security concerns privately to the repository maintainers. Avoid putting sensitive details or keys into public issues.

The protocols directory assumes trusted pool provisioning and a synthetic oracle. Review its README before interpreting settlement tests. No external registry is operated by this preview. Check native distribution dependencies and licensing before redistribution.

The shared C router is a benchmark adapter. Its fixture IDs and numeric limits are deliberate. Direct market or vault calls bypass routing. The Pyth example relies on a preconfigured trusted receiver, feed ID and compatible token decimals. Local tests do not establish safety for production use.

The integrated programs are small, bounded, per-user examples. Their arithmetic does not model arbitrary token supplies or decimals. The public oracle data is replayed locally. The account resolver trusts all input snapshots and cannot authenticate the supplied hook. The cost model does not constrain external compute usage at runtime.

## 1.1 review priorities

Review interval inference and binary IR handling, register scheduling across calls, Token-2022 privilege forwarding and the ABI client. Treat source and binary inputs as trusted in all compiler entry points. Never expose the loopback development server through a network proxy. The static browser playground loads third-party runtime assets. It is intended for public examples. Independent review has not occurred.
