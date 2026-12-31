# Crust ABI v2 receipt replay

[Issue #27](https://github.com/SrMessiSOL/rootbit/issues/27) asks whether
the two tools encode the same vault instruction. The contract is 41 bytes
without a discriminator. An unsigned little-endian u64 amount starts at
offset 0, a u8 bump at 8 and a 32-byte owner key at 9. The authority signs
and is writable, the delegate signs, the vault is writable and the mint is
read-only. The vault account stores its holder at offset 9.

[The input file](https://github.com/SrMessiSOL/rootbit-dev/blob/689eaa5754409e560cdfce53517d835b8b3c326a/protocols/rootbit-abi-1/peer-inputs.json)
provides 32 cases. The [pinned Crust v2 directory](https://github.com/Solizardking/Crust/tree/aba309255f0a7966a507b225a27e0319a7649fd6/fixtures/rootbit-abi-1/v2)
contains TypeScript and Rust JSON receipts from [Crust #193](https://github.com/Solizardking/Crust/pull/193).
The peer identifies its client revision as `59d7e23ff6a6531e5564eb65a6ed68963682684c`.
The replay downloads only JSON and checks the Git blob IDs before parsing.
It builds [the local fixture](vault.root) with the experimental profile.
The commitment to the original v2 manifest includes its trailing newline.

## GitHub Actions

Run in a disposable Ubuntu checkout with Python 3.13, Node 24 and Git.

```sh
python -m pip install --no-deps --only-binary=:all: --require-hashes -r tools/security/litesvm.lock
python -B -m interop.crust.check "$RUNNER_TEMP/crust"
```

* **Encoding.** Compare a separately written Python model with the generated
  Rootbit TypeScript client and both peer receipts. Require identical arguments
  in order, complete wire bytes, names, keys, boolean privileges, errors and
  manifest digest. Six altered receipts must fail. The result covers the
  supplied vectors only. It does not execute the Crust clients or validate
  other ABI types, Anchor prefixes, PDA derivation or runtime parity.
* **Rootbit execution.** Sign with disposable keys in place of the repeated
  fixture bytes. Keep all 32 payloads and account privileges. Test the
  generated ELF against a full u64 balance. The four zero amounts must fail
  with code 18. The other 28 must debit exactly the requested amount. Three
  additional transactions check an unauthorized holder (16) before a zero
  amount, insufficient funds (17), and rollback after the second debit fails
  (17). Compare all four accounts, fees, calls and the first failing index.
  The program does not authenticate the owner or bump inputs. It is a
  serialization fixture only.

The output directory includes the inputs, both peer receipts, the generated
client and IDL, ELF, `rootbit.json` receipt and `report.json` with the checkout,
tool versions, hashes, mutation labels and separate execution observations.
