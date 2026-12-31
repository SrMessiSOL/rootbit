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


def establish(program, image, statements, *, partial=False, back_edge_limit=None, selector=None, metadata_sizes=None, read_views=None, tails=None, word_views=None, partition_admission=False):
    import z3 as z
    from . import promise_vm as vm
    from .promise_spec import align, example, expression, policy

    clock_assumed = bool(statements and statements[0] == "clock success")
    if clock_assumed:
        statements = statements[1:]
    event_rule = None
    if statements and statements[-1].startswith("event "):
        event_rule = [s.strip() for s in statements[-1][6:].split(";")]
        check(len(event_rule) == 5 and all(event_rule), "expected five semicolon-separated event expressions")
        statements = statements[:-1]
    check(not partial or not (clock_assumed or event_rule), "context requires complete promise")
    read_views=frozenset(read_views or ())
    tails=dict(tails or {})
    word_views=dict(word_views or {})
    code, mem, env, fields, permissions = vm.entry(program, image, context=clock_assumed or event_rule is not None or selector is not None, metadata_sizes=metadata_sizes, read_views=read_views, tails=tails, word_views=word_views)
    if selector is not None:
        check(not partial and type(selector) is int and 0 <= selector <= 255,
              "expected one byte selector and complete promise")
        leading = [name for name, spec in program.inputs.items() if spec == (0, "u8")]
        check(len(leading) == 1, "linked proof requires a leading u8 selector")
        name = leading[0]
        sites = [loc for loc, value in mem.items() if loc[0] == 1 and loc[2] == 1
                 and z.is_bv(value) and z.eq(value, env[name])]
        check(len(sites) == 1 and sites[0] not in fields, "ambiguous selector storage")
        env[name] = mem[sites[0]] = vm.word(selector)
    clock = None
    if clock_assumed:
        check("clock" not in env, "reserved clock context name")
        env["clock"] = clock = z.FreshConst(z.BitVecSort(64))
    by_name = {}
    for loc,name in fields.items():
        by_name.setdefault(name,[]).append(loc)
    def field_value(state,name):
        cells=sorted(by_name[name])
        return state[cells[0]] if len(cells)==1 else z.Concat(*(state[loc] for loc in reversed(cells)))
    check(not partial or all(len(cells)==1 for cells in by_name.values()),"partial pubkey promise unsupported")
    admission, defined, updated = policy(statements[:-1] if partial else statements,
                                         env, set(fields.values()), partial, tails=tails, word_views=word_views)
    eligible = z.And(admission, *permissions.values())
    check(type(partition_admission) is bool and not (partial and partition_admission),
          "admission partitions require a complete promise")
    if len(program.accounts) > 1 or selector is not None or clock_assumed or event_rule is not None or read_views or tails or word_views:
        mutable = {loc for loc,name in fields.items()
                   if "mut" in program.accounts[name.split(".",1)[0]].flags and name not in read_views}
    else:
        mutable = None
    options = dict(writable_fields=mutable, back_edge_limit=back_edge_limit,
                   local_calls=bool(program.functions) or selector is not None,
                   clock=clock, observe_event=event_rule is not None, clear_regions=bool(tails or word_views))
    def conjuncts(term):
        if z.is_and(term):
            for child in term.children():
                yield from conjuncts(child)
        else:
            yield term
    predicates = list(conjuncts(eligible))
    # First-failed predicate partitions plus the fully admitted partition
    # are exhaustive. Permissions are part of the partition, not assumed.
    initial_guards = [z.BoolVal(True)]
    if partition_admission:
        initial_guards = []
        prefix = z.BoolVal(True)
        for predicate in predicates:
            reject_guard = vm.guarded_goal(prefix, z.Not(predicate))
            if not z.is_false(reject_guard):
                initial_guards.append(reject_guard)
            prefix = vm.guarded_goal(prefix, predicate)
        if not z.is_false(prefix):
            initial_guards.append(prefix)
        check(0 < len(initial_guards) <= 256, "too many input partitions")
    executions=[]
    direct, groups, exits = [], [], []
    for index,initial in enumerate(initial_guards):
        try:
            if selector is not None:
                head, calls = vm.execute_composed(code, mem, fields, initial_guard=initial, **options)
                direct.extend(head)
                groups.extend(calls)
                current = head + [row for _, rows in calls for row in rows]
            else:
                current = list(vm.execute(code, mem, fields, initial_guard=initial, **options))
                head, calls = current, []
        except ValueError as exc:
            if not partition_admission:
                raise
            raise ValueError(f"input partition {index+1}/{len(initial_guards)}: {exc}") from exc
        executions.append((initial, head, calls))
        exits.extend(current)
    success = z.Or(*(z.And(g, status == 0) for g, status, _ in exits))

    linear_proofs = [0]
    def witness(goal, label):
        goal = z.simplify(goal)
        if z.is_false(goal):
            return None
        solver = z.SolverFor("QF_BV")
        solver.set(timeout=500)
        solver.add(goal)
        result = solver.check()
        if result == z.unknown:
            # A conservative arithmetic abstraction can establish UNSAT
            # without bit-blasting every carry. Never use an abstract model.
            from .promise_linear import abstract_unsat
            if abstract_unsat(goal):
                linear_proofs[0] += 1
                return None
            solver.set(timeout=30000)
            result = solver.check()
        check(result != z.unknown, f"inconclusive solver result: {label}: {solver.reason_unknown()}")
        return solver.model() if result == z.sat else None

    check(witness(z.Not(defined), "eligibility defined") is None, "undefined eligibility")
    check(witness(eligible, "eligible domain") is not None, "no eligible inputs")
    check(witness(z.And(eligible, z.Not(z.And(*(ok for _, ok in updated.values())))), "post-state defined") is None,
          "undefined post-state on eligible input")
    check(witness(z.Not(z.Or(*initial_guards)), "input partition coverage") is None,
          "input partitions do not cover all inputs")
    for i,(initial,head,calls) in enumerate(executions):
        covered = z.Or(*(g for g, _, _ in head), *(cut.state[3] for cut, _ in calls))
        missing = vm.guarded_goal(initial, z.Not(covered))
        label = f"input partition {i} execution coverage" if partition_admission else ("linked prefix coverage" if selector is not None else "execution coverage")
        check(witness(missing, label) is None,
              "execution may trap before a call or exit" if selector is not None else "execution may trap or fail to exit")
    for i,(cut,rows) in enumerate(groups):
        guard=cut.state[3]
        missing=vm.guarded_goal(guard,z.Not(z.Or(*(g for g,_,_ in rows))))
        check(witness(missing,f"linked continuation {i} coverage") is None,
              "execution may trap or fail to return after call")
    wrong, effect_labels = [], []
    for index,(guard, status, state) in enumerate(exits):
        for name, (expected, valid) in updated.items():
            actual, expected = align(field_value(state,name), expected)
            mismatch = z.simplify(z.Or(z.Not(valid), actual != expected))
            if z.is_false(mismatch):
                continue
            # Effect is a conjunction over fields. Proving the failure
            # predicate per field/exit is equivalent to the combined OR.
            wrong.append(vm.guarded_goal(guard, z.And(status == 0, mismatch)))
            effect_labels.append(f"exit {index} field {name}")
    claims, examples = {}, {}
    scope = SCOPE if len(program.accounts) == 1 else (
        "All scalar inputs and initial fields on two to four valid distinct fixed-size accounts; "
        "declared signer, writable and owner constraints vary independently. "
        "Exact loader count, sizes and input extent, sufficient compute and valid VM assumed. "
        "No CPI, exact errors, rollback or deployment proof.")
    if partial:
        sample = example(statements[-1], env)
        check(witness(z.And(sample, eligible, success), "example reaches success") is not None,
              "example does not reach an eligible success")
        goals = {"ConditionalEffect": [z.And(eligible, term) for term in wrong]}
        scope = ("Only named fields on successful, authorized calls satisfying the predicate. "
                 "Correctly serialized fixed accounts, valid VM and sufficient compute assumed. "
                 "No admission, availability, history, rollback or deployment proof.")
    else:
        # Coverage is established above. On a complete deterministic path
        # partition, disprove each claim on every individual exit rather
        # than bit-blast the entire disjunction. No path is omitted.
        # Admission is itself a conjunction of independent promises.
        # Prove each admitted predicate separately on each successful
        # exit. This is exactly success => And(predicates), not a weaker
        # condition or a changed policy. Rejecting exits remain in Works.
        only_if, admission_labels = [], []
        for i,(guard,status,_) in enumerate(exits):
            if z.is_false(z.simplify(status==0)):
                continue
            for j,predicate in enumerate(predicates):
                only_if.append(vm.guarded_goal(guard,z.And(status==0,z.Not(predicate))))
                admission_labels.append(f"exit {i} admission predicate {j}")
        goals = {"OnlyIf": only_if,
                 "Works": [vm.guarded_goal(g,z.And(eligible,status!=0)) for g,status,_ in exits],
                 "Effect": wrong}
    expected_event = None
    if event_rule is not None:
        expected_event = [expression(text,env) for text in event_rule]
        check(all(z.is_bv(v) for v,_ in expected_event), "expected five unsigned event words")
        wrong_events = []
        for guard,status,state in exits:
            logs = state.get(vm.EVENT_KEY,())
            if len(logs) != 1:
                mismatch = z.BoolVal(True)
            else:
                differences = []
                for actual,(expected,valid) in zip(logs[0],expected_event,strict=True):
                    a,b = align(actual,expected)
                    differences.append(z.Or(z.Not(valid),a != b))
                mismatch = z.Or(*differences)
            wrong_events.append(vm.guarded_goal(guard,z.Or(z.And(status == 0,mismatch),
                                                z.And(status != 0,z.BoolVal(bool(logs))))))
        goals["Event"] = wrong_events
    for name, partitions in goals.items():
        model = None
        seen = {}
        for index, goal in enumerate(partitions):
            goal = z.simplify(goal)
            if goal.get_id() in seen:
                continue
            # Keep the simplified expression alive so z3 AST IDs cannot
            # be reused for a different goal.
            seen[goal.get_id()] = goal
            label = (effect_labels[index] if name in ("Effect","ConditionalEffect") else
                     admission_labels[index] if name == "OnlyIf" else f"exit {index}")
            model = witness(goal, f"{name} {label}")
            if model is not None:
                break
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
                    if name == "Event":
                        case["actual_event"] = [[value(v) for v in event] for event in state.get(vm.EVENT_KEY,())]
                        case["expected_event"] = ([value(v) if value(ok) else None for v,ok in expected_event]
                                                  if case["exit"] == 0 else [])
                    if name in ("Effect", "ConditionalEffect"):
                        case["actual"] = {k: value(field_value(state,k)) for k in updated}
                        case["expected"] = {k: value(v) if value(ok) else None
                                            for k, (v, ok) in updated.items()}
                    break
            examples[name] = case
    if clock_assumed or event_rule is not None:
        scope = ("All scalar fields and declared permissions on one to four correctly serialized fixed accounts; "
                 "other opaque regions may not be accessed. Sufficient compute and valid VM assumed. "
                 "No precise errors, transaction rollback, history, CPI or deployment proof.")
        if clock_assumed:
            scope += " Assumes a successful clock sysvar read of an immutable arbitrary u64 slot."
        if event_rule is not None:
            scope += " Exact single log64 on success; no log64 on rejection within this instruction."
    if tails:
        scope += " Explicit fixed prefix-tail extents: " + str(tails) + ". All tail words modeled; only exact bounded zero fills of writable cells assumed successful. No variable extent proof."
    if word_views:
        scope += " Explicit fixed opaque word views: " + str(word_views) + ". Every word in each declared region modeled; no unmodeled accesses admitted."
    if read_views:
        scope += " Read-only complete key views of explicitly named opaque32 regions: " + str(sorted(read_views)) + "."
    if metadata_sizes:
        scope += " Metadata-only read-only account data lengths fixed by the promise: " + str(metadata_sizes) + ". No data access in these regions."
    if any(z.is_bv(value) and value.size()==256 for value in env.values()):
        scope += " Public keys represented as complete 256-bit little-endian words; all four lanes checked."
    if selector is not None:
        scope += (f" Selected first input byte {selector}; execution begins at instruction zero of the supplied full ELF."
                  " Exact count, data sizes and input length, distinct loader records assumed."
                  " Other selectors, malformed layouts and variable sizes are outside the claim.")
    if program.functions or selector is not None:
        scope += (" Direct forward local sBPFv3 calls executed with fixed frames, saved registers and exact returns; "
                  "maximum depth eight, no recursion or other external calls.")
    if back_edge_limit is not None:
        scope += (" Native loops checked by exhaustive bounded symbolic execution; "
                  "all feasible paths must exit within the proof budget. Not an inductive invariant proof.")
    report = dict(status="refuted" if examples else "proved", claims=claims, counterexamples=examples,
                  exits=len(exits), scope=scope, linear_unsat_obligations=linear_proofs[0])
    if partition_admission:
        report["input_partitions"]={"count":len(initial_guards),"coverage":"proved","policy":"first failed predicate or admitted; includes missing permissions"}
        report["scope"]+=" Exhaustive first-failed admission partitions, including rejecting inputs and permissions; no weakened admission domain."
    if selector is not None:
        report["linked_execution"] = {
            "prefix_direct_exits":len(direct),
            "prefix_coverage":"proved",
            "continuations":[{"call_pc":cut.call_pc,"entry_pc":cut.state[0],
                              "return_pc":cut.state[5][-1][0],
                              "coverage":"proved","exits":len(rows)}
                             for cut,rows in groups],
            "state_transfer":"exact_symbolic_state"}
    return report


def certify(path, against=None, *, compact=False, back_edge_limit=None, profile=None, partition_admission=False):
    from .promise_spec import match_layout, parse
    check(path.suffix in (".promise", ".property"), "expected .promise or .property")
    check(type(compact) is bool, "expected explicit compact predicate option")
    check(back_edge_limit is None or type(back_edge_limit) is int and 0 <= back_edge_limit <= 64,
          "expected bounded proof budget from 0 to 64")
    check(profile is None or not compact and back_edge_limit is None,
          "--profile conflicts with --compact and --back-edge-limit")
    raw = path.read_bytes()
    file, layout, statements = parse(raw)
    source_path = path.parent / file
    native = back_edge_limit is not None
    if profile is None:
        source = source_path.read_bytes()
        blob = ir.encode_typed(source.decode("utf8"), compact_predicates=compact, native_loops=native)[0]
    else:
        from rb import build_profile, project
        source = project.read(source_path)
        metadata = {}
        text = project.source(source_path, text=source.decode("utf8"))
        blob, compiler = build_profile.prepare(text, metadata, profile)
    # Decode the ABI independently of any in-place changes during code generation.
    program = Program(blob)
    metadata_sizes, read_views, tails, word_views = match_layout(program, layout)
    image = compile_program(blob, **PROFILE)[0] if profile is None else compiler.build(verify_all=False)[0]
    if against is not None:
        if profile is not None:
            check(against.is_file() and against.stat().st_size == len(image), "ELF differs from candidate build")
        supplied = against.read_bytes()
        check(supplied == image, "ELF differs from candidate build")
        image = supplied
    report = establish(program, image, statements, partial=path.suffix == ".property",
                       back_edge_limit=back_edge_limit, metadata_sizes=metadata_sizes, read_views=read_views,
                       tails=tails, word_views=word_views, partition_admission=partition_admission)
    import z3
    report.update(elf_bytes=len(image), elf_sha256=sha256(image).hexdigest(), solver=z3.get_version_string(),
                  profile=profile if profile is not None else dict(PROFILE, compact_predicates=compact),
                  promise_sha256=sha256(raw).hexdigest(), source_sha256=sha256(source).hexdigest(),
                  metadata_account_sizes=metadata_sizes, read_only_key_views=sorted(read_views),
                  prefix_tail_bytes=tails, fixed_word_views=word_views)
    if profile is not None:
        report.update(build_manifest=build_profile.manifest(blob, compiler, metadata, image),
                      image_kind="standalone_profile_elf", entry_pc=0)
    if native:
        report['profile']['native_loops'] = True
        report['proof_back_edge_limit'] = back_edge_limit
    return image, report


def certify_linked(path, against, *, selector, back_edge_limit=8, partition_admission=False):
    """Prove one fixed-ABI route from PC zero of an externally linked ELF.
    
    The source is an ABI witness only; the machine proof uses the supplied
    image, not a compiled or sliced handler. The caller must independently
    pin the full ELF identity to the candidate deployment artifact.
    """
    from .promise_spec import match_layout, parse
    check(path.suffix == ".promise" and against is not None, "linked proof requires a complete promise and ELF")
    check(type(selector) is int and 0 <= selector <= 255, "invalid linked selector")
    check(type(back_edge_limit) is int and 0 <= back_edge_limit <= 64, "invalid proof budget")
    raw = path.read_bytes()
    file, layout, statements = parse(raw)
    source = (path.parent / file).read_bytes()
    program = Program(ir.encode_typed(source.decode("utf8"))[0])
    metadata_sizes, read_views, tails, word_views = match_layout(program, layout)
    image = against.read_bytes()
    report = establish(program, image, statements, selector=selector, back_edge_limit=back_edge_limit, metadata_sizes=metadata_sizes, read_views=read_views, tails=tails, word_views=word_views, partition_admission=partition_admission)
    import z3
    report.update(elf_bytes=len(image), elf_sha256=sha256(image).hexdigest(),
                  solver=z3.get_version_string(), promise_sha256=sha256(raw).hexdigest(),
                  source_sha256=sha256(source).hexdigest(), selected_input_byte=selector,
                  entry_pc=0, proof_back_edge_limit=back_edge_limit, image_kind="supplied_full_elf", metadata_account_sizes=metadata_sizes, read_only_key_views=sorted(read_views), prefix_tail_bytes=tails, fixed_word_views=word_views)
    return image, report


def run(argv):
    parser = argparse.ArgumentParser(prog="rootbit certify", description=__doc__, allow_abbrev=False)
    parser.add_argument("contract", type=Path)
    parser.add_argument("--profile", choices=["experimental"], help="prove the shared standalone source build")
    parser.add_argument("--compact", action="store_true", help="prove the compact predicate build")
    parser.add_argument("--back-edge-limit", type=int, help="compile native loops; prove that all paths fit this total backward-edge budget (0 to 64)")
    parser.add_argument("--linked-selector", type=int, help="prove a selected leading byte from PC zero of the supplied linked ELF")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--against", type=Path, help="require these exact ELF bytes")
    mode.add_argument("-o", type=Path, help="create a new ELF only on proof")
    args = parser.parse_args(argv)
    try:
        check(args.profile is None or args.linked_selector is None, "--profile conflicts with --linked-selector")
        if args.linked_selector is not None:
            check(not args.compact and args.against is not None and args.o is None,
                  "linked proof requires --against, not standalone build flags")
            image, report = certify_linked(args.contract, args.against, selector=args.linked_selector,
                                           back_edge_limit=8 if args.back_edge_limit is None else args.back_edge_limit)
        else:
            image, report = certify(args.contract, args.against, compact=args.compact,
                                    back_edge_limit=args.back_edge_limit, profile=args.profile)
        if report["status"] == "proved" and args.o:
            with args.o.open("xb") as out:
                out.write(image)
    except (OSError, ImportError, ValueError, SyntaxError, IndexError, KeyError, TypeError,
            OverflowError, RecursionError) as exc:
        report = dict(status="inconclusive", reason=str(exc))
    print(json.dumps(report, indent=2))
    if report["status"] != "proved":
        raise SystemExit(1)
