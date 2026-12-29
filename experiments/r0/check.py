"""Corpus, malformed input and targeted mutation checks. No Solana dependencies."""
import copy
import json
from pathlib import Path
import sys
import r0


def check(cases):
    failures = [c["id"] for c in cases if r0.run(c) != c["expect"]]
    if failures or not cases:
        raise AssertionError(failures)
    altered = copy.deepcopy(cases)
    for i, row in enumerate(altered):
        row["expect"] = {}
        row["id"] = str(i)
    for a, b in zip(cases, altered):
        if dict(r0.run(a), id=b["id"]) != r0.run(b):
            raise AssertionError("id or expectation influenced evaluator")
    return len(cases)


def malformed(case):
    def bad(**patch):
        return json.dumps(dict(format="rootbit.r0.1", cases=[dict(case, **patch)]))
    ix = case["tx"][0]
    samples = [bad(tx=[dict(ix, data="f")]), bad(tx=[dict(ix, signer=["B"])]),
               bad(tx=[dict(ix, writable=["S","S"])]), bad(tx=[]),
               bad(initial=dict(owner="P", data=-1)), bad(extra=True),
               bad().replace('"format":', '"format":"x","format":', 1),
               json.dumps(dict(format="rootbit.r0.1", cases=[case, case]))]
    for sample in samples:
        try:
            r0.load(sample)
        except ValueError:
            continue
        raise AssertionError("invalid fixture accepted")
    return len(samples)


def mutations(cases):
    source = Path(r0.__file__).read_text("utf8")
    edits = {
        "reverse updates": ("in updates:", "in reversed(updates):"),
        "omit authority": ("s[10:42] == KEY[i[\"roles\"][1]]", "True"),
        "leak partial write": ("index=index, site=site, status=status)",
                               "index=index, site=site, status=status, data=state.hex())"),
        "restore instruction input": ("data = blob(ix[\"data\"])",
                                      "result['data'] = state.hex()\n        data = blob(ix[\"data\"])"),
        "require header": ("len(s) == 8)", "len(s) == 18)"),
    }
    detected = {}
    for label, (before, after) in edits.items():
        if before not in source:
            raise AssertionError("stale edit: " + label)
        # Only the trusted sibling module is transformed. Fixtures are always data.
        ns = {"__name__": "mutant"}
        exec(compile(source.replace(before, after), label, "exec"), ns)
        ids = [c["id"] for c in cases if ns["run"](c) != c["expect"]]
        if not ids:
            raise AssertionError("surviving mutation: " + label)
        detected[label] = ids
    return detected


if __name__ == "__main__":
    rows = r0.load(Path(sys.argv[1]).read_text("utf8"))
    print(json.dumps(dict(matches=check(rows), malformed=malformed(rows[0]),
                          detected=mutations(rows)), indent=2))
