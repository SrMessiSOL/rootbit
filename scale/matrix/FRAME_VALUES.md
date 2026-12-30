# Private frame values across reads

The opt-in Python compiler and dispatcher setting `frame_values=True`
requires `source_reuse=True`. It adds no source syntax. Existing handlers
must accept the same signed messages, reject at the same first error,
and leave the same committed accounts, fees and rollback. This comparison
isolates one compiler option. It makes no claim about other languages.

An intervening load can observe a private spill. A saved value may live in
a spare register across that load only when the emitter still identifies
the exact instruction object as reading the input buffer. Both the address
and destination registers count as busy. A copied instruction loses this
evidence. Even an unknown read leaves the stack unchanged, so a later
reload can use a surviving equal register. The earlier save stays live
when that unknown read could observe it.

Only aligned, direct full words qualify. Labels, unrecognized operations,
partial frame accesses, indirect writes, calls and protected account-base
slots split the scan. It spans at most 128 instructions. Literal error exits
preserve equality on fallthrough. After forwarding, at most three rounds
remove private transfers whose destinations are dead on every successor,
including loop edges. Inconclusive liveness stops deletion.

## Pass ordering

The [first Actions run](https://github.com/SrMessiSOL/rootbit/actions/runs/52858343051/job/163633229917)
extended register lifetimes before baseline copy coalescing finished.
It made 19 transactions more expensive across three independent workloads.
The matrix shrank in aggregate but failed its per-transaction gate. Finish
ordinary allocation and forwarding first. Then reuse equal registers
across reads before considering any new live ranges. These last operations
can replace transfers one for one or remove them. No workload names,
input vectors or measurements enter the choice.

## Reproduce on GitHub Actions

Use an Ubuntu 24.04 runner, Python 3.13 and the revision recorded in the
report. Run from the repository root with assertions enabled.

```bash
python -m pip install --only-binary=:all: --no-deps --require-hashes -r tools/security/litesvm.lock -r tools/security/z3.lock
export PYTHONPATH="$PWD:$PWD/tests"
python -B -m unittest -v test_frame_values
python -B -u -m scale.matrix.frame_values --out "$RUNNER_TEMP/frame-values.json"
```

The report separates 49 standalone programs under the checked bounds
profile, two dispatch programs under the source reuse profile and two native
loop controls. Both builds must reproduce their ELF bytes and match the
independent signed LiteSVM oracles. Deliberately wrong state updates must
fail both profiles' oracles. An increase in any ELF size or individual
transaction CU fails the run, even if the aggregate improves.

Compare source, IR where applicable, signed transaction and ELF hashes in
the artifact. The report records tool versions, options, dispatch seed
and each case's CU. Direct stack loads and stores are static instruction
counts. They exclude indirect memory operations. These are finite examples,
with no guarantee of improvement or equivalence for untested programs.

The [next comparison](FLOW_VALUES.md) pins this pass as its control and
measures two optional simplifications after register allocation.
