# Certifying the experimental CLI image

A standalone certificate can target the same source policy as the CLI.
This example uses a complete declaration with an independent admission
condition and post-state.

~~~sh
python -B rootbit.py scale/matrix/simple/counter.root --profile experimental -o "$RUNNER_TEMP/counter.so"
python -B rootbit.py certify scale/promises/counter.promise --profile experimental --against "$RUNNER_TEMP/counter.so"
~~~

The command rebuilds the candidate using the shared profile, checks the
declared ABI and requires byte equality before executing the supplied
image symbolically from PC zero. The report includes the build manifest,
source and declaration hashes, solver version, claim results and scope.
With -o, only a successful proof can create a new file. Omitting the
profile retains the previous certificate build policy. The named profile
rejects --compact, --back-edge-limit and --linked-selector. Linked proofs
have their own entry and identity rules.

## GitHub Actions evidence

Use the candidate checkout and a separate, clean Git worktree pinned to
449fcdc73f5f0ccf3df4e62d7eb32b5d712f568a from PR #126. Set PROMISE_REFERENCE
to its absolute root. Install the CI versions of z3-solver and solders
in the runner Python environment. The isolated verifier requires z3 to
be visible with python -I. The JSON output path must be new.

~~~sh
export PYTHONPATH="$PWD:$PWD/tests"
export PROMISE_REFERENCE="$RUNNER_TEMP/promise-reference"
python -B -m unittest discover -s tests -p 'test_certify_profile.py'
python -B tools/check_profile_promises.py --out "$RUNNER_TEMP/profile-promises.json"
~~~

The driver builds counter, clamp and decision with checked integers.
For each example it compares the CLI ELF and IR digests with the build
manifest, checks the exact image with the current verifier and passes the
same IR, ELF and declaration bytes to an isolated process. That process
checks the reference revision and verifier tree, decodes the supplied IR
for the ABI and calls establish with admission partitions enabled. All
compilation happens in the candidate checkout. Both verifiers share
ancestry and use Z3. Agreement cross-checks two revisions of the verifier.

The consolidated tree includes the verifier logic from #126. The second
checkout now exercises that same logic with a different admission schedule
and independent process, pinned imports and raw inputs. This check can
catch integration drift. Both sides can share a logic error.

For each original contract both revisions must prove OnlyIf, Works and
Effect. Changing one ELF byte must stop certification before claims are
issued. Changing one declared effect must refute Effect while preserving
the admission claims. Both concrete counterexamples must reproduce their
actual post-state in signed LiteSVM calls against the original image.
The JSON also records fixed success and rejection vectors, committed
account bytes, transaction hashes, fees, compute units and observed errors.

The three examples cover a single correctly serialized, signer-writable,
program-owned account with scalar fields. The symbolic claims include
permission checks and assume a valid VM with sufficient compute. Error
codes, cost and rollback are checked on the replay vectors only. This
evidence establishes no deployment, upgrade, CPI, transaction-history or
general compiler-correctness guarantee.
