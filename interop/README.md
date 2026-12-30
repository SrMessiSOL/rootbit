# External compatibility on the unified compiler

The question is whether an independent frontend, a published workload and
another interpreter agree with our declared behavior. All jobs run in
GitHub Actions on disposable Ubuntu 24.04 machines. The compiler in this
checkout uses its default options. No emitter or language changes are needed.

| Experiment | Required result | Limits |
| --- | --- | --- |
| [RootScript](rootscript/) | Rebuild two upstream examples, encode a Raydium Anchor call, reject three bad sources and replay five signed SPL transactions | No live swap, deployment or third-party endorsement |
| [Mycelium](mycelium/) | Match the original 48 builds using the historical compilers and check the current compiler on 480,672 external cases | Recorded CU differences and changes to the candidate ELF are observations. Signatures are disabled in these simulations. |
| [Rattlesnake](rattlesnake/) | Compare 51 program images through three VM modes on 879 inputs. Check 15 signed transactions separately in LiteSVM. | No CPI or proof of compiler equivalence in this lane. |

[External compatibility](../.github/workflows/interop.yml) runs on the
experiment branch. The RootScript and Mycelium jobs repeat on the sibling
arithmetic PR #115 at 9fcf2cce2d0385064d722dbfd11483d684bfc77f. These
reports are in the pr115 directory. They use default compiler settings and
do not measure the opt-in arithmetic optimizations. Only this checkout
supplies the VM corpus. [Engine builds](rattlesnake/build.sh)
use upstream sources and lock files. The Rattle compiler comes from an
unofficial rattle-bench bootstrap, with archive and compiler
SHA-256 checks. It uses no shared proof cache. Dependencies and tools are
fetched on GitHub-hosted runners with read-only repository permissions,
no persisted checkout credentials and no deployment keys. No downstream
code is copied into the compiler. A workflow run binds the reports to its
checkout and transfers executables only between jobs in that same run.

Download the rootscript, mycelium and sbpf-replay artifacts for per-case
results and hashes. A missing report or skipped dependent job is incomplete
evidence. An external reviewer can use the replay package without compiling
Rootbit, or rebuild the sources and compare hashes. No throughput or
cross-language ranking is inferred.
