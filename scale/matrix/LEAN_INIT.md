# Acceptance contract for InitDex

The pinned [Lean handler](https://github.com/aeyakovenko/percolator-lean/blob/54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd/Percolator/Core/Impl/InitDex.lean)
and [Dex layout](https://github.com/aeyakovenko/percolator-lean/blob/54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd/Percolator/Records.lean)
specify the following behavior. Keep this reference-only suite separate
from the 50 workloads and Rootbit coverage. It uses only the existing
Lean ELF and the local LiteSVM System and classic SPL Token programs.

## Expected behavior

* The exact two bytes are selector zero and a Boolean freeze opt-in.
  Require six roles in order. The DEX and vault payer sign and are
  writable. The DEX is a program-owned 80-byte account with a blank
  first word. The vault is writable at the PDA derived from `dvlt` and
  the DEX key. The mint is an initialized 82-byte SPL mint. A nonzero
  freeze authority option requires the explicit opt-in.
* Write every DEX byte including the marker `PDEX`, canonical bump,
  decimals, opt-in, zero reserved byte, mint and vault keys and the first
  market number 1. The vault must be a rent-exempt initialized 165-byte
  SPL token account with the same mint, its own address as authority,
  zero balance and no delegate, native amount or close authority.
* Verify the entire CPI transcript including top-level instruction
  index, program IDs, ordered keys, data and call depth. The payer
  supplies the missing rent through System transfer. System allocate
  and assign prepare the vault, then SPL InitializeAccount3 sets its
  authority. Check the five-word event and empty return payload.
* Keep the fee payer separate from the payer for vault creation.
  Compare all touched state, including the mint and full balances.
  Check the exact first error and failure index. Any rejected transaction
  rolls back the DEX, vault and creation payer. An earlier successful
  instruction can still leave events and inner instructions in the trace.
  Include both an existing dirty record and a newly created DEX followed
  by a late rejection.

Run `python -B -m scale.matrix.lean_init --port ../lean --out ../report`
on the clean [pinned checkout](https://github.com/SrMessiSOL/percolator-rootbit/tree/16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c/lean_core).

## Evidence and limits

The 42 signed histories give 10 successful transactions and 32
rejections. Four rejections follow an earlier successful instruction
in the same transaction. The initial 80-byte DEX has nonzero padding
except in the new-account path. The fixtures use three distinct vault
bumps. The pre-funded vault retains any excess lamports. A vault with
enough lamports skips the transfer entirely. Underfunding the payer
by one lamport triggers System error 1 after a single attempted CPI.
The independent record and CPI builders have local tests in
[test_lean_init.py](../../tests/test_lean_init.py).

These measurements use simulated accounts and classic SPL only.
The fixture does not establish equivalent semantics for Token-2022,
every invalid combination, or general Rootbit support for initialization.
