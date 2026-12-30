# One ELF and one input stream per program

The [pinned Rattlesnake revision](https://github.com/BastianMIllan/rattlesnake/tree/1e53a939a419572d0c8eb5ca5b59030195f664b6)
supplies the native Rattle VM, input serializer and Agave 4.5.1 harness.
The compiler is Rattle 3237c1496bb7566637d2bacf51c67d8c984d4e56.
CI builds the native runner with Bazel and the Agave harness with Rust 1.99.1.
It does not translate the interpreter to another language.

Each of the 48 external workloads contributes CSV indices 0, 1, 4999 and
9999 plus all 14 rejections. Indices are zero-based within a workload.
The external expected u64 comes from Mycelium. Rootbit assigns error codes
for invalid domain (13), short instruction (8), missing state (1), read-only
state (4), missing signature flag (3), wrong owner (9) and length (6).
The remaining 15 observations exercise existing fee bounds, capped deposits
and two-account balance moves, including underflow and overflow. A code of
zero must commit exactly the result specified by each rule. Raw memory
on rejection is checked separately from committed state. In this revision,
moving 1 from 7 to a full destination writes the debit before addition
fails. All three engines must expose 6 at exit. A signed LiteSVM transaction
must leave the original 7 after rollback. These 15 signed controls use a
disposable actor key in place of the raw signer when required. They check
program status, account data and the fee paid on success or failure.

The fixture uses a 200,000 CU budget and a 32 KiB heap. Every output must
show a loaded and verified ELF, a normal VM exit, the specified return
code, empty call stack and no logs. Compare the entire serialized input
region to the expected bytes after execution, including account metadata
and gaps. Compare all lines across engines including loader, memory hash
and CU. Two negative controls change the observed return code and returned
memory. A failed comparison preserves the failing inputs and available
answers in the replay artifact.

For an independent check in GitHub Actions, extract the sbpf-replay artifact
into a fresh directory. Every subdirectory has program.so, cases.bin and
expected.json. For example, with the two upstream tools on PATH, run

```sh
cd bench-sum
runner show program.so cases.bin > rattle.txt
AGAVE_JIT=0 agave-run show program.so cases.bin > interpreter.txt
AGAVE_JIT=1 agave-run show program.so cases.bin > jit.txt
diff -u interpreter.txt rattle.txt
diff -u interpreter.txt jit.txt
```

To regenerate all streams on the exact checkout in CI, set ENGINES to
the directory with both executables, CORPUS to the unpacked mycelium
artifact and OUT_DIR to a fresh output directory. Install the dependencies
in tools/security/litesvm.lock with pip hash checking. Run
`bash interop/rattlesnake/run.sh` from the checkout root. The replay JSON
includes executable and input hashes plus per-case observations. The Rattle
proof concerns the interpreter relative to its specification. The loader,
host adapters, expected results and Rootbit compiler are outside that claim.
