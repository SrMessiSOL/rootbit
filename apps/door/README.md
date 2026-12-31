# Door · Night Shift

Run a two-place listening session for three guests. This example uses the extracted Rootbit Developer Preview, Python 3.13 with pip and venv, Node.js 24, npm and an internet connection for dependencies. From the directory containing `preview.json` run `python start.py` (or `python3 start.py` on macOS). Open http://127.0.0.1:8787/ when the server is ready. Use `--port 8788` if the default port is busy. Press Ctrl+C to stop. The launcher compiles a copy in a fresh temporary environment. Edits to your original files survive a restart.

1. Open another tab before making a reservation. Reserve for Mara in the first tab. Try to reserve for Leo in the second. The program rejects the old revision with 7207 and refreshes the list.
2. In the first tab reserve for Leo, then try Inés. Look for 7204 and zero places left.
3. Cancel Mara, reserve for Inés and check in Leo. He still takes up a place. Check-in is final.
4. Open an activity row for its fee, signature, compute and transaction digest. Open program details to identify the ELF. Reset starts a new bank.

## Follow an action

The browser sends the action, guest and last observed revision. In [client.ts](client.ts), the generated TypeScript client encodes the instruction and the bundled Kit adapter maps account roles. [door.py](door.py) checks the ABI against the [contract](SPEC.md), signs for the demo roles, submits the transaction to LiteSVM and reads the committed account bytes. The program enforces [reservation](reserve.root), [cancellation](cancel.root) and [admission](admit.root) rules.

One process controls all roles, including the gate. Keys are temporary and accounts are preallocated. Anyone who can operate this demo can act for any of its guests. Keep it on loopback. No RPC, wallet, real tickets or funds are involved.

## Try a change

Edit a handler in this directory and rerun `python start.py --check --report door-evidence.json` from the extracted root. Pick a new report name on each run. The check uses reproducible test signers. It asserts the first error and resulting state for 19 transactions, including a pair of reservations in one transaction that must fully roll back.

To inspect generated files in place, finish the vault walkthrough in START-HERE.md first. In the same activated environment run these commands from the extracted root.

~~~sh
cd door
rootbit bundle
rootbit bundle --check
cd ../vault/client
npm run check -- ../../door/client.ts
cd ../../door
python -I -B door.py serve --port 8787
~~~

Compare `build/index.ts` with the calls in `client.ts`. The other build outputs include the linked ELF and manifest. The browser test in `browser.mjs` is for GitHub Actions and uses an additional test dependency.
