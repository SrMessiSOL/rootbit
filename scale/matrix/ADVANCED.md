# Program contracts 41 through 49

## Before implementation

Use one writable, program-owned signing account for each checked program.
Each local instruction has its own fixed little-endian layout. Require
exact post-state on success, including untouched records, and original
account bytes and exact custom code on failure. No CPI is expected.
The matrix runner checks signed VM receipts in both compiler profiles.
Expected states come from Python integer arithmetic with separate
rounding formulas and explicit state choices. The URLs below pin the
origins of the selected rules. None of these local models claims full
wire compatibility or replay against the upstream executable.

| ID | Computation and source | Contract and boundaries |
|---|---|---|
| 41 | [Token-2022 transfer fee](https://github.com/solana-program/token-2022/blob/23050008d15d60009e59f751df398b20ee801fa8/interface/src/extension/transfer_fee/mod.rs#L58-L75) | Select the fee schedule at an epoch boundary. Round basis points up and cap the withheld amount. Reject a wrong expected fee and a balance overflow after debit. Model ledger fields only. |
| 42 | [SPL Governance single choice](https://github.com/solana-labs/solana-program-library/blob/264ca72de06b0c2b45c0b15d298000fe3f82db2e/governance/program/src/state/proposal.rs#L472-L473) | Finalize after the local deadline. Require the [rounded threshold](https://github.com/solana-labs/solana-program-library/blob/264ca72de06b0c2b45c0b15d298000fe3f82db2e/governance/program/src/state/proposal.rs#L1053-L1075) and strictly more support than denial. Treat a tie as defeat. Check status, bounds and stale proposals. This model assumes fixed voting power, a deny option and one proposal choice. No voter records, tipping, quorum extension, execution or veto. |
| 43 | [SPL Stake Pool deposit](https://github.com/solana-program/stake-pool/blob/5492b68b37a10a13c7c662f0cc819048514ecb62/program/src/state.rs#L162-L172) | Issue shares at the initial or current exchange rate. Deduct a [rounded manager fee](https://github.com/solana-program/stake-pool/blob/5492b68b37a10a13c7c662f0cc819048514ecb62/program/src/state.rs#L939-L950), credit manager and depositor separately and enforce a minimum. Ignore validator and referral operations. |
| 44 | [Meteora DLMM fee](https://github.com/MeteoraAg/dlmm-sdk/blob/97d92d8cc7c65e95bef299f022f5fbb56dc8cb51/ts-client/src/dlmm/helpers/fee.ts#L44-L64) | Reuse `scale/dlmm_fees.root`. Exercise both ceiling formulas with a supplied fee rate. Select one of eight packed positions and preserve its neighbors. Reject invalid mode, rate and out-of-bounds access. |
| 45 | [SPL Token Lending reserve](https://github.com/solana-labs/solana-program-library/blob/264ca72de06b0c2b45c0b15d298000fe3f82db2e/token-lending/program/src/state/reserve.rs#L125) | Reuse `scale/reserve.root`. Convert liquidity to collateral and back under a scaled exchange rate. Exercise a bootstrap, fractional debt and late insufficient liquidity. No interest accrual, freshness or token movement. |
| 46 | [SPL Token Swap](https://github.com/solana-labs/solana-program-library/blob/264ca72de06b0c2b45c0b15d298000fe3f82db2e/token-swap/program/src/curve/constant_product.rs#L27) | Reuse `scale/swap.root`. Check two fee floors, adjusted constant product division, minimum received and rounding dust. Model reserves and outcomes only. |
| 47 | [Orca Whirlpools token B delta](https://github.com/orca-so/whirlpools/blob/044d08286c12eff1948b78f8cb692bb9e05ebdcd/programs/whirlpool/src/math/token_math.rs#L142-L172) | Order two square-root prices, multiply their Q64.64 difference by active liquidity and round the result down or up as requested. Exercise a reversed range, zero width, an exact product, overflow and a local maximum. Prices are supplied. No tick traversal or full swap. |
| 48 | [OpenBook-inspired order matching](https://github.com/openbook-dex/openbook-v2/blob/f3e17421e675b083b584867594bf3cf4f675d156/programs/openbook-v2/src/state/orderbook/book.rs) | Fill a bounded buy against up to four sorted ask levels, converting base and quote lots. Roll back on unsorted asks, an insufficient fill or a breached quote cap. This is a local price-time model with zero fees, no order tree or event heap. |
| 49 | Rootbit portfolio stress model | Revalue three signed positions, deduct signed funding from stressed equity and apply a separate maintenance rate per leg with upward rounding. Reject stale marks, invalid rates and insufficient equity after tentative writes. This one-shot scenario consumes funding inputs and leaves cash unchanged. Future settlement, price feeds and liquidation are out of scope. |

## Why separate these decisions

A fee cap cannot justify dropping the checked product used to derive it.
A proven nonzero denominator can remove a redundant division check only
inside the branch where the fact holds. A slot-dependent price or rate
needs fresh evidence after the slot or account changes. An early write
must still roll back when the final guard rejects a transaction.

The tiers describe workload complexity. ELF sizes can vary within each
tier. For compiler comparison use the same instructions and inputs within
each row. A result on one row cannot establish protocol-wide parity.
