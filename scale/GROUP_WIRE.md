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
and every dynamic wire read retains its own bounds check. The checker does
not prove that any given expression uses the declared stride.

The signed sensor test uses 12-byte records and group sizes 0 through 16,
with and without a fixed alternative. It includes late rollback. The
[separate trade experiment](matrix/lean_group.root) uses 18-byte records.
Neither changes the default ABI.

## Unscored trade experiment

* OnlyIf. Both owners sign. The portfolios and ordered markets belong to
  one exchange. All occupied slots must have a matching key, number,
  opposite side and equal quantity in the same physical slot. No unrelated
  open interest, pending settlement, lending or fees are supported.
* Works. Within the settled test domain, a new trade can consume a free
  slot or update an existing slot. A zero quantity consumes none. Existing
  slots stay reserved throughout the call. The portfolio has eight slots.
  Capacity of the account group is sixteen, subject to transaction size.
* Effect. Compare the entire resulting portfolio and market records against
  independent expected bytes and the pinned Lean ELF. On rejection require
  the exact instruction index, code, account rollback and payer fee.
  This is sampled execution evidence. It does not establish an invariant
  over arbitrary prior states, all combinations of invalid inputs, compute
  exhaustion, CPI effects or an equivalence proof.

The linked candidate retains all exact routes for zero, one and two markets.
It replays the original histories, the 41 arity probes and 48 lifecycle
probes. The additional 25 cases include the original third-market exclusion,
sparse slots, increases, reductions, closes, missing signatures, duplicate
accounts, malformed records, simultaneous errors and late rollback.
A four-order transaction for eight markets exceeds the packet limit.
Testing close from an open state is a separate experiment. The frozen
control and all input digests remain independent of this candidate.

Reproduce with the pinned port from the matrix instructions. Inspect
`linked_profiles[-1].grouped` in the emitted lean-scan JSON. Compare
the added bytes and the much costlier ninth-position rejection against
any apparent gains on successful trades. Do not enable this diagnostic
as a default or treat the reference subset as a complete port.
