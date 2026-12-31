"""Replay signed SDK messages on two Rootbit bundles and their pinned Anchor peers."""
import argparse
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
from struct import pack
import subprocess
from tempfile import TemporaryDirectory

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey

from rb import build_profile, bundle_cli
from scale.foundation import anchor_basics, extra
from scale.foundation.catalog import COMMIT
from scale.foundation.paired import STATE, SYSTEM


HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1] / "sdk"
HANDLERS = {"favorites": "set_favorites", "lever": "switch_power"}


def build(name):
    source = (HERE / f"borsh_{name}.root").read_text(encoding="utf8")
    tag = extra.discriminator("global:" + HANDLERS[name])[0]
    image, info = bundle_cli.build([dict(tag=tag, source=source)], build_profile.NAME)
    manifest = info["build_manifest"]
    if (manifest["profile"] != build_profile.NAME or manifest["options"] != dict(build_profile.DISPATCH)
            or manifest["elf_sha256"] != sha256(image).hexdigest()):
        raise ValueError("Borsh bundle profile drift")
    binding, = info["bindings"]
    if sha256(binding["typescript"].encode()).hexdigest() != manifest["handlers"][0]["typescript_sha256"]:
        raise ValueError("unexpected generated Borsh client")
    return image, manifest, binding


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


def utf8_controls(name):
    # Keep these out of the original 21-case denominator. In Favorites,
    # malformed bytes are in a noninitial element, after a valid multibyte field.
    limits = "\0\x7f\u0080\u07ff\u0800\ud7ff\ue000\uffff\U00010000\U0010ffff"
    valid = favorites(13, limits, ["", limits]) if name == "favorites" else lever(limits)
    yield "Unicode scalar boundaries", [valid]

    def invalid(raw):
        try:
            raw.decode("utf8")
        except UnicodeDecodeError:
            if name == "favorites":
                return Body(pack("<Q", 13) + string("紫".encode()) + pack("<I", 2) + string(b"ok") + string(raw))
            return Body(string(raw))
        raise ValueError("expected invalid UTF-8")

    for label, raw in (
        ("isolated continuation", b"\x80"),
        ("two-byte overlong", b"\xc1\xbf"),
        ("three-byte overlong", b"\xe0\x9f\xbf"),
        ("four-byte overlong", b"\xf0\x8f\xbf\xbf"),
        ("surrogate", b"\xed\xa0\x80"),
        ("past U+10FFFF", b"\xf4\x90\x80\x80"),
        ("illegal leading byte", b"\xf5\x80\x80\x80"),
        ("wrong second byte", b"\xe2(\xa1"),
        ("wrong last byte", b"\xf0\x90\x80a"),
        ("incomplete final scalar", b"x\xf0\x9f\x8c"),
    ):
        yield label, [invalid(raw)]
    yield "rollback after invalid scalar", [valid, invalid(b"\xed\xbf\xbf")]


def sdk_inputs(name, trials, binding):
    # Obtain expanded byte field names from the IDL. The expected prefix
    # comes from Anchor's discriminator convention, independently of the IDL.
    header = extra.discriminator("global:" + HANDLERS[name])
    fields = [f for f in binding["abi"]["inputs"] if f.get("offset") is not None and f["offset"] < 8]
    if sorted((f["offset"], f["type"]) for f in fields) != [(i, "u8") for i in range(8)]:
        raise ValueError("expected eight fixed discriminator bytes")
    prefix = {f["name"]: header[f["offset"]] for f in fields}
    requests = [dict(program=name, hex=b.wire.hex(), args=b.args, policy=b.policy)
                for _, bodies in trials for b in bodies]
    payload = dict(header=header.hex(), prefix=prefix, inputs=requests)
    with TemporaryDirectory() as directory:
        client = Path(directory) / f"{name}.ts"
        client.write_bytes(binding["typescript"].encode())
        result = subprocess.run(["node", str(HERE / "borsh.mjs"), str(client)], check=True, text=True,
                                input=json.dumps(payload), stdout=subprocess.PIPE)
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
    else:
        metas = [AccountMeta(STATE, False, True)]
        header = extra.discriminator("account:PowerStatus")
        accounts = {STATE: Account(extra.CASH, header + b"\0padding", program)}
        if valid:
            changes[STATE] = Account(extra.CASH, header + bytes([len(bodies) % 2]) + b"padding", program)
    tag = extra.discriminator("global:" + HANDLERS[name])
    calls = [Instruction(program, tag + next(inputs), metas) for _ in bodies]
    return extra.Case(label, accounts, calls, changes, None if valid else 102, inner=trace)


def rootbit_case(name, bodies, anchor):
    # Decode precedes all account checks, even on the second instruction.
    if anchor.error is not None:
        return anchor, "exact"
    if bodies[-1].policy:
        # These over-limit messages are single calls. Rejection precedes CPI.
        return replace(anchor, changes={}, error=102, inner=()), "limit"
    if name == "favorites" and len(bodies) > 1:
        # A valid update reaches the fresh guard. Retain the creation CPI
        # in the trace but roll its account effects back.
        return replace(anchor, changes={}, error=6), "fresh"
    return anchor, "exact"


def target_for(name):
    return anchor_basics.target("preferences") if name == "favorites" else extra.target("lever")


def check_local_models(*, clients=False):
    """Early Actions gate using the byte model and optionally both clients."""
    for name in HANDLERS:
        program = target_for(name)[2]
        image, _, binding = build(name)
        trials = [*examples(name), *utf8_controls(name)]
        if clients:
            list(sdk_inputs(name, trials, binding))
        for label, bodies in trials:
            raw = (b.wire for b in bodies)
            expected = trial(name, program, label, bodies, raw)
            case, _ = rootbit_case(name, bodies, expected)
            tx = extra.signed(case)
            tx.verify()
            extra.replay(image, case, tx, case.error)
            if label == "all field limits":
                # A one-byte short copy must be observable at the very end
                # of the PDA, independent of agreement between two builds.
                key = case.calls[0].accounts[1].pubkey
                account = case.changes[key]
                short = Account(account.lamports, account.data[:-1] + b"\0", account.owner)
                wrong = replace(case, changes=case.changes | {key: short})
                try:
                    extra.replay(image, wrong, tx, None)
                except ValueError as exc:
                    if "account drift" not in str(exc):
                        raise
                else:
                    raise ValueError("missed truncated PDA payload")
        print("Rootbit Borsh", name, len(trials), "signed model checks passed")


def cost(image, case, tx):
    cu = extra.replay(image, case, tx, case.error)
    if extra.replay(image, case, tx, case.error) != cu:
        raise ValueError((case.name, "compute drift"))
    return cu


def replay(name, load):
    target = target_for(name)
    path, _, program = target
    peer = load(*target)
    image, manifest, binding = build(name)
    trials = list(examples(name))
    controls = list(utf8_controls(name))
    inputs = sdk_inputs(name, trials + controls, binding)
    rows = []
    for label, bodies in trials + controls:
        case = trial(name, program, label, bodies, inputs)
        native, comparison = rootbit_case(name, bodies, case)
        tx = extra.signed(case)
        tx.verify()
        anchor_cu = cost(peer, case, tx)
        rootbit_cu = cost(image, native, tx)
        outcome = "policy" if bodies[-1].policy else "malformed" if case.error else "accepted"
        rows.append(dict(name=label, outcome=outcome, sdk_accepted=outcome == "accepted",
                         anchor_error=case.error, error_index=None if case.error is None else len(bodies)-1,
                         comparison=comparison, rootbit_error=native.error,
                         rootbit_error_index=None if native.error is None else len(bodies)-1,
                         tx_sha256=sha256(bytes(tx)).hexdigest(), input_hex=[ix.data.hex() for ix in case.calls],
                         before_sha256=extra.state_hash(case.accounts),
                         after_sha256=extra.state_hash(case.accounts | case.changes),
                         rootbit_after_sha256=extra.state_hash(native.accounts | native.changes),
                         cpis=len(case.inner), rootbit_cpis=len(native.inner),
                         fee=5000 * len(tx.signatures), anchor_cu=anchor_cu, rootbit_cu=rootbit_cu))
    if next(inputs, None) is not None:
        raise ValueError("unused SDK input")
    if len({row["tx_sha256"] for row in rows}) != len(rows):
        raise ValueError("duplicate signed Borsh case")
    rows, probes = rows[:len(trials)], rows[len(trials):]
    totals = {k: sum(row["outcome"] == k for row in rows) for k in ("accepted", "malformed", "policy")}
    if totals != dict(accepted=5, malformed=4 if name == "favorites" else 3, policy=3 if name == "favorites" else 1):
        raise ValueError("unexpected Borsh trial coverage")
    native_totals = {k: sum(row["comparison"] == k for row in rows) for k in ("exact", "limit", "fresh")}
    if native_totals != dict(exact=8, limit=totals["policy"], fresh=int(name == "favorites")):
        raise ValueError("unexpected native Borsh coverage")
    if len(probes) != 12 or any(row["comparison"] != "exact" for row in probes):
        raise ValueError("unexpected UTF-8 controls")
    print("SDK Borsh / Anchor", name, totals)
    print("Rootbit Borsh / Anchor", name, native_totals, "extra UTF-8 matches", len(probes),
          "ELF bytes", len(image), len(peer))
    return dict(name=name, path=path, program_id=str(program), anchor_bytes=len(peer),
                anchor_sha256=sha256(peer).hexdigest(),
                build_manifest=manifest, totals=totals, rootbit_totals=native_totals,
                cases=rows, utf8_controls=probes)


def summary(rows):
    lines = [
        "### Native bounded Borsh and the original Anchor programs", "",
        "Each pair receives the same signed bytes. Exact matches include status, first error, "
        "fee, committed state, inner calls and rollback. Logs are excluded.", "",
        "| Program | Matched successes | Matched rejections | Limit differences | Fresh account differences "
        "| Extra UTF-8 matches | ELF bytes Rootbit / Anchor |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        totals = row["rootbit_totals"]
        successes = sum(c["comparison"] == "exact" and c["anchor_error"] is None for c in row["cases"])
        lines.append(f"| {row['name']} | {successes} | {totals['exact'] - successes} | {totals['limit']} | "
                     f"{totals['fresh']} | {len(row['utf8_controls'])} | "
                     f"{row['build_manifest']['elf_bytes']} / {row['anchor_bytes']} |")
    lines.extend(["", "The SDK and Rootbit enforce stricter field limits. Rootbit Favorites also "
                  "requires a fresh PDA. Extra UTF-8 cases are separate from the original transactions. "
                  "The programs differ in scope and logging. See foundation-borsh.json for both outcomes.", ""])
    return "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("elf-dir", "inventory", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    args = p.parse_args()
    subprocess.run(["node", str(SDK / "borsh.test.mjs")], check=True)
    load = extra.inventory_loader(args.inventory, args.elf_dir)
    rows = [replay(name, load) for name in HANDLERS]
    report = dict(commit=COMMIT, sdk_sha256=sha256((SDK / "borsh.ts").read_bytes()).hexdigest(), rows=rows)
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / "foundation-borsh.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (args.out / "foundation-borsh.md").write_text(summary(rows), encoding="utf8")


if __name__ == "__main__":
    main()
