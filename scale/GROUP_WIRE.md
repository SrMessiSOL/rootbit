# Instruction bytes and account keys in checked programs

* OnlyIf. An entry may read one or eight bytes at an unsigned byte offset
  only when all bytes belong to the current instruction. Offsets include
  the selector. Account keys may only be read from in-scope accounts at
  a literal word index 0 through 3.
* Works. For a complete span, `wire8(offset)` and `wire64(offset)` return
  the unsigned little-endian value as u64, even when unaligned.
  `wire_len()` includes any allowed suffix. `key_word(account, index)`
  returns the corresponding little-endian u64 of its public key.
* Effect. These reads change no accounts. Short spans fail with the
  instruction error, before dereferencing a computed address. Arithmetic
  producing an offset can fail earlier under the usual checked rules.

## Existing declarations

An unqualified call resolves to a declared function, native function or
record constructor first. This rule applies to `wire8`, `wire64`,
`wire_len` and `key_word`, as it already does to `rent_minimum`. Given
`fn wire8(k:u64) -> u64 = k + 1`, `wire8(7)` must yield 8 even if the
instruction has fewer than eight bytes. A bad argument to that function
is a type error. Only an undeclared name selects the entry read above.

The RC1 comparison exposed a change in the result of a local `wire8`
call and rejected valid calls to `wire_len` and `key_word`. Matching the
spelling alone discarded the source declaration. The compiler must use
the same resolution for type inference, checking and lowering. The
[regression cases](../tests/test_entry_names.py) cover successful calls,
rejection order and unchanged state on failure in two checked programs.
This is a source compatibility rule for these five names. It does not
change older reserved names, qualified methods or instruction bounds.

With explicit `group_fallback=True`, a selector with trailing input may
have one bounded owned group and fixed alternatives. Exact counts win.
The group covers only higher counts after a contiguous fixed prefix
beginning at its base arity. No retry follows a size or execution error.
The application still checks record counts, suffix policy and semantics.
The loader supplies the serialized input length. Linked account-data
checks do not constitute an independent proof of instruction decoding.

## One record per additional account

The optional Python linker argument `group_input_strides={source: width}`
checks a minimum header plus one fixed-width record per extra account
of a bounded owned group. It requires decode-first dispatch and an explicit
trailing source. Width is a positive signed 32-bit immediate. The account
bounds hold before multiplication. Even 255 accounts cannot overflow u64.
No selector, field, or protocol name enters this calculation.

Only a matching selector and valid arity reach this test. A short final
record fails as instruction data before the program checks permissions.
Padding is mandatory even if the application reads only part of a record.
A suffix remains permitted. The handler must still validate record contents,
including each instruction-specific flag and quantity.

The signed sensor test uses 12-byte records and group sizes 0 through 16,
with and without a fixed alternative. It includes late rollback. The
[separate trade experiment](matrix/lean_group.root) uses 18-byte records.
Neither changes the default ABI.

## Reusing the dispatch bound

With the separate `group_wire_bounds=True` experiment, only an immutable
straight-line prefix of a complete owned pass is eligible. For an index
i in [0, n), header H and stride S, the dispatch check ensures length
at least H + n*S. A read of w bytes starting at a*i + b fits whenever
0 <= a <= S, b >= 0 and b + w <= H + S. All address calculations retain
checked arithmetic. Other expressions, mutable values and reads beyond a
branch keep the runtime checks. The opt-in requires typed ranges and
excludes outlining. The default keeps every read check.

The linked checker rederives coefficients from the IR, checks the
actual arity and span instructions on each entry and checks the outer
group induction. It trusts the lowering of the offset expression and
the ABI cursor. It does not independently establish end-to-end
correspondence between every instruction-data load and the source.
An inner search may break because its exit stays inside the pass.
Breaking the outer pass remains invalid. The linked checker checks the
outer loop's branches for an early exit.

## Unscored trade experiment

* OnlyIf. Both owners sign. The portfolios and ordered markets belong to
  one exchange. Occupied slots have matching keys, numbers, opposite sides
  and equal quantities. Their physical indices can differ. The sample
  excludes unrelated open interest, lending, fees and prior side cuts.
* Works. A new trade consumes a free slot on each side or updates an
  existing pair. A zero-size leg uses no new slot. Keep old slots reserved
  for the whole call. Nine required markets fail after the first pass
  and before price and fill checks. The account group has capacity 16,
  subject to the packet limit. Portfolios have eight slots.
* Effect. Compare complete portfolio and market records with independent
  expected bytes and the pinned Lean ELF. Check the payer fee, failed
  instruction, status and account rollback. The signed probes establish
  observations within this domain. They cannot prove arbitrary histories,
  all combinations of invalid input or equivalence at compute exhaustion.

The wind-down subset requires a full close at the mark, buyer short and
seller long, no available pool cash, prior credit or borrowing, and
nonnegative counter changes of at most 10^10. Units are bounded by 10^9.
Each unpaid gain is floor(units * change / 10^10). Release the old lock,
clear exposure and margins, retain the account key and market number only
for an unpaid balance and add those balances to the market's obligations.
The four single-market probes exercise this handler separately. The
linked single-market handler keeps its wider existing ABI and still
excludes the pending-settlement and side-cut histories. Losses, partial
settlement, asymmetric quantities and payouts require separate work.

## Comparisons and release decision

The first control retains fixed routes for zero, one and two markets.
The second uses the group for two or more markets. Repeat each route
with [terminal transfer permissions](TRANSFER_ORDER.md). All four
images replay the same 866 histories. Compare 41 count probes, 48
lifecycle histories and 25 other signed trades from fixed entry to
fixed terminal and shared terminal. The two terminal builds also
share 91 transfer probes. An eight-market four-order transaction exceeds the packet
limit. Closing from an open state is a separate trial. See
[additional probes](matrix/lean_variants.py) for competing capacity
errors, different slot layouts, wind-down and rollback.

Run the pinned matrix, then `python -B -m scale.matrix.profile_review
--out ../report --expect "$EXPECTED_SHA"`. The review binds the intermediate images, compares
costs per case and keeps regressions visible. A cost increase on any
measured path blocks promotion. The [qualification command](../CONSOLIDATION.md)
fails on a hold. Independent review, evidence in
unrelated applications and an explicit decision remain necessary.
The smaller profile can be considerably more expensive on two-market
trades. Keep both policies experimental. The frozen score is unchanged.
