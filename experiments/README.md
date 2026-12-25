# Rootbit language experiments

Start with the [language draft and executable example](LANGUAGE.md) on next. The migration experiments below use the earlier core syntax.

We want developers to be able to write general-purpose programs for Solana in Rootbit and move existing Rust and Anchor code over one instruction at a time.

## Design direction

These are working decisions. The examples below exercise a small part of them.

1. **Keep Rust concepts familiar.** Start with structs, explicit integer widths and checked arithmetic. Keep Rootbit's own syntax for program inputs and accounts. Document any differences in overflow and error behavior.
2. **Make Solana accounts explicit.** Show which accounts a program can write, who owns them and who must sign. Keep the intermediate representation and emitted sBPF available for inspection.
3. **Separate required checks from optional proofs.** Require type and account checks. Let developers request stronger properties. A requested proof that is unsupported or inconclusive should block a strict build.
4. **Migrate incrementally.** Preserve the instruction and account layouts that existing clients use. Compare success, errors and account changes before replacing an instruction. Flag unsupported patterns for manual review.
5. **Work in public.** Pair each language proposal with a small example, a runnable check and known limits. Track stable releases separately.

## Try two source translations

From the repository root with Python 3.10+ and its standard library, run

```sh
python experiments/migration/check.py
```

The seven tests compare two translations against checked-in Rootbit source and exercise five rejection cases. To see the output directly, run

```sh
cd experiments/migration
python import_core.py counter.rs
python anchor_assignment.py assignment.rs assignment.json set_data
```

- [Rust counter](migration/counter.rs) → [Rootbit](migration/counter.root). Two checked additions on different integer widths. Mapping a value to a mutable account is an explicit modeling choice. The test rejects an unchecked addition.
- [Anchor fragment](migration/assignment.rs) + [IDL excerpt](migration/assignment.json) → [Rootbit](migration/set_data.root). One writable account and one direct assignment. The output carries the two discriminator prefixes supplied by the IDL. The tests reject an extra signer constraint, a changed expression, a read-only account and a mismatched field width.

## Limits and next check

These are synthetic fixtures. The Anchor fragment uses a placeholder program ID. The adapters recognize narrow text patterns and can miss surrounding code or attributes. They trust the IDL discriminator bytes. Review generated code manually.

The checks compare source text only. They do not compile the examples, run Solana transactions or establish equivalent behavior. The output targets experimental syntax, with no compatibility guarantee for the released CLI.

## Runtime comparison

[Run the replays and inspect known differences](migration/REPLAY.md). The experimental Rust compiler snapshot in compiler/ includes an opt-in Anchor error profile. Compatibility is limited to tested cases.
