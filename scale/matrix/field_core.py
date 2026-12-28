"""Compare current codegen to frozen Core, then change only field_ranges."""
import csv
from hashlib import sha256
from pathlib import Path
import sys
import unittest


CURRENT_SHA = "b8842af5da9675df525a3380aab39e301c2a354434e3e4bda0d6fb630f099fcc"
FIELD_SHA = "2998c463e17fa00194fa42dfdb99fa4337bc9795e20174fcb13d91241de031aa"


def main(port, report):
    if not __debug__:
        raise RuntimeError("enable assertions for signed account checks")
    sys.path.insert(0, str(port.resolve() / "lean_core"))
    import integrated as core

    assert Path(sys.modules["rb.dispatch"].__file__).resolve() == Path(__file__).resolve().parents[2] / "rb/dispatch.py"
    frozen = (report / "core.elf").read_bytes()
    assert sha256(frozen).hexdigest() == core.ELF_SHA
    current = compare(core, report, frozen, "current", CURRENT_SHA, False)
    fields = compare(core, report, current, "field", FIELD_SHA, True)
    compare_initialization(core, report, frozen, current, fields)


def compare(core, report, baseline, name, expected, field_ranges):
    routes, options = core.plan()
    assert not options.get("field_ranges")
    options["field_ranges"] = field_ranges
    image = core.check.bundle(routes, **options)
    checked = core.check.check_bundle(routes, image, reads=True, direct_fields=True,
                                      fixed_regions=True, **options)
    assert checked["elf_sha256"] == sha256(image).hexdigest() == expected, checked["elf_sha256"]
    assert sorted(t for h in checked["handlers"] for t in h["selectors"]) == sorted(t for t, _ in routes)
    core.inventory(checked["handlers"])
    for selector, public, stop in ((19, False, 992), (26, True, 544)):
        handler, = (h for h in checked["handlers"] if h["selectors"] == [selector])
        proof = handler["fixed_close"]
        assert proof["zero_range"] == [40, stop]
        assert proof["public_refund"] == public and proof["recipient_signer"] != public
        assert proof["credit_range"] == [72, 80]
        assert proof["authority_offset"] == (264 if public else 128)
    print("\n###", "Field ranges versus current" if field_ranges else "Current versus frozen", "Core\n")
    print("Baseline and candidate bytes", len(baseline), len(image))
    print("Candidate SHA256", checked["elf_sha256"], flush=True)
    assert len(image) <= len(baseline)

    reference = core.check.reference(core.HERE / "fixtures/core-54c7ebe.elf")
    suites = (core.matcher_cases.check_matcher(reference, image, baseline=baseline),
              core.matcher_cases.check_matcher(reference, image, bulk=True, baseline=baseline),
              core.matcher_book_cases.check_book(reference, image, baseline=baseline),
              core.matcher_scale.compare(image, reference, baseline=baseline))
    assert [len(s["costs"]) for s in suites] == [71, 39, 57, 760]
    assert [tuple(s[k] for k in ("total", "success", "failed", "cpis")) for s in suites] == [
        (71, 38, 33, 73), (39, 33, 6, 87), (57, 47, 10, 96), (760, 552, 208, 1424)]
    economic_regressions(core, image, reference, expected)
    history = []
    _, covered = core.economic_path(image, reference, baseline=baseline, costs=history)
    assert covered == core.SELECTORS and len(history) == 84
    groups = [("Historical matcher", [r for s in suites[:3] for r in s["costs"]]),
              ("Matcher v0", suites[3]["costs"]), ("Continuous Core", history)]
    assert all(row[5] is not None for _, cases in groups for row in cases)
    core.compare_costs(groups, report / f"{name}-core.csv")
    with (report / f"{name}-core.elf").open("xb") as out:
        out.write(image)
    return image


def economic_regressions(core, image, reference, expected):
    """Exercise each new image against the same pinned economic and sparse-slot oracles."""
    from test_matcher_slots import SparseBooks

    core.summary("Takeover", core.takeover_cases.verify_takeover(image, reference), 126, 60)
    rows = core.lean_close.histories(image, reference) + core.lean_market.histories(image, reference)
    assert len(rows) == 95 and all(r["rootbit_error"] == r["lean_error"] for r in rows)
    core.summary("Closures", [(r["case"], r["lean_error"], r["rootbit_cu"], r["lean_cu"])
                              for r in rows], 95, 13)
    core.summary("Settlement", core.settlement_cases.compare(image, reference), 55, 39)
    core.summary("Economic variants", core.settlement_cases.compare_variants(image, reference), 384, 227)
    core.check.run_sample([image, reference], strict=True, limits=core.trading)

    # The upstream setup pins only its historical ELF. Keep the same test
    # methods and bank configuration with a separate immutable pin per build.
    class CandidateBooks(SparseBooks):
        @classmethod
        def setUpClass(cls):
            assert sha256(image).hexdigest() == expected
            cls.ms = ms = core.matcher_scale
            cls.banks = []
            oracle = ms.responder(True)
            for binary in (reference, image):
                bank = ms.LiteSVM().with_transaction_history(0)
                bank.warp_to_slot(ms.SLOT)
                bank.airdrop(ms.PAYER.pubkey(), 10**9)
                bank.add_program(ms.PID, binary)
                bank.add_program(ms.QUOTE, oracle)
                cls.banks.append(bank)

    tests = unittest.defaultTestLoader.loadTestsFromTestCase(CandidateBooks)
    result = unittest.TextTestRunner().run(tests)
    assert result.wasSuccessful() and not result.skipped and result.testsRun == 5


def compare_initialization(core, report, *images):
    """Check signed creation, CPI effects, errors and individual CU with the same Lean oracle."""
    cases = [core.init_dex.measure(image, precedence=True) for image in images]
    assert all(len(rows) == 106 and sum(r["error"] is None for r in rows) == 10 for rows in cases)
    with (report / "init-dex.csv").open("x", newline="", encoding="utf8") as out:
        writer = csv.writer(out)
        writer.writerow(("case", "tx_sha256", "error", "lean_cu", "frozen_cu", "current_cu", "field_cu"))
        for a, b, c in zip(*cases, strict=True):
            costs = [r["rootbit_cu"] for r in (a, b, c)]
            assert a == dict(b, rootbit_cu=costs[0]) == dict(c, rootbit_cu=costs[0])
            assert costs[0] >= costs[1] >= costs[2], (a["name"], costs)
            writer.writerow((a["name"], a["tx_sha256"], a["error"], a["lean_cu"], *costs))
    print("InitDex, 106 cases. CU for frozen, current and field ranges",
          [sum(r["rootbit_cu"] for r in rows) for rows in cases])


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
