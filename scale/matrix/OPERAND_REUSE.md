# Reuse exact operands after register allocation

An optimized program must preserve branch destinations, error order and
account effects on success and rejection. The experiment requires no larger
ELF per workload and no greater CU for any measured signed transaction.

The optional `operand_reuse=True` step follows [flow values](flow_values.py)
in the same compiler and dispatch builder. It requires `flow_values=True`.
All defaults stay unchanged. The implementation uses machine instructions
and control flow only.

## Evidence required for a rewrite

* Give each unknown word a fresh identity. A copy retains the old identity.
  A repeated total scalar operation needs the same opcode and both operand
  identities. A replacement register must still hold that exact value.
* Use a small nonnegative immediate when representable. Reverse the unsigned
  comparison if moving a literal from left to right. Use shifts for unsigned
  multiplication or division by a known power of two and masks for supported
  remainders. Keep zero-divisor behavior.
* Track full aligned private frame words on the fallthrough path. Restart
  at labels and barriers, including calls and unsupported writes. Never
  infer equality between separate indirect loads.
* Keep the original guard and side exits. Retire dead transfers using
  control-flow liveness. Discard a rewrite sequence that saves no slots.

## Checks and limits

[Unit tests](../../tests/test_operand_reuse.py) include symbolic checks
of scalar identities and counterexamples for invalid rewrites. These
checks do not prove the entire compiler or every possible program.

The [CI comparison](../../.github/workflows/sdk-proof-mcp.yml) builds
revision `f80d2ec987a3987a97457caf3fc386f2a49b254e` in a separate worktree.
[The harness](operand_reuse.py) checks the new control against that build
before accepting the candidate. The 49-program matrix, two dispatch
programs, two loop programs and [division configurations](../../tests/test_flow_division.py)
remain separate. Inspect the per-case JSON and division logs in the
`frame-values-<commit>` artifact. Aggregate savings alone cannot pass the gate.
