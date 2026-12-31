"""Check a two-way bound invalidation on a fixed, forward-only checked ELF.

The caller specifies two incoming input partitions, exact exit status and all
successful field values. No compiler labels, symbols or ranges are trusted.
"""
import z3 as z

from rb.checks.promise_vm import BRANCH, entry, execute
from rb.language import check
from rb.machine_ssa import analyze


def _possible(condition):
    solver = z.SolverFor("QF_BV")
    solver.set(timeout=12000)
    solver.add(condition)
    answer = solver.check()
    check(answer != z.unknown, "inconclusive join query")
    return answer == z.sat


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
    graph = analyze(code)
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

    for join, parents in graph.parents.items():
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

        # Dominance alone could select a decision on an unrelated register.
        # Require both a data dependency and the two semantic interventions.
        for pc in graph.reads:
            op, _, offset, _ = code[pc]
            if op & ~8 not in BRANCH or not offset or not graph.dominates(join, pc):
                continue
            merged = sorted(loc for at, loc in graph.origins(pc) if at == join)
            if not merged:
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
                    phis = [dict(location=loc, kept=graph.phis[join, loc][order[0]],
                                 changed=graph.phis[join, loc][order[1]]) for loc in merged]
                    return dict(join_pc=join, kept_pc=order[0], changed_pc=order[1],
                                guard_pc=pc, bypass_offset=bypass, guard_phis=phis)
    raise ValueError("no necessary checked guard after the specified join")
