# Reproducing checked builds from the command line

## Contract

A developer with a checked source program or encoded checked IR should be
able to reproduce the optimized single-entry ELF without writing Python.
Keep existing invocations byte-identical. The new option must match
`compile_program(blob, compact_math=True, register_alloc=True, typed_ranges=True)`
for the same input. Reject legacy arithmetic and conflicting code generation
policies. On failure leave an existing destination untouched. Apply byte
and modeled compute budgets to the actual selected build.

## Usage

```sh
python rootbit.py build --optimize-checked src/main.root -o build.so
python rootbit.py check --optimize-checked src/main.root
python rootbit.py --optimize-checked program.rbb --emit asm -o program.asm
```

Use a program containing `checked integers`. An explicit `--native-loops`
still controls source encoding separately. The option only affects code
generation. Encoded IR and interface metadata do not persist a build policy.
Include the option again when compiling a saved IR file.

The profile keeps distinct errors. Existing switches such as `--range-opt`
control the legacy pipeline. This option does not enable whole-program
verification for typed integers or change the bundle linker configuration.

## Reproduction

Run `python -B -m unittest discover -s tests -p test_checked_cli.py` with
the pinned dependencies. The finance test uses the checked translation in
`scale.matrix.equivalence.typed_source`. The historical untyped source in
`compare/full.root` must be translated before using the option.

| Single-entry source | Default CLI bytes | Optimized CLI and API bytes |
|---|---:|---:|
| Checked finance, 14 operations | 70,424 | 10,144 |
| Instrument catalog, 4,096 rows, 4 outputs, 4 adjustments | 7,008 | 2,112 |

The old `--compact-errors --range-opt` combination produced 70,312 and
6,896 bytes and changed the error policy. The new profile reproduced the
finance digest in [the fixed precision experiment](FIXED_POWERS.md).
These comparisons change all three optimization settings together.
They do not attribute the size reduction to fixed powers alone.
The catalog here is one unbundled handler. It excludes the additional
selector and record-bound optimizations in the multiprogram grid.
