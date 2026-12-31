# Rootbit in VS Code

Use the VSIX and CLI from the same Developer Preview revision. The extension checks
the current buffer with the shared experimental source profile. It runs a local
`rootbit lsp` process over standard input and output in trusted workspaces only.

## Install

1. Install the Developer Preview in a Python virtual environment. Run
   `rootbit doctor` and confirm the preview commit. Locate the executable
   with `(Get-Command rootbit).Source` in PowerShell or `command -v rootbit`
   in a Linux or macOS shell.
2. In VS Code 1.85 or newer, run **Extensions: Install from VSIX** and select
   the downloaded `.vsix` file. Set the machine setting `rootbit.compiler`
   to the absolute executable path. Omit shell commands and extra arguments.
3. Run **Developer: Reload Window** and open a trusted `.root` source file.
   If the server cannot confirm the experimental profile, the extension stops
   and shows a warning. Check the configured path and reload.

## Try it

- In the counter template, replace `state.value` on the left of the assignment
  with `state.vlaue`. The Problems panel retains the compiler error and suggests
  the declared field. Restore the field and the diagnostic clears.
- Type `state.` for account fields and their types. Type `input amount:`
  for scalar types. A program that declares `checked integers` gets the wider
  integer set. In a vault handler, compare `custody.` with `state.`.
- Request completion with Ctrl+Space after an account name and a space for
  common permissions and layouts. After `require amount > 0 else `, only
  declared error names appear. Type `solana.` to see library signatures.
- Use Go to Definition (F12) and Outline for declarations in this document.

Completion uses the current text, including incomplete lines. It cannot prove
an edit correct. Check the account policy before changing any permissions.
Diagnostics show the first compiler error and may refer to a lowered line
after static expansion. Files over 65,536 UTF-16 code units are skipped.
Imports, shadowed names and multi-handler linking require separate review.
Build the full project and run the signed examples before drawing conclusions
about execution.

## Reproduce the checks

On the preview runner, put the installed `rootbit` on PATH and run
`node --test editor/preview.test.js` from the repository root with Node 22+.
The test uses the real extension and CLI with a VS Code API test double.
It covers unsaved edits, stale results, restricted workspaces and both
the counter and vault sources. A graphical VS Code session is outside its scope.
