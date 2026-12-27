# Rootbit 4.1 RC1

This candidate is for source testing. The CLI and editor report `4.1.0-rc.1`.
The published [4.0.0 compiler](https://github.com/SrMessiSOL/rootbit-tools/releases/tag/v4.0.0)
and the earlier 3.5.0 tree on this repository have different histories.
Keep the prior compiler, executable, client and account fixtures together for rollback.
Merging this candidate neither publishes packages nor migrates stored accounts.

## Source and review boundary

The signed snapshot [41526b1](https://github.com/SrMessiSOL/rootbit/commit/41526b138a880b4b96a7c55705e4d560638067ef)
and the original unsigned snapshot share parent `edb5bdb` and tree
`923b548eb4c549ed10e175bba40233f588748e66`. The signed import
[756751e](https://github.com/SrMessiSOL/rootbit/commit/756751e1f3e233e9ea33a3e5ed1fd37e9023662b)
reproduces the [reviewed development revision](https://github.com/SrMessiSOL/rootbit/commit/1239d2dd10023b8126cb2cb7b46b96c98e39470a)
at tree `c8ba321304f436fde2de1a4b31a4a6c04be294da`. The original 31 signed
updates stay on develop. A full checkout containing both histories can verify
the import with `git diff --exit-code 1239d2dd 756751e`. Inspect
`git diff 756751e HEAD` separately at the candidate revision.

## Before rebuilding

* Keep the default build unless you explicitly select the
  [checked profile](scale/CHECKED_CLI.md). It applies to a single checked
  entry. A saved IR does not carry the optimization policy. Reapply it
  when compiling that IR. Check byte and compute budgets on the final image.
* The shared RB 6.1 reference is 4.0.0. Older 3.5.0 builds can retain an
  extra high-word guard on scalar products. In `examples/v17/prorata.root`
  the guard is constant because both high words are zero. The 4.1 division
  sequence also changes the ELF relative to 4.0.0. Recheck size and cost.
  Readers predating [RB 7.x](VERSIONING.md) must reject extended records.
* In `examples/v09/fee.root` the legacy Token-2022 presence query follows
  the 3.5.0 rule. A single trailing type byte counts as absent. The 4.0.0
  reference rejects it. Use checked integers or the explicit
  `has_extension_compat` reader for rejection of that truncated type, and
  [replay the tail cases](tests/test_tlv_compat.py). Treat this difference
  as a migration decision before a stable release.
* Regenerate token clients and review delegate fields. Fixed opaque account
  fields decode as byte copies in TypeScript. Pinned addresses and the Rent
  and Clock sysvars are fixed in generated clients. ABI 1 cannot represent
  required duplicates or variable account lists. IDL, JS, TS and Rust
  export fail explicitly on aliases, repeated fixed addresses and remaining
  accounts. Both Playgrounds keep the compiled ELF available and explain
  why a client cannot be generated in the corresponding output panes.
* The [typed analysis](scale/P0.md) reports incomplete coverage where a
  legacy path remains. Strict analysis rejects unsupported bodies. Linked
  memory checks establish only the documented properties at recognized sites.
  No whole-program proof follows from successful compilation.

## Evidence to require on the candidate commit

Use the [pinned setup and regression commands](STATUS.md#reproduce-from-this-repository)
in a trusted checkout. For the historical reader comparison, make the two
Git objects named in [VERSIONING.md](VERSIONING.md) available locally.

```sh
python -B rootbit.py --version
python -B scale/check_ir_compat.py --strict
python -B -m unittest discover -s tests -p test_rc_arithmetic.py -v
python -B -m unittest discover -s tests -p 'test_*client*.py' -v
python -B tools/refresh.py --check
bash tools/security/reproduce.sh /tmp/rc1-fresh-output
```

The independent integer model uses signed LiteSVM transactions with 12
programs and 1,880 inputs per profile. The expected split is 1,042 commits
and 838 rejections, including 391 arithmetic errors. It checks account data,
status, fees and rollback after an early write. It does not establish
equivalence under every CU limit. See [the cases](tests/test_rc_arithmetic.py).

Require the PR's offline comparison against the signed snapshot, checked
CLI tests, client regressions, browser checks and signature verification.
On the release branch require Python 3.11 and 3.12 to reproduce the same
Playground archive and reference finance ELF. Check the full benchmark,
proof and SDK job. The initial 50-program comparison uses `1239d2dd`
because the 3.5.0 branch lacks a matrix. Inspect rejecting paths and
[independent scaling axes](scale/FIXED_POWERS.md) as well as averages.
These are functional reviews. An external audit remains outstanding.

## Separate protocol benchmark

The [frozen V16 replay](https://github.com/SrMessiSOL/percolator-rootbit/blob/2f77744dd54f8b11ef3b79c36e434d5adb8b5179/reports/ECONOMIC_CYCLE.md)
documents four differences for partial observations and same-key authority
updates. It records 18 additional outcomes under fixed compute ceilings.
Different errors, instruction indices or committed effects remain different
even if a new transaction with another budget succeeds. See the
[rollback policy](https://github.com/SrMessiSOL/percolator-rootbit/blob/2f77744dd54f8b11ef3b79c36e434d5adb8b5179/reports/CU_EQUIVALENCE.md).
Those results concern the pinned application and its historical compiler.
Neither protocol equivalence nor automatic translation is a claim of RC1.
