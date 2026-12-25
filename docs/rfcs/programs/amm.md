# 05 • Single-provider constant-product market

**Review 03.** This is a distinct economic design. The [comparison with main](../reference/baseline.md) found 7,591 differing quotes on the chosen grid. Preserve final division when reproducing the historical swap.

[Shared rules](README.md). This is a bounded pool with two legacy mints, one initial liquidity provider, bilateral exact-input swaps and full withdrawal. No LP tokens, partial liquidity changes, external price oracle, protocol fee or Token-2022. The provider may withdraw at any time. This makes the design unsuitable for a permissionless multi-provider market.

State: Pool { provider, mintX, mintY, vaultX, vaultY: Pubkey each, active: bool }. No cached reserves. Use current verified token balances. Donations alter the price and belong to the sole provider while active. Never treat the spot price as a trusted oracle.

## Handlers

**Open(id,x,y)** uses Fresh with domain pool, provider as creator, sources X and Y W, vaults X and Y W. Pin distinct mints, distinct fresh vaults and Authority(S). Require x,y > 0. Transfer x and y from provider in that order, check exact final balances and set active. Failure of either deposit rolls back the transaction.

**Swap(direction,n,minOut,deadline)** roles S R, trader!, trader input W, trader output W, vaultX W, vaultY W, Authority(S) R. Direction is bool: false X to Y, true Y to X. Map x,y to current input and output reserves. Bind both trader token accounts to the signer and correct mints. Require active, Now ≤ deadline, positive reserves, n > 0 and minOut > 0. Check x+n fits u64 and the trader can pay. All additions and multiplications in the quote widen operands to u128 first.

```text
fee = ceil(3*n/1000) = floor((3*n + 999)/1000)
net = n - fee
out = floor(y*net/(x + net))
```

Reject net=0, out=0, out ≥ y, out < minOut or receiver overflow. Narrow after range checks. Transfer gross n from trader to input vault. Transfer out from opposite vault to trader under scoped Authority(S). Revalidate both vaults and trader accounts. Require input reserve x+n and output reserve y−out, exact trader deltas and product at least x*y. Roll back on any failure. The input vault retains the rounded fee. This rule differs from retaining fractional precision until the final division. One-unit inputs are entirely consumed by rounding and must reject before either call.

**WithdrawAll()** roles S W, provider!, vaultX W, vaultY W, destinations X and Y W, Authority(S) R. Check stored provider and destinations, active and both vaults. Read both live balances. Move each positive balance to the matching provider destination in X then Y order. Require both vaults empty, then set active=false. Failure of leg two reverts leg one. Terminal pools cannot reopen. Later deposits are stranded.

## Arithmetic argument and examples

Because x+n ≤ max u64 and net ≤ n, x+net also fits. The product of two u64 values is below 2^128. The numerator y*net fits u128, as do reserve products. Since out ≤ y*net/(x+net), (x+net)(y−out) ≥ x*y. Replacing net by n cannot decrease this product. This local inequality assumes positive reserves, no other transfers and exact post-call balances. It proves neither fair pricing nor correct recipient authorization.

With x=1000, y=2000 and n=100, fee=1 and out=180. Post-state is (1100,1820) with product 2,002,000. minOut=181 rejects. A gross input of 333 pays 1, and 334 pays 2. At x=max u64, n=2 rejects before a transfer. A donation of 20 to the input vault changes the next quote even if Pool bytes are unchanged.

**Challenge.** The product invariant alone accepts a no-op. A common alternative formula multiplies y, n and a fee scale before division and can exceed u128. This version trades rounding precision for a bounded expression. Do not add U256 solely for this example. Compare economic results against the intended external algorithm first.
