"""Check successful path sets across two builds and exact Vault exit codes."""
import hashlib
import json
from pathlib import Path
import sys
import z3 as z

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb import branches, ir
from rb.compiler import Compiler
from rb.language import Program
from rb.language import check


def build(program, optimized, *, compact_ratios=False):
    c = Compiler(program)
    c.fused = c.compact_wide = c.precision = c.tuned = c.global_alloc = True
    c.adaptive = c.paired = c.live_alloc = c.compact_errors = True
    c.range_opt = optimized
    c.compact_ratios = compact_ratios
    binary = c.build()[0]
    targets = {c.labels[k]: k for k in ('power', 'ratio')}
    targets['preserves_base'] = True
    return binary, targets


def signatures(program, build, op):
    binary, targets = build
    code, mem, _, _, fields = branches._fixed_abi(program, binary, op)
    paths = {}
    for state, guard in branches.execute(code, mem, fields, targets):
        guard = z.simplify(guard)
        if not z.is_false(guard):
            outputs = tuple(branches.canonical_words(z.simplify(state[k])) for k in fields)
            paths.setdefault(outputs, []).append(branches.canonical_words(guard))
    check(paths, 'no successful paths')
    return paths


def equivalent(left, right):
    # Abstract each distinct arithmetic operand consistently on both sides.
    # Proving equality for arbitrary values implies it for the actual operands.
    terms = {}
    def abstract(t):
        if z.is_bv(t) and not z.is_bv_value(t):
            if t not in terms:
                terms[t] = z.FreshConst(t.sort())
            return terms[t]
        return t.decl()(*(abstract(x) for x in t.children())) if t.num_args() else t
    goal = z.simplify(z.Or(*left) != z.Or(*right))
    solver = z.Solver()
    solver.set(timeout=3000)
    solver.add(abstract(goal))
    return solver.check() == z.unsat


def vault(program, build):
    binary, targets = build
    code, mem, env, _, fields = branches._fixed_abi(program, binary, 10)
    paths = list(branches.execute(code, mem, fields, targets, statuses=True))
    def covers(names):
        balance, *debits = [env[k] for k in names]
        return z.And(z.UGE(balance, debits[0]),
                     z.UGE(balance-debits[0], debits[1]),
                     z.UGE(balance-debits[0]-debits[1], debits[2]))
    expected = z.If(z.And(covers('abcd'), covers('efgh')), branches.word(0), branches.word(1))
    solver = z.Solver()
    solver.set(timeout=30000)
    solver.add(z.Or(z.Not(z.Or(*(g for _,g in paths))),
                    *(z.And(g, status != expected) for status,g in paths)))
    check(solver.check() == z.unsat, 'vault status mismatch or inconclusive')
    return len(paths)


if __name__ == '__main__':
    program = Program(ir.encode(Path('compare/full.root').read_text()))
    baseline, candidate = [build(program, flag) for flag in (False, True)]
    result = dict(elf=[hashlib.sha256(b[0]).hexdigest() for b in (baseline,candidate)],
                  scope='Fixed valid ABI, matching simplified success guards and outputs under shared arithmetic summaries. Vault checks exact compact status.',
                  vault_exits=vault(program, candidate), matched={})
    for op in (3,4,7,8):
        before, after = [signatures(program,b,op) for b in (baseline,candidate)]
        if before.keys() == after.keys() and all(equivalent(before[k],after[k]) for k in before):
            result['matched'][op] = len(after)
    check(len(result["matched"]) == 4, "incomplete differential validation")
    print(json.dumps(result,indent=2))
