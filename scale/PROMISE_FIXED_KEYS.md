# Fixed-scope public keys and metadata-only accounts

This shared promise verifier experiment represents every public key with
four little-endian symbolic u64 cells. Admission compares full 256-bit
values; success effects reassemble every lane before equality, rather
than relying on a truncated key. Metadata-only source accounts without
a declared data layout can be modeled as read-only with an independently
selected exact serialized length (`account authority signer size=0`,
for example). Data loads and writes in that region still fail closed.
Each chosen length is a separate proof, not quantification over all
possible lengths. Metadata account sizes appear in the report. Exact
valid distinct loader records, sufficient compute and valid VM remain
assumptions. No CPI or arbitrary length claim. Independent key-copy
fixtures and a wrong-key negative control exercise the general verifier.
