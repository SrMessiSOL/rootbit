"""Static code and executed instruction families on matched signed ledger ELFs.

Run in the reserve job after reuse_ledger. See ../SIZE_ATTRIBUTION.md.
"""
import ast
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from scale.matrix.division_profile import Image
from scale.matrix.word_ledger import PINS, ROOT, digest, ledger, replay
from tests import test_frame_examples as examples


def family(op, regs, off, imm):
    if op in (0x79, 0x71, 0x69, 0x61):
        return "frame load" if regs >> 4 == 10 else "other load"
    if op in (0x7b, 0x73, 0x6b, 0x63, 0x72, 0x7a, 0x6a, 0x62):
        return "frame store" if regs & 15 == 10 else "other store"
    if op == 0x18:
        return "wide literal"
    if op in (0x85, 0x95):
        return "call or exit"
    if op & 7 in (5, 6):
        return "branch"
    if op & 7 in (4, 7):
        return {2: "multiply", 3: "divide or modulo", 9: "divide or modulo",
                6: "shift", 7: "shift", 12: "shift", 11: "move",
                0: "add or subtract", 1: "add or subtract"}.get(op >> 4, "other ALU")
    return "other"


def repeated(image, width=6):
    pcs = list(image.code)
    spans = defaultdict(list)
    for i in range(len(pcs) - width + 1):
        end = pcs[i+width] if i+width < len(pcs) else len(image.text) // 8
        spans[image.text[8*pcs[i]:8*end]].append((i, pcs[i]))
    occupied, windows = set(), []
    for raw, starts in spans.items():
        chosen, slots = [], set()
        for index, pc in starts:
            group = set(range(index, index + width))
            if group.isdisjoint(occupied) and group.isdisjoint(slots):
                chosen.append(pc)
                slots.update(group)
        if len(chosen) >= 2:
            occupied.update(slots)
            windows.append(dict(bytes=len(raw), pcs=chosen, hex=raw.hex()))
    extra = sum(w["bytes"] * (len(w["pcs"]) - 1) for w in windows)
    return dict(width=width, extra_bytes=extra, windows=windows)


def analyze(raw, histories=None, cases=None, baseline=None):
    image = Image(raw)
    groups = defaultdict(list)
    sizes = Counter({"outside text": image.offset})
    for pc, words in image.code.items():
        key = family(*words)
        groups[key].append(pc)
        sizes[key] += 16 if words[0] == 0x18 else 8
    assert sum(sizes.values()) == len(raw)
    info = dict(sha256=digest(raw), elf_bytes=len(raw), text_bytes=len(image.text),
                categories=sizes, repetitions=repeated(image), pcs=groups)
    if histories is None:
        return info
    assert replay(raw, histories, cases) == baseline
    visits, hashes = {}, {}
    for key, pcs in groups.items():
        probe = image.insert(pcs)
        hashes[key] = digest(probe)
        measured = replay(probe, histories, cases)
        visits[key] = [b-a for a, b in zip(baseline, measured, strict=True)]
        assert min(visits[key]) >= 0
    assert [sum(row) for row in zip(*visits.values(), strict=True)] == baseline
    return dict(info, visits=visits, probe_sha256=hashes, cu=baseline)


def sum_control(source, selected):
    """Replace isolated calls in checked assignment expressions, preserving operands."""
    lines = source.splitlines(keepends=True)
    locations = [i for i, line in enumerate(lines) if "mul_div_floor(" in line]
    assert selected <= set(range(len(locations)))
    for index in selected:
        i = locations[index]
        line = lines[i]
        start = line.index("mul_div_floor(")
        rhs = line[line.index("=")+1:].strip()
        call, = [n for n in ast.walk(ast.parse(rhs, mode="eval"))
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and n.func.id == "mul_div_floor"]
        assert len(call.args) in (3, 4) and not call.keywords
        expr = ast.get_source_segment(rhs, call)
        add = " + ".join("(" + ast.get_source_segment(rhs, a) + ")" for a in call.args)
        assert line[start:].startswith(expr)
        lines[i] = line[:start] + "(" + add + ")" + line[start+len(expr):]
    return "".join(lines)


# Matched Rust fixture only. quote receives the 129-bit denominator sum.
# All operands are nonnegative. Any carry above 128 bits rejects the sum.
SUM_HELPER = """
#[inline(always)]
fn checked_sum(x: u64, y: Pair, den: Wide) -> Result<Pair, u64> {
    let a = sum(Pair(x, 0), y);
    let b = sum(Pair(a.0, a.1), Pair(den.0, den.1));
    if (a.2 | b.2 | den.2) != 0 { return Err(ARITH); }
    Ok(Pair(b.0, b.1))
}
"""


def rust_control(source, selected):
    calls = list(re.finditer(r"\bquote\((supply|amount),", source))
    assert [m[1] for m in calls] == ["supply", "amount", "amount"]
    for match in reversed(calls):
        if int(match[1] == "amount") in selected:
            i = match.start()
            source = source[:i] + "checked_sum" + source[i+len("quote"):]
    return source + SUM_HELPER if selected else source


def rust_build(source):
    platform = Path(os.environ["RUNNER_TEMP"]) / "platform"
    llvm = platform / "llvm/bin"
    flags = ["--edition=2021", "--target", "sbpfv3-solana-solana", "--crate-type", "cdylib",
             "-C", "opt-level=3", "-C", "panic=abort", "-C", "lto=fat",
             "-C", "codegen-units=1", "-C", f"linker={llvm / 'ld.lld'}"]
    with TemporaryDirectory() as tmp:
        (Path(tmp) / "reserve.rs").write_bytes(source.encode())
        env = dict(os.environ, PATH=f"{llvm}:{platform / 'rust/bin'}:{os.environ['PATH']}")
        subprocess.run([platform / "rust/bin/rustc", *flags, "reserve.rs", "-o", "raw.so"],
                       cwd=tmp, env=env, check=True)
        subprocess.run([llvm / "llvm-objcopy", "--strip-sections", "raw.so", "reserve.so"],
                       cwd=tmp, env=env, check=True)
        return (Path(tmp) / "reserve.so").read_bytes()


def receipt(source, raw):
    return dict(source_sha256=digest(source.encode()), sha256=digest(raw), elf_bytes=len(raw))


def sensitivity(source, peer, flags, baseline, rust):
    assert source.count("mul_div_floor(") == 2
    rows = {}
    for name, sites in (("original", set()), ("rate", {0}), ("output", {1}), ("both", {0, 1})):
        root_text = sum_control(source, sites)
        rust_text = rust_control(peer, sites)
        root_raw = ledger.bundle([(0, root_text)], **flags)
        rust_raw = rust_build(rust_text)
        if not sites:
            assert root_raw == baseline and rust_raw == rust
        rows[name] = dict(rootbit=receipt(root_text, root_raw), rust=receipt(rust_text, rust_raw),
                          gap=len(root_raw)-len(rust_raw))
    differences = {name: rows["original"]["gap"]-r["gap"] for name, r in rows.items()}
    return dict(builds=rows, reduction=differences,
                interaction=differences["both"]-differences["rate"]-differences["output"])


def independent(source, tag, data):
    expected = data["builds"]["reuse"]
    flags = expected["options"]
    assert source.count("mul_div_floor(") == 1
    assert digest(source.encode()) == data["source_sha256"] and len(data["cases"]) == 74
    raw = ledger.bundle([(tag, source)], **flags)
    assert digest(raw) == expected["sha256"]
    control = sum_control(source, {0})
    other = ledger.bundle([(tag, control)], **flags)
    return dict(original=analyze(raw), sum_only=receipt(control, other),
                difference=len(raw)-len(other))


def summary(images, controls, others, slower):
    a, b = images["rootbit"], images["rust"]
    print("\n### Physical ELF bytes and dynamic visits over the 48 original transactions\n")
    print("| Family | Rootbit B | Rust B | Gap B | Rootbit visits | Rust visits |")
    print("|---|---:|---:|---:|---:|---:|")
    for key in sorted(a["categories"].keys() | b["categories"].keys()):
        x, y = (row["categories"][key] for row in (a, b))
        n, m = (sum(row["visits"].get(key, ())) for row in (a, b))
        print(f"| {key} | {x} | {y} | {x-y} | {n} | {m} |")
    for name, row in images.items():
        print(name, "ELF", row["elf_bytes"], "text", row["text_bytes"],
              "extra bytes in repeated six-instruction windows", row["repetitions"]["extra_bytes"],
              "CU", sum(row["cu"]))
    print("Rootbit with only word quotients disabled", slower["elf_bytes"], "bytes",
          sum(slower["cu"]), "CU")
    print("\n### Synthetic sums replacing selected ratios, compile only\n")
    print("| Replaced | Rootbit B | Rust B | Gap B | Gap reduction B |")
    print("|---|---:|---:|---:|---:|")
    for name, row in controls["builds"].items():
        x, y = (row[key]["elf_bytes"] for key in ("rootbit", "rust"))
        print(f"| {name} | {x} | {y} | {row['gap']} | {controls['reduction'][name]} |")
    print("\nInteraction in gap reduction", controls["interaction"], "bytes")
    for name, row in others.items():
        print(name, "original", row["original"]["elf_bytes"], "sum", row["sum_only"]["elf_bytes"],
              "difference", row["difference"])


def main(out):
    if not __debug__:
        raise RuntimeError("receipt and size checks require assertions")
    word = json.loads((out / "word-ledger.json").read_bytes())
    reuse = json.loads((out / "reuse-ledger.json").read_bytes())
    assert word["word_revision"] == reuse["revision"] == os.environ["HARNESS"]
    assert Path(ledger.bundle.__code__.co_filename).resolve().is_relative_to(ROOT)
    programs = reuse["programs"]
    reserve = programs["reserve"]
    source = Path(ledger.__file__).with_suffix(".root").read_bytes().decode()
    peer = Path(__file__).with_name("reserve.rs").read_bytes().decode()
    assert digest(source.encode()) == word["rootbit_source"] == reserve["source_sha256"]
    assert digest(peer.encode()) == word["rust_source"]
    raw = (out / "bounded_reuse.so").read_bytes()
    rust = (out / "reserve.so").read_bytes()
    info = reserve["builds"]["reuse"]
    assert digest(raw) == info["sha256"] and len(raw) == info["elf_bytes"] == 19128
    assert digest(rust) == PINS["rust"] and len(rust) == 8512
    flags = info["options"]
    assert flags["word_quotients"] and flags["source_reuse"]
    rows = word["cases"]
    assert len(rows) == 48 and sum(r["error"] is None for r in rows) == 19
    histories = list(ledger.histories(word["max_batch"]))
    costs = [r["reuse_cu"] for r in reserve["cases"]]
    rust_costs = [r["cu"]["rust"] for r in rows]
    assert sum(costs) == 135003 and sum(rust_costs) == 332220
    images = dict(rootbit=analyze(raw, histories, rows, costs),
                  rust=analyze(rust, histories, rows, rust_costs))
    assert images["rust"]["text_bytes"] == word["static"]["rust"]["text_bytes"]
    assert images["rootbit"]["text_bytes"] == info["text_bytes"]
    assert sum(images["rootbit"]["categories"][k] for k in ("frame load", "frame store")) == info["stack_bytes"]
    original = [(0, source)]
    bit_flags = dict(flags, word_quotients=False)
    bit_raw = ledger.bundle(original, **bit_flags)
    proof = ledger.check_bundle(original, bit_raw, records=True, reads=True, **bit_flags)
    assert proof["elf_sha256"] == digest(bit_raw)
    bits = dict(receipt(source, bit_raw), options=bit_flags, cu=replay(bit_raw, histories, rows))
    controls = sensitivity(source, peer, flags, raw, rust)
    others = {name: independent(text, tag, programs[name]) for name, tag, text in (
        ("vault_deposit", 7, examples.DEPOSIT), ("weighted_payout", 8, examples.PAYOUT))}
    report = dict(revision=reuse["revision"], inputs=[r["tx_sha256"] for r in rows],
                  implementations=images, original_options=flags, bit_division=bits,
                  compile_only_controls=controls, independent=others)
    (out / "size-attribution.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    summary(images, controls, others, bits)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
