# Explicit PDA address preparation

The opt-in `inline_bump` path previously built three stack addresses from
the frame pointer independently. Derive the bump pointer, marker pointer
and start of the descriptor table by two successive additions after
evaluating the supplied bump. Both stores snapshot the address before
reusing r1. All offsets belong to the same bounded stack frame. There
is no expression, branch or external call between the additions.

- OnlyIf. A signer still requires the same ordered seeds, explicit bump,
  successful SHA, off-curve result and matching account key.
- Works. Admissible noncanonical supplied bumps remain valid given the
  same accounts, supported VM and sufficient compute.
- Effect. Preserve the checked bump snapshot for subsequent CPI, including
  after the source field changes. The hash still uses the program ID and
  marker. Neither is part of the signer list. Errors and rollback stay
  observable in their original order.

## Local replay

Compare the same fixtures with the emitter from `327f147` and the new one.
The visits rows enable compact scans and packed loads in both builds.
The register and treasury rows enable inline bumps independently.

| Fixture | ELF bytes before / after | Selected CU before / after |
|---|---:|---:|
| Native visits creation | 2,512 / 2,496 | 1,802 / 1,800 |
| Pinocchio visits creation | 3,112 / 3,096 | 1,802 / 1,800 |
| Register receipt | 1,352 / 1,336 | 410 / 408 |
| SPL treasury withdrawal | 5,552 / 5,536 | 1,927 / 1,925 |

The labels on the first two rows identify the Foundation layouts. Both
columns measure Rootbit. Across 24 visits transactions, 18 reached the
changed path and saved two CU, while six tied. The three receipt cases
(commit, late rollback, wrong key) and two treasury directions each saved
two CU. These are measurements, not an equivalence proof. In particular,
the historical first-error differences with upstream PDA creation remain.

Run the following with the pinned LiteSVM dependency.

```sh
python -B -m unittest tests.test_pda_addresses tests.test_inline_bump tests.test_cpi_roles tests.test_foundation_pda
```

The gain is small. The optional inline profile can still increase ELF size
relative to the standard syscall. Keep the existing default.
