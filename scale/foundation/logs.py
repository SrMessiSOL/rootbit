"""Signed log comparisons with pinned Foundation programs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.pubkey import Pubkey

from rb import ir
from rb.compiler import compile_program
from .catalog import COMMIT
from .run import park_input, repeat


HERE = Path(__file__).resolve().parent
HELLO, PARK = "hello-solana", "processing-instructions"
CARNIVAL = "repository-layout"
ANCHOR_IDS = {HELLO: "2phbC62wekpw95XuBk4i1KX4uA8zBUWmYbiTMhicSuBV",
              PARK: "DgoL5J44aspizyUs9fcnpGEUJjWTLJRCfx8eYtUMYczf",
              CARNIVAL: "8t94SEJh9jVjDwV7cbiuT6BvEsHo4YHP9x9a5rYH1NpP"}
DEFAULT_ID = str(Pubkey.from_bytes(bytes([91])*32))
FRAMEWORKS = {"core": ("native", "pinocchio"), "anchor": ("anchor",)}
NAMES = (b"Rootbit!", b" Ada~42!", b"T9-A_B7?")
HEIGHTS = (0, 5, 6, 2**32-1)


def build(topic, framework):
    if topic == HELLO:
        name = "greeting_anchor" if framework == "anchor" else "greeting"
    elif topic == CARNIVAL:
        name = "carnival_anchor" if framework == "anchor" else "carnival"
    else:
        name = "park" if framework == "pinocchio" else f"park_{framework}"
    source = (HERE / f"{name}.root").read_text(encoding="utf8")
    return compile_program(ir.encode(source), compact_math=True, typed_ranges=True, register_alloc=True)[0]


def cases(topic, framework):
    anchor = framework == "anchor"
    address = ANCHOR_IDS[topic] if anchor else DEFAULT_ID
    if topic == HELLO:
        data = sha256(b"global:hello").digest()[:8] if anchor else b""
        yield address, data, None, None
        if not anchor:
            yield str(Pubkey.from_bytes(bytes(range(32)))), data, None, None
        return
    for height in HEIGHTS:
        template = park_input(framework, height)
        for name in NAMES:
            if len(name) != 8 or not all(32 <= byte <= 126 for byte in name):
                raise ValueError("expected eight printable bytes")
            yield address, template[:-12] + name + template[-4:], name.decode("ascii"), height


def messages(framework, address, visitor, height, upstream):
    if visitor is None:
        banner = ["Instruction: Hello"] if framework == "anchor" else []
        rendered = address
        if upstream:
            rendered = (str(list(bytes(Pubkey.from_string(address)))) if framework == "pinocchio"
                        else f"Our program's Program ID: {address}")
        return banner + ["Hello, Solana!", rendered]
    banner = ["Instruction: GoToPark"] if framework == "anchor" else []
    return banner + [f"Welcome to the park, {visitor}!",
                     "You are tall enough to ride this ride. Congratulations." if height > 5
                     else "You are NOT tall enough to ride this ride. Sorry mate."]


def check(receipt, address, data, expected):
    # Validate the complete trace. No unrecognized banner, message or
    # nested invocation can disappear during the greeting comparison.
    trace = [f"Program {address} invoke [1]", *(f"Program log: {line}" for line in expected),
             f"Program {address} consumed {receipt['cu']} of 200000 compute units", f"Program {address} success"]
    if (receipt["outcome"] != "accepted" or receipt["error"] is not None or receipt["fee"] != 5000
            or receipt["program_id"] != address or receipt["input_hex"] != data.hex()
            or receipt["logs"] != trace):
        raise ValueError(("unexpected signed log trace", receipt, trace))


def fixtures(topic, framework):
    if topic == CARNIVAL:
        for visitor in NAMES:
            name = visitor.decode("ascii")
            for height, tickets in ((0, 0), (1, 2), (0, 3), (2**32-1, 2**32-1)):
                data = pack("<I8sIII4sI9s", 8, visitor, height, tickets, 4, b"game", 9, b"Ring Toss")
                lines = [f"Welcome to the carnival, {name}!", "You're about to play Ring Toss!"]
                if framework == "anchor":
                    data = sha256(b"global:play_game").digest()[:8] + pack("<I8sII9s", 8, visitor, tickets, 9, b"Ring Toss")
                    lines[0] = "Instruction: PlayGame"
                if tickets < 3:
                    lines.append(f"  Sorry {name}, you need 3 tickets to play Ring Toss!")
                else:
                    lines.extend(["  Let's see what you got!", "  You get 5 attempts and the prize is a teddy bear!"])
                if framework == "anchor":
                    yield ANCHOR_IDS[topic], data, dict(visitor=name, tickets=tickets), lines, lines
                else:
                    yield DEFAULT_ID, data, dict(visitor=name, height=height, tickets=tickets), lines, lines
        return
    for address, data, name, height in cases(topic, framework):
        yield (address, data, dict(visitor=name, height=height),
               messages(framework, address, name, height, False),
               messages(framework, address, name, height, True))


def compare(topic, framework, path, peer):
    image = build(topic, framework)
    records = []
    for address, data, params, expected, upstream in fixtures(topic, framework):
        payer = topic == CARNIVAL and framework == "anchor"
        left = repeat(image, address, data, payer_meta=payer)
        right = repeat(peer, address, data, payer_meta=payer)
        check(left, address, data, expected)
        check(right, address, data, upstream)
        if left["tx_sha256"] != right["tx_sha256"]:
            raise ValueError(("signed inputs differ", path))
        records.append(dict(**params, rootbit=left, upstream=right))
    return dict(path=path, comparison="normalized ID" if topic == HELLO else "exact",
                rootbit_bytes=len(image), rootbit_sha256=sha256(image).hexdigest(),
                upstream_bytes=len(peer), upstream_sha256=sha256(peer).hexdigest(), cases=records)


def run(group, inventory, elf_dir):
    data = json.loads(inventory.read_text(encoding="utf8"))
    probes = {r["path"]: r for r in data["rows"]}
    if data["commit"] != COMMIT or len(probes) != len(data["rows"]):
        raise ValueError("unexpected upstream inventory")
    rows = []
    for topic in (HELLO, PARK, CARNIVAL):
        for framework in FRAMEWORKS[group]:
            module = "carnival" if topic == CARNIVAL else topic
            suffix = f"programs/{module}" if framework == "anchor" else "program"
            path = f"basics/{topic}/{framework}/{suffix}"
            probe = probes.get(path, {})
            peer = (elf_dir / (path + ".so")).read_bytes()
            if (probe.get("elf_sha256") != sha256(peer).hexdigest() or probe.get("elf_bytes") != len(peer)
                    or probe.get("framework") != framework or probe.get("topic") != f"basics/{topic}"
                    or probe.get("program_id") != (ANCHOR_IDS[topic] if framework == "anchor" else DEFAULT_ID)):
                raise ValueError(("unmatched upstream image", path))
            rows.append(compare(topic, framework, path, peer))
    return rows


def save(group, rows, out):
    out.mkdir(parents=True, exist_ok=True)
    counts = {kind: sum(len(r["cases"]) for r in rows if r["comparison"] == kind)
              for kind in ("exact", "normalized ID")}
    unique = {c["rootbit"]["tx_sha256"] for r in rows for c in r["cases"]}
    body = dict(commit=COMMIT, group=group, counts=counts, distinct_transactions=len(unique), rows=rows)
    lines = ["### Foundation log comparisons", "",
             f"{counts['exact']} exact message sequences and {counts['normalized ID']} greetings "
             f"with normalized program IDs. {len(unique)} distinct signed transactions. "
             "Each executable ran twice in fresh LiteSVM banks. CU totals use one run per pair.", "",
             "Park covers three printable eight-byte names at heights 0, 5, 6 and 4,294,967,295. "
             + ("Carnival covers Ring Toss at four ticket counts under Native and Pinocchio. "
                if group == "core" else "Anchor Carnival supplies its writable signer as the sole account. ") +
             "Greetings require the same program ID with each implementation's own rendering. "
             "Anchor banners are checked literally. No malformed inputs are included.", "",
             "| Upstream path | Comparison | Cases | ELF bytes Rootbit / upstream | CU Rootbit / upstream |",
             "| --- | --- | ---: | ---: | ---: |"]
    for row in rows:
        cpu, peer = (sum(c[side]["cu"] for c in row["cases"]) for side in ("rootbit", "upstream"))
        lines.append(f"| {row['path']} | {row['comparison']} | {len(row['cases'])} | "
                     f"{row['rootbit_bytes']} / {row['upstream_bytes']} | {cpu} / {peer} |")
    (out / "foundation-logs.json").write_text(json.dumps(body, indent=2) + "\n", encoding="utf8")
    (out / "foundation-logs.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print(group, counts, "distinct transactions", len(unique))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=FRAMEWORKS, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--elf-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    save(args.group, run(args.group, args.inventory, args.elf_dir), args.out)
