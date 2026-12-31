# Cross-program generality gate

The linked proof experiment must not optimize for Percolator. Before changing
compiler behavior, freeze independent models, programs, options and observations.
The initial control set reuses existing, non-Percolator workloads:

* Governance: 50 signed transaction steps, capacity 2/32/1000, time, votes,
  arithmetic and whole-record effects, multi-instruction rollback.
* Lending: 48 signed steps, fractional debt/share conversion, checked arithmetic,
  records, capacity 2/32/1000, and error position / rollback.
* Classic SPL Token TransferChecked: 32 bounded cases against the pinned local SPL
  ELF, including delegation, precision, frozen accounts and rollback.
  This is not a CPI proof, nor full SPL compatibility. Separate signed CPI
  receipt and token PDA tests cover independent local invocations.

These are three workload families with existing independently stated oracles,
not three newly ported complete production protocols. No case is selected by
how fast a candidate runs. Each profile is retained independently.
The gate pins the previous shared compiler revision, checks the source/oracle
and dependency hashes, replays all cases on both versions, compares exact
receipts and reports individual case costs, ELF sizes and hashes. For
verifier-only work, all prior build evidence and case CU must be equal.
For future deliberate emitter changes, the separate nonregression policy
permits a changed ELF but no changed receipt, larger image or slower case.
Any different policy needs explicit review and documentation before testing,
not after seeing results. A failed case may not be dropped or averaged away.

A prospective holdout should be independently selected and frozen, ideally
with a separate implementation and no feedback from its results until the
candidate is fixed; this existing regression set is not blind. Expand the
holdout for different ABI, instruction arity, loops, data sizes and CPI
semantics, not for favorable speed alone. Keep feature-level proof tests,
whole-program differential replays and actual ELF certificates separately
counted. Current gate does not make these independent workloads formally
certified nor prove Port CLI generality over all Lean programs.

The consolidation keeps the historical control at
`848fb2d7c97dba7594dff7a445a2cd56007ed5dc` and checks the identical policy
again against #131 at `2ef03425c13421145b0fc24e2ad89785360d8352`.
The same 130 cases feed both comparisons. Inspect `comparison.json` and
`from-131.json` separately.

Run through Cross-program generality gate under GitHub Actions. Artifacts
include baseline, candidate and comparison with exact revisions, versions,
source hashes and all case-by-case data. No external RPC or real funds.
