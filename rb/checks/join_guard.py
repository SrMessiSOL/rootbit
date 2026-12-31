"""Check a two-way bound invalidation on a fixed, forward-only checked ELF.

The caller specifies two incoming input partitions, exact exit status and all
successful field values. No compiler labels, symbols or ranges are trusted.
"""
import z3 as z

from rb.checks.promise_vm import BRANCH, entry, execute
from rb.language import check


def _possible(condition):
    solver = z.SolverFor("QF_BV")
    solver.set(timeout=12000)
    solver.add(condition)
    answer = solver.check()
    check(answer != z.unknown, "inconclusive join query")
    return answer == z.sat


def _graph(code):
    """Reachable predecessors and dominators in instruction-slot order."""
    incoming, dom = {0: set()}, {}
    for pc, (op, _, offset, _) in enumerate(code):
        if pc not in incoming:
            continue
        check(op not in (0, 0x85, 0x8d), "unsupported continuation or call")
        parents = incoming[pc]
        dom[pc] = {pc}
        if parents:
            dom[pc].update(set.intersection(*(dom[p] for p in parents)))
        if op == 0x95:
            continue
        targets = set()
        if op != 5:
            targets.add(pc + (2 if op == 0x18 else 1))
        if op == 5 or op & ~8 in BRANCH:
            targets.add(pc + 1 + offset)
        for target in targets:
            check(pc < target < len(code), "expected forward control flow")
            incoming.setdefault(target, set()).add(pc)
    return incoming, dom


def _edge_probe(code, join, selected):
    """Cut immediately before join and return 1 only on selected -> join.

    Earlier exits and jumps around the join return 0. Both new exits are
    outside the prefix. Each original instruction up to the cut is still at
    its original PC, including the continuation of a wide load.
    """
    prefix = code[:join]
    previous = join - (2 if code[join - 1][0] == 0 else 1)
    fall = int(previous == selected)
    for pc, (op, pair, offset, imm) in enumerate(prefix):
        if op == 0x95:
            prefix[pc] = (5, 0, join + 2 * fall - pc - 1, 0)
        elif op == 5 or op & ~8 in BRANCH:
            target = pc + 1 + offset
            if target >= join:
                tag = int(target == join and pc == selected)
                end = join if tag == fall else join + 2
                prefix[pc] = (op, pair, end - pc - 1, imm)
    for tag in (fall, 1 - fall):
        prefix.extend([(0xb7, 0, 0, tag), (0x95, 0, 0, 0)])
    return prefix


def prove_join(program, image, contract):
    """Return PCs of a necessary post-join arithmetic guard, or fail closed.

    Assumes a valid fixed layout with declared privileges. The two oracle
    partitions name inputs using the bounded value and its replacement.
    The latter must be the sole possible source of checked error 11.
    """
    code, memory, env, fields, permissions = entry(program, image)
    incoming, dom = _graph(code)
    valid = z.And(*permissions.values())
    kept, changed, status, effects = contract(env)
    check(z.is_bv(status) and status.size() == 64 and
          set(effects) == set(fields.values()), "incomplete join contract")

    def paths(instructions):
        return list(execute(instructions, memory, fields, initial_guard=valid))

    def returns(rows, value):
        return z.Or(*(z.And(path, result == value) for path, result, _ in rows))

    # Only unmodified bytes participate in the status and effect proof.
    original = paths(code)
    missing = z.Not(z.Or(*(path for path, _, _ in original)))
    check(not _possible(z.And(valid, missing)), "uncovered execution")
    for path, result, state in original:
        wrong = z.Or(*(state[loc] != effects[key] for loc, key in fields.items()))
        check(not _possible(z.And(path, z.Or(result != status, z.And(result == 0, wrong)))),
              "incorrect status or effect")
    check(not _possible(z.And(valid, z.Or(z.And(kept, changed),
                                          z.And(status == 11, z.Not(changed))))),
          "invalid edge partition")
    for condition in (z.And(kept, status == 0), z.And(changed, status == 0), status == 11):
        check(_possible(z.And(valid, condition)), "empty join case")

    for join, parents in incoming.items():
        if len(parents) != 2:
            continue
        edges = {p: returns(paths(_edge_probe(code, join, p)), 1) for p in parents}
        order = []
        for part in (kept, changed):
            matches = [p for p, edge in edges.items()
                       if not _possible(z.And(valid, z.Xor(edge, part)))]
            if len(matches) != 1:
                break
            order.append(matches[0])
        if len(order) != 2:
            continue

        # A conditional must be dominated by this particular merge. Forcing
        # one direction must admit an arithmetic failure. Forcing the other
        # must turn successful inputs from both incoming edges into error 11.
        for pc, ancestors in dom.items():
            op, _, offset, _ = code[pc]
            if join not in ancestors or op & ~8 not in BRANCH or not offset:
                continue
            outcomes = {}
            for jump in (0, offset):
                probe = code.copy()
                probe[pc] = (5, 0, jump, 0)
                outcomes[jump] = paths(probe)
            for bypass, rows in outcomes.items():
                if not _possible(z.And(status == 11, returns(rows, 0))):
                    continue
                reject = returns(outcomes[offset - bypass], 11)
                if all(_possible(z.And(part, status == 0, reject)) for part in (kept, changed)):
                    return dict(join_pc=join, kept_pc=order[0], changed_pc=order[1],
                                guard_pc=pc, bypass_offset=bypass)
    raise ValueError("no necessary checked guard after the specified join")
