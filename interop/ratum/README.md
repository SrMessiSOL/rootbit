# Ratum vault replay

[Issue #4](https://github.com/SrMessiSOL/rootbit/issues/4) includes a minimal
withdrawal by JoeStrangeQ. [ratum_withdraw.root](ratum_withdraw.root) preserves
that example. A signer must match the authority stored in the 81-byte
record. The canonical PDA binds the authority and source token account.
At and after the unlock slot, a matching instruction may transfer a
positive amount between compatible SPL accounts if both balances fit.
The signed replay checks the exact transfer, state of all transaction
accounts, fee and rejection code. The original example leaves the choice
of same-mint destination to the signer.

## Reproduce

Use the integration checkout and the pinned dependencies in the Linux
[regression job](../../.github/workflows/interop.yml).

```sh
python -m pip install --no-deps --only-binary=:all: --require-hashes -r tools/security/z3.lock -r tools/security/litesvm.lock
python -B -m unittest discover -v -s tests -p 'test_ratum*.py'
python -B rootbit.py verify interop/ratum/ratum_withdraw.root --equivalence
```

The [tests](../../tests/test_ratum.py) check the nine successful-path
contracts and validate the ELF before and after late scheduling. The
translation checker now reads both words of wide scalar literals among
key comparisons and tracks the temporary stack spill. It checks a second
program with an unrelated record layout. Altering either half of a
discriminator must invalidate the comparison. Corrupting continuation
metadata must fail decoding.

## Separate experiments

* [bind.root](bind.root) writes two public keys to a preallocated record,
  sets the slot and kind and keeps its existing bump. The IR verifier
  checks the assignments, including a negative control with a different
  key. The VM checks binding and rejection of a second bind. Creation,
  funding, bump provisioning and machine equivalence for these key stores
  are outside this test.
* [ordered_withdraw.root](ordered_withdraw.root) uses checked integers,
  the clock syscall and an explicit validation point after the identity
  and time checks. The account list stays unchanged. The ordinary
  `explicit_bump(vault.bump)` path uses one address derivation. Its
  correctness as a canonical vault policy depends on trusted storage of
  the canonical bump at initialization. See the [bump policy](../../scale/INLINE_BUMP.md).
  The typed variant is exercised in LiteSVM only.
* Two differences are intentional. Changing just the stored bump leaves
  the original canonical lookup unaffected and makes the stored policy
  reject. A locked withdrawal with a wrong PDA fails first with code 10
  in the original and 13 with the explicit validation point.

The ELF checker assumes well-formed distinct account records and the
modeled behavior of successful SPL calls and Solana syscalls. It checks
guard acceptance, scalar effects and supported CPI descriptors. The
replay observes error ordering on selected inputs. This covers the issue
example only. It establishes no equivalence to a deployed Ratum program.
