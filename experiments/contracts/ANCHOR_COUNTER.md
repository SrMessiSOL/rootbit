# External migration probe: Anchor Counter

Pinned [source](https://github.com/solana-developers/program-examples/blob/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/counter/anchor/programs/counter_anchor/src/lib.rs)
and [test](https://github.com/solana-developers/program-examples/blob/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/counter/anchor/programs/counter_anchor/tests/test_counter.rs).

The upstream test creates a counter and increments it twice. We built the
unmodified program and replayed that sequence using Python LiteSVM. This is
a manual port and an independent test harness. The upstream Rust test
runner was not executed. No external source or executable is vendored.

## Reproduction

From the Rootbit checkout with Git, cargo-build-sbf and Python with solders
0.29.0 installed, use a fresh directory outside the checkout for the oracle.

```sh
oracle=$(mktemp -d)
git clone https://github.com/solana-developers/program-examples.git "$oracle"
git -C "$oracle" checkout --detach dbda10716155e8a00ca2023d8660c32035bf17c4
base="$oracle/basics/counter/anchor"
(cd "$base" && cargo build-sbf --manifest-path programs/counter_anchor/Cargo.toml)
export ROOTBIT_ANCHOR_COUNTER_ELF="$base/target/deploy/counter_anchor.so"
python -m unittest discover -s tests -p test_counter_port.py -v
```

Without the environment variable only the two Rootbit modes run. Local
comparison used cargo-build-sbf 3.1.14, platform tools v1.52 and anchor-lang
1.2.2 resolved from the upstream manifest. Resolution may change over time.

## Observations

* Both programs used the upstream program ID in separate VMs. All three
  snapshots matched on the 16 data bytes, owner, rent balance and executable
  flag. The eight-byte account discriminator is ffb004f5bcfd7c19. The count
  is a little-endian u64. Both increments use identical instruction bytes,
  account order and permissions.
* Initialization differs. Anchor creates the account via CPI. Rootbit's
  client prepends a System Program create-account instruction in the same
  transaction, then supplies only the signed writable counter. Existing
  Anchor initialization clients therefore need adaptation.
* Additional overflow probe at u64::MAX: both preserve state. Anchor's
  checked_add().unwrap() yields ProgramFailedToComplete. Rootbit returns
  custom error 11. This is a behavioral difference.
* This experiment uses eight-byte discriminators through the physical layout
  adapter. The generated client SDK still expects one-byte tags.
* No performance ranking follows from this example. Initialization work
  differs, and the counter exercises very little arithmetic or control flow.
