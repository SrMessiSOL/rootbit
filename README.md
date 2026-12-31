# Rootbit Developer Preview

[Download Rootbit-Developer-Preview-cc1e35aab49d.zip](https://raw.githubusercontent.com/SrMessiSOL/rootbit/refs/heads/preview/rc-cc1e35aab49d/Rootbit-Developer-Preview-cc1e35aab49d.zip) · [SHA-256](SHA256SUMS) · [First program](https://github.com/SrMessiSOL/rootbit/blob/cc1e35aab49dd8ddd249a166285011ba0c33ffe6/PREVIEW.md) · [Source](https://github.com/SrMessiSOL/rootbit/tree/cc1e35aab49dd8ddd249a166285011ba0c33ffe6) · [Build and installation checks](https://github.com/SrMessiSOL/rootbit/actions/runs/52973387659)

Try a Solana program locally with a temporary LiteSVM bank. This experimental build comes from [PR #133](https://github.com/SrMessiSOL/rootbit/pull/133). The ZIP contains the compiler, an editor extension, a counter tutorial, Kit examples, an escrow demo and Door. No wallet or SOL is needed.

## Run Door

1. Use Python 3.13 with pip and venv, Node.js 24 with npm and internet access to install dependencies.
2. Download the ZIP above, compare its SHA-256 with the [build log](https://github.com/SrMessiSOL/rootbit/actions/runs/52973387659/job/164014614959), and extract it into an empty folder.
3. Open a terminal beside `preview.json`. Run `py -3.13 start.py` in Windows PowerShell or `python3 start.py` on macOS and Linux.
4. Open http://127.0.0.1:8787/ when the server is ready. Reserve both places and try a third reservation. Cancel one, check in a guest and inspect the signed receipt. Press Ctrl+C to stop.

[Door source](https://github.com/SrMessiSOL/rootbit/tree/cc1e35aab49dd8ddd249a166285011ba0c33ffe6/apps/door) · [Mobile view](mobile.png) · [Browser test](https://github.com/SrMessiSOL/rootbit/actions/runs/52973387659/job/164015071792)

![Door showing reservations, a check-in and receipts in Chrome](activity.png)

Door controls all temporary signers on the local machine. Its accounts are preallocated. Use it for development only. For the compiler alone, open `START-HERE.md` in the ZIP and follow the offline counter instructions.

## Identify this build

| Field | Value |
| --- | --- |
| Source | `cc1e35aab49dd8ddd249a166285011ba0c33ffe6` |
| Profile | `experimental` |
| ZIP SHA-256 | `49102532835eac1a5ed4b07b7f7c831391485d932231be8387426dcbb7dabbcd` |
| Wheel SHA-256 | `2ce85021a4cb5bbb4200ea5119796ae1c63d2fd9ba1fa1f43c3ecf327c7f0aee` |

The ZIP is the inner file from the [candidate artifact](https://github.com/SrMessiSOL/rootbit/actions/runs/52973387659/artifacts/18332838003). The [cross-platform check](https://github.com/SrMessiSOL/rootbit/actions/runs/52973387659/job/164015647539) compares all 19 Door receipts and the program bytes across Linux, Windows and macOS. The operating systems use a fresh copy of the same ZIP, without a checkout. The screenshots come from Chrome on Linux at desktop and mobile viewport widths.
