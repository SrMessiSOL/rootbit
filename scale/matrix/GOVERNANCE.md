# Single-choice governance history model

The row 42 [threshold rule](ADVANCED.md) has a single proposal snapshot.
This companion uses two independent entry points and a sequence of signed
transactions in one local LiteSVM bank. It preserves the original matrix.
The test is a local model with the same threshold rule. It does not claim
the SPL Governance wire format or parity with the Rust or Lean programs.

## Contract before compilation

A proposal contains a revision, deadline, fixed total power, approval and
denial weights, percentage threshold, decision, required weight and opaque
padding. Each voter has a separate, previously provisioned ballot bound to
both a proposal and a signing key. An unused ballot may cast its entire
positive weight exactly once, through the last slot. A successful vote
increments the revision and exactly one tally and writes only the choice
in the ballot. Eligibility, allocation and uniqueness of pre-provisioned
ballots are assumptions. There is no token custody or CPI.

Anyone may finalize after the deadline using only the proposal. Finalize
stores the rounded-up percentage of total power, increments the revision
and marks approval only for sufficient support strictly above denial.
A tie loses. Terminal decisions cannot be changed through either route.
A stale revision takes precedence over terminal state. The clock comes
from the VM. Total power bounds both tallies together. Every failure must
roll back all earlier writes in that transaction while retaining prior
commits. Charge fees to a separate payer even on rejection.

The source expresses each effect by assigning typed fields. The independent
test oracle starts from full record bytes, changes only the allowed slices
and compares all accounts, including untouched ballots and nonzero padding.
It checks the exact error and instruction index, signer and payer balances,
return data, application logs and absence of inner instructions. This is a
sampled frame check, not a universal proof of generated code.

Rootbit already has typed fixed records, signed accounts, checked arithmetic,
clock access and dispatch. This test needs no new syntax or protocol-aware
compiler behavior. Separate vote and finalize handlers avoid requiring a
writable ballot just to finalize.

## Reproduce

Run `python -B -m scale.matrix.governance --out ../report` with the repository's
pinned VM. Compare separate builds of the same program on the same signed
inputs. Cases include a fixed amount of work as the number of provisioned
ballots grows. Ballots outside a transaction are not passed to the program.
Those probes measure the cost of the supplied records only. They do not
establish a single-transaction capacity for processing an entire electorate.

The control enables typed ranges, compact math and register allocation
with decode-first dispatch. Scan adds compact scanning. Combined also
enables compact predicates, signed words, literal reuse and word proofs.
Counts include the repeated capacity probes. They do not measure the
effect of any single option beyond compact scanning.

| Build | ELF bytes | CU on 23 successes | CU on 27 rejections |
| --- | ---: | ---: | ---: |
| Control | 5,528 | 10,523 | 9,275 |
| Scan | 5,512 | 10,411 | 9,131 |
| Combined | 3,680 | 8,647 | 8,168 |

The 21 histories include four rejections after a successful instruction
in the same transaction. In one case both votes were previously committed.
Finalization succeeds but the next instruction tries to vote on a closed
proposal. The bank must restore the approved weights and pending status.
A subsequent transaction can finalize successfully. This distinguishes
transaction-local rollback from clearing all previous history.

The maximum representable voting power passes at a 100% threshold. The
next increment at a maximum revision rejects after the tally and ballot
stores, and the original bytes must remain. No test here executes more
than three instructions or supplies more than two ballots in one transaction.
