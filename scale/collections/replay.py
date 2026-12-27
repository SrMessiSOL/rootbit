"""Signed Alpha and Beta replays, including a separate Rust error comparison."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack

from .benchmark import CONTROL, build, source

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.sysvar import CLOCK
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


RUST_DEVNET = "bcd89dcbaefa294495994d25c29129405eb38abdec11c3e62d76517ec82d6fb9"


def equal(actual, expected, label="fixture"):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def key(n):
    return Pubkey.from_bytes(bytes([n]) * 32)


def signer(n):
    # Disposable local fixture identities, never used on a network.
    return Keypair.from_seed(bytes([n]) * 32)


def token(owner, amount):
    # Basic 165-byte account, no extensions, delegate or close authority.
    return bytes(key(224)) + bytes(owner) + pack("<Q36xB56x", amount, 1)


def replay(before, after, phase, rust=None):
    if LiteSVM is None:
        raise RuntimeError("the signed staking replay requires solders")
    # These seeds give the same PDA bump counts as the two reference phases.
    program, vault, rewards = key(225), key(226), key(227)
    spl = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
    pool = signer((32, 49)[phase])
    authority, bump = Pubkey.find_program_address([b"stake", bytes(pool.pubkey())], program)
    equal(bump, 255 - phase)
    wallets = [signer(i) for i in range(32)]
    users = [key(128 + i) for i in range(32)]
    cap = (5_000_000_000, 10_000_000_000)[phase]
    budget = (500_000_000, 5_000_000_000)[phase]
    deposit = 100_000_000
    funds = [2 * cap] + [deposit] * 31
    start = 1_800_000_000
    owners = [bytes(32)] * 32
    balances, checkpoints, credits = ([0] * 32 for _ in range(3))
    paused = 0
    vms = []
    images = dict(expanded=before, indexed=after)
    if rust is not None:
        images["rust"] = rust
    for image in images.values():
        vm = LiteSVM()
        vm.add_program(program, image)
        vm.set_account(pool.pubkey(), Account(10**8, bytes(1928), program))
        vm.set_account(vault, Account(10**8, token(authority, 0), spl))
        vm.set_account(rewards, Account(10**8, token(authority, budget), spl))
        for wallet, user, amount in zip(wallets, users, funds):
            vm.airdrop(wallet.pubkey(), 10**8)
            vm.set_account(user, Account(10**8, token(wallet.pubkey(), amount), spl))
        vms.append(vm)

    results = {}

    def send(label, op, qty, idx=0, *, who=0, seconds=0, fail=False, failed_cpi=False):
        nonlocal paused, budget
        now = start + seconds
        wallet, user = wallets[who], users[who]
        accounts = [
            AccountMeta(wallet.pubkey(), True, False),
            AccountMeta(pool.pubkey(), op == 0, True),
            AccountMeta(user, False, True),
            AccountMeta(vault, False, True),
            AccountMeta(rewards, False, True),
            AccountMeta(authority, False, False),
            AccountMeta(CLOCK, False, False),
            AccountMeta(spl, False, False),
        ]
        ix = Instruction(program, pack("<BBQ", op, idx, qty), accounts)
        signers = [wallet, pool] if op == 0 else [wallet]
        for vm in vms:
            vm.expire_blockhash()
            clock = vm.get_clock()
            clock.unix_timestamp = now
            vm.set_clock(clock)
        equal(len({vm.latest_blockhash() for vm in vms}), 1)
        tx = Transaction.new_signed_with_payer([ix], wallet.pubkey(), signers,
                                               vms[0].latest_blockhash())

        # Independent ledger for the exercised transitions. A rejection
        # must leave every byte of all four application accounts alone.
        payout = 0
        if not fail:
            if op == 4:
                paused = qty
            elif op in (1, 2, 3):
                owners[idx] = bytes(wallet.pubkey())
                credits[idx] += balances[idx] * (now - checkpoints[idx])
                checkpoints[idx] = now
                if op == 3:
                    payout, credits[idx] = divmod(credits[idx], 60_480_000)
                    funds[who] += payout
                    budget -= payout
                else:
                    delta = qty if op == 1 else -qty
                    funds[who] -= delta
                    balances[idx] += delta
        count = sum(t > 0 for t in checkpoints)
        state = (bytes(wallets[0].pubkey()) + bytes(vault) + bytes(rewards)
                 + pack("<5Q", start, sum(balances), count, paused, phase)
                 + b"".join(owners) + pack("<96Q", *balances, *checkpoints, *credits))
        expected = {
            pool.pubkey(): Account(10**8, state, program),
            user: Account(10**8, token(wallet.pubkey(), funds[who]), spl),
            vault: Account(10**8, token(authority, sum(balances)), spl),
            rewards: Account(10**8, token(authority, budget), spl),
        }
        receipts, cu = [], []
        for vm in vms:
            previous = vm.get_balance(wallet.pubkey())
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            meta = result.meta() if failed else result
            if failed != fail:
                raise AssertionError(f"{label} unexpected execution outcome {meta.logs()}")
            equal(vm.get_balance(wallet.pubkey()), previous - meta.fee())
            for address, value in expected.items():
                equal(vm.get_account(address), value, (label, address))
            inner = [call for group in meta.inner_instructions() for call in group]
            transfer = failed_cpi or (not fail and op in (1, 2, 3))
            equal(len(inner), int(transfer), label)
            if transfer:
                ins = inner[0].instruction()
                equal(tx.message.account_keys[ins.program_id_index], spl)
                equal(ins.data, pack("<BQ", 3, payout if op == 3 else qty))
            receipts.append((str(result.err()) if failed else None, meta.fee(),
                             [bytes(call) for call in inner]))
            cu.append(meta.compute_units_consumed())
        equal(receipts[0], receipts[1], label)
        if rust is not None:
            equal(receipts[1][1:], receipts[2][1:], label)
            if fail and not failed_cpi:
                # The Rust pilot deliberately uses a different rejection ABI.
                equal(receipts[2][0], "TransactionErrorInstructionError((0, Fieldless(InvalidArgument)))", label)
            else:
                equal(receipts[1][0], receipts[2][0], label)
        results[label] = dict(
            cu=dict(zip(images, cu, strict=True)),
            errors={name: item[0] for name, item in zip(images, receipts, strict=True)},
            accepted=not fail, fee=receipts[0][1], transfer_attempts=len(receipts[0][2]),
            message_sha256=sha256(bytes(tx.message)).hexdigest(),
        )

    send("init", 0, phase)
    send("over cap", 1, cap + 1, fail=True)
    send("stake", 1, cap)
    send("duplicate", 1, 1, 1, fail=True)
    send("wrong owner", 2, 1, who=1, fail=True)
    send("overdraw", 2, cap + 1, fail=True)
    send("skip position", 1, 1, 2, who=1, fail=True)
    send("failed transfer", 1, deposit + 1, 1, who=1, fail=True, failed_cpi=True)
    for idx in range(1, 32):
        if idx == 31:
            send("duplicate near end", 1, 1, idx, who=30, fail=True)
        send(f"append {idx}", 1, deposit, idx, who=idx)
    send("bad index", 2, 1, 32, fail=True)
    send("wrong owner last", 2, 1, 31, fail=True)
    send("pause", 4, 1, seconds=2)
    send("unstake", 2, cap // 2, seconds=4)
    send("paused", 1, 1, seconds=5, fail=True)
    send("exit", 2, cap // 2, seconds=6)
    send("claim", 3, 0, seconds=8)
    send("repeat claim", 3, 0, seconds=8, fail=True)
    send("exit last", 2, deposit, 31, who=31, seconds=10)
    send("claim last", 3, 0, 31, who=31, seconds=12)
    return results


def report(rust):
    before = build(32, expanded=True)
    equal(sha256(before).hexdigest(), CONTROL, "PR 85 reference digest")
    after = build(32, expanded=False)
    binaries = dict(expanded=before, indexed=after, rust=rust)
    return dict(
        solders=version("solders"),
        rust_matches_devnet=sha256(rust).hexdigest() == RUST_DEVNET,
        rootbit_sources={k: sha256(source(32, expanded=k == "expanded").encode()).hexdigest()
                         for k in ("expanded", "indexed")},
        builds={k: dict(size=len(image), sha256=sha256(image).hexdigest())
                for k, image in binaries.items()},
        phases={name: replay(before, after, i, rust) for i, name in enumerate(("Alpha", "Beta"))},
    )


def markdown(result):
    rows = [row for phase in result["phases"].values() for row in phase.values()]
    differences = sum(r["errors"]["rust"] != r["errors"]["indexed"] for r in rows)
    accepted = sum(r["accepted"] for r in rows)
    names = ("expanded", "indexed", "rust")
    sizes = [str(result["builds"][name]["size"]) for name in names]
    match = "matches" if result["rust_matches_devnet"] else "differs from"
    improved = sum(r["cu"]["indexed"] < r["cu"]["expanded"] for r in rows)
    tied = sum(r["cu"]["indexed"] == r["cu"]["expanded"] for r in rows)
    lines = ["# Staking with 32 public-key positions", "",
             f"{len(rows)} signed local transactions per ELF, {accepted} accepted, "
             f"{len(rows) - accepted} rejected. Preloaded pool and Token-2022 accounts. "
             "Initialization excludes system account creation. No RPC or deployment.", "",
             "All three images agreed on fees, account bytes, transfer instructions and outcomes. "
             f"Rust error codes differed on {differences} precondition failures. "
             "Both Rootbit builds returned identical errors.", "",
             f"The Rust ELF digest {match} the original devnet digest. "
             f"Indexed Rootbit used fewer CU in {improved} calls, tied in {tied} and used "
             f"more in {len(rows) - improved - tied} compared with expanded Rootbit.", "",
             "| Measure | Expanded Rootbit | Indexed Rootbit | Pinocchio |",
             "|---|---:|---:|---:|", "| ELF bytes | " + " | ".join(sizes) + " |"]
    for phase, entries in result["phases"].items():
        for step in ("init", "stake", "append 31", "unstake", "claim", "pause"):
            costs = [str(entries[step]["cu"][name]) for name in names]
            lines.append(f"| {phase} {step} CU | " + " | ".join(costs) + " |")
    lines.append("")
    for phase, entries in result["phases"].items():
        slower = [f"{step} (+{delta} CU)" for step, row in entries.items()
                  if (delta := row["cu"]["indexed"] - row["cu"]["expanded"]) > 0]
        if slower:
            lines.append(f"* {phase} used more CU for " + ", ".join(slower) + ".")
    lines.extend(["", "See staking.json for all per-transaction CU, errors and digests.", ""])
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust", required=True, type=Path, help="trusted staking pilot ELF")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    result = report(args.rust.read_bytes())
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / "staking.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (args.out / "staking.md").write_text(markdown(result), encoding="utf-8")
    print(markdown(result))
