# Language decision, baseline f21b81f

Owner direction for the experimental branch under C07/C08. Preserve the release gates. Specify the program before changing any implementation. No release or main integration.

A program declares a bounded repeated group with named capabilities. A group is consumed in order, completely or not at all. Zero groups are valid. Partial groups, excess groups, unexpected aliases and missing writable privileges fail before effects. Values are scoped to one iteration. Only fixed-layout payments may repeat. An external PDA constraint must not grant signer rights. Route selection must distinguish input variants and explicit alias layouts even when account counts coincide. No protocol identifiers or fixture values in the compiler.

    account payouts remaining group 5 wallet readonly vault writable
    for i in 0..len(payouts)
        ...
    done

For financial arithmetic, mul_div_floor(x,y,d) means floor of the exact product divided by d for u128, with a checked u128 result. Reject zero denominator and overflow. Preserve each rounding boundary. A shared definition must replace duplicated formulas. Verify independently in a reserve and an allocation. An extreme reserve rejected a valid deposit when adding two u128 quantities. Define mul_div_floor(x,y,d,e) to use the exact sum d+e as denominator, including its carry. Keep the original scalar operations unchanged at source level.

For Asks, preserve creator order, floor each share separately and pay the residual to the counterparty. No payouts for zero fees. For Lending, preserve the original fixed-point intermediate rate and verify actual Rust methods. Never equate state arithmetic with migration of a whole protocol.

## Evidence and decisions

* The baseline failed three of 37 Asks replays and rejected allocation.root at checked conversion. A single homogeneous tail could not model ordered wallet and token account pairs. Explicit groups allow one top-level traversal with bounded roles. A readonly role does not demand transaction-level exclusivity. The first implementation lost the bound through a generated local, then reused a stale key after computing the group length. Track immutable counts and invalidate the cache. Initializing count tracking only during input parsing broke alternative entry paths in regression tests. Moved initialization to construction.
* Asks now matches the local upstream ELF on 67 paired executions, including 0 through 5 creators, both fee directions, SOL and SPL, native maker rejection for nonzero payments, rounding, accounts, inner calls and rollback. The three-way fixture previously allocated only 99 percent. Distribute remainder points first and floor each payment independently. ELF 38,896 vs 108,952 bytes. This is bounded coverage. Malformed metadata including UTF-8, trailing roles, aliases, embedded mint inconsistencies, combined error precedence and unrestricted creator counts are outside this claim. No universal equivalence or formal proof. A separate disbursement tests 8 group shapes including truncation, duplicates, readonly and overflow of the bound.
* Arithmetic uses base 2^32 limbs. Multiply without truncation, guard high product < divisor and shift 128 bits. Before each step remainder < divisor, so one subtraction suffices after shifting. Differential allocation checks 134 vectors per form against Python exact integers. The first reserve version passed 96 cases but failed with available 1, debt 2^128−1, supply 0 and deposit 1. Rust accepted. A sum of two u128 values needs 129 bits. A bitwise expression for nonempty was also unsupported. Use explicit tests and preserve the denominator carry. Revisit whether an explicit wide type would be clearer than a fourth argument before stabilization.
* Deposit and redemption share one conversion after selecting direction. On 104 Rust host comparisons including 21 normalized errors, scalar vs ratio ELF 77,696 vs 20,744 bytes, compiler peak 1,080 vs 1,064 bytes, CU ranges 2,775–176,865 vs 31,533–71,368. 82 cheaper and 22 more expensive. Fixed iterations are a tradeoff. This compares Rootbit implementations, not Rust runtime costs. No general stack solution yet. Each use still expands code. A second reserve program for utilization and borrow rates matched 142 host vectors including 21 errors with the compiler frozen, ELF 31,192 bytes and peak 1,504. Host comparisons do not check ABI, CPI, exact errors, accrual, obligations or liquidation.
* Ten additional scale scripts passed including original validation and interface proofs. On the intermediate clean archive 132/133 unit tests passed after fixing initialization. Windows denied symlink creation in test_roundtrip (1314). Later changes to the denominator, rates and native royalties were tested directly. No gate change.

## Reproduce from the branch with the existing scale dependencies and upstream Asks ELF

    python scale/build_lending.py ../solana-program-library-264ca72de06b0c2b45c0b15d298000fe3f82db2e/token-lending/program ../port-out
    python scale/check_asks.py ../port-out
    python scale/check_groups.py ../port-out
    python scale/check_allocation.py ../compare ../port-out
    python scale/check_reserve.py ../compare ../port-out
    python scale/check_rates.py ../compare ../port-out
