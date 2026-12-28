# Error order for terminal checked transfers

## Promise

* **OnlyIf.** A successful transfer requires writable source and destination
  accounts in the effective Solana message. Signer, local ownership and
  local writable checks remain at entry. Any account written locally is
  ineligible for this policy. The linker checks a single unconditional
  terminal classic SPL TransferChecked with the original writable metas.
* **Works.** Under the reference VM, with adequate compute, a transfer
  meeting the application and external program conditions can succeed.
  Effective privileges can come from another instruction in the same
  transaction. A missing external write privilege is still fatal.
* **Effect.** Instruction decoding, local account constraints and business
  guards may reject before the CPI. Otherwise an insufficient external
  privilege gives the VM error `PrivilegeEscalation`. A rejected instruction
  leaves no committed account changes other than the transaction fee.
  The signed tests also compare the failing index, CPI traces, application
  logs and return data.

## Evidence

[The linker policy](TOKEN_PDA.md) is explicit for each source and role.
The [Core diagnostic](matrix/lean_permissions.py) applies it to four
handlers covering seven selectors. It compares the identical signed
histories with all original error allowances removed. The old profile
and its exceptions remain in the historical report. Check the candidate
and control SHA-256 values before comparing costs across runs.

Two probes per selector remove one writable privilege. For each such
probe, six variants omit the signature, mark the local record read-only,
truncate the input, set quantity to zero, precede the call with a separate
portfolio update, or grant the missing privilege elsewhere in the message.
There are also seven cases with both transfer accounts read-only. For
selector 21 a zero quantity requests the entire reward and reaches the
privilege check. The other six selectors reject a zero quantity earlier.
The later failure must undo the earlier portfolio update. These 91
variants remain outside the original sample.

An independent settlement program in `tests/test_cpi_writes.py` checks
that the opt-in does not propagate to a different linked selector, even
when the handlers have the same transfer shape. It also covers the
priority of a domain error, rollback of a preceding local write and
message-wide privileges.

## Decision

Keep the default entry checks. Reaching the CPI to reproduce an exact
error can be far more expensive than rejecting an invalid message at
entry. Record both costs and report regressions even if most accepted
calls benefit. The linked memory checker binds an image to its account
access inventory. It does not prove VM privilege handling, the external
token implementation, rollback in every runtime, or behavior under
compute exhaustion. Passing these histories does not imply a full
protocol port.
