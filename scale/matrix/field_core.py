"""Change only field_ranges on the pinned integrated Core workload."""
from hashlib import sha256
from pathlib import Path
import sys


def main(port, report):
    if not __debug__:
        raise RuntimeError("enable assertions for signed account checks")
    sys.path.insert(0, str(port.resolve() / "lean_core"))
    import integrated as core

    baseline = (report / "core.elf").read_bytes()
    assert sha256(baseline).hexdigest() == core.ELF_SHA
    routes, options = core.plan()
    assert not options.get("field_ranges")
    options["field_ranges"] = True
    image = core.check.bundle(routes, **options)
    checked = core.check.check_bundle(routes, image, reads=True, direct_fields=True,
                                      fixed_regions=True, **options)
    assert checked["elf_sha256"] == sha256(image).hexdigest()
    assert sorted(t for h in checked["handlers"] for t in h["selectors"]) == sorted(t for t, _ in routes)
    core.inventory(checked["handlers"])
    print("\n### Field ranges on integrated Core\n")
    print("Baseline and candidate bytes", len(baseline), len(image))
    print("Candidate SHA256", checked["elf_sha256"], flush=True)
    assert len(image) <= len(baseline)

    reference = core.check.reference(core.HERE / "fixtures/core-54c7ebe.elf")
    suites = (core.matcher_cases.check_matcher(reference, image, baseline=baseline),
              core.matcher_cases.check_matcher(reference, image, bulk=True, baseline=baseline),
              core.matcher_book_cases.check_book(reference, image, baseline=baseline),
              core.matcher_scale.compare(image, reference, baseline=baseline))
    assert [len(s["costs"]) for s in suites] == [71, 39, 57, 760]
    history = []
    _, covered = core.economic_path(image, reference, baseline=baseline, costs=history)
    assert covered == core.SELECTORS and len(history) == 84
    groups = [("Historical matcher", [r for s in suites[:3] for r in s["costs"]]),
              ("Matcher v0", suites[3]["costs"]), ("Continuous Core", history)]
    assert all(row[5] is not None for _, cases in groups for row in cases)
    core.compare_costs(groups, report / "field-core.csv")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
