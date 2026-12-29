"""Replay the historical V16 control independently of the 50 current workloads."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys


PORT = "2f77744dd54f8b11ef3b79c36e434d5adb8b5179"
CONTROL = "89dacb4608474fa60f6a656ea8496f8e653a71d72231e429f878f83d0191bbb4"


def check_checkout(port):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(port), *args], text=True).strip()

    if (Path(git("rev-parse", "--show-toplevel")).resolve() != port
            or git("rev-parse", "HEAD") != PORT
            or git("status", "--porcelain=v1", "--untracked-files=all")):
        raise ValueError(f"expected a clean percolator-rootbit checkout at {PORT}")


def local_deploy(image):
    """Exercise the pinned loader with exact capacity in a new, isolated VM."""
    from contextlib import redirect_stdout
    from io import StringIO
    from tempfile import TemporaryDirectory
    from check_local_deploy import deploy

    log = StringIO()
    with TemporaryDirectory() as scratch, redirect_stdout(log):
        elf = Path(scratch) / "economic.so"
        elf.write_bytes(image)
        deploy(elf)
    fields = dict(token.split("=", 1) for token in log.getvalue().split() if "=" in token)
    assert fields.pop("sha256") == sha256(image).hexdigest()
    result = {key: int(value) for key, value in fields.items()}
    assert result["bytes"] == len(image)
    assert result["transactions"] == result["writes"] + 2
    assert result["rent"] == result["program"] + result["programdata"]
    assert result["debit"] == result["rent"] + result["fees"]
    return result


def inventory(routes, image, options):
    from check_write_frames import check_closure
    from tools.check_bundle import check_bundle

    report = check_bundle(routes, image, records=True, **options)
    sites = words = assignments = 0
    closures = []
    for handler in report["handlers"]:
        writes = handler["sites"]
        for site in writes:
            if site["kind"] == "close":
                check_closure(site)
                closures.append(handler["selectors"])
        pcs = [pc for field in handler["assignments"] for pc in field["pcs"]]
        assert len(pcs) == len(set(pcs))
        assert set(pcs) <= {s["pc"] for s in writes if s["kind"] == "word"}
        sites += len(writes)
        words += len(pcs)
        assignments += len(handler["assignments"])
    assert (sites, words, assignments, closures) == (471, 461, 325, [[8]])
    return dict(dynamic_sites=sites, member_words=words, assignments=assignments, close_tag=8)


def observe(label, control, ranged, scalar):
    """The relevant cost baseline for scalar changes already has ranges on."""
    if control[:-1] != ranged[:-1] or ranged[:-1] != scalar[:-1]:
        raise ValueError(f"V16 receipt mismatch in {label}")
    if scalar[-1] > ranged[-1]:
        raise ValueError(f"V16 scalar profile used more CU in {label}: {ranged[-1]} -> {scalar[-1]}")
    return ranged[-1], scalar[-1]


def replay(port, *, scalar_report=None):
    # The upstream script imports its own local modules and parses sys.argv.
    # Run only in a fresh process, with its offline Rust transcript checks enabled.
    check_checkout(port)
    os.environ["ROOTBIT_HOME"] = str(Path(__file__).resolve().parents[2])
    sys.dont_write_bytecode = True
    sys.argv = [sys.argv[0]]
    tests = port / "tests"
    sys.path.insert(0, str(tests))
    import check_economic as economic
    from rb.dispatch import bundle
    from tools.profile_elf import profile

    assert Path(economic.__file__).resolve() == tests / "check_economic.py"
    assert economic.IMAGE == CONTROL
    verification = dict(port_commit=PORT, rust_reference="frozen receipt digests")
    row = dict(series="historical-v16", name="Percolator V16", scope="V16 economic cycle, 31 of 50 tags",
               source=f"https://github.com/SrMessiSOL/percolator-rootbit/tree/{PORT}",
               path="tests/check_economic.py", cases=[], verification=verification)
    counts = Counter()
    same_key = set()
    scalar = dict(port=PORT, cases=[])

    class Paired(economic.Transcript):
        label = None
        historical = False

        def __init__(self, vm, recipe, reference_only):
            super().__init__(vm, recipe, reference_only)
            assert not reference_only and vm.original is None
            assert sha256(self.image).hexdigest() == CONTROL
            routes, options = recipe()
            assert len(set(tag for tag, _ in routes)) == 31
            policy = dict(options, typed_ranges=True)
            candidate = bundle(routes, **policy)
            for key, image, flags in (("base", self.image, options), ("test", candidate, policy)):
                row[key + "_bytes"] = len(image)
                row[key + "_profile"] = profile(image)
                row[key + "_sha256"] = sha256(image).hexdigest()
                print(key, len(image), row[key + "_sha256"], flush=True)
                verification[key] = inventory(routes, image, flags)
                row[key + "_deployment"] = local_deploy(image)
            if scalar_report is not None:
                flags = dict(policy, compact_predicates=True, signed_word=True, reuse_literals=True)
                optimized = bundle(routes, **flags)
                scalar.update(control_sha256=row["test_sha256"], control_bytes=len(candidate),
                              sha256=sha256(optimized).hexdigest(), elf_bytes=len(optimized),
                              verification=inventory(routes, optimized, flags))
                if len(optimized) > len(candidate):
                    raise ValueError("V16 scalar profile grew")
            execute = vm.execute

            def paired(image, *args, **kwargs):
                before = execute(image, *args, **kwargs)
                if image is self.image:
                    # Both runs start from the same account bytes in separate VMs.
                    after = execute(candidate, *args, **kwargs)
                    assert before[:-1] == after[:-1], ("receipt", counts["paired"], self.label)
                    counts["paired"] += 1
                    counts["slower"] += after[-1] > before[-1]
                    tx = sha256(before[2]).hexdigest()
                    if scalar_report is not None:
                        other = execute(optimized, *args, **kwargs)
                        base_cu, test_cu = observe((counts["paired"], self.label), before, after, other)
                        scalar["cases"].append(dict(primary=self.label is not None and not self.historical,
                                                   label=str(self.label), success=before[1] is None,
                                                   tx_sha256=tx, fee=before[3],
                                                   base_cu=base_cu, test_cu=test_cu))
                    if tx in economic.next_tags.SAME_KEY.values():
                        assert self.label is None and before[1] is not None
                        same_key.add(tx)
                    if self.label is not None:
                        if self.historical:
                            counts["historical"] += 1
                        else:
                            cases = row["cases"]
                            cases.append(dict(label=f"{len(cases) + 1:04d} {self.label}",
                                              success=before[1] is None, tx_sha256=tx, fee=before[3],
                                              base_cu=before[-1], test_cu=after[-1]))
                return before

            vm.execute = paired

        def run(self, label, *args, **kwargs):
            self.label = label
            try:
                return super().run(label, *args, **kwargs)
            finally:
                self.label = None

        def finish(self, expected, reference_only):
            super().finish(expected, reference_only)
            if expected == economic.portfolio_close.RUST:
                assert len(row["cases"]) == 2756
                self.historical = True

    # Keep observations and rotations outside the matched public denominator.
    # The pinned suite separately checks their expected divergent receipts.
    class Partial(economic.variable.Transcript):
        def run(self, label, *args, **kwargs):
            result = super().run(label, *args, **kwargs)
            # The pinned Rust controls commit on all three partial-hint inputs.
            if not kwargs["success"]:
                counts["partial"] += 1
            return result

    preflight = economic.limits.preflight

    def count_budget(vm, suite, disagreements):
        initial = counts["paired"]
        preflight(vm, suite, disagreements)
        verification["rust_budget_differences"] = len(disagreements)
        verification["budget_rechecks"] = counts["paired"] - initial

    economic.variable.Transcript = Partial
    economic.limits.preflight = count_budget
    economic.Transcript = Paired
    economic.main()
    assert len(row["cases"]) == 2756 and sum(c["success"] for c in row["cases"]) == 1800
    assert counts["historical"] == 281
    assert counts["partial"] == len(same_key) == 2
    verification.update(paired_receipts=counts["paired"], historical_receipts=counts["historical"],
                        slower_including_controls=counts["slower"],
                        rust_partial_observation_differences=counts["partial"],
                        rust_same_key_differences=len(same_key))
    # Fixed reference in the separately versioned port. Never label it a fresh run.
    archived = (port / "reports/LOCAL_DEPLOY.md").read_text(encoding="utf8")
    section = archived.split("## Previous reference builds", 1)[1]
    checksum = "8c1d180ec7a0a37edb07069615e33e26659998452c0cbc0f4f4e9b22351bc961"
    assert checksum in section
    numbers = [int(line.split("|")[-2].strip().replace(",", ""))
               for line in section.splitlines() if line.startswith("| ")
               and line.split("|")[-2].strip()[0].isdigit()]
    keys = ("bytes", "writes", "transactions", "buffer", "program", "programdata", "rent", "fees", "debit")
    row["rust_archive"] = dict(
        source=f"https://github.com/SrMessiSOL/percolator-rootbit/blob/{PORT}/reports/LOCAL_DEPLOY.md",
        sha256=checksum, **dict(zip(keys, numbers, strict=True)))
    check_checkout(port)
    if scalar_report is not None:
        save_scalars(scalar, scalar_report)
    return row


def save_scalars(report, directory):
    cases = report["cases"]
    main = [c for c in cases if c["primary"]]
    if len(cases) != 3743 or len(main) != 2756 or sum(c["success"] for c in main) != 1800:
        raise ValueError("incomplete V16 scalar comparison")
    lines = ["### V16 with independent scalar passes", "",
             "Ranges and register allocation remain enabled on both sides. The candidate adds "
             "compact predicates, signed words and literal reuse after selection. "
             "This extra replay keeps the frozen historical row intact.", "",
             f'ELF size changes from {report["control_bytes"]} to {report["elf_bytes"]} bytes.', "",
             "| Cohort | Cases | Control CU | Scalar CU | Cheaper | Slower |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for label, cohort in (("Success", [c for c in main if c["success"]]),
                          ("Rejection", [c for c in main if not c["success"]]),
                          ("Primary", main), ("Including controls", cases)):
        lines.append(f'| {label} | {len(cohort)} | {sum(c["base_cu"] for c in cohort)} | '
                     f'{sum(c["test_cu"] for c in cohort)} | '
                     f'{sum(c["test_cu"] < c["base_cu"] for c in cohort)} | '
                     f'{sum(c["test_cu"] > c["base_cu"] for c in cohort)} |')
    directory.mkdir(exist_ok=True, parents=True)
    (directory / "v16-scalars.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    (directory / "v16-scalars.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")


def main():
    if not __debug__:
        raise SystemExit("enable assertions for transcript and write verification")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scalar-report", type=Path)
    args = parser.parse_args()
    row = replay(args.port.resolve(), scalar_report=args.scalar_report)
    args.out.write_text(json.dumps(row, indent=2) + "\n", encoding="utf-8")
    print(row["verification"])


if __name__ == "__main__":
    main()
