# C13 typed entry coverage

## Contract before changes

Use the existing checked Rootbit spelling. Recognize typed PDA creation,
closure, lamport transfers, bump access, explicit account modifiers, token
interfaces and scoped record methods without inferring types from a
physical layout. Preserve declaration order, source lines, writable and
signer privileges, owner checks, branch order, runtime error priority,
account images, CPI payloads and rollback. Statements with account effects
belong in entry code. The alias of a bound account grants no new permission.
A PDA derived for another program cannot sign or create a local account.
A writable payer must sign. Rent and Clock are read-only. The amount in
move_lamports must already be a u64 input or account field.

C07/C08 baseline at staged tree 8c70e4044aebce1440c3a971d5a7d943d478d6dc
compiled 49 sources, including 27 typed, 17 mixed and five legacy entries.
A strict analysis cannot describe clockvar, close_pda, bump_of, token2022
or a mutable receiver. Freeze RBB and ELF hashes for the same 49 files
before implementing anything. Compare each individually and exercise
independent applications and invalid variants. Report byte differences
and remaining limitations. Preserve the explicit opt-in to checked arithmetic.

## Results on a fixed denominator

The same 49 C12 sources at ec7d576 were recompiled with C13. The source
list is the one in check_analysis.py, with the two pool includes expanded
before encoding. Newer protocol files count separately.

| C12 set | Typed | Mixed | Legacy |
|---|---:|---:|---:|
| C12 implementation | 27 | 17 | 5 |
| C13 implementation | 44 | 0 | 5 |

Every checked entry now passes strict analysis in this set. That is
44/49 (89.80%) of the original sources. A separate working-tree run also
compiled eight additional checked sources, for 52 typed, zero mixed and
five legacy entries out of 57. The census measures this corpus only.
The compatibility path remains available for unsupported source features.

* Nine entries moved after modeling account lifecycle, role bindings,
  sysvars, fixed and dynamic token interfaces, signer tails and PDA bumps.
  Two more moved after typing grouped accounts and key comparison reads.
  The remaining six needed record arrays, exclusive loans, mutable methods
  or record results. The new separation test disables both physical statement
  and expression parsing and the old textual block expander on all 17.
* Procedure calls retain the actual receiver and argument types. The
  receiver is writable, and value arguments are copied before updating
  any field. Borrowed paths carry the root record array in the write list.
  Index evaluation happens once. The layout pass chooses contiguous words,
  packed bytes or separate record slots, preserving the previous layout
  rules. Nine extra signed LiteSVM calls on an independent cache check
  argument snapshots, final errors, index bounds and rollback across those
  three layouts. Existing inventory and indexed-account checks exercise
  different field counts, nested calls and capacities 2, 16 and 64.
* Alias and pinned bindings do not grant extra rights. Token interface
  declarations must name the matching kind of callee. A conditional
  authority requires a final signer tail. A grouped member is available
  only in the bounded top-level traversal. Group membership and conditional
  signing are explicit in the model. Dynamic account validity, PDA seed
  encoding and CPI sequencing still have checks in the backend.

## Failures, costs and limitations

The five legacy sources omit checked integers. Adding the directive worked
on four of them. Meter failed on adding a u64 step to a u8 sample. The
migration test now widens the sample, adds the step, then narrows explicitly
with u8(u64(window[i]) + step). The five checked variants agree with their
originals on ten paired local replays (one valid and one malformed input
per program). This does not establish equivalent overflow semantics. Leave
the original five files and their arithmetic policy unchanged.

The former test_fallback failed because indexed now has a typed entry.
Its replacement verifies the actual borrow interval and operations, keeps
the three negative checks and requires a genuinely unsupported record to
remain rejected under strict analysis. A trial selecting test_blocks.py
found zero tests. The correct test_blocks_checked.py ran five successfully.

45/49 RBB and 47/49 ELF artifacts matched byte for byte in the fixed-source
comparison. Rate limit and withdrawal changed generated names in RBB while
preserving the ELF. The two pool handlers use typed scalar block calls
without textual parameter temporaries. Liquidity stayed at 17,688 bytes
and settlement went from 20,416 to 20,320. Replaying both revisions through
run_pool.py matched all eight rows by operation, input, CPI count, status,
expected balances or rollback. Total CU moved from 37,448 to 37,424. Four
rows tied, one fell by 12 CU and three by 4 CU. These eight observations
cannot predict protocol costs generally. The independent Rust and Anchor
executions also passed their expected checks.

| Source | Prior ELF SHA256 | C13 ELF SHA256 |
|---|---|---|
| liquidity | 23e2272266ceedc4d4122ab457bc4596749cf0c618fecd5065abca8c91484004 | a4780def014f767f6a07aabb028a5e358402ad128ac4406a188fdcbfa230193b |
| settle_swap | cd26ac1b6e605cc2f7628d25552373892af45369c55b1ea08c036e5e11844230 | 8d1121afe8c119177711f6ccbf9fcd04f2b98648e2bfe186330a299c9b009083 |

The comparison used the same archived C12 sources on both sides. The live
C13 protocol work changes several source files separately. For the complete
comparison, each line is the relative Windows path, RBB SHA256, ELF SHA256
and decimal ELF length separated by one space. Sort by path, join with LF,
omit the trailing newline and take SHA256. C12 yielded
1359235cf50425391887be7db28cd7ad4521d11680d09a12a0b3157627f2b7a7 and the
C13 typed-entry pass yielded
640985f05ed2eb2593df73f278ce361f9beb9323c04e101b649a549104c5def2.

The new path is still restricted to flat scalar return records, direct
mutable method calls and fixed record arrays of up to 64 elements. It
rejects nested mutable loans. Static checking of a callee's role does not
prove what the external program does. A census cannot certify the ELF or
close C07/C08. Future work should remove duplicated flag and group rules
between the semantic model and the binary reader while retaining independent
validation of externally supplied binaries.

## Reproduce

Use the local offline scale fixtures and environment documented in README.md.
For the fixed comparison, extract the scale directory from ec7d576 with
core.autocrlf=false into a temporary folder, and feed its source paths to
the two compiler trees using the include handling from check_analysis.py.
Record the RBB returned by ir.encode_typed and compile_program(blob)[0].
For a current checkout, the working-tree census and checks are below.

    python -B scale/check_analysis.py
    python -B -m unittest discover -s tests -p test_typed_entries.py -v
    python -B -m unittest discover -s tests -p test_source_analysis.py
    python -B -m unittest discover -s tests -p test_blocks_checked.py
    python -B scale/check_ir_compat.py --strict
    python -B scale/check_records.py ../compare ../port-out
    python -B scale/check_indexed.py ../compare ../port-out
    python -B scale/run_composition.py ../compare ../port-out
    python -B scale/check_frames.py ../compare ../port-out
    python -B scale/check_groups.py ../port-out
    python -B scale/check_tails.py ../port-out
    python -B scale/check_interface.py ../port-out
    python -B scale/check_asks.py ../port-out
    python -B scale/run_pool.py ../port-out

The commands passed during this pass, including 332 composition matches,
eight account group cases and 16 account-tail checks. Targeted unit suites
for runtime_data, composition, while, break, ordered validation, record
views, transfer views, outlining and semantics also passed. The full-tree
suite belongs to the combined integration run.

## Follow-up review with independent sources

A writable transaction account can be passed to a callee, but direct data
writes require ownership. The initial analysis missed that condition for
indexed stores, slices and resize operations. It also let methods overwrite
a bounded array's count field directly. Authorization now follows the
array through its slices, and protected lengths apply inside methods.
Resize operations are included in the body's write list.

Raw reads had no field path and could bypass the fresh PDA and borrow
checks. Analysis now requires a canonical account with initialized data.
It conservatively rejects raw reads from the entire account while a
record is exclusively borrowed. This may reject disjoint byte ranges.
The cache test reads another account in that scope and succeeds. The
method named load64 in that test exercises a second failure where a
qualified call was mistaken for a built-in.

A returned local record used to fall through to integer lookup. Calls on
local records could fail with a missing receiver. Immutable flat scalar
records now copy by value across let, return and record loans. A nested
constructor previously raised an internal attribute error. It now gives
a source error, pending a general aggregate value model. Nested account
fields are separate from record values. The queue test exercises a method
using a slice, another method reading an indexed element, and a call
through self with a dynamic length. Lengths 1 through 3 succeed. Zero and
four fail and leave the account unchanged.

All 51 tests in test_blocks_checked, test_semantics, test_record_views,
test_composition, test_runtime_data, test_source_analysis and
test_typed_entries passed, including nine new negative cases and six
additional signed LiteSVM transactions. The working corpus at this check
had 52 typed and five legacy entries. The indexed fixture still compiled
to 2,584 bytes at capacities 2, 16 and 64. The composition run matched
332 cases. These checks cover representative inputs and do not establish
a general non-aliasing proof.
