# Selected linked entry promises (experimental)

A complete independent promise can be checked against the entire supplied
ELF using `rootbit certify contract.promise --against bundle.elf
--linked-selector N --back-edge-limit 8`. The ABI witness must match the
promise, with one leading u8 input. The selected byte is fixed in loader
memory; symbolic execution starts at PC zero and includes the actual
dispatcher and handler. No separately compiled handler is compared or
substituted. The exact input length, account count, distinct serialized
records and fixed account sizes are premises; no claim is made for other
layouts/selectors. The caller must bind the report digest to its
independently identified deployment artifact. No external CPI is modeled.
The existing bound is checked for each feasible path, including dispatcher
scans. Symbolic pointer offsets and unsupported instructions fail closed.

Two unrelated record transitions test different selector routes in the
same ELF, a deliberately different effect, and a missing selector. These
are local fixture proofs, not production audit claims.
