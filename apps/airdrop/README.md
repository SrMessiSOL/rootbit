# Rootbit Airdrop

Run a small distribution from both sides with disposable wallets. Open `Rootbit-Airdrop.html` from the Actions artifact in Chrome. The page works offline and asks for no wallet extensions. Its keys are public test fixtures. Never fund their addresses.

## What to expect

1. Review and sign a deposit of 1,000 demo tokens. The maker creates the custody ATA and funds the campaign together.
2. Adjust the split. One maker signature allocates two grants atomically. The grants must be positive and sum to the deposit.
3. Choose a recipient and review their claim. Only that recipient can claim their exact amount, once, before slot 121. Try leaving the other grant unpaid.
4. Advance the practice clock to slot 121. The maker can now recover the full unclaimed balance and close custody. A separate transaction returns the rent on both tickets. The campaign record stays closed.
5. Save signed transactions for inspection or start over. Restarting creates a fresh rehearsal, including a fresh bank in the replay. It cannot reopen a closed campaign in the same bank.

The page builds the [five original handlers](../../examples/airdrop/README.md) through the generated TypeScript client and the shared Kit adapter. A replaceable signing interface receives the reviewed Kit transaction. The practice implementation signs with a test actor and a separate test fee payer. The page verifies the message and signatures, then projects balances locally. Only the CI replay executes the signed bytes against the compiled program in LiteSVM. There is no network transport, real payment or deployment.

## Independent checks in GitHub Actions

Use the repository's Ubuntu runner with Chrome, Node 24, Python 3.13 and the pinned solders wheel in `tools/security/litesvm.lock`. Set `ROOTBIT_PREVIEW_CLI` to the absolute path of the installed CLI for the job commit. From the repository root run the following in a clean runner.

~~~sh
bash apps/airdrop/ci.sh
python -I -B apps/airdrop/scale.py "$RUNNER_TEMP/airdrop"
~~~

The CLI builds the unified experimental bundle. The installed and checkout outputs must match. The browser checks the standalone artifact with HTTP blocked. Signed transactions, screenshots and the replay report go to `$RUNNER_TEMP/airdrop/evidence/`. The replay verifies independent account roles, instruction bytes, signatures, ordered CPIs, fees, rent, remaining balances and the expiry boundary.

## Scale experiment

Measure fresh banks of 100, 1,000 and 10,000 distinct recipients against the same ELF. Fund once, allocate one raw unit per recipient, claim each grant, settle at expiry and retire every ticket. Use one signed transaction per operation. Repeat the first claim after payment as a rejection control. The common prefix uses the same wallets and order in each bank. Inspect the first and last transactions alongside the distribution of compute costs because PDA bumps vary.

`scale.json` summarizes measurements and `transactions.jsonl.gz` records each observed transaction. The output identifies the ELF, solders version, deterministic seed recipe and simulated fees and rent in lamports. The fixture assumes existing destination ATAs. Its test budget covers ticket rent and fees. These runs measure sequential LiteSVM execution with a shared writable campaign and custody account. They cannot establish cluster throughput, inclusion, priority fees or real-world cost. No results are extrapolated.
