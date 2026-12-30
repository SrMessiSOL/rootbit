"""Check independent user promises over one exact sBPF image."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from rb import ir
from rb.compiler import compile_program
from rb.language import Program, check


PROFILE = dict(compact_math=True, register_alloc=True, typed_ranges=True, word_proofs=True)
SCOPE = ("All scalar inputs and initial field values on one correctly serialized account. "
         "Signer, writable and owner checks included. Sufficient compute and valid VM assumed. "
         "No proof of transaction rollback, precise error codes, history, deployment or upgrades.")


def establish(program, image, statements, *, partial=False, back_edge_limit=None):
    import z3 as z
    from . import promise_vm as vm
    from .promise_spec import align, example, policy

    code, mem, env, fields, permissions = vm.entry(program, image)
    admission, defined, updated = policy(statements[:-1] if partial else statements,
                                         env, set(fields.values()), partial)
    eligible = z.And(admission, *permissions.values())
    if len(program.accounts) > 1:
        mutable = {loc for loc,name in fields.items()
                   if "mut" in program.accounts[name.split(".",1)[0]].flags}
        exits = list(vm.execute(code, mem, fields, writable_fields=mutable, back_edge_limit=back_edge_limit, local_calls=bool(program.functions)))
    else:
        exits = list(vm.execute(code, mem, fields, back_edge_limit=back_edge_limit, local_calls=bool(program.functions)))
    success = z.Or(*(z.And(g, status == 0) for g, status, _ in exits))

    def witness(goal):
        goal = z.simplify(goal)
        if z.is_false(goal):
            return None
        solver = z.SolverFor("QF_BV")
        # Keep a bounded but sufficient budget for nonlinear bit-vector goals.
        # UNKNOWN still fails closed; no claim is accepted on timeout.
        solver.set(timeout=30000)
        solver.add(goal)
        result = solver.check()
        check(result != z.unknown, "inconclusive solver result")
        return solver.model() if result == z.sat else None

    check(witness(z.Not(defined)) is None, "undefined eligibility")
    check(witness(eligible) is not None, "no eligible inputs")
    check(witness(z.And(eligible, z.Not(z.And(*(ok for _, ok in updated.values()))))) is None,
          "undefined post-state on eligible input")
    coverage = z.Or(*(g for g, _, _ in exits))
    check(witness(z.Not(coverage)) is None, "execution may trap or fail to exit")
    wrong = []
    for guard, status, state in exits:
        changes = []
        for loc, name in fields.items():
            if name not in updated:
                continue
            expected, valid = updated[name]
            actual, expected = align(state[loc], expected)
            changes.append(z.Or(z.Not(valid), actual != expected))
        wrong.append(z.And(guard, status == 0, z.Or(*changes)))
    claims, examples = {}, {}
    scope = SCOPE if len(program.accounts) == 1 else (
        "All scalar inputs and initial fields on two to four valid distinct fixed-size accounts; "
        "declared signer, writable and owner constraints vary independently. "
        "Exact loader count, sizes and input extent, sufficient compute and valid VM assumed. "
        "No CPI, exact errors, rollback or deployment proof.")
    if partial:
        sample = example(statements[-1], env)
        check(witness(z.And(sample, eligible, success)) is not None,
              "example does not reach an eligible success")
        goals = {"ConditionalEffect": z.And(eligible, z.Or(*wrong))}
        scope = ("Only named fields on successful, authorized calls satisfying the predicate. "
                 "Correctly serialized fixed accounts, valid VM and sufficient compute assumed. "
                 "No admission, availability, history, rollback or deployment proof.")
    else:
        goals = {"OnlyIf": z.And(success, z.Not(eligible)),
                 "Works": z.And(eligible, z.Not(success)), "Effect": z.Or(*wrong)}
    for name, goal in goals.items():
        model = witness(goal)
        claims[name] = "proved" if model is None else "refuted"
        if model is not None:
            def value(term):
                result = model.eval(term, model_completion=True)
                return z.is_true(result) if z.is_bool(result) else result.as_long()

            case = dict(initial={k: value(x) for k, x in env.items()},
                        permissions={k: value(x) for k, x in permissions.items()})
            for guard, status, state in exits:
                if value(guard):
                    case["exit"] = value(status)
                    if name in ("Effect", "ConditionalEffect"):
                        case["actual"] = {k: value(state[loc]) for loc, k in fields.items() if k in updated}
                        case["expected"] = {k: value(v) if value(ok) else None
                                            for k, (v, ok) in updated.items()}
                    break
            examples[name] = case
    if program.functions:
        scope += (" Direct forward local sBPFv3 calls executed with fixed frames, saved registers and exact returns; "
                  "maximum depth eight, no recursion or external calls.")
    if back_edge_limit is not None:
        scope += (" Native loops checked by exhaustive bounded symbolic execution; "
                  "all feasible paths must exit within the proof budget. Not an inductive invariant proof.")
    return dict(status="refuted" if examples else "proved", claims=claims, counterexamples=examples,
                exits=len(exits), scope=scope)


def certify(path, against=None, *, compact=False, back_edge_limit=None):
    from .promise_spec import match_layout, parse
    check(path.suffix in (".promise", ".property"), "expected .promise or .property")
    raw = path.read_bytes()
    file, layout, statements = parse(raw)
    source = (path.parent / file).read_bytes()
    check(type(compact) is bool, "expected explicit compact predicate option")
    text = source.decode("utf8")
    check(back_edge_limit is None or type(back_edge_limit) is int and 0 <= back_edge_limit <= 64,
          "expected bounded proof budget from 0 to 64")
    native = back_edge_limit is not None
    blob = ir.encode_typed(text, compact_predicates=compact, native_loops=native)[0]
    program = Program(blob)
    match_layout(program, layout)
    image = compile_program(blob, **PROFILE)[0]
    if against is not None:
        check(against.read_bytes() == image, "ELF differs from candidate build")
    report = establish(program, image, statements, partial=path.suffix == ".property", back_edge_limit=back_edge_limit)
    import z3
    report.update(elf_bytes=len(image), elf_sha256=sha256(image).hexdigest(), solver=z3.get_version_string(),
                  profile=dict(PROFILE, compact_predicates=compact),
                  promise_sha256=sha256(raw).hexdigest(), source_sha256=sha256(source).hexdigest())
    if native:
        report['profile']['native_loops'] = True
        report['proof_back_edge_limit'] = back_edge_limit
    return image, report


def run(argv):
    parser = argparse.ArgumentParser(prog="rootbit certify", description=__doc__, allow_abbrev=False)
    parser.add_argument("contract", type=Path)
    parser.add_argument("--compact", action="store_true", help="prove the compact predicate build")
    parser.add_argument("--back-edge-limit", type=int, help="compile native loops; prove that all paths fit this total backward-edge budget (0 to 64)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--against", type=Path, help="require these exact ELF bytes")
    mode.add_argument("-o", type=Path, help="create a new ELF only on proof")
    args = parser.parse_args(argv)
    try:
        image, report = certify(args.contract, args.against, compact=args.compact, back_edge_limit=args.back_edge_limit)
        if report["status"] == "proved" and args.o:
            with args.o.open("xb") as out:
                out.write(image)
    except (OSError, ImportError, ValueError, SyntaxError, IndexError, KeyError, TypeError,
            OverflowError, RecursionError) as exc:
        report = dict(status="inconclusive", reason=str(exc))
    print(json.dumps(report, indent=2))
    if report["status"] != "proved":
        raise SystemExit(1)
