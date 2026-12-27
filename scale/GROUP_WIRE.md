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
