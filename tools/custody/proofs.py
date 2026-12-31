"""Independent policies for ten custody handlers at the checked-source boundary."""
import z3 as z

from tools.custody.proof_model import MAX, Route, check


def prove_ratio():
    """Bound the exact floor for a full-width u64 allocation, without sampling slots."""
    # Nonnegative integer division gives p = q*d + r with 0 <= r < d.
    # The real relaxation rules out even fractional q <= -1, so integer q
    # cannot be negative. For elapsed == 0 it also forces integer q == 0.
    t, e, d, q, r = z.Reals("total elapsed duration quotient remainder")
    p = t * e
    solver = z.SolverFor("QF_NRA")
    solver.set(timeout=10000)
    solver.add(0 <= t, t <= MAX, 0 <= e, e <= MAX)
    check(solver.check(z.Or(p < 0, p > MAX**2)) == z.unsat, "unproved u128 product bound")
    solver.add(e < d, d <= MAX, p == q * d + r, 0 <= r, r < d)
    check(solver.check(t == 7, e == 2, d == 3, q == 4) == z.sat, "empty ratio model")
    failure = z.Or(q <= -1, q > t, z.And(e == 0, q > 0), z.And(t > 0, q >= t))
    check(solver.check(failure) == z.unsat, "unproved vesting floor bounds")
    return dict(status="proved", numerator="u64 allocation * u64 elapsed fits u128",
                floor="0 <= q <= total, q = 0 at start, q < positive total before expiry")


def policy(name, tag, route):
    """Specify each precondition and field effect independently of the handler body."""
    b = route.before
    quantity, left, now = b["amount"], b["state.remaining"], b["clock"]
    custody, wallet = b["custody.balance"], b["wallet.balance"]
    signed = not (name == "vesting" and tag == 1)
    receiver = b["state.payee"] if name != "vault" and tag == 1 else b["maker.key"]
    auth = z.And(route.signed if signed else True,
                 b["custody.authority"] == b["state.key"],
                 b["custody.delegate_option"] == 0, b["custody.close_authority_option"] == 0,
                 b["wallet.mint"] == b["custody.mint"], b["wallet.authority"] == receiver,
                 b["custody.mint"] == b["mint.key"] if tag == 0 else b["custody.key"] == b["state.custody"])
    timing = z.BoolVal(True)
    if name != "vault":
        if tag == 0:
            timing = now < b["until"]
        else:
            timing = b["until"] == b["state.until"]
            if tag != 3:
                if name == "vesting":
                    timing = z.And(timing, b["state.start"] < b["state.until"], now >= b["state.start"])
                elif tag == 1:
                    timing = z.And(timing, now < b["state.until"])
                else:
                    timing = z.And(timing, now >= b["state.until"])

    expected = {"state." + key: b["state." + key] for key, _ in route.fields}
    due = quantity
    if tag == 0:
        amounts = quantity > 0
        expected["state.custody"] = b["custody.key"]
        expected["state.remaining"] = quantity
        if name != "vault":
            expected["state.payee"] = b["payee.key"]
            expected["state.until"] = b["until"]
        if name == "vesting":
            expected["state.start"] = now
            expected["state.total"] = quantity
    elif tag == 3:
        amounts = z.And(quantity == 0, left == 0)
        due = custody
    else:
        if name == "vesting":
            total = b["state.total"]
            # Equality with the supplied amount and deadline binds the exact
            # quotient checked in Route to this independently specified schedule.
            vested = z.If(now >= b["state.until"], total, route.floor)
            due = vested - (total - left)
            amounts = z.And(quantity == total, left <= total, due > 0)
        elif name == "vault":
            amounts = z.And(quantity > 0, quantity <= left)
        else:
            amounts = z.And(quantity > 0, quantity == left)
        expected["state.remaining"] = left - due

    allowed = z.And(b["tag"] == tag, auth, timing, amounts)
    actual = route.transfer
    admitted = route.admitted
    post = z.And(*[route.env[key] == value for key, value in expected.items()])
    # For distinct accounts and a successful classic SPL transfer with no fee,
    # success requires enough debit balance and a representable credit.
    debit, credit = (wallet, custody) if tag == 0 else (custody, wallet)
    funded = z.And(actual <= debit, credit + actual <= MAX)
    delta = actual if tag == 0 else -actual
    new_custody, new_wallet = custody + delta, wallet - delta
    reserve = route.env["state.remaining"]
    surplus = custody if tag == 0 else custody - left
    frame = new_custody == 0 if tag == 3 else new_custody - reserve == surplus
    goals = {
        "authorization": z.Implies(admitted, auth),
        "exact_admission": admitted == allowed,
        "transfer_amount": z.Implies(admitted, z.And(actual == due, actual >= 0 if tag == 3 else actual > 0)),
        "state_fields_before_retirement": z.Implies(admitted, post),
        "conditional_token_conservation": z.Implies(z.And(admitted, funded),
            z.And(new_custody + new_wallet == custody + wallet, new_custody >= 0, new_wallet >= 0,
                  new_custody <= MAX, new_wallet <= MAX, frame)),
    }
    if name != "vault":
        goals["time_binding"] = z.Implies(admitted, timing)
    if tag == 3:
        goals["close_after_settlement"] = z.Implies(admitted, z.And(left == 0, actual == custody))
    if route.vesting:
        goals["no_repeat_payout_at_same_slot"] = z.Implies(admitted, total - reserve == vested)
        goals["full_release_at_expiry"] = z.Implies(z.And(admitted, now >= b["state.until"]), actual == left)
    return goals, funded


def solver_for(route):
    solver = z.SolverFor("QF_LIA")
    solver.set(timeout=5000)
    solver.add(*route.domain)
    return solver


def midpoint(route):
    """Concrete, non-integral ratio for witness queries only. floor(7*2/3) = 4."""
    b = route.before
    return z.And(b["state.start"] == 0, b["until"] == 3, b["clock"] == 2,
                 b["amount"] == 7, b["state.remaining"] == 6, route.product == 14, route.floor == 4)


def negative(name, tag, source):
    # Re-run the typed front end on an actual source mutation. A parser failure
    # or unknown solver result is never counted as a successful negative control.
    if tag == 0:
        old, new = "wallet.authority == maker.key", "wallet.authority != maker.key"
    elif tag == 3:
        old, new = "state.remaining == 0", "state.remaining >= 0"
    elif name == "escrow":
        old, new = (("clock_slot() < until", "clock_slot() <= until") if tag == 1 else
                    ("clock_slot() >= until", "clock_slot() < until"))
    elif name == "vault":
        old, new = "amount > 0", "amount >= 0"
    else:
        old, new = "u64(payout)", "u64(amount)"
    check(source.count(old) == 1, "unbound mutation " + old)
    mutant = Route(name, tag, source.replace(old, new))
    goals, funded = policy(name, tag, mutant)
    solver = solver_for(mutant)
    solver.add(mutant.admitted, funded)
    claim = "transfer_amount" if mutant.vesting else "exact_admission"
    if mutant.vesting:
        solver.add(midpoint(mutant))
    check(solver.check(z.Not(goals[claim])) == z.sat, "missing counterexample for " + new)
    model = solver.model()
    sample = {key: str(model.eval(value, model_completion=True)) for key, value in mutant.before.items()}
    sample["maker_signed"] = z.is_true(model.eval(mutant.signed, model_completion=True))
    sample["transfer"] = str(model.eval(mutant.transfer, model_completion=True))
    return dict(tag=tag, original=old, replacement=new, source_sha256=mutant.source_sha256,
                claim=claim, status="refuted", witness=sample)


def prove(name: str, sources: dict[int, str]) -> dict:
    check(name in ("escrow", "vault", "vesting"), "unsupported custody example")
    tags = [0, 1, 2, 3] if name == "escrow" else [0, 1, 3]
    check(all(type(t) is int for t in sources) and sorted(sources) == tags, "incomplete custody routes")
    report = dict(name=name, solver=z.get_version_string(), routes=[], negative_controls=[],
                  scope="Checked source statements and CPI requests. Assumes valid distinct loader records, "
                        "enforced role and PDA declarations, a stable clock slot and sufficient compute. "
                        "Token balance conclusions assume successful fee-free classic SPL transfers. "
                        "Excludes machine-code equivalence, CPI implementation, rent, rollback and deployment.")
    if name == "vesting":
        report["ratio"] = prove_ratio()
    for tag in tags:
        route = Route(name, tag, sources[tag])
        goals, funded = policy(name, tag, route)
        solver = solver_for(route)
        for label, goal in goals.items():
            result = solver.check(z.Not(goal))
            check(result == z.unsat, f"{name} tag {tag} unproved {label} ({result})")
        solver.add(route.admitted, funded)
        if route.vesting:
            check(solver.check(midpoint(route), z.Not(route.signed), route.transfer == 3) == z.sat,
                  "missing permissionless partial payout")
            solver.add(route.before["clock"] == route.before["until"])
        if tag == 3:
            check(solver.check(route.transfer == 0) == z.sat, "missing empty close")
            solver.add(route.transfer > 0)
        check(solver.check() == z.sat, f"{name} tag {tag} vacuous proof")
        report["routes"].append(dict(tag=tag, source_sha256=route.source_sha256, ir_sha256=route.ir_sha256,
                                     effects=route.effects, claims=dict.fromkeys(goals, "proved")))
        report["negative_controls"].append(negative(name, tag, sources[tag]))
    report["status"] = "proved"
    return report
