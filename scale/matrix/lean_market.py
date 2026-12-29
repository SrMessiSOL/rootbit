"""Signed replay of public market refunds against the pinned Lean Core."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path

from rb.dispatch import bundle
from scale.matrix import lean, lean_close
from scale.matrix.lean_close import BAD_DATA, BAD_INSTRUCTION, FUNDS, MAX, require
from tools.check_bundle import check_bundle


SOURCE = Path(__file__).with_suffix(".root")
ERRORS = {
    "instruction": "InvalidInstructionData", "accounts": "NotEnoughAccountKeys",
    "extra_accounts": "InvalidArgument",
    "mut.market": BAD_DATA, "owner.market": "IllegalOwner", "size.market": BAD_DATA,
    "custom.31": "AccountNotRentExempt",
    "custom.34": "ArithmeticOverflow",
}


def extend(routes, options):
    source = SOURCE.read_text(encoding="utf-8")
    routes = list(routes)
    require(all(tag != 26 for tag, _ in routes), "market close is already integrated")
    flags = dict(options)
    errors = flags.get("errors", {})
    require(all(errors.get(k, v) == v for k, v in ERRORS.items()), "incompatible market ABI")
    flags["errors"] = {**errors, **ERRORS}
    local = dict(flags.get("handler_errors", {}))
    require(source not in local, "market handler already mapped")
    local[source] = {"mut.destination": BAD_DATA, "alias.destination.market": 1}
    flags["handler_errors"] = local
    flags["header_guards"] = {**flags.get("header_guards", {}), source: 2}
    if flags.get("dispatch_order") is not None:
        require(type(flags["dispatch_order"]) in (tuple, list), "expected an ordered selector list")
        flags["dispatch_order"] = (*flags["dispatch_order"], 26)
    return [*routes, (26, source)], flags


def build():
    options = {k: v for k, v in lean_close.OPTIONS.items() if k != "errors"}
    routes, flags = extend([], options)
    image = bundle(routes, **flags)
    report = check_bundle(routes, image, reads=True, **flags)
    proof = report["handlers"][0]["fixed_close"]
    require(proof["authority_offset"] == 264 and proof["zero_range"] == [40, 544]
            and proof["credit_range"] == [72, 80] and proof["public_refund"]
            and not proof["recipient_signer"], "unexpected market close effect")
    return image, report


@dataclass(frozen=True)
class Market(lean_close.Case):
    size: int = 456
    status: int = 2


def trial(name, error=None, index=0, *, flags=(), signed=False, **fields):
    return Market(name, error, index, flags=flags if signed else (*flags, "unsigned"), **fields)


def cases():
    yield trial("close")
    yield trial("signed recipient", signed=True)
    yield trial("external recipient", flags=("external",))
    yield trial("ignored words", flags=("dirty",))
    yield trial("one lamport", funds=1)
    yield trial("exact maximum", balance=MAX - FUNDS)
    yield trial("refill", flags=("refill",))
    yield trial("close twice", "IllegalOwner", 1, flags=("again",))
    yield trial("refill then close", "IllegalOwner", 2, flags=("refill", "again"))
    yield trial("overflow", "ArithmeticOverflow", balance=MAX - FUNDS + 1)
    yield trial("read-only source", BAD_DATA, flags=("readonly",))
    yield trial("read-only recipient", BAD_DATA, flags=("locked",))
    yield trial("wrong owner", "IllegalOwner", flags=("foreign",))
    yield trial("missing source", "IllegalOwner", flags=("absent",))
    yield trial("short", BAD_DATA, size=455)
    yield trial("long", BAD_DATA, size=457)
    yield trial("invalid magic", 100, flips=(3,))
    yield trial("trailing data", BAD_INSTRUCTION, flags=("extra_byte",))
    yield trial("missing account", "NotEnoughAccountKeys", flags=("missing",))
    yield trial("extra account", "InvalidArgument", flags=("extra",))
    yield trial("duplicate valid account", 1, flags=("alias",))
    for status in (0, 1, 3, 255):
        yield trial(f"status {status}", 101, status=status)
    for word in range(4):
        yield trial(f"rent word {word}", 111, flips=(183 + 8 * word,))
    for offset in (352, 376, 360, 368, 392, 400):
        for byte in (offset, offset + 7):
            yield trial(f"nonzero byte {byte}", 119, flips=(byte,))
    yield trial("owner before length", "IllegalOwner", size=455, flags=("foreign",))
    yield trial("owner before width", "IllegalOwner", flags=("foreign", "extra_byte"))
    yield trial("magic before width", 100, flips=(0,), flags=("extra_byte",))
    yield trial("magic before recipient", 100, flips=(0,), flags=("locked",))
    yield trial("recipient before width", BAD_DATA, flags=("locked", "extra_byte"))
    yield trial("width before status", BAD_INSTRUCTION, status=3, flags=("extra_byte",))
    yield trial("status before rent key", 101, status=0, flips=(176,))
    yield trial("rent key before balance", 111, flips=(207, 352))
    yield trial("balance before overflow", 119, flips=(400,), balance=MAX)


def market_data(case, dst):
    raw = bytearray(case.size)
    raw[:4] = b"MKTP"
    raw[4] = case.status
    raw[176:208] = bytes(dst)
    if "dirty" in case.flags:
        for start, end in ((5, 176), (208, 352), (384, 392), (408, 456)):
            raw[start:end] = b"\x93" * (end - start)
    return raw


def histories(image, reference):
    rows = lean_close.compare(image, reference, cases(), 26, market_data)
    require(len(rows) == 50 and len({r["case"] for r in rows}) == 50
            and len({(r["tx_sha256"], tuple(r["before"])) for r in rows}) == 50
            and sum(r["lean_error"] is None for r in rows) == 7, "incomplete market close suite")
    return rows


def measure(port):
    lean.check_port(port)
    reference = (port / "lean_core" / "fixtures" / "core-54c7ebe.elf").read_bytes()
    image, report = build()
    rows = histories(image, reference)
    lean.check_port(port)
    return dict(core=lean.CORE, port=lean.PORT, lean_sha256=lean.LEAN_SHA,
                effect=report["handlers"][0]["fixed_close"], rootbit_sha256=report["elf_sha256"],
                rootbit_bytes=len(image), rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=Path, required=True)
    print(json.dumps(measure(parser.parse_args().port.resolve()), indent=2))
