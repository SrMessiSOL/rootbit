# Resolved market closure

## Behavior before implementation

Measure the same instruction as selector 26 of Lean Core at
[54c7ebe](https://github.com/aeyakovenko/percolator-lean/blob/54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd/Percolator/Core/Impl/CloseMarket.lean).
Use its [record layout](https://github.com/aeyakovenko/percolator-lean/blob/54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd/Percolator/Records.lean)
and run its pinned executable independently. Keep this experiment in the
Rootbit matrix, separate from the frozen port.

The one-byte instruction takes exactly two distinct writable accounts.
Check the 456-byte owned market and its `MKTP` marker, then the recipient,
message width, resolved status (2), full stored rent key at byte 176,
and six zero words. Those words are active legs, total positive PnL,
realized pool, insurance, buffer and accrued rewards. Keep the first
error on combined faults. Anybody can submit the instruction. Requiring
the rent recipient to sign would change observable behavior.

Express the exceptional public refund explicitly as
`close(market, destination, public_refund(market.rent_to))`. Preserve
the stored key check at the effect. On success, close the source,
credit the exact balance without overflow, and emit the selector and
slot. A refill in the same transaction should revive an empty system
account. A later rejection must revert both account changes while
charging the fee. Check the exact error, instruction index, logs, return
data, CPI, fees and whole accounts in two independent LiteSVM instances.

The DSL relies on the market's other invariants for open interest,
raw basis and fronted insurance. We can compare the two implementations
on synthetic bytes, including ignored fields. Such tests cannot establish
whether a state is reachable from a valid initialization or certify that
the application maintained those invariants.

## Isolated replay

Use the clean [fixture checkout](https://github.com/SrMessiSOL/percolator-rootbit/tree/16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c)
and the pinned dependencies in the [matrix instructions](README.md).

~~~sh
python -B -m scale.matrix.lean_market --port /path/to/percolator-rootbit
python -B -m unittest discover -s tests -p test_lean_market.py -v
~~~

The first command emits the recipe identities, the checked local effect,
and 50 distinct signed transaction and input-state pairs. One recipient
also signs. The other 49 transactions use only the payer signature.
The second compares a two-handler bundle with the isolated program and
rechecks the mandatory signature on the portfolio route.

| Sample | Matched | Rootbit CU | Lean Core CU |
| --- | ---: | ---: | ---: |
| Committed | 7 | 3,006 | 3,377 |
| Reverted | 43 | 7,684 | 14,137 |

Direct closure takes 408 CU in the 1,792-byte single-route Rootbit ELF
and 461 CU in the full Lean reference. This comparison includes different
dispatcher costs. Use the linked matrix for the cost after integration.
Rootbit SHA-256 is `126b5b4f68d9fb39f67582260db989e17b058064e872b25e3a997d5f90c862ba`.
The reference SHA-256 is `02ac408ab31285572d2da7a64c628ac7b5432a99470f1c15376c1e3853fc26bf`.

The local check binds the stored key at ABI offset 264, the source clear
range `[40, 544)` and the recipient credit range `[72, 80)`. The signed
tests separately observe slot logs, combined errors, double closure,
refunding the source, and rollback after a prior successful instruction.
The experiment assumes sufficient compute and the same ABI and runtime
conditions as the [fixed close proof](../CLOSE_EFFECTS.md). It does not
prove equivalence across all inputs or change the pinned port.
