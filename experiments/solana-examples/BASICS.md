# Basics comparison

Solana Foundation revision dbda10716155e8a00ca2023d8660c32035bf17c4. Local LiteSVM, solders 0.29.0, release sBPFv3. No network fees.

346 expected outcomes across 14 topics. This includes expected differences and partial ports.
Each cell shows transaction CU / stripped ELF bytes. For Hand the size includes both programs. Shared ELFs appear more than once. Do not sum these columns.

| Successful workload | Rootbit | Anchor | Pinocchio | Native Rust |
|---|---:|---:|---:|---:|
| Hello | 222 / 344 | 6793 / 61888 | 2206 / 4952 | 6654 / 27568 |
| Counter increment | 38 / 552 | 1241 / 118120 | 285 / 10656 | 945 / 34016 |
| Account validation | 68 / 776 | 1400 / 54176 | 4390 / 11856 | 14183 / 28872 |
| Create system account | 1255 / 1592 | 12086 / 117448 | 4199 / 10000 | 10956 / 74624 |
| Direct SOL | 89 / 2016 | 900 / 94912 | 54 / 10872 | 663 / 59072 |
| SOL via system CPI | 1252 / 2016 | 2726 / 94912 | 1219 / 10872 | 2567 / 59072 |
| Hand calls lever | 1158 / 2248 | 5226 / 220416 | 1530 / 18472 | 3472 / 121656 |
| Lever alone | 83 / 936 | 1975 / 124504 | 469 / 13000 | 1459 / 72392 |
| Process height | 272 / 1208 | 965 / 74112 | 423 / 12376 | 834 / 40808 |
| Profile update | 1662 / 2808 | N/A | 1650 / 14576 | N/A |
| Grow profile | 5900 / 2496 | 10739 / 153664 | 5993 / 14576 | 8734 / 83480 |
| Close profile | 1660 / 2808 | 3590 / 153664 | 1647 / 14576 | 2647 / 83480 |
| PDA pays rent | 3153 / 1632 | 6586 / 102008 | 1748 / 13120 | 4117 / 65840 |
| Set favorites | 4335 / 2272 | 26812 / 145576 | 2964 / 19904 | 15580 / 91248 |
| Create visits PDA | 7388 / 3808 | 10324 / 122456 | 1394 / 11368 | 3302 / 61016 |
| Increment visits | 1665 / 3808 | 3158 / 122456 | 40 / 11368 | 552 / 61016 |
| Tilt-a-Whirl | 300 / 13776 | 2198 / 86920 | 1048 / 25536 | 2368 / 51152 |
| Scrambler | 299 / 13776 | 2162 / 86920 | 1024 / 25536 | 2380 / 51152 |
| Ferris Wheel | 302 / 13776 | 2236 / 86920 | 1051 / 25536 | 2406 / 51152 |
| Zero Gravity | 420 / 13776 | 2373 / 86920 | 1160 / 25536 | 2543 / 51152 |
| Ring Toss | 395 / 13776 | 2534 / 86920 | 1216 / 25536 | 2755 / 51152 |
| I Got It! | 396 / 13776 | 2574 / 86920 | 1222 / 25536 | 2795 / 51152 |
| Ladder Climb | 399 / 13776 | 2588 / 86920 | 1240 / 25536 | 2761 / 51152 |
| Larry's Pizza | 283 / 13776 | 2243 / 86920 | 1055 / 25536 | 2416 / 51152 |
| Taco Shack | 283 / 13776 | 2207 / 86920 | 1028 / 25536 | 2428 / 51152 |
| Dough Boy's | 286 / 13776 | 2227 / 86920 | 1039 / 25536 | 2448 / 51152 |

## Different acceptance behavior

- checking / funded | rootbit rejects, anchor accepts, pinocchio rejects, native rejects
- checking / unsigned | rootbit rejects, anchor rejects, pinocchio rejects, native accepts
- hand / invalid_bool | rootbit rejects, anchor rejects, pinocchio accepts, native rejects
- hand / trailing_byte | rootbit rejects, anchor accepts, native rejects
- lever / invalid_bool | rootbit rejects, anchor rejects, pinocchio accepts, native rejects
- lever / trailing_byte | rootbit rejects, anchor accepts, native rejects
- visits / wrong_pda | rootbit rejects, anchor rejects, pinocchio accepts, native accepts

## Limits of the comparison

- Fixtures adapt discriminators, seeds, funding, account layouts and string encodings. Different validation, logging and initialization work changes CU. No general ranking follows from this table.
- Rootbit checks the visits PDA on increment. Native Rust and Pinocchio increment an unrelated owned account in the wrong-address case. The visits initialization fixtures also differ in stored bump.
- Anchor funds a new account through System CPI. The other rent-payer fixtures debit a program-owned vault. Rootbit uses the Rent sysvar and checks its multiplier. These examples are educational, with no production authorization policy.
- Hand and lever use eight ASCII name bytes on Rootbit. Initialization and formatted name logs are absent. The Anchor decoder accepts a trailing byte. Pinocchio uses raw bytes without a length prefix.
- Greeting compares content and program ID, allowing different ID presentation. Park compares application text with eight ASCII name bytes and ignores Anchor instruction banners.
- The carnival uses compact numeric selectors for ten attractions. Comparisons exclude the native welcome and Anchor instruction banner. Pinocchio omits the inch symbol on height rejection. The roster uses declared ASCII names, not arbitrary user text.
- Favorites covers creation with four fixed hobbies. The Rootbit profile and favorites layouts use fixed widths. Growth adds twelve bytes and covers a prefunded PDA. Shrink, general dynamic Borsh strings, favorites reads and later updates remain outside these cases.
- The growth handler is measured standalone. The update and close handlers are bundled together. Counter initialization is outside the benchmark. See README.md for the original six workloads.

## Catalog

55 topics, 73 linked implementation folders, 76 including the unlisted projects, and 86 cdylib manifests.
The 39 Basics ELFs were built separately. The remaining 41 topics have no measurements in this suite.
