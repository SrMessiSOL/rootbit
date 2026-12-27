# Frozen follow-up at 7f9d5b1

Use SPL Stateless Asks from the same pinned SPL tree as Token Upgrade. Token Wrap was rejected because the pinned processors are unimplemented. Start with the SPL pair without metadata. Require exact delegate allowance, wallet and mint relationships, the supplied PDA bump and canonical associated addresses, then two atomic payments. The first draft omits bump and ATA checks and cannot be treated as deployable. Native SOL and metadata creator payments are separate open paths. No change to compiler before this attempt.

Token Upgrade acceptance requires a single program, runtime selection restricted to the two SPL executables, account owners bound to the selected executable, bounded signer forwarding without source generation, and differential replay. Test transfer fees and hook invocation separately. Never infer support for arbitrary extensions from base fields. Require checked wide arithmetic and rejection on overflow.
Frozen compile failed on line 18, unknown integer sell.delegated_amount. No ELF.

## Results after fdae7fb

Rootbit v4 now accepts a bounded final signer list, a conditional signing authority and CPI signer forwarding. Only read-only signer metas are forwarded for that list. No arbitrary writable tail, no duplicate signer aliases, one tail per handler, up to 16 and at most 32 accounts total. The bound determines reserved stack and unrolled code size. Only one handler per selector in bundles with variadic accounts. A token_interface callee must be executable and equal to classic SPL Token or Token-2022. token_any and mint_any bind each base layout to its declared callee. Repeated interface callees may reference a previously checked interface in the short ABI form. Dynamic proofs explicitly fail closed. Base type and length checks do not fully validate TLV contents. This is neither a general interface system nor a verification result.

### Exchange

One 10,240-byte ELF built from exchange_interface.root and the existing error manifest. The previous four binaries ranged from 63,584 to 68,448 bytes. The same byte string handled 288 prior pairs and 24 extension pairs against the original 60,432-byte program. 172 success pairs and 140 rejection pairs matched account state, error and inner instructions, with payer excluded. See UPGRADE.md for the original matrix and limits. The four basic owner-signature CU samples at one token unit were:

| Pair | Original | Rootbit |
|---|---:|---:|
| Classic to classic | 8744 | 4170 |
| Classic to 2022 | 10579 | 5878 |
| 2022 to classic | 10144 | 5444 |
| 2022 to 2022 | 11671 | 7111 |

No universal CU claim. The new interface adds 35–50 CU on these paths relative to the old expanded profiles. Seven invalid declaration or forwarding cases must fail compilation. Account list generation is gone from this port. Python still supplies the error mapping, builds the dispatch wrapper and drives replay.

Fees use 100 basis points capped at 99 units and check the exact withheld balance. Disabled hooks succeed. Active hooks missing the program account return MissingAccount in both versions. Do not extend Exchange to silently add accounts absent from the reference ABI. A separate transfer program invokes a Rootbit limit hook through Token-2022 with a pinned extra program account and a bounded signer list. Six runs cover single authority, two signers, a missing signer and rollback on policy rejection. Arbitrary extra account resolution, fee changes across epochs and exhaustive hook behavior are open.

### Third external protocol

SPL Stateless Asks (stateless-asks/program, 264ca72de06b0c2b45c0b15d298000fe3f82db2e) failed first on delegated amount. After adding typed delegate access, raw integer PDA seeds failed. Reused le64, program_id and bump_of. The current draft checks four ATAs and only accepts the canonical bump. Upstream uses create_program_address with a supplied bump. A noncanonical valid bump, native SOL settlement, metadata royalties and creator accounts remain outside this port. The token-only subset matched 12 pairs including delegated allowance mismatch, failure of either leg and rollback. The single sampled 1-for-2 exchange used 23,834 versus 36,610 CU. An allowance rejection cost 21,507 versus 14,027 CU. The extra PDA checks happen earlier. No size comparison is meaningful with missing branches.

### Checked 256-bit fields

Keep the limb layout. Use 32-bit partial products, checked magnitude bounds and restoring division. Match truncation toward zero and dividend-signed remainder. Reject division by zero and signed MIN divided or reduced modulo -1. Reuse the checked conversion machinery through 128 bits. Tested 840 add/subtract cases, 855 product/division/remainder cases and 246 conversion executions against Python integers. Counts include repeated values. Two separate ledger examples cover four add/subtract and six multiply/divide executions with rollback. Scalar field assignments only. No claim for nested arbitrary expressions, arrays, methods, compositional verification or efficient full-width division.

The first implementation paid for 256 iterations even on small inputs. A general magnitude check now uses native division for two u64-sized operands. For 2 / 1 the u256 and i256 handlers consumed 272 and 309 CU. The largest observed wide remainder still reached 132,546 CU. The larger fast-path binary and full-width expense need explicit regression budgets before complex migrations.

### Build and test notes

The locked upstream ATA client was absent from offline Cargo. Windows curl could not check revocation. Python HTTPS succeeded and the script validates the exact upstream lock digest before extracting the dependency. The first replay tried to read an unfinished build. A later import cleanup dropped sys in the Asks test. Both were fixed and rerun. The hook initially failed to compile because declarations alone did not activate token field typing. The broader typed declaration detection fixes it. Upstream builds emit macro cfg warnings.

Use the same prerequisites and output directories as UPGRADE.md, including the original Token Upgrade ELF. The additional dependency can be cached as ../port-out/client.crate.

```sh
python scale/build_upgrade.py ../solana-program-library-264ca72de06b0c2b45c0b15d298000fe3f82db2e/stateless-asks/program ../port-out
python scale/check_asks.py ../port-out
python scale/check_interface.py ../port-out
python scale/check_hook.py ../port-out
python scale/check_quad.py ../compare ../port-out
python scale/check_long.py ../compare ../port-out
```

Prior expanded profiles, narrow controls, module sharing, indexing, SPL Swap suites, pool, settlement and live checks passed again. No main change, deployment or publication.

Full unittest discovery from an LF Git archive with native-deps on PYTHONPATH passed 132 of 133. test_style.Style.test_roundtrip still requires Windows symlink permission (WinError 1314), also observed before this work. No skip or assertion change.
