# N0 • discriminating examples and finite arithmetic check

These are specification examples, not transaction receipts. All roles and host input are valid except where stated. All tests assume sufficient runtime resources. The native profile is independent of the previous Anchor examples.

## Paper vectors

| ID | Initial condition and action | Expected result | Distinguishing observation |
| --- | --- | --- | --- |
| E1 | Unknown dispatch and missing signer | Dispatch.Unknown before roles | Failure stage |
| E2 | Writable state required at position 0 but read-only, signer missing at 1 | Role(0,writable) | Per-role order |
| E3 | Writable state has wrong owner and signer missing at 1 | Role(0,owner) | Global signer pass would differ |
| E4 | Two top-level writes, 8 → 6 then 6 → 2, guard fails | Application value 8 | Transaction rollback |
| T1 | Same key in shared and exclusive data roles with malformed layout | Alias(0,1) | Key resolution before decoding |
| T2 | Same key in two compatible shared roles | Both views readable | Overly strict alias rejection |
| T3 | Versioned record with bool byte 2, otherwise valid | Role(0,invalid field) | Byte validity |
| T4 | u8(255) + u8(1), then widen | Arithmetic.Range | Destination width must not change evaluation |
| T5 | Widen each operand to u16 before addition | 256 | Explicit conversion |
| C1 | Caller snapshot 10, permitted external call changes balance to 4 | Historical snapshot remains 10, fresh validated read gives 4 | Snapshot vs live view |
| C2 | A branch forwards a writable account after closing its view, other arm closes without forwarding | Old view unusable at join. New validation required | Branch-sensitive lifetime |
| C3 | Valid signer Bob, stored authority Alice, declared equality | Relation(0,Authority) | Signature alone is insufficient |
| C4 | Call returns identical bytes on forwarded writable state | Generation changes. Old authorization witness expires | Equality of bytes does not preserve provenance |
| C5 | Missing host response | Unknown, excluded from successful comparisons | Refuse invented behavior |
| C6 | Transfer 6, vault 10 and receiver 2, fee-free model | Expect 4 and 8. A no-op fails exact delta despite sum 12 | Conservation is necessary but insufficient |

## Exhaustive reduced arithmetic domain

All 16,777,216 triples (available, used, amount) in u8 were enumerated in JavaScript. Apply a nonzero guard, then checked debit followed by checked credit. The alternative swaps the two checks. Debit and credit are distinct source sites with the same range category. The guard remains first in both orders.

| Disjoint outcome in original order | Count |
| --- | ---: |
| Nonzero guard failed | 65,536 |
| Debit failed | 8,355,840 |
| Credit failed after successful debit | 2,796,160 |
| Both succeeded | 5,559,680 |

Swapping checks changes the first failure site in 5,559,680 cases without changing success vs rejection. A mistaken partial commit after debit would change available in 2,796,160 cases. The latter count measures exposure to a hypothetical bug. No implementation was run. The identical success and disagreement counts are a combinatorial coincidence here, not the same inputs. For each positive n, both failures are possible on n² pairs while successful pairs number (256−n)². Summing over 1 through 255 gives the same total.

Reproduce with standalone JavaScript. The stale counter denotes a hypothetical leaked debit. It does not measure CPI freshness.

```js
const max = 255;
const counts = { ok: 0, debit: 0, credit: 0, zero: 0, reordered: 0, stale: 0 };
for (let a = 0; a <= max; a++)
for (let b = 0; b <= max; b++)
for (let n = 0; n <= max; n++) {
  const first = !n ? "zero" : a < n ? "debit" : b + n > max ? "credit" : "ok";
  const reversed = !n ? "zero" : b + n > max ? "credit" : a < n ? "debit" : "ok";
  counts[first]++;
  if (first !== reversed) counts.reordered++;
  const fits = n > 0 && n <= Math.min(a, max - b);
  if (fits !== (first === "ok")) throw Error("admission");
  if (fits && (a - n) + (b + n) !== a + b) throw Error("sum");
  if (first === "credit" && a - n !== a) counts.stale++;
}
console.log(counts);
```

## What would change the proposal?

- If external clients intentionally share one numeric code for both sites, preserve internal trace identity without requiring a new public error table.
- If account-level exclusion blocks a real program, specify an explicit alias-aware primitive and prove its state transition before relaxing the default.
- If a typed tree expresses all of these observations, no additional graph representation is justified by this exercise.
- A second reviewer should predict the expected column from the three RFCs before looking at the answers. A disagreement is a specification issue until resolved. This enumeration establishes no compiler, host or arbitrary-width correctness claim.
