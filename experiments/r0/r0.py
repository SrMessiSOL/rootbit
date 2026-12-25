"""Off-chain R0 evaluator. Standard library only. No compiler imports."""
import json
from pathlib import Path
import re
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
    return dict(pairs)


def shape(obj, keys):
    require(type(obj) is dict and set(obj) == set(keys.split()), "unexpected fields")


def blob(value):
    require(type(value) is str and re.fullmatch("(?:[0-9a-f]{2})*", value), "invalid bytes")
    return bytes.fromhex(value)


def load(text):
    doc = json.loads(text, object_pairs_hook=unique, parse_constant=lambda x: require(False, x))
    shape(doc, "format cases")
    require(doc["format"] == "rootbit.r0.1", "unsupported format")
    rows = doc["cases"]
    require(type(rows) is list and rows, "empty corpus")
    seen = set()
    for c in rows:
        shape(c, "id profile initial tx expect")
        i = c["id"]
        require(type(i) is str and i and i not in seen, "invalid id")
        seen.add(i)
        require(type(c["profile"]) is str and type(c["expect"]) is dict, "profile/expect")
        shape(c["initial"], "owner data")
        require(c["initial"]["owner"] in ("P", "B"), "owner")
        blob(c["initial"]["data"])
        require(type(c["tx"]) is list and c["tx"], "empty tx")
        for ix in c["tx"]:
            shape(ix, "roles signer writable data")
            blob(ix["data"])
            roles = ix["roles"]
            require(type(roles) is list and all(k in ("A", "B", "S") for k in roles), "roles")
            for flag in ("signer", "writable"):
                keys = ix[flag]
                require(type(keys) is list and all(k in roles for k in keys)
                        and len(keys) == len(set(keys)), "invalid privilege")
            if len(roles) == {"main-counter": 1, "native-quota": 2}.get(c["profile"]):
                require(roles[0] == "S", "wrong state role")
    return rows


KEY = {name: bytes([i])*32 for i, name in enumerate("SAB", 1)}
# A manifest supplies lazy checks, argument offset and ordered field updates.
# Check predicates receive (instruction, data, state, owner).
COUNTER = ([
    ("Roles.Count", 1, lambda i, d, s, o: len(i["roles"]) == 1),
    ("State.Signer", 3, lambda i, d, s, o: "S" in i["signer"]),
    ("State.Write", 4, lambda i, d, s, o: "S" in i["writable"]),
    ("State.Length", 6, lambda i, d, s, o: len(s) == 8),
    ("Args.Length", 8, lambda i, d, s, o: len(d) == 8),
    ("State.Owner", 9, lambda i, d, s, o: o == "P"),
], 0, 13, [("value", 0, 1, "Body.Add", 11)], 0)

QUOTA = ([
    ("Dispatch.Short", None, lambda i, d, s, o: len(d) >= 8),
    ("Dispatch.Unknown", None, lambda i, d, s, o: d[:8] == b"CONSUME1"),
    ("Args.Length", None, lambda i, d, s, o: len(d) == 16),
    ("Roles.Count", None, lambda i, d, s, o: len(i["roles"]) == 2),
    ("Alias", None, lambda i, d, s, o: i["roles"][1] != "S"),
    ("State.Write", None, lambda i, d, s, o: "S" in i["writable"]),
    ("State.Owner", None, lambda i, d, s, o: o == "P"),
    ("State.Short", None, lambda i, d, s, o: len(s) >= 8),
    ("State.Tag", None, lambda i, d, s, o: s[:8] == b"QUOTA001"),
    ("State.VersionShort", None, lambda i, d, s, o: len(s) >= 10),
    ("State.Version", None, lambda i, d, s, o: s[8:10] == bytes([1, 0])),
    ("State.Length", None, lambda i, d, s, o: len(s) == 58),
    ("Actor.Signer", None, lambda i, d, s, o: i["roles"][1] in i["signer"]),
    ("Relation.Authority", None, lambda i, d, s, o: s[10:42] == KEY[i["roles"][1]]),
], 8, None, [("available", 42, -1, "Body.Debit", None),
             ("used", 50, 1, "Body.Credit", None)], None)

PROFILES = {"main-counter": COUNTER, "native-quota": QUOTA}


class Reject(Exception):
    """A modeled runtime rejection, distinct from unsupported input."""


def evaluate(profile, initial, tx, *, program=None):
    state = bytearray(blob(initial["data"]))
    writes = []
    result = dict(outcome="Unsupported", index=None, site=None, status=None,
                  data=initial["data"], writes=writes)
    if program is not None:
        for i, item in enumerate(tx):
            try:
                program.step(item, blob(item["data"]), state, initial["owner"], writes, i)
            except Reject as err:
                site, status = err.args
                return dict(result, outcome="Fail", index=i, site=site, status=status)
        return dict(result, outcome="Return", data=state.hex(), status=0)
    if profile not in PROFILES:
        return result
    checks, base, zero, updates, success = PROFILES[profile]
    for index, ix in enumerate(tx):
        data = blob(ix["data"])
        for site, status, predicate in checks:
            if not predicate(ix, data, state, initial["owner"]):
                return dict(result, outcome="Fail", index=index, site=site, status=status)
        amount = int.from_bytes(data[base:], "little")
        if amount == 0:
            return dict(result, outcome="Fail", index=index, site="Body.Zero", status=zero)
        for field, offset, sign, site, status in updates:
            old = int.from_bytes(state[offset:offset+8], "little")
            new = old + sign*amount
            if not 0 <= new < 2**64:
                return dict(result, outcome="Fail", index=index, site=site, status=status)
            state[offset:offset+8] = new.to_bytes(8, "little")
            writes.append([index, field, str(old), str(new)])
    return dict(result, outcome="Return", data=state.hex(), status=success)


def run(c):
    return dict(id=c["id"], **evaluate(c["profile"], c["initial"], c["tx"]))


if __name__ == "__main__":
    print(json.dumps([run(c) for c in load(Path(sys.argv[1]).read_text("utf8"))]))
