"""Sign SDK Borsh bytes against two pinned Anchor ELFs, including policy differences."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from struct import pack
import subprocess

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey

from scale.foundation import anchor_basics, extra
from scale.foundation.catalog import COMMIT
from scale.foundation.paired import STATE, SYSTEM


HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1] / "sdk"


@dataclass(frozen=True)
class Body:
    wire: bytes
    args: dict | None = None  # None means malformed Borsh
    policy: bool = False  # valid Borsh, deliberately outside client limits


def string(raw):
    return pack("<I", len(raw)) + raw


def favorites(number, color, hobbies, *, policy=False):
    data = pack("<Q", number) + string(color.encode()) + pack("<I", len(hobbies))
    data += b"".join(string(h.encode()) for h in hobbies)
    return Body(data, dict(number=str(number), color=color, hobbies=hobbies), policy)


def lever(name, *, policy=False):
    return Body(string(name.encode()), dict(name=name), policy)


def examples(name):
    if name == "favorites":
        first = favorites(2**64 - 1, "verde", ["🎵", "棋", "nadar"])
        short = favorites(0, "", [])
        full = favorites(42, "é" * 25, ["a" * 50] * 4 + ["🚀" * 12 + "ab"])
        bad_hobby = Body(pack("<QII", 0, 0, 1) + string(b"\xff"))
        yield "empty", [short]
        yield "multilingual", [first]
        yield "BOM and distinct Unicode representations", [favorites(7, "\ufeff", ["", "a\0b", "é", "e\u0301"])]
        yield "all field limits", [full]
        yield "shorter update preserves tail", [first, short]
        yield "truncated hobby count", [Body(short.wire[:-1])]
        yield "invalid color UTF-8", [Body(pack("<Q", 3) + string(b"\xff") + pack("<I", 0))]
        yield "invalid hobby UTF-8", [bad_hobby]
        yield "rollback after truncated hobby", [first, Body(first.wire[:-1])]
        yield "color exceeds declared allocation hint", [favorites(3, "é" * 25 + "x", [], policy=True)]
        yield "six short hobbies", [favorites(3, "", ["x"] * 6, policy=True)]
        yield "one long hobby", [favorites(3, "", ["a" * 51], policy=True)]
    else:
        yield "empty", [lever("")]
        yield "multilingual", [lever("Renée 🦊")]
        yield "BOM and embedded NUL", [lever("\ufeff\0A")]
        yield "client byte limit", [lever("🦊" * 16)]
        yield "two switches", [lever("uno"), lever("二")]
        yield "invalid UTF-8", [Body(string(b"\xc0\x80"))]
        yield "truncated length", [Body(b"\1\0\0")]
        yield "rollback after truncated name", [lever("uno"), Body(pack("<I", 4) + b"abc")]
        yield "longer than client limit", [lever("a" * 65, policy=True)]


def sdk_inputs(name, trials):
    requests = [dict(program=name, hex=b.wire.hex(), args=b.args, policy=b.policy)
                for _, bodies in trials for b in bodies]
    result = subprocess.run(["node", str(HERE / "borsh.mjs")], check=True, text=True,
                            input=json.dumps(requests), stdout=subprocess.PIPE)
    data = json.loads(result.stdout)
    for request, output in zip(requests, data, strict=True):
        allowed = request["args"] is not None and not request["policy"]
        if output != (request["hex"] if allowed else None):
            raise ValueError("unexpected SDK wire decision")
        # For client rejections send the independent model's original bytes.
        yield bytes.fromhex(output if allowed else request["hex"])


def trial(name, program, label, bodies, inputs):
    valid = bodies[-1].args is not None
    trace = ()
    changes = {}
    if name == "favorites":
        key, _ = Pubkey.find_program_address([b"favorites", bytes(extra.FUND)], program)
        metas = [AccountMeta(extra.FUND, True, True), AccountMeta(key, False, True),
                 AccountMeta(SYSTEM, False, False)]
        accounts = {extra.FUND: Account(extra.CASH, b"", SYSTEM)}
        space = 344
        rent = LiteSVM().minimum_balance_for_rent_exemption(space)
        if bodies[0].args is not None:
            create = pack("<IQQ", 0, rent, space) + bytes(program)
            trace = ((0, 2, SYSTEM, (extra.FUND, key), create),)
        if valid:
            # Anchor writes only the serialized prefix of an existing account.
            state = bytearray(space)
            state[:8] = extra.discriminator("account:Favorites")
            for b in bodies:
                state[8:8+len(b.wire)] = b.wire
            changes[extra.FUND] = Account(extra.CASH - rent, b"", SYSTEM)
            changes[key] = Account(rent, bytes(state), program)
        tag = extra.discriminator("global:set_favorites")
    else:
        metas = [AccountMeta(STATE, False, True)]
        header = extra.discriminator("account:PowerStatus")
        accounts = {STATE: Account(extra.CASH, header + b"\0padding", program)}
        if valid:
            changes[STATE] = Account(extra.CASH, header + bytes([len(bodies) % 2]) + b"padding", program)
        tag = extra.discriminator("global:switch_power")
    calls = [Instruction(program, tag + next(inputs), metas) for _ in bodies]
    return extra.Case(label, accounts, calls, changes, None if valid else 102, inner=trace)


def replay(name, load):
    target = anchor_basics.target("preferences") if name == "favorites" else extra.target("lever")
    path, _, program = target
    peer = load(*target)
    trials = list(examples(name))
    inputs = sdk_inputs(name, trials)
    rows = []
    for label, bodies in trials:
        case = trial(name, program, label, bodies, inputs)
        tx = extra.signed(case)
        tx.verify()
        cu = extra.replay(peer, case, tx, case.error)
        if extra.replay(peer, case, tx, case.error) != cu:
            raise ValueError("Anchor replay drift")
        outcome = "policy" if bodies[-1].policy else "malformed" if case.error else "accepted"
        rows.append(dict(name=label, outcome=outcome, sdk_accepted=outcome == "accepted",
                         anchor_error=case.error, error_index=None if case.error is None else len(bodies)-1,
                         tx_sha256=sha256(bytes(tx)).hexdigest(), input_hex=[ix.data.hex() for ix in case.calls],
                         before_sha256=extra.state_hash(case.accounts),
                         after_sha256=extra.state_hash(case.accounts | case.changes),
                         cpis=len(case.inner), fee=5000 * len(tx.signatures), anchor_cu=cu))
    if next(inputs, None) is not None:
        raise ValueError("unused SDK input")
    totals = {k: sum(row["outcome"] == k for row in rows) for k in ("accepted", "malformed", "policy")}
    if totals != dict(accepted=5, malformed=4 if name == "favorites" else 3, policy=3 if name == "favorites" else 1):
        raise ValueError("unexpected Borsh trial coverage")
    print("SDK Borsh / Anchor", name, totals)
    return dict(path=path, program_id=str(program), anchor_sha256=sha256(peer).hexdigest(),
                totals=totals, cases=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("elf-dir", "inventory", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    args = p.parse_args()
    subprocess.run(["node", str(SDK / "borsh.test.mjs")], check=True)
    load = extra.inventory_loader(args.inventory, args.elf_dir)
    rows = [replay(name, load) for name in ("favorites", "lever")]
    report = dict(commit=COMMIT, sdk_sha256=sha256((SDK / "borsh.ts").read_bytes()).hexdigest(), rows=rows)
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / "foundation-borsh.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
