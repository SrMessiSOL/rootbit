# Fixed multi-account promises (experimental)

The same certify command now accepts two to four ordered fixed scalar
account declarations, with signer, writable and owner requirements
derived independently from the promise. The language, emitter and
compilation options are unchanged. Single-account promises retain their
existing requirements. All declared initial fields and inputs are
symbolic, as are signer bits and owner words. The modeled loader ABI is
valid and distinct, with exact account and instruction lengths. A write
to a declared read-only role or unknown storage fails closed. The proof
still requires sufficient compute and VM semantics; it covers exit
admission/availability and selected field effects, not exact errors,
transaction rollback, loops, internal calls, clock syscalls or CPI.

Two independent synthetic programs (two-account balance transfer and
three-account revision registry) have separate mathematical contracts.
The tests compare the exact compiled ELF on both profiles and require
incorrect independent outcomes or incompatible layouts to be rejected.
No application-specific rule enters the verifier. Full distributed
packaging, signing and integration review are deferred until the common
compiler line incorporates the experiment. This is not yet certification
of the Percolator Core ELF.
