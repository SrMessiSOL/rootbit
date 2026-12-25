# Small countermodels • reproducible review evidence

These are finite comparisons of proposed rules, written and run as standalone JavaScript. They do not load the compiler, submit transactions or establish runtime behavior. Counts describe the chosen grids only. Run the block in a modern JavaScript console with BigInt support.

| Comparison | Cases | Differences | Interpretation |
| --- | ---: | ---: | --- |
| Signature without authority binding | 8 | 1 | A different signer passes |
| Relationship before role checks | 8 | 3 | First failure differs, even though both reject |
| Reject only pairs of mutable roles | 8 | 2 | Shared/exclusive overlap slips through in either order |
| Reorder debit and credit with distinct errors | 64 | 12 | Both operations can fail on the same input |
| Same reorder observing only success | 64 | 0 | A weaker observer hides all 12 disagreements |
| Reuse a pre-call balance | 6 | 3 | Every nonzero modeled transfer changes the expected value |

The signer grid assumes the writable state role is checked before the signer role. The arithmetic grid compares the update pair in isolation and assigns distinct hypothetical failure labels. It does not assert the current compiler exposes these errors. The alias grid models two data roles. The call grid assumes a successful fee-free debit. No grid covers arbitrary programs.

```js
const bits = [false, true];
const counts = {};
function check(name, a, b) {
  const c = counts[name] ??= { cases: 0, differences: 0 };
  c.cases++;
  if (a !== b) c.differences++;
}
for (const keyMatches of bits)
for (const signed of bits)
for (const writable of bits) {
  const common = !writable ? "Write" : !signed ? "Signer" : "OK";
  const expected = common !== "OK" ? common : !keyMatches ? "Authority" : "OK";
  check("signatureOnly", expected, common);
  check("relationshipFirst", expected, !keyMatches ? "Authority" : common);
}
for (const sameKey of bits)
for (const aWrites of bits)
for (const bWrites of bits) {
  check("duplicateMutableOnly", sameKey && (aWrites || bWrites), sameKey && aWrites && bWrites);
}
const values = [0n, 1n, 2n, (1n << 64n) - 1n];
for (const available of values)
for (const used of values)
for (const n of values) {
  const debit = available < n;
  const credit = used + n > values[3];
  const a = debit ? "Debit" : credit ? "Credit" : "OK";
  const b = credit ? "Credit" : debit ? "Debit" : "OK";
  check("reorderedChecks", a, b);
  check("onlySuccessObserved", a === "OK", b === "OK");
}
for (const balance of [0, 1, 2])
for (const transfer of [0, 1, 2]) {
  if (transfer <= balance) {
    check("staleAfterCall", balance - transfer, balance);
  }
}
console.log(JSON.stringify(counts));
```

Minimal witnesses: writable and signed with a mismatched key, one key with exclusive and shared access, (available 0, used max, amount 1), and balance 1 debited by 1. Test these independently before drawing conclusions about compiled behavior.
