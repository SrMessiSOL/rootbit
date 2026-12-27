"""Observable contracts for the 20 smallest single-account programs."""
from struct import pack

from scale.matrix.model import Case, Program


MAX = (1 << 64) - 1


def workload(number, name, stem, scope, message, state, vectors):
    """A tuple is the full post-state. An integer is the first error and implies rollback."""
    def case(label, args, before, expected):
        initial = pack("<" + state, *before)
        error = expected if isinstance(expected, int) else None
        after = initial if error is not None else pack("<" + state, *expected)
        return Case(label, pack("<" + message, *args), initial, after, error)

    cases = tuple(case(*v) for v in vectors)
    return Program(number, name, f"scale/matrix/simple/{stem}.root", scope, cases)


def programs():
    yield workload(1, "Counter", "counter", "Checked word addition", "Q", "Q", [
        ("zero step", (0,), (MAX,), (MAX,)),
        ("increment", (3,), (9,), (12,)),
        ("last step", (1,), (MAX-1,), (MAX,)),
        ("wrap", (1,), (MAX,), 11),
    ])
    yield workload(2, "Pause switch", "pause", "Two valid flag values", "B", "B", [
        ("pause", (1,), (0,), (1,)),
        ("resume", (0,), (1,), (0,)),
        ("idempotent", (1,), (1,), (1,)),
        ("invalid", (2,), (0,), 6101),
        ("all bits set", (255,), (1,), 6101),
    ])
    yield workload(3, "High score", "high_score", "Strict unsigned record", "I", "I", [
        ("first", (1,), (0,), (1,)),
        ("top bit", (2**31,), (2**31-1,), (2**31,)),
        ("maximum", (2**32-1,), (2**31,), (2**32-1,)),
        ("tie", (9,), (9,), 6102),
        ("lower", (0,), (2**32-1,), 6102),
    ])
    yield workload(4, "Registration", "registration", "One-time nonzero identifier", "Q", "Q", [
        ("lowest", (1,), (0,), (1,)),
        ("highest", (MAX,), (0,), (MAX,)),
        ("blank", (0,), (0,), 6104),
        ("already set", (9,), (9,), 6103),
        ("occupied before invalid", (0,), (9,), 6103),
    ])
    yield workload(5, "Compare and swap", "compare_swap", "Conditional word replacement", "2Q", "Q", [
        ("replace", (9, MAX), (9,), (MAX,)),
        ("clear", (MAX, 0), (MAX,), (0,)),
        ("unchanged", (5, 5), (5,), (5,)),
        ("stale", (0, 7), (1,), 6105),
    ])
    yield workload(6, "Palette", "palette", "Checked narrowing between packed neighbors", "H", "BBH", [
        (str(x), (x,), (171, 3, 65535), (171, x, 65535) if x < 256 else 11)
        for x in (0, 127, 255, 256, 65535)
    ])
    yield workload(7, "Clock", "clock", "Minutes since midnight", "BB", "H", [
        ("midnight", (0, 0), (55,), (0,)),
        ("midday", (12, 0), (0,), (720,)),
        ("last minute", (23, 59), (9,), (1439,)),
        ("bad minutes", (23, 60), (9,), 6107),
        ("hours first", (24, 60), (9,), 6106),
    ])
    yield workload(8, "Countdown", "countdown", "Positive turn consumption", "I", "I", [
        ("partial", (2,), (9,), (7,)),
        ("empty", (2**32-1,), (2**32-1,), (0,)),
        ("no turns", (0,), (0,), 6108),
        ("overdraw", (9,), (8,), 6109),
    ])
    yield workload(9, "Distance", "distance", "Absolute unsigned displacement", "Q", "2Q", [
        (f"{a} to {x}", (x,), (a, 9), (a, abs(a-x)) if x != a else 6110)
        for a, x in ((5, 2), (5, 5), (5, 7), (0, MAX), (MAX, 0))
    ])
    yield workload(10, "Duration", "duration", "Bounded seconds to milliseconds", "Q", "Q", [
        ("second", (1,), (77,), (1000,)),
        ("day", (86400,), (7,), (86400000,)),
        ("zero", (0,), (7,), 6111),
        ("over day", (86401,), (7,), 6112),
        ("guard before overflow", (MAX,), (7,), 6112),
    ])
    yield workload(11, "Grouping", "grouping", "Whole groups and remainder", "2Q", "2Q", [
        (f"{n} by {width}", (n, width), (9, 8), divmod(n, width) if width else 6113)
        for n, width in ((0, 4), (13, 3), (3, 7), (MAX, 1), (MAX, MAX), (MAX, 0))
    ])
    yield workload(12, "Clamp", "clamp", "Clip a value to a closed interval", "Q", "3Q", [
        (f"{low}-{high} value={x}", (x,), (low, high, 77),
         (low, high, min(max(low, x), high)) if low <= high else 6114)
        for low, high, x in ((2, 8, 1), (2, 8, 2), (2, 8, 5), (2, 8, MAX), (3, 3, 9), (8, 2, 4))
    ])
    yield workload(13, "Thermometer", "thermometer", "Signed narrow adjustment", "h", "h", [
        (f"{x} delta={d}", (d,), (x,), (x+d,) if -32768 <= x+d <= 32767 else 11)
        for x, d in ((-1, 3), (3, -9), (-32767, -1), (32766, 1), (-32768, -1), (32767, 1))
    ])
    yield workload(14, "Page extent", "page_extent", "Closed byte range in a 4 GiB space", "Q", "2Q", [
        (str(p), (p,), (3, 4), (p << 12, ((p+1) << 12)-1) if p < 2**20 else 6115)
        for p in (0, 1, 2**20-1, 2**20, MAX)
    ])
    yield workload(15, "Range quote", "range_quote", "Checked endpoint before capacity bound", "2Q", "2Q", [
        ("partial", (3, 4), (9, 0), (9, 2)),
        ("exact", (MAX-2, 2), (MAX, 9), (MAX, 0)),
        ("above cap", (8, 2), (9, 5), 6116),
        ("sum overflow first", (MAX, 1), (0, 5), 11),
    ])
    yield workload(16, "Tile costs", "tile_cost", "Area and total charge", "BBQ", "2Q", [
        ("single", (1, 1, MAX), (0, 0), (1, MAX)),
        ("rectangle", (3, 5, 9), (1, 2), (15, 135)),
        ("largest free", (255, 255, 0), (7, 5), (65025, 0)),
        ("columns first", (0, 0, MAX), (7, 5), 6117),
        ("no rows", (1, 0, 9), (7, 5), 6118),
        ("rollback count", (1, 2, MAX), (7, 5), 11),
    ])
    yield workload(17, "Sequence", "sequence", "Consecutive revision and payload", "QH", "QH", [
        ("first", (1, 5), (0, 0), (1, 5)),
        ("last", (MAX, 65535), (MAX-1, 4), (MAX, 65535)),
        ("repeat", (1, 7), (1, 5), 6119),
        ("skipped", (3, 7), (1, 5), 6119),
        ("wrap", (0, 7), (MAX, 5), 11),
    ])
    yield workload(18, "Retry log", "retry_log", "Late division and ratio guard", "2Q", "2Q", [
        ("fraction", (17, 5), (9, 8), (17, 3)),
        ("one to one", (MAX, MAX), (9, 8), (MAX, 1)),
        ("zero failures", (8, 0), (9, 8), 11),
        ("zero ratio", (3, 4), (9, 8), 6120),
    ])
    yield workload(19, "Seat claim", "seat_claim", "Indexed single-byte update", "Q", "4B", [
        ("first", (0,), (0, 1, 0, 0), (1, 1, 0, 0)),
        ("last", (3,), (0, 1, 0, 0), (0, 1, 0, 1)),
        ("taken", (1,), (0, 1, 0, 0), 6121),
        ("past end", (4,), (0, 1, 0, 0), 13),
        ("huge index", (MAX,), (0, 1, 0, 0), 13),
    ])
    yield workload(20, "Code entry", "code_entry", "Ordered comparison with progress rollback", "4B", "5B", [
        ("match", (4, 3, 2, 1), (4, 3, 2, 1, 7), (4, 3, 2, 1, 4)),
        ("zeros", (0, 0, 0, 0), (0, 0, 0, 0, 255), (0, 0, 0, 0, 4)),
        ("first mismatch", (9, 3, 2, 1), (4, 3, 2, 1, 7), 6122),
        ("last mismatch", (4, 3, 2, 9), (4, 3, 2, 1, 7), 6122),
    ])
