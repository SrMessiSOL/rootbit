# Read-only key views

An independently declared public key can refine exactly one source opaque32
field at its exact offset. Its four words are modeled for reads and complete
preservation, but never added to the permitted writable set. Every other
opaque range remains inaccessible. This is a verifier-only change: the source
and the executable are unchanged. A mismatched effect and machine write to
the purported read-only view must fail. The caller's promise must identify the
correct physical layout; this does not prove a key's authority or provenance.
