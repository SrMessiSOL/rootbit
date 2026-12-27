"""Review a local linked image against an explicit per-selector write contract."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from rb import ir
from rb.dispatch import bundle
from rb.language import Program
from .check_bundle import check_bundle
from .check_writes import require


OPTIONS = {"register_alloc", "compact_math", "compact_scan", "compact_predicates", "signed_word",
           "reuse_literals", "word_proofs", "prefix_loops", "packed_loads", "wide_ratio"}


def unique(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, f"duplicate key {name}")
        result[name] = value
    return result


def recipe(path):
    doc = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    require(isinstance(doc, dict) and doc.keys() <= {"routes", "dispatch_order", "options"}
            and isinstance(doc.get("routes"), list) and doc["routes"], "expected routes")
    routes, claims = [], {}
    for item in doc["routes"]:
        require(isinstance(item, dict) and set(item) in ({"tag", "file", "fields"}, {"tag", "file", "close"}),
                "expected tag, file and either fields or close")
        tag = item["tag"]
        require(type(tag) is int and 0 <= tag <= 255 and tag not in claims, "invalid or duplicate tag")
        require(isinstance(item["file"], str) and item["file"], "expected a source file")
        text = (path.parent / item["file"]).read_text(encoding="utf-8")
        routes.append((tag, text))
        claims[tag] = item
    options = dict(decode_first=True, typed_ranges=True, register_alloc=True)
    selected = doc.get("options", {})
    require(isinstance(selected, dict) and selected.keys() <= OPTIONS
            and all(type(v) is bool for v in selected.values()), "invalid effects options")
    options.update(selected)
    if "dispatch_order" in doc:
        require(isinstance(doc["dispatch_order"], list), "expected a selector order")
        options["dispatch_order"] = doc["dispatch_order"]
    return routes, options, claims


def check_contract(text, claim, handler, options=None):
    options = options or {}
    blob, typed = ir.encode_typed(text, compact_predicates=options.get("compact_predicates", False),
                                  signed_word=options.get("signed_word", False))
    require(typed and typed.analysis.entry and not typed.analysis.fallback
            and sha256(blob).hexdigest() == handler["ir_sha256"], "expected exact checked IR")
    # A grow prologue can write before the first statement. Restrict the
    # allowed syntax independently of the evidence for individual sites.
    require(not any("grow" in a.flags for a in Program(blob).accounts.values()),
            "unsupported growth effect")
    allowed = {"let", "var", "require", "if", "else", "end", "for", "done", "break", "log64", "accept"}
    allowed.update({"close"} if "close" in claim else {"store", "store64"})
    entry = typed.analysis.entry
    require(all(s.op in allowed for s in entry.statements), "unsupported statement or write")
    close = handler["fixed_close"]
    fields = handler["assignments"]
    sites = handler["sites"]
    if "close" in claim:
        expected = claim["close"]
        names = ("account", "recipient", "authority", "public_refund", "recipient_signer")
        require(close and not sites and not fields and isinstance(expected, dict)
                and all(type(expected.get(k)) is bool for k in names[-2:])
                and expected == {k: close[k] for k in names}, "close policy mismatch")
    else:
        require(not close and [pc for f in fields for pc in f["pcs"]] == [s["pc"] for s in sites]
                and len(sites) == sum(s.op == "store64" for s in entry.statements),
                "unclaimed or missing record write")
        direct = handler.get("direct_fields") or []
        variables = {s.target for s in entry.statements if s.op == "var"}
        require(len(direct) == sum(s.op == "store" and s.target not in variables for s in entry.statements),
                "unclaimed or unsupported fixed assignment")
        fields = sorted([*direct, *fields], key=lambda f: f["pcs"][0])
        require(fields, "no checked assignments")
        actual = []
        for f in fields:
            role = f['account']
            if "record" not in f:
                actual.append(f"{role}.{f['field']}")
                continue
            base = f"{role}.{f['region']}" if "region" in f else f"tail({role})"
            actual.append(f"{base}[].{f['field']}")
        require(claim["fields"] == actual, "record field order or target mismatch")
    return dict(tag=claim["tag"], ir_sha256=handler["ir_sha256"], assignments=fields, close=close)


def review(path, against=None):
    routes, options, claims = recipe(path)
    image = against.read_bytes() if against else bundle(routes, **options)
    report = check_bundle(routes, image, reads=True, records=True, fixed_regions=True,
                          direct_fields=True, **options)
    by_tag = {tag: h for h in report["handlers"] for tag in h["selectors"]}
    require(by_tag.keys() == claims.keys(), "incomplete selector evidence")
    effects = [check_contract(text, claims[tag], by_tag[tag], options) for tag, text in routes]
    return image, dict(status="checked", scope=report["scope"], elf_bytes=len(image),
                       elf_sha256=report["elf_sha256"], effects=effects, options=options,
                       limits="Local write sites only. Assumes valid ABI, pointers, stack, syscalls "
                              "and sufficient compute. Business rules and rollback require execution tests.")


def run(argv):
    parser = argparse.ArgumentParser(prog="rootbit effects", description=__doc__, allow_abbrev=False)
    parser.add_argument("recipe", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--against", type=Path, help="inspect an existing linked ELF")
    mode.add_argument("-o", type=Path, help="create a new ELF only after all checks pass")
    args = parser.parse_args(argv)
    try:
        image, report = review(args.recipe, args.against)
        data = json.dumps(report, indent=2)
        if args.o:
            with args.o.open("xb") as out:
                out.write(image)
    except (ValueError, OSError, KeyError, TypeError, IndexError, SyntaxError, ImportError) as exc:
        print(json.dumps(dict(status="inconclusive", reason=str(exc))))
        raise SystemExit(1) from exc
    print(data)
