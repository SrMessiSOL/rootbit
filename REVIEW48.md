# What an exact ELF check establishes

Response to [emberian's architecture review, #48](https://github.com/SrMessiSOL/rootbit/issues/48).
The review examined Rootbit at `4afab49` and rootbit-tools at `20ccc26`.
The evidence below concerns the experimental [`c316489` checkout](https://github.com/SrMessiSOL/rootbit/tree/c316489e1957879bfe6dec2f5774eb4bd5ecae6b).
The published v4.0.0 compiler and the experimental compiler are different builds.

The central criticism stands. A post-link rewrite selected by the digest
of a particular benchmark can establish a result for that image only.
We withdraw any inference from that comparison about the speed or size
of programs compiled by the general language. The old figures cannot
serve as a ranking of languages.

## 1. How a change earns a place in the compiler

* **Selection.** The v4 `finance36` through `finance40` patch chain,
  `translation40.py` and the `--finance40` switch are absent from the
  reviewed experiment. [Build manifests](rb/build_profile.py) record
  hashes to identify inputs and outputs. An optimization must have a
  precondition about the operation, its operands and observable effects.
  A source name, digest or benchmark offset cannot supply that condition.
* **Shared profile.** [CLI and MCP](scale/matrix/BUILD_PROFILE.md) use
  the same experimental policy. [The parity run](https://github.com/SrMessiSOL/rootbit/actions/runs/52884465603/job/163720982810)
  matched 49 standalone programs and three examples. Checked and standard
  lowering still differ. Historical helpers such as [scale40](rb/scale40.py)
  and protected instruction sequences in [flow](rb/flow.py) still need review.
  Profile parity cannot detect a mistake shared by both entry points.
* **Counterexamples and holdouts.** The [frozen replay](https://github.com/SrMessiSOL/rootbit/actions/runs/52884465621/job/163720982534)
  compared 50 governance, 48 lending and 32 SPL transfer cases with
  two previous revisions. The same 130 cases ran twice. Their receipts,
  ELF hashes and individual CU matched under the frozen options. These
  are public regression cases. A blind evaluation still needs independent
  selection, varied constants and layouts, and a candidate frozen before
  anyone sees the results. [Comparison rules](scale/GENERALITY_GATE.md)
* **Controls still needed.** The [review rules](AGENTS.md) require a
  second program, independent expectations and preservation of first
  errors and effects. They do not mechanically prevent a future
  benchmark-specific pass. A source check for suspicious selectors,
  separate review of changes to machine semantics and a smaller
  independent checker remain open. A blanket ban on SHA-256 would also
  reject legitimate PDA computation and artifact identity checks.

## 2. Five questions about the verifier

The following answers concern [`certify`](rb/checks/promises.py).
The [source verifier](rb/verify.py) and [legacy equivalence checks](rb/equiv.py)
have separate models. A successful run of one command does not grant
the guarantees of the others.

| Concern | What the current check does | Boundary |
| --- | --- | --- |
| Signed immediates | The [decoder and executor](rb/checks/promise_vm.py) decode a signed 32-bit immediate. MOV64 and immediate comparisons use [64-bit words and unsigned predicates](rb/branches.py). Thus `-1` becomes `0xffffffffffffffff` and unsigned zero is below it. | The [new regression](tests/test_certify_immediates.py) supplies identical instruction bytes to the symbolic VM and LiteSVM. It includes bit 31 clear and set, plus all ones. This test was added after the baseline run. |
| Fixed opcode patterns | The executor decodes the supported ELF layout, interprets register operands and follows reachable branches from entry. Unsupported reachable instructions stop certification. | This is a subset of the ISA and ELF format. Other local checks still recognize instruction patterns. |
| Opaque callee summaries | [Linked composition](scale/LINKED_PROMISE_COMPOSITION.md) retains the actual registers, memory, guard, stack and return address at the call. It follows the relocated target and return and checks coverage before and after the call. | [Tests](tests/test_certify_composition.py) exercise direct local calls. Forward calls and bounded frames do not model arbitrary CPI or recursion. |
| Memory and aliasing | The [entry model](rb/checks/promise_vm.py) uses region, offset and width. It varies permissions over one to four correctly serialized, distinct fixed accounts. [Word views](scale/PROMISE_WORD_VIEWS.md) and [prefix extents](scale/PREFIX_TAIL_PROMISES.md) add specified regions. | Account count, distinct encoding and declared extents are premises. Malformed loader buffers, general aliasing and arbitrary reallocations remain outside this model. |
| Assumptions vs obligations | A complete contract must have a defined, nonempty eligible domain and defined outputs. The checker requires execution coverage, then searches for violations of admission, success and field effects separately. [Controls](tests/test_certify.py) include empty eligibility, inconsistent rules and an inconclusive solver. | A [partial property](scale/PROMISES.md) checks only conditional effects. The legacy source checker still accumulates path conditions. There is no common verification language enforcing the distinction across all passes. |

The [51-test certificate run](https://github.com/SrMessiSOL/rootbit/actions/runs/52884465697/job/163720982674)
includes a missing route, a wrong effect and a too-small loop budget.
The [exact-image comparison](scale/PROFILE_PROMISES.md) checks byte
identity before issuing claims. A changed effect can refute Effect even
when OnlyIf and Works hold. The two verifier revisions share Python code
and Z3. The [integer abstraction](scale/LINEAR_PROMISES.md) can discharge
only an unsatisfiable query. It adds to the trusted code. A counterexample
must come from the bit-vector solver.

## 3. What remains before a general SSA pipeline

The [binary IR](rb/ir.py) stores statements and expressions.
[Path bounds](scale/PATH_BOUNDS.md) narrow facts along branches, join
ranges and discard invalidated facts. [Checked products](rb/checked_wide.py)
can drop an upper word proved zero. [Register allocation](rb/frame_registers.py)
uses backward liveness and copy coalescing, and [outlining](rb/outline.py)
shares selected repeated regions. These passes have separate applicability
rules. They do not implement a common SSA graph with dominance, explicit
joins and a single register allocator for every program.

The language has [bounded while loops](scale/WHILE.md), [collections](scale/COLLECTIONS.md)
and [typed integers](scale/INTEGERS.md). Backend shifts and selected
bitwise operations do not imply general checked source shifts, arbitrary
slices, tables or syscalls. The [loop controls](tests/test_certify_loops.py)
check a bounded search. Invariant initiation and preservation, a decreasing
measure for unbounded loops, and modular call contracts with explicit
write sets remain open.

### SSA for forward machine code on the current branch

The [shared machine analysis](rb/machine_ssa.py) assigns a fresh version to
each write to a register or an aligned, direct frame word. At a merge, it
creates a phi node only when a live location has different definitions
on the incoming edges. Each operand names the exact predecessor and its
version. The graph also records immediate dominators and read-before-write
dependencies. The two slots of a wide literal belong to one instruction.

* **Before linking**, [scalar cleanup](rb/known_bits.py) resolves labels
  on a copy. Implicit returns and failures overwrite the return register.
  On supported bodies, the graph vetoes a proposed batch of deletions
  if any removed definition has a use, including a phi operand. It can
  never authorize an additional deletion. The existing liveness check
  still handles bodies outside this subset.
* **After linking**, the checker rebuilds the graph from the ELF. It
  requires the arithmetic decision to be dominated by a merge and
  its comparison to depend on a phi created there. The report identifies
  the two incoming definitions. A register location is numbered 0 through
  10. A negative location denotes a frame offset. This is a structural
  dependency. The independent symbolic checks below still decide status
  and effect against the contract.

The [path tests](tests/test_machine_ssa.py) independently follow both arms
of 24 diamonds and compare the last writer with the selected phi operand.
They include equal constants from different instructions, dead definitions,
nested branches, stack words, wide constants and a deliberately wrong
liveness result. A third Rootbit example records a branch-dependent marker
but checks the original input for overflow. Dominance and error order
alone cannot justify attributing the check to the marker.

The forward join checker assumes fixed register inputs and a private frame. It treats
external loads as fresh values, and traces no data through account memory.
It excludes calls, backedges, escaping frame pointers and partial frame
accesses. A missing frame definition on any path or an exceeded analysis
budget stops the SSA check. The exact-image join checker rejects such a
request. The compiler retains its previous behavior for unsupported bodies.
The shared machine graph also supports [declared loops and direct local
calls](scale/SSA_CYCLES.md) under separate restrictions. A fixed point
over unsigned intervals can remove redundant masks and remainders in
loop bodies. The compiler now uses [direct scalar return summaries](scale/SSA_RETURNS.md)
before final encoding to remove those same identities when every return
fits. Indirect calls, general memory reasoning across calls and a full
typed language SSA pipeline remain open.

### Semantic checks on the emitted image

The [join checker](rb/checks/join_guard.py) asks whether a checked operation
still rejects an invalid value after only one branch replaces a bounded
input. It computes predecessors and dominators from the emitted instructions.
Two symbolic prefix probes must match the specified input partitions exactly.
On the original ELF the checker requires coverage, the first error code
and every successful field value. In separate copies, forcing one direction
of a dominated branch must admit a failing input. Forcing the other must
reject a valid input from each edge with arithmetic error 11.

The [two positive examples](tests/test_join_guard.py) cover a resumed sensor reading
that can overflow and a replacement seat count that can underflow. Signed
LiteSVM transactions check boundary cases, fees and rollback after late
failure. The tests remove the reported guard in a copy of each ELF and
require the resulting status or effect mismatch to be detected.

These examples assume forward control flow, a valid fixed account layout
and declared permissions. They use the existing symbolic VM and Z3.

## 4. Machine assurance a developer can rely on

| Requested property | Available evidence | Still open |
| --- | --- | --- |
| Success implies the contract | OnlyIf and Effect for the exact supported image under the declared layout. | An arbitrary raw input buffer, loader decoding and a kernel-checked correspondence to the VM. |
| Eligible calls succeed within budget | Works checks all eligible paths under sufficient compute. Rejecting every input fails a complete contract with an eligible witness. | A resource bound for every accepted input and behavior at exhaustion. |
| Bystanders are unchanged | `keep` clauses, modeled write restrictions and [linked write checks](scale/WRITE_FRAMES.md). | A byte-level frame theorem over all loader memory, including aliases and external calls. |
| Invariants survive CPI | [Specific transition checks](scale/CPI_TRANSITIONS.md) and [signed custody replays](https://github.com/SrMessiSOL/rootbit/actions/runs/52884465603/job/163720982441). | A general external-call model, post-call revalidation, rollback and history guarantees. |

[Rattlesnake and both Agave modes](https://github.com/SrMessiSOL/rootbit/actions/runs/52884465625/job/163725693259)
agreed on 879 cases across 51 programs. That execution check complements
the model. It cannot remove the decoder, symbolic executor, contract
translation, solver or runtime assumptions from the trusted base.
There is no kernel-checked certificate for general Rootbit ELF refinement.
Range propagation, specific account checks and explicit conservation
equations also leave refinement types, separation logic and linear
resource typing as open design choices.

## Appendix. Historical compiler measurements in #17

[Solizardking's report](https://github.com/SrMessiSOL/rootbit/issues/17)
records 24 removed instructions, 8,392 to 8,200 bytes and 112,000
differential cases on a v3.5 image. Those are the contributor's totals.
[Crust's bridge review](https://github.com/Solizardking/Crust/pull/121)
also distinguishes its own measurements from the report. The published
totals do not isolate each rewrite. The following four review categories
group the proposals and [follow-up](https://github.com/SrMessiSOL/rootbit/issues/17#issuecomment-7925224076).

| Opportunity | Related implementation and evidence | Unresolved attribution |
| --- | --- | --- |
| Shorter constants and redundant register copies | [Immediate selection](rb/sbpf.py), [move coalescing](rb/frame_registers.py) and [scalar controls](tests/test_scalar_cleanup.py). | Count each removed constant and copy separately, including both slots of wide literals. |
| Spills, repeated reloads and copies at joins | [Spill lifetimes](scale/CHECKED_SPILLS.md) and [private frame controls](tests/test_private_spills.py) preserve unknown readers. | Reproduce the reported join sites with both agreeing and conflicting predecessors. |
| Narrow products and limb splitting | [Bounded high product](rb/checked_wide.py) can exploit one factor below 2^32. [Low words](scale/COMPACT_RATIOS.md) and [division](rb/division.py) use MOV32 or shifts in specific paths. | Measure each transformation independently, including the case where neither factor fits. |
| Quotient correction | [Ratio code](rb/ratio.py) and [limb division controls](tests/test_limb_division.py) exercise quotient estimation and correction. | The proposed zero-high-digit shortcut has no isolated result here. |

To attribute a saving, fix the baseline, tools, options, input distribution
and candidate rewrite before comparison. Record first errors, all account
effects, per-case CU and both images. Recheck claims against each resulting
image. Later aggregate compiler measurements cannot establish which of
the original proposals produced a particular saving.
