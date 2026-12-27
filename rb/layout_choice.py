"""Opt-in measured choice among existing inline and outlined link policies."""
from hashlib import sha256

from .dispatch import bundle
from .language import check


class UnverifiedLayout(ValueError):
    """The required proof does not cover this image. Do not execute it."""


def _profile(rows):
    ids, receipts, units = [], [], []
    seen = set()
    for row in rows:
        check(isinstance(row, (tuple, list)) and len(row) == 3, "expected case, receipt, CU")
        case, receipt, cu = row
        check(isinstance(case, str) and case.strip() and case not in seen,
              "expected unique nonempty case IDs")
        check(type(cu) is int and cu > 0, "expected positive integer CU")
        check(receipt is not None, "missing execution receipt")
        seen.add(case)
        ids.append(case)
        receipts.append(receipt)
        units.append(cu)
    check(ids, "empty layout profile")
    return ids, receipts, units


def choose_layout(routes, evaluate, *, max_extra_cu=0, consider_nested=False, **options):
    """Return exact bytes and JSON-ready evidence. evaluate(image, **link_options)
    verifies the image and yields ordered (case_id, receipt, CU) triples.
    """
    check(type(max_extra_cu) is int and max_extra_cu >= 0, "invalid CU allowance")
    check(type(consider_nested) is bool and (not consider_nested or options.get("typed_ranges")),
          "nested choice requires typed ranges")
    check(not options.keys() & {"outline", "repeats", "nested", "match_by_content", "_trace", "_layout"}
          and options.get("share", True) is True, "conflicting layout policy")
    routes = list(routes)
    cache, candidates = {}, []
    best, selected = None, None
    policies = [("inline", False, False), ("shared", True, False), ("repeated", True, True)]
    if consider_nested:
        policies.append(("nested", True, False))
    for name, outline, repeats in policies:
        policy = dict(options, outline=outline, repeats=repeats)
        if name == "nested":
            policy["nested"] = True
        image = bundle(routes, **policy)
        if image not in cache:
            try:
                cache[image] = _profile(evaluate(image, **policy))
            except UnverifiedLayout as exc:
                if name == "inline":
                    raise
                cache[image] = str(exc) or "missing proof"
        if isinstance(cache[image], str):
            candidates.append(dict(name=name, bytes=len(image), sha256=sha256(image).hexdigest(),
                                   eligible=False, reason=cache[image]))
            continue
        ids, receipts, units = cache[image]
        if name == "inline":
            cases, expected, baseline = ids, receipts, units
        check(cases == ids, "missing or reordered layout cases")
        check(expected == receipts, "layout receipt mismatch")
        deltas = [a-b for a, b in zip(units, baseline, strict=True)]
        increase = max(0, max(deltas))
        eligible = increase <= max_extra_cu
        candidates.append(dict(name=name, bytes=len(image), sha256=sha256(image).hexdigest(),
                               cu=units, slower=sum(d > 0 for d in deltas),
                               max_increase=increase, eligible=eligible))
        rank = len(image), increase, sum(units)
        if eligible and (best is None or rank < best):
            best, selected, result = rank, name, image
    return result, dict(selected=selected, max_extra_cu=max_extra_cu,
                        candidates=candidates, cases=cases)
