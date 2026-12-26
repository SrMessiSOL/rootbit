# Windows file-link test on the v4 experiment

This check supports C08 regression evidence. The default suite requires real
file symlinks. Neither this change nor a run with missing coverage closes C08.

## Contract

For a regular source, formatting stabilizes after one pass and lint succeeds.
For a symbolic link to a source, both commands return 1 with diagnostic RB001.
The link must retain its target and the target must keep its original bytes.

At 27d0844, Windows error 1314 occurred during fixture creation at the end
of the formatter test. The process lacked permission to create file symlinks in
both temporary storage and the project. Creating a directory junction also
failed with Windows error 5. A junction would exercise a different file type.
The WSL inventory command returned E_ACCESSDENIED. No system permissions,
production checks or CI policy were changed.

The portable round trip now stands alone. A separate unit test supplies only
the result of Path.is_symlink on a real unformatted file. This covers the
CLI decision but cannot establish native link recognition. The integration
test still creates a file symlink, checks both commands and verifies the link
and target afterwards. It remains strict by default.

## Reproduce from the checkout root

Use a PowerShell session with the test Python environment active.
For the complete file-link check run the strict command.

~~~powershell
Remove-Item Env:ROOTBIT_ALLOW_MISSING_SYMLINK -ErrorAction SilentlyContinue
python -B -m unittest discover -s tests -p test_style.py -v
~~~

All four tests must pass without skips. If Windows reports error 1314, use
an existing symlink-capable runner or a normal PowerShell session on a host
that permits file symlinks. On supported Windows versions an administrator
can enable Developer Mode under Settings > System > Advanced > For developers.
The managed workspace may impose additional restrictions. See
[Python documentation](https://docs.python.org/3.13/library/os.html#os.symlink)
and [Windows settings](https://learn.microsoft.com/en-us/windows/advanced-settings/developer-mode).

For an explicitly partial local run only, set the variable for the duration
of the command in a fresh PowerShell session.

~~~powershell
$env:ROOTBIT_ALLOW_MISSING_SYMLINK = '1'
try {
    python -B -m unittest discover -s tests -p test_style.py -v
} finally {
    Remove-Item Env:ROOTBIT_ALLOW_MISSING_SYMLINK
}
~~~

This mode still attempts symlink creation. Only error 1314 during creation
on Windows produces an explicit skip. Other errors and failed assertions
remain failures. Keep the variable unset for release evidence.

## Local evidence

On Windows build 26300 with CPython 3.13.9, three style tests passed. The
native case reported error 1314 by default and one skip with local opt-in.
Fault injection checked that Windows error 5 remains an error with opt-in
and that error 1314 remains an error without it. A native success is pending.

## Isolated discovery

The control was Git revision 27d0844504bcdee0d4f72ded0e581eaceab2dc41
with only the changed tests/test_style.py (normalized Git blob
92546825fa187cf33eef92b0dcd905fec74fbd42). A first archive used this
machine's core.autocrlf=true setting. It produced five failures or errors
and one skip in 168 tests, including changed digests of the ABI schema and
the bundled library. Keep the reference bytes intact. No pins were updated.

Extract a new archive using git -c core.autocrlf=false archive --format=zip
with the desired revision and output file. For the control, copy the style
test above into the extracted tests directory. Run from that extraction
with the test virtual environment, UTF-8 mode and the opt-in flag as
described above. This run used PYTHONUTF8=1 and the project's native-deps
directory on PYTHONPATH for jsonschema and cryptography. The ABI, workflow,
developer tools and style suites yielded 17 passes and one skip. Running
python -B -m unittest discover -s tests -v then yielded 167 passes and one
explicit skip in 168 tests. This result applies only to the control revision
and the isolated test change. It excludes any later compiler work.

## Recovery on December 26

A subsequent local session mapped the workspace to a valid Windows path.
Developer Mode was enabled (AllowDevelopmentWithoutDevLicense was 1).
The strict command ran all four style tests, including the real symlink
test without any opt-in. No additional privilege change was required.
