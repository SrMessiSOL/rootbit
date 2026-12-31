# Four grants per page

This variant of the [individual ticket program](../airdrop/README.md) trades ordering at allocation time for fewer accounts and transactions. The original program and its measurements remain the control.

## Contract

Only the maker can fund a campaign, reserve grants, sweep custody and recover account rent. Each beneficiary signs a separate claim for the exact recorded amount to a classic SPL token account they control. The maker cannot reduce, replace or cancel an outstanding grant. Claims and allocations stop at the deadline. Settlement starts at the deadline, returns the entire custody balance to the maker and closes custody. Paid and expired pages can be retired only after settlement. The closed campaign remains to block reuse.

Each 160-byte page holds four full recipient keys and four unsigned amounts. The PDA seeds are `"page"`, campaign key and little-endian u64 page number. A positive amount denotes an unspent grant. Claiming clears that amount while leaving the other entries unchanged. The maker can reserve one to four positive grants in a page, up to the available budget. For a short page pass distinct spare account keys in the trailing positions and zero for their amounts. These positions are permanently unclaimable.

The 96-byte campaign adds a 32-byte high-water mark to the original record. Sort keys by the tuple returned by `struct.unpack("<4Q", bytes(key))`. Each new active key must be strictly greater than the last committed key. The program compares all four words in order, including ties, and updates the mark inside the allocation. This prevents repeat grants across pages even after a claim. The initial all-zero key denotes the system program, already excluded by the distinct-account rule. A failed batch leaves the mark and budget unchanged.

The maker must order recipients before allocation. A key behind the mark cannot be added later. Claims can occur in any order and need the page number and slot supplied by the distributor. Sharing a page adds a writable account in common within each group. The campaign and custody accounts are still shared. Every transaction has its own atomicity boundary. A bad operation in a batch reverts its siblings. There is no guaranteed concurrent throughput, off-chain eligibility check or migration of existing campaigns. Use a separate program identity for this layout. The measurements reuse the control's public test program address only in fresh isolated banks.

## Reproduction in GitHub Actions

Use a clean Ubuntu job with Python 3.13, the matching installed Developer Preview CLI and the pinned solders wheel. First run the [control](../../apps/airdrop/README.md) in the same job. From a fresh copy of this example, with the original checkout still available, run the following.

~~~sh
rootbit bundle
rootbit bundle --check
python -I -B "$GITHUB_WORKSPACE/examples/airdrop_pages/replay.py" "$RUNNER_TEMP/airdrop/evidence"
~~~

The runner executes the unified experimental ELF in fresh LiteSVM banks. It uses the control's deterministic wallets, existing destination ATAs, mint, starting balances, rent settings, one raw unit per recipient and two signatures per transaction. It groups up to three page allocations and twelve page retirements, preserving individual claims and the same claim order. Rejecting a duplicate claim is measured separately from successful actions. The negative histories include partial pages, grants with a common key prefix, bad slot and signer, redirects, expired actions, reallocation after payment, insufficient budget and late failures in multi-instruction transactions.

Inspect `pages.json` and `pages-transactions.jsonl.gz` alongside `scale.json`. The report counts actual accepted transactions, calls, compute, fees, packet sizes, peak and retained maker rent. Full pages save account overhead but add data and a larger permanent campaign record. Short pages can cost more than individual grants. Rent, fees and compute are fixture observations. There is no real network, wallet funding or deployment.
