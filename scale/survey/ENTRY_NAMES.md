# Independent checks for local entry names

## Contract

OnlyIf. The input gate must allow an update. Every intermediate unsigned
64-bit value must fit, including a value in a helper or a native call.
A late gate can still reject after the state has been written.

Works. A declared function has the same meaning after a consistent rename
to any of the five names in [the entry rules](../GROUP_WIRE.md). Inferred
types must preserve a narrow result. Calling a qualified method must
leave the corresponding unqualified entry read available.

Effect. A successful call stores the predicted word and marker. The first
failure reports the exact error at instruction zero and rolls back both
fields. The VM must preserve account ownership and lamports, charge two
signatures and make no inner calls. The fee survives rollback.

The model covers a small set of typed expressions and one writable signed
account. It assumes a fresh LiteSVM bank with the pinned fee schedule and
sufficient compute. It does not model arbitrary Rootbit source or CPIs.

## Reproduction

Use the [development toolchain](../../CONTRIBUTING.md#development-on-trusted-sources)
on a clean trusted checkout with Python 3.13 and the packages in
[the LiteSVM lockfile](../../tools/security/litesvm.lock). Supply the
full reviewed commit as `EXPECTED_SHA` independently of the checkout.

```sh
python -B -m unittest discover -s tests -p 'test_entry*.py' -v
python -B -m scale.survey.check_entries --expect "$EXPECTED_SHA" --out ../entries.json
```

The [model](entry_model.py) evaluates a short list of mathematical steps
without importing the compiler or decoding its IR. Two selected operations
cover all nine ordered pairs of addition by one, subtraction by two and
multiplication by three. Check every intermediate before the next step.
For instance, starting at the largest u64, adding one and then subtracting
two must fail on the first step even though the final integer would fit.

The [runner](check_entries.py) tests ordinary, nested and native calls with
a neutral name and five entry names. It also exercises constructors,
inferred u8 returns and a method beside the real instruction-length read.
The 174 distinct sources are generated in fixed order without a random
seed. SHA-256 of their concatenated UTF-8 bytes, with no extra separators,
is `1f4408ea03d620345ce413743331654a8a350d92e49ac0ada921c6bc54e99a02`.

The ten packed messages in order have SHA-256
`7817f9579fdc57ec210f25d7aaa0278f9dfee7b525d180b0535100f41d29da1a`
when concatenated. Duplicating one gate rejection in place of another
must fail even if the aggregate counts stay unchanged.

Each source uses ten messages with fresh signed accounts and both the
default and checked profiles. The report stores the source, input order,
profile flags, revision, compiler tree, ELF sizes, per-case costs, error
codes and hashes of IR, ELF, input, transaction and resulting state.
The complete error including the instruction index is checked before
recording its custom code. A rename or a profile change cannot alter the
signed receipt. CU and ELF equality are not conditions of this test.

| Outcome per profile | Transactions |
| --- | ---: |
| Committed | 596 |
| Early rejection, 711 | 348 |
| Checked arithmetic failure, 11 | 576 |
| Late rejection, 712 | 220 |

## Why compare against a model

The commands above exercise the selected checkout. The following local
observations come from separate historical exports of the compiler,
its tools and its VM helper under the same new model. They are excluded
from the current pass count.

In a separate local replay against the trusted `17b00cd` compiler, 77
of the 174 sources failed to compile. Another 37 compiled with at least
one wrong receipt. The remaining 60 matched. There were 516 mismatches
across the two profiles among the 1,940 transactions that could run.
These are generated examples of the same name-resolution problem, not
hundreds of independent defects. The [minimal regressions](../../tests/test_entry_names.py)
show the resolution rule restored by `301e58c`.

On RC1 (`49716e2`), 172 sources passed with 3,440 matching transactions.
Two programs use the newer instruction-length read and could not compile.
The first historical runner mixed today's bundle helper with the old
compiler and failed to import its checker. The successful replay used
each revision's own VM helper together with its compiler. Neither absence
of the newer operation nor a runner failure counts as a matching result.

The [permanent controls](../../tests/test_entry_equivalence.py) also
supply deliberately incorrect state, fee, error code, instruction index
and rollback to the checker. These must fail even if both profiles agree.
A correct receipt in this corpus does not imply full protocol equivalence
or correctness at every compute limit.
