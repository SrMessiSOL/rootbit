"""Escrow refund using an adapted instruction, matching account and CPI effects."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey
from solders.token import ID as TOKEN
from solders.token.associated import get_associated_token_address
from solders.token.state import Mint, TokenAccount, TokenAccountState

from rb.dispatch import bundle
from . import extra
from .catalog import COMMIT
from .extra import CASH, CORE_ID, Case, FUND, discriminator
from .paired import HERE, OPTIONS, OTHER, SYSTEM
from .token import MINT


GROUPS = {"core": ("native", "pinocchio"), "anchor": ("anchor",)}
TRIALS = ("success", "empty", "unsigned", "wrong destination", "close denied", "rollback")


def target(framework):
    if framework == "anchor":
        return ("tokens/escrow/anchor/programs/escrow", "anchor",
                Pubkey.from_string("3o3jk7aj2aGCGsbChkgeNdHcBmeEmGA7BtpnTXdVSgtr"))
    return f"tokens/escrow/{framework}/program", framework, CORE_ID


def build(framework, *, compact_scan=False):
    name = "refund_anchor" if framework == "anchor" else "refund_once"
    source = (HERE / f"{name}.root").read_text(encoding="utf8")
    return bundle([(0, source)], compact_scan=compact_scan, **OPTIONS)


def trial(framework, name, *, upstream=False):
    _, _, pid = target(framework)
    order = pack("<Q", 101)
    offer, bump = Pubkey.find_program_address([b"offer", bytes(FUND), order], pid)
    vault = get_associated_token_address(offer, MINT, TOKEN)
    recipient = OTHER if name == "wrong destination" else FUND
    dest = get_associated_token_address(recipient, MINT, TOKEN)
    amount = 0 if name == "empty" else 999
    authority = OTHER if name == "close denied" else None
    anchor = framework == "anchor"
    prefix = discriminator("account:Offer") if anchor else b""
    data = prefix + order + bytes(FUND) + bytes(MINT) + bytes(OTHER) + pack("<QB", 250, bump)

    def token(owner, units, close=None):
        state = TokenAccount(MINT, owner, units, None, TokenAccountState.Initialized, None, 0, close)
        return Account(CASH, bytes(state), TOKEN)

    accounts = {FUND: Account(CASH, b"", SYSTEM), offer: Account(CASH, data, pid),
                MINT: Account(CASH, bytes(Mint(FUND, amount+7, 6, True, FUND)), TOKEN),
                vault: token(offer, amount, authority), dest: token(recipient, 7)}
    maker = AccountMeta(FUND, name != "unsigned", True)
    grant, send, receive = [AccountMeta(k, False, True) for k in (offer, vault, dest)]
    mint, spl, system = [AccountMeta(k, False, False) for k in (MINT, TOKEN, SYSTEM)]
    if not upstream:
        metas, body = [grant, mint, receive, send, maker, spl], b"\0" + order + b"\6"
    elif anchor:
        metas, body = [maker, mint, receive, grant, send, spl], discriminator("global:refund_offer")
    else:
        metas, body = [grant, mint, receive, send, maker, spl], b"\2"
        if framework == "native":
            metas.append(system)
    calls = [Instruction(pid, body, metas)]
    if name == "rollback":
        calls.append(Instruction(pid, body, []))
    changes = {}
    if name in ("success", "empty"):
        changes = {FUND: Account(3*CASH, b"", SYSTEM), offer: None, vault: None, dest: token(FUND, 7+amount)}

    inner = ()
    if name not in ("unsigned", "wrong destination"):
        if not upstream or anchor:
            transfer = (vault, MINT, dest, offer), pack("<BQB", 12, amount, 6)
        else:
            keys = (vault, dest, offer) + ((offer,) if framework == "native" else ())
            transfer = keys, pack("<BQ", 3, amount)
        inner = ((0, 2, TOKEN, *transfer), (0, 2, TOKEN, (vault, FUND, offer), b"\t"))
    errors = {"unsigned": 3, "wrong destination": 10, "close denied": 4, "rollback": 1}
    if upstream:
        errors.update({"unsigned": 3010 if anchor else "MissingRequiredSignature",
                       "wrong destination": {"anchor": 2015, "pinocchio": "InvalidAccountData",
                                             "native": 1}[framework],
                       "rollback": 3005 if anchor else "NotEnoughAccountKeys"})
    return Case(name, accounts, calls, changes, errors.get(name), inner=inner)


def measure(image, case):
    tx = extra.signed(case)
    cost = extra.replay(image, case, tx, case.error)
    if cost != extra.replay(image, case, tx, case.error):
        raise ValueError(("compute drift", case.name))
    trace = [[i, depth, str(pid), list(map(str, keys)), data.hex()]
             for i, depth, pid, keys, data in case.inner]
    return dict(tx_sha256=sha256(bytes(tx)).hexdigest(), tx_bytes=len(bytes(tx)), instructions=len(case.calls),
                before_sha256=extra.state_hash(case.accounts), after_sha256=extra.state_hash(case.accounts | case.changes),
                fee=5000 * len(tx.signatures), error=case.error, cu=cost, cpis=len(trace), trace=trace,
                error_index=None if case.error is None else len(case.calls)-1)


def compare(framework, peer):
    path, _, pid = target(framework)
    image = build(framework)
    compact = build(framework, compact_scan=True)
    cases = []
    for name in TRIALS:
        case = trial(framework, name)
        root = measure(image, case)
        scan = measure(compact, case)
        original = measure(peer, trial(framework, name, upstream=True))
        if dict(root, cu=scan["cu"]) != scan:
            raise ValueError((framework, name, "compact scan changed receipt"))
        # Native and Pinocchio use Transfer. Anchor and Rootbit use
        # TransferChecked. Each exact trace is independently enforced by replay.
        for key in ("fee", "before_sha256", "after_sha256", "error_index", "cpis"):
            if root[key] != original[key]:
                raise ValueError((framework, name, key))
        if framework == "anchor" and root["trace"] != original["trace"]:
            raise ValueError((framework, name, "different Anchor CPI"))
        kind = "adapted success" if root["error"] is None else "adapted rejection"
        cases.append(dict(operation="refund", case=name, comparison=kind, rootbit=root, upstream=original,
                          compact_cu=scan["cu"], rootbit_cu=root["cu"]))
    return dict(path=path, program_id=str(pid), cases=cases,
                rootbit_bytes=len(image), rootbit_sha256=sha256(image).hexdigest(),
                compact_bytes=len(compact), compact_sha256=sha256(compact).hexdigest(),
                upstream_bytes=len(peer), upstream_sha256=sha256(peer).hexdigest())


def run(group, inventory, elf_dir):
    return extra.run_examples(GROUPS[group], target, compare, inventory, elf_dir)


def save(group, rows, out):
    out.mkdir(parents=True, exist_ok=True)
    counts = Counter(c["comparison"] for row in rows for c in row["cases"])
    lines = [f"### Adapted escrow refunds ({group})", "",
             "Identical modeled account effects. Instruction encodings and rejection codes differ. "
             "Successful totals cover a funded and an empty vault. "
             "The scan comparison includes successes and rejections.", "",
             "| Path | Success / rejection | ELF bytes Rootbit / compact / original | "
             "Success CU Rootbit / compact / original | Compact CU lower / equal / higher |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for row in rows:
        cases = row["cases"]
        ok = [c for c in cases if c["comparison"] == "adapted success"]
        delta = [c["compact_cu"] - c["rootbit_cu"] for c in cases]
        lines.append(f"| {row['path']} | {len(ok)} / {len(cases)-len(ok)} | "
                     f"{row['rootbit_bytes']} / {row['compact_bytes']} / {row['upstream_bytes']} | "
                     f"{sum(c['rootbit_cu'] for c in ok)} / {sum(c['compact_cu'] for c in ok)} / "
                     f"{sum(c['upstream']['cu'] for c in ok)} | "
                     f"{sum(x<0 for x in delta)} / {delta.count(0)} / {sum(x>0 for x in delta)} |")
    body = dict(commit=COMMIT, group=group, counts=dict(counts), rows=rows)
    (out / "foundation-refund.json").write_text(json.dumps(body, indent=2) + "\n", encoding="utf8")
    (out / "foundation-refund.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print(group, dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=GROUPS, required=True)
    for name in ("inventory", "elf-dir", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    save(args.group, run(args.group, args.inventory, args.elf_dir), args.out)
