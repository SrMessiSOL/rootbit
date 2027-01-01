# Core Candy Machine fixtures

These two public, unmodified program images from the Metaplex Foundation are used only in disposable, offline VM banks. The files include the full allocated program payload, including any trailing padding. Their lengths should not be used to compare compiler code generation against a custom mint implementation.

| File | Solana mainnet-beta program | Upgradeable loader ProgramData | Last deployment slot | Bytes | SHA-256 |
| --- | --- | --- | ---: | ---: | --- |
| `machine.so` | `CMACYFENjoBMHzapRXyo1JZkVS6EtaDDzkjMrmQLvr4J` | `3w3omcedXpcSCMASSGLFrbeSR4Bv27EUUxWuE7JXV7WC` | 422993841 | 548380 | `3f222337bff5417264f366b56b5585ab2c1b98540bf3cf1f05573a3f414c7d8a` |
| `guard.so` | `CMAGAKJ67e9hRZgfC5SFTbZH8MgEmtqazKXjmkaJjWTJ` | `GADi4g14b9y6fcn6DWbZy7nd2DCToD7viEMu9UGEDXqB` | 462986465 | 1444740 | `fcf5242706148bbc2be0293ce40b2b99c8b408b8511802b14cfc82457f3061f0` |

The source of the bytes was the public Solana RPC endpoint `https://api.mainnet-beta.solana.com`. A finalized `getMultipleAccounts` read at slot 488752132 provided the executable accounts. Each 36-byte account starts with little-endian u32 tag 2 followed by the 32-byte ProgramData address. A second finalized read at slot 488752246 returned both ProgramData accounts. The owner was `BPFLoaderUpgradeab1e11111111111111111111111`, and the little-endian u32 tag was 3. The deployment slot is the little-endian u64 at offset 4. Each file contains the bytes starting at offset 45 through the end of the corresponding account. Upgrades may change these values. No synchronous RPC retrieval is needed during the benchmark.

[Official repository](https://github.com/metaplex-foundation/mpl-core-candy-machine/tree/f3df373339a16ee647a4cbb6cf79ef6815e81283). The [machine](https://github.com/metaplex-foundation/mpl-core-candy-machine/blob/f3df373339a16ee647a4cbb6cf79ef6815e81283/programs/candy-machine-core/program/src/lib.rs) and [guard](https://github.com/metaplex-foundation/mpl-core-candy-machine/blob/f3df373339a16ee647a4cbb6cf79ef6815e81283/programs/candy-guard/program/src/lib.rs) declare the listed program IDs. This revision documents the interfaces and licensing. No source-to-binary equivalence for the deployed builds is claimed.

Both images are distributed with the [Metaplex NFT Open Source License 1.0](LICENSE.metaplex). See the upstream [license](https://github.com/metaplex-foundation/mpl-core-candy-machine/blob/f3df373339a16ee647a4cbb6cf79ef6815e81283/LICENSE) and the license-file references in both program crates. No upstream NOTICE file was present in the cited revision.
