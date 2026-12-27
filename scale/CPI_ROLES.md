# A writable PDA in a second signer position

## Expected behavior

A treasury accepts tokens from a signer. On redemption the authority
stored in the treasury must sign the transaction. The program validates
the treasury's own token account, its mint and its signing address before
requesting a transfer. The token account occupies two ordered positions
in the inner instruction. The caller supplies it once.

~~~text
pda reserve = ["reserve", treasury.key, explicit_bump(treasury.bump)]
invoke(spl, [write(reserve), read(mint), write(dst), sign_again(reserve)], [u8(12), u64(amount), u8(decimals)])
~~~

## Decision

The previous duplicate check rejects this ABI. A single
`write_sign(reserve)` supplies only one position. An implicit exception
for every repeated key would also admit accidental duplicates. In checked
programs, `sign_again` explicitly repeats a preceding `write` of the same
local PDA once per call. Both the effect checker and backend enforce the
rule. Forward two metas, one account info and one signer seed list for
that key. The callee receives the union of privileges for a repeated key.
Only use a trusted callee whose contract permits this reuse.

Reject implicit repetitions, transaction-only signers, external PDAs,
reordered roles, and combinations with conditional authority or variable
tails. Keep all outer account, ownership and writability checks. Programs
remain responsible for checking who can authorize a withdrawal, the
relationship between accounts and any business limits.

An explicit bump may come from a `u8` input or a declared `u8` data field
of a program-owned account. Snapshot it when checking the address and
use the same byte for signing. This verifies the supplied derivation.
Programs requiring a canonical bump should use ordinary PDA derivation.
Explicit bump entry proofs remain unavailable.

## A derivation scoped to the call

When the caller needs a signature only for a transfer, it can request
verification by the runtime at the call itself. Keep the ordinary
`pda` declaration and its earlier error order for applications that
need to establish the address before executing their logic.

~~~text
invoke(spl, [write(reserve), read(mint), write(dst), sign_with(reserve, ["reserve", treasury.key, explicit_bump(treasury.bump)])], [u8(12), u64(amount), u8(decimals)])
~~~

Here there is no `pda reserve` declaration. The seed list is local to
one invocation. It accepts literal strings and account keys followed
by an explicit bump from program-owned data. The caller validates the
state and the business authorization separately. The signature gives
no guarantee on a path that skips the call.

Require one signer role, one signer seed list, a preceding write role
and fixed account metas. Reject an existing outer signer privilege on
that key at runtime, including privilege inherited from a calling
program. Consequently the only possible source of its requested signer
privilege is this invocation's derived address. Solana checks the
derivation and the requested signature before executing the callee.
Invalid seeds or a mismatched address produce runtime invocation errors.
Transaction failure rolls back earlier writes. These errors and their
ordering differ from entry validation, so this choice always requires
explicit source code.

## Independent treasury replay

`scale/treasury.root` uses an initialized ledger that binds the manager,
mint and reserve key. Both routes check those bindings. A deposit of 25
units moves the reserve from 20 to 45. A redemption of 25 restores the
original token accounts. Each operation appends one before/after record
to a runtime-sized journal. The linked write checker identifies both
word stores after the 107-byte header of the compiled program's ledger.
The tests check untouched records, full and malformed journals, missing
privileges, mismatched bumps, incorrect mint precision and rollback.

Local signed transactions in LiteSVM with solders 0.29.0 yielded the
following results. The optimized build enables outlining, repeated
regions, typed ranges and register allocation.

| Derivation | Build | ELF bytes | Deposit CU | Redemption CU |
| --- | --- | ---: | ---: | ---: |
| Entry | Default | 5,832 | 3,097 | 3,153 |
| Entry | Optimized | 4,976 | 3,021 | 3,074 |
| Call | Default | 5,640 | 1,559 | 1,629 |
| Call | Optimized | 4,784 | 1,483 | 1,550 |

The call variant trusts the initialized reserve binding on deposit.
It checks the signature on redemption only. A bad bump therefore
fails at a different point, and a deposit can succeed with a bad bump.
These measurements cover successful calls with valid state. They
exclude initialization and deployment. The linked checker covers the
two dynamic writes. CPI behavior relies on the runtime and is tested
by inspecting actual inner instructions and account bytes.

Run `python -m unittest discover -s tests -p test_cpi_roles.py -v`
from the repository root with solders and Z3 installed. To reproduce
the table, run the following Python from the same directory.

~~~python
import sys
sys.path.insert(0, "tests")
from test_cpi_roles import Treasury, SOURCE, LATE, bundle

optimized = dict(outline=True, repeats=True, typed_ranges=True, register_alloc=True)
for source in (SOURCE, LATE):
    for options in ({}, optimized):
        replay = Treasury()
        replay.setUp()
        image = bundle([(0, source), (1, source)], **options)
        replay.vm.add_program(replay.program, image)
        print(len(image), replay.send(0, 25), replay.send(1, 25))
~~~
