# Solana example measurements

Local LiteSVM / solders 0.29.0 / sBPFv3

Cells show successful transaction CU / stripped program bytes. The two transfer rows share one binary. Close and update also share a binary. Reference programs can include additional instructions. Do not add sizes or rank frameworks. A dash means no measurement.

| Operation | rootbit | anchor | pinocchio | native |
|---|---:|---:|---:|---:|
| counter | 38 / 552 | 1241 / 118120 | 285 / 10656 | 945 / 34016 |
| cpi | 1252 / 2016 | 2726 / 94912 | 1219 / 10872 | 2567 / 59072 |
| direct | 89 / 2016 | 900 / 94912 | 54 / 10872 | 663 / 59072 |
| checking | 68 / 776 | 1400 / 54176 | 4390 / 11856 | 14183 / 28872 |
| close | 1660 / 2808 | 3590 / 153664 | 1647 / 14576 | 2647 / 83480 |
| update | 1662 / 2808 | N/A | 1650 / 14576 | N/A |

78 / 78 expected outcomes. Includes expected differences.

## Observed differences

- checking / unsigned - rootbit rejects, anchor rejects, pinocchio rejects, native accepts
- checking / funded - rootbit rejects, anchor accepts, pinocchio rejects, native rejects

Exact errors and log messages are retained in results.json. These checks compare state and acceptance, not full ABI or log equivalence.
