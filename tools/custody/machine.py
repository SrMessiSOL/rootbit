"""Machine certificates for the exact linked custody handlers and their CPI requests."""
from hashlib import sha256
from struct import iter_unpack

import z3 as z

from rb import ir
from rb.build_profile import LOWERING
from rb.checks.promise_vm import ARITH, BRANCH
from rb.sbpf import elf
from tools.custody.machine_abi import ABI, SPL, key, read
from tools.custody.machine_ratio import certify_floor
from tools.custody.machine_vm import execute
from tools.custody.proof_model import check


def policy(a):
    """Authorization and amounts specified independently of handler instructions."""
    b, tag = a.before, a.tag
    maker = b["state.payee"] if a.timed and tag == 1 else b["maker.key"]
    auth = [b["state.key"] == a.pda["state"], b["spl.key"] == key(SPL), b["spl.executable"] == 1,
            b["custody.authority"] == b["state.key"], b["custody.delegate_option"] == 0,
            b["custody.close_authority_option"] == 0, b["wallet.authority"] == maker,
            b["custody.mint"] == b["wallet.mint"], b["state.writable"] == 1]
    for role in ("custody", "wallet"):
        auth.extend([b[role+".writable"] == 1, b[role+".owner"] == key(SPL), b[role+".status"] == 1])
    if not a.linear:
        auth.append(b["maker.signer"] == 1)
    if tag in (0, 3):
        auth.append(b["maker.writable"] == 1)
    quantity = b["amount"]
    expected = {"custody": b["custody.key"]}
    early = z.BoolVal(False)
    if tag == 0:
        auth.extend([b["state.owner"] == 0, b["state.lamports"] == 0, b["system.key"] == 0,
                     b["system.executable"] == 1, b["custody.key"] == a.pda["custody"],
                     b["custody.mint"] == b["mint.key"], quantity != 0])
        expected["remaining"] = quantity
        if a.timed:
            auth.append(z.ULT(a.slot, b["until"]))
            expected.update(payee=b["payee.key"], until=b["until"])
        if a.name == "vesting":
            expected.update(start=a.slot, total=quantity)
        due = quantity
    else:
        auth.extend([b["state.owner"] == a.pid, b["state.custody"] == b["custody.key"]])
        left = b["state.remaining"]
        if a.timed:
            auth.append(b["state.until"] == b["until"])
        if tag == 3:
            auth.extend([quantity == 0, left == 0])
            due = b["custody.balance"]
        else:
            if a.linear:
                auth.extend([quantity == b["state.total"], z.ULT(b["state.start"], b["until"]),
                             z.UGE(a.slot, b["state.start"])])
                early = z.And(*auth, z.ULT(a.slot, b["until"]))
                expired = z.UGE(a.slot, b["until"])
                vested = z.If(expired, quantity, a.quotient)
                claimed = quantity - left
                auth.extend([z.Or(expired, a.div_status == 0), z.ULE(left, quantity),
                             z.ULE(vested, quantity), z.UGT(vested, claimed)])
                due = vested - claimed
            elif a.name == "vault":
                auth.extend([quantity != 0, z.ULE(quantity, left)])
                due = quantity
            else:
                auth.extend([quantity == left, left != 0,
                             z.ULT(a.slot, b["until"]) if tag == 1 else z.UGE(a.slot, b["until"])])
                due = left
            expected = {k: b["state."+k] for k in a.fields}
            expected["remaining"] = left - due
    return z.And(*auth), early, expected, due


def postcondition(a, mem, expected):
    state = a.base["state"]
    if a.tag == 3:
        return z.And(read(mem, a.base["maker"], 72) == a.credit + a.before["state.lamports"],
                     read(mem, state, 40, a.space + 48) == 0)
    check(set(expected) == set(a.fields), "incomplete post-state")
    return z.And(*[read(mem, state, *a.fields[k]) == v for k, v in expected.items()])


def decode(image):
    check(type(image) is bytes and len(image) % 8 == 0 and image == elf(image[120:]), "unexpected ELF")
    return list(iter_unpack("<BBhi", image[120:]))


def register_only(code):
    """Bound the native summary to one acyclic routine without stores or calls."""
    check(code and code[-1] == (0x95, 0, 0, 0), "expected native return")
    pending, seen = [0], set()
    while pending:
        pc = pending.pop()
        if pc in seen:
            continue
        seen.add(pc)
        check(0 <= pc < len(code), "nonlocal helper edge")
        op, ds, off, imm = code[pc]
        check((ds & 15) < 10 and (ds >> 4) < 10, "bad helper register")
        if op == 0x95:
            check(ds == off == imm == 0, "bad helper return")
            continue
        if op == 0x18:
            check(pc+1 < len(code) and code[pc+1][:3] == (0, 0, 0), "bad helper literal")
            pending.append(pc+2)
            continue
        if op == 5 or op & ~8 in BRANCH:
            check(off >= 0, "backward helper edge")
            pending.append(pc+1+off)
            if op == 5:
                continue
        else:
            check(op & ~8 in ARITH or op in (0xbf, 0xb7, 0x67), "unexpected helper operation")
        pending.append(pc+1)


def certificate(a, image, code, start, stop):
    events, exits, cuts, guards, count = execute(a, code, start, stop)
    authorized, early, expected, due = policy(a)
    accepts = authorized
    calls = ["transfer"]
    if a.tag == 0:
        calls.insert(0, "create")
    if a.tag == 3:
        calls.append("close")
        accepts = z.And(authorized, z.UGE(a.credit + a.before["state.lamports"], a.credit))
    goals = {}
    for kind in calls:
        reached = z.Or(*[g for _, k, g, _, _ in events if k == kind])
        goals[kind+"_exact_admission"] = reached == authorized
    def on_path(guard, history, goal):
        if a.linear:
            # Establish which side of the deadline actually reaches this
            # site before reducing the independent specification on that arm.
            expired = z.UGE(a.slot, a.before["until"])
            choice = z.BoolVal("muldiv" not in history)
            reduced = z.substitute(goal, (expired, choice))
            goal = z.And(expired == choice, z.simplify(reduced, som=True))
        return z.Implies(guard, z.simplify(goal, som=True))

    goals["transfer_quantity"] = z.And(*[on_path(g, history, amount == due)
                                          for _, k, g, amount, history in events if k == "transfer"])
    if a.linear:
        check(len({pc for pc, _, _ in cuts}) == 1, "expected a single pre-expiry arithmetic entry")
        goals["pre_expiry_entry"] = z.Or(*[g for _, g, _ in cuts]) == early
        # The register certificate specializes to mode zero and e < d.
        # Keep the caller proof universal in the return words, then apply
        # the helper theorem only after checking these preconditions.
        b = a.before
        goals["floor_domain"] = z.Implies(z.Or(*[g for _, g, _ in cuts]),
            z.And(z.UGE(a.slot, b["state.start"]), z.UGT(b["until"], b["state.start"]),
                  z.ULT(a.slot - b["state.start"], b["until"] - b["state.start"])))
    success, effects = [], []
    for guard, status, history, mem in exits:
        if z.is_false(z.simplify(status == 0)):
            continue
        ok = z.And(guard, status == 0)
        success.append(ok)
        observed = [k for k in history if k in ("create", "transfer", "close")]
        effects.append(on_path(ok, history, z.And(observed == calls, postcondition(a, mem, expected))))
    goals["exact_success"] = z.Or(*success) == accepts
    goals["success_state_and_call_order"] = z.And(*effects)
    goals["exhaustive_paths"] = z.Or(*[g for g, _, _, _ in exits])

    solver = z.SolverFor("QF_BV")
    solver.set(timeout=10000)
    solver.add(a.rate != 0)
    for label, goal in goals.items():
        result = solver.check(z.Not(goal))
        if result != z.unsat:
            reason = solver.model() if result == z.sat else solver.reason_unknown()
            raise ValueError(f"{a.name}/{a.tag} unproved {label}: {reason}")
    check(solver.check(accepts) == z.sat and solver.check(z.Not(z.Or(authorized, early))) == z.sat,
          "missing success or rejection witness")
    if a.linear:
        b = a.before
        check(solver.check(accepts, early, b["maker.signer"] == 0, b["state.start"] == 0, a.slot == 2,
                           b["until"] == 3, b["amount"] == 7, b["state.remaining"] == 6,
                           a.quotient == 4, due == 3) == z.sat, "missing partial vesting witness")
        check(solver.check(accepts, a.slot == b["until"]) == z.sat, "missing full vesting witness")

    # Flip the permission branch in the serialized ELF. Re-decode and run
    # its instructions. Look for an unauthorized first CPI request in the
    # model, without assuming that request would succeed on the bank.
    flag = "state.writable" if a.linear else "maker.signer"
    pc = guards[flag]
    changed = bytearray(image)
    changed[120 + 8*pc] ^= 0x40
    mutant = bytes(changed)
    mutated_events = execute(a, decode(mutant), start, stop)[0]
    bypass = z.Or(*[g for _, k, g, _, _ in mutated_events if k == calls[0]])
    check(solver.check(bypass, a.before[flag] == 0, z.Not(authorized)) == z.sat, "undetected permission mutation")
    model = solver.model()
    negative = dict(status="refuted", elf_sha256=sha256(mutant).hexdigest(), pc=pc, flag=flag, value=0,
                    reached=calls[0], amount=str(model.eval(a.before["amount"], model_completion=True)))
    return dict(tag=a.tag, entry_pc=start, end_pc=stop, visited_slots=count, exits=len(exits),
                calls=[dict(pc=pc, kind=k) for pc, k in sorted({(e[0], e[1]) for e in events})],
                cut_pcs=sorted({pc for pc, _, _ in cuts}), claims=dict.fromkeys(goals, "proved")), negative


def certify_machine(name: str, sources: dict[int, str], image: bytes, layout: list) -> dict:
    check(name in ("escrow", "vesting", "vault"), "unknown custody program")
    tags = [0, 1, 2, 3] if name == "escrow" else [0, 1, 3]
    check(sorted(sources) == tags and all(type(k) is int for k in sources), "unexpected custody route set")
    code = decode(image)
    labels = ["dispatch", *(f"handler {i+1}" for i in range(len(tags))), "shared", "native"]
    check([k for k, _, _ in layout] == labels, "unexpected linked layout")
    edge = 0
    for label, start, stop in layout:
        check(start == edge and start <= stop, "invalid linked section span")
        edge = stop
    check(edge == len(code), "layout does not cover image")
    ratio = None
    if name == "vesting":
        register_only(code[layout[-1][1]:])
        start = layout[-1][1]
        raw = image[120+8*start:]
        ratio = certify_floor(raw)
        ratio["entry_pc"] = start
        wrong = bytearray(raw)
        check(wrong[4*8] == 0x2f, "unexpected low product")
        wrong[4*8] = 0x0f
        try:
            certify_floor(bytes(wrong))
        except ValueError as exc:
            check("incorrect ratio register r0" in str(exc), "unexpected ratio rejection")
            ratio["negative_control"] = dict(pc=start+4, change="mul to add", status="refuted",
                                               elf_sha256=sha256(image[:120+8*start] + wrong).hexdigest())
        else:
            raise ValueError("undetected low product mutation")
    routes, controls = [], []
    for i, tag in enumerate(tags, 1):
        source = sources[tag]
        blob, typed = ir.encode_typed(source, **LOWERING)
        abi = ABI(name, tag, typed.analysis, layout[-1][1])
        try:
            row, control = certificate(abi, image, code, *layout[i][1:])
        except Exception as exc:
            raise ValueError(f"{name} handler {tag} machine proof failed: {exc}") from exc
        row.update(source_sha256=sha256(source.encode()).hexdigest(), ir_sha256=sha256(blob).hexdigest(),
                   account_lengths=abi.sizes)
        routes.append(row)
        controls.append(dict(tag=tag, **control))
    return dict(name=name, status="proved", solver=z.get_version_string(), elf_sha256=sha256(image).hexdigest(),
                routes=routes, negative_controls=controls, ratio=ratio,
                scope="From the selected entry on distinct serialized records at the reported lengths. "
                      "All scalar and key values, effective signer and writable flags. Successful opaque PDA "
                      "lookups, stable clock, unit rent multiplier with positive u32 rate, successful System "
                      "creation and classic SPL calls assumed. Checks requests and local success effects. "
                      "Maker balance after token closure is arbitrary. The vesting caller is checked for all "
                      "return words. Floor arithmetic is linked separately to the decoded helper by its register "
                      "and Euclidean division invariants. Excludes syscall implementations, rollback and compute budget.")
