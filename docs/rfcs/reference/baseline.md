# Should Rootbit keep redesigning the language?

Decision review against [main at 8a33accd](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/README.md). Source and fixture inspection plus standalone arithmetic, without building or modifying either compiler. This compares a pinned repository snapshot to a proposal. It is not a performance benchmark, security audit or assertion that a release package exactly matches this snapshot.

## Recommendation

Keep main as the behavioral baseline for existing clients. Freeze new language surface and parallel compiler work during one bounded experiment. Build R0 as a small independent oracle for ordered updates. Compare existing main and candidate semantics on the same observations. Carry improvements back into the existing language where feasible. A new frontend must earn its maintenance cost.

## Evidence that challenges the redesign

| Existing artifact | What the redesign risks losing | Decision |
| --- | --- | --- |
| [Language guide](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/LANGUAGE.md), [portfolio](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/examples/v24/portfolio.root) and [case](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/examples/v24/portfolio.json) | Dynamic checked indexing, named error, enum, function and two writes in one example. The N0 subset expresses less. | Preserve this as a holdout integration task before claiming feature parity. Index 2 starts at 8 and receives 34. Expected 42 and last=1. |
| [Binary format](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/BINARY.md), [encoder](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/rb/ir.py) and [CLI](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/rootbit.py) | .rbb already exists. RB 06 01 stores lowered statement records and expression trees. | Preserve reading existing artifacts. A new typed proof representation is a different decision. Do not introduce another permanent encoding for R0. |
| [Linked simulator](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/rb/dev.py) and [developer guide](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/V15.md) | An existing test runner already executes linked instructions. It shares compiler structures and restricts syscalls. | Keep it as the target-side comparator. A second implementation is warranted only for independent source semantics. |
| [Client generation](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/rb/client.py) and [ABI checks](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/rb/compiler.py) | A mandatory new tag, version or role changes existing bytes and clients. The existing account path rejects duplicates. | Never infer a profile based on payload size. Preserve old fixtures. Native alias relaxation needs its own profile. |
| [Vault](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/examples/vault.root) and [swap](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/integrated/swap.root) | Main already expresses real account relationships, PDA declarations and CPI calls. | Test whether a proposed checker identifies omitted policy checks. Counting language features alone adds little. |
| [Verification scope](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/verified/README.md) | Existing verification work has specific domains. | Retain the stated scope and independent evidence. Never inherit a proof across changed error priority or account layout. |

### Counter is not yet a migration

The [main template](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/rb/templates/counter.root) requires the writable state account itself to sign. Its input and data are each a packed u64. The [new counter design](../programs/counter.md) authenticates a separate signer against a stored key and returns an integer. These are different authorization and wire contracts. An adapter cannot conjure a missing authority. Preserve main's behavior and treat moving to separate authority as an explicit state migration. The [four public cases](https://github.com/SrMessiSOL/rootbit/blob/8a33accdb242aab72a2aae4d046e4ac0c8204e70/examples/counter_cases.json) expect 0, 13, 3 and 11. Do not compare compact errors to detailed ones.

### The proposed market changed the economics

The pinned swap computes floor(y×997n / (1000x + 997n)). The [market design](../programs/amm.md) first rounds the effective input down to floor(997n/1000). For x=1000, y=2000, n=100 the former yields 181 and the latter 180. A minimum of 181 distinguishes the quote guards before considering any other constraints.

Reproduction in JavaScript with exact integers:

```js
const totals = { equal: 0, candidateZero: 0, differentPositive: 0 };
const inputs = [...Array.from({length:32}, (_,i)=>BigInt(i+1)),333n,334n,1000n];
for (let x=1n; x<=32n; x++)
for (let y=1n; y<=32n; y++)
for (const n of inputs) {
  const main = y*(997n*n)/(1000n*x+997n*n);
  const net = 997n*n/1000n;
  const candidate = y*net/(x+net);
  if (candidate > main) throw Error("unexpected direction");
  totals[main === candidate ? "equal" : candidate === 0n ? "candidateZero" : "differentPositive"]++;
}
console.log(totals);
```

28,249 equal, 874 positive main quotes reduced to zero, 6,717 differing positive quotes. That is 7,591 differences in 35,840 input triples. This selected grid overweights small quantities. It estimates neither production frequency nor transaction success. It ignores account validation, other guards, signed token effects and fees outside the formula. A versioned economic policy must precede any optimization. Do not extend the final-division formula to arbitrary u64 operands without a separate width proof.

## Critique of the process itself

The earlier reviews generated examples, rules, expectations and interpretations from one design process. Agreement can be circular. Paper programs also invented provisioning and call assumptions easier than actual integration. A smaller core is useful for specification but can accidentally turn existing features into permanent exclusions. The proposed ten-byte header and separate signer are measurable costs, not universal improvements.

There are three rival options. Maintain main plus targeted diagnostics if the current syntax can express the same guarantees. Add a typed checking layer if it catches extra mistakes without changing client bytes. Consider replacing a component only after a documented mismatch cannot be corrected locally without violating another requirement. Do not assume an IR rewrite is needed to improve errors.

**Stop rule.** The next work unit ends after the R0 corpus, one independently authored held-out counter case and an actual comparison with main. Do not start a general VM or more RFCs in that unit. If the evaluator mirrors the compiler or adds no independent failure detection, keep the fixtures and stop expanding it. If useful, try the portfolio program before fresh accounts or token adapters. If main plus a library catches the same errors with less disruption, prefer the library. No decision here authorizes a release.
