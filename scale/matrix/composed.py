"""Signed compositional accounting across five instructions. See COMPOSED.md."""
import argparse
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
from struct import iter_unpack, pack, unpack_from

from solders.account import Account
from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

from rb.dispatch import bundle
from scale.matrix import governance, lending
from scale.matrix.frames import updated
from scale.matrix.governance import PROPOSAL, DEADLINE, Vote, Finalize, Step, ballot
from scale.matrix.lending import A, B, BOOKS, POOL, PROGRAM, PAYER, FUNDS, MAX, Call, Reject
from tools.check_bundle import check_bundle

DESK = Pubkey.from_bytes(bytes([128])*32)


@dataclass(frozen=True)
class Enroll:
    revision: int
    amount: int
    tag: int = 1
    user: int = 0
    index: int = 0
    minimum: int = 0
    signed: bool = True
    wrong_actor: bool = False
    wrong_book: bool = False


@dataclass(frozen=True)
class Scenario:
    label: str
    steps: tuple
    capacity: int = 2
    x: int = 2000
    y: int = 1000
    backing: int = 1500
    trade_bps: int = 30
    mint_bps: int = 100
    version: int = 0
    mismatch: str = ""


def batch(count):
    return tuple(Enroll(i, 30, tag=1+i%2) for i in range(count))


def histories(limit):
    redeem = Call(0, 400, op=1)
    stake = Enroll(0, 1200, tag=2, minimum=792)
    buy = Enroll(1, 100, minimum=47)
    # A successful instruction consumes a balance created earlier in this transaction.
    for capacity in (2, 32, 1000):
        yield Scenario(f"capacity {capacity}", (
            Step(-1, (redeem, stake, replace(buy, minimum=48)), 6508),
            Step(-1, (redeem, stake, buy, Vote(2, 0, 1))),
            Step(0, (Enroll(3, 1),), 6502),
            Step(1, (Finalize(3),)), Step(2, (Finalize(4),), 6411)), capacity=capacity)
    other = replace(buy, user=1, index=999, amount=750)
    yes, no = Vote(2, 0, 1), Vote(3, 1, 2)
    yield Scenario("two voters last record", (
        Step(-3, (redeem, stake)), Step(-2, (other, yes, Vote(2, 1, 2)), 6410),
        Step(-1, (other, yes)), Step(0, (no,)), Step(1, (Finalize(4),))), capacity=1000)
    yield Scenario("freeze at first vote", (
        Step(-2, (redeem, stake, Vote(1, 0, 2), buy), 6410),
        Step(-1, (redeem, stake, Vote(1, 0, 2), replace(buy, revision=2)), 6502),
        Step(0, (redeem, stake, Vote(1, 0, 2))), Step(1, (Finalize(2),))))
    yield Scenario("finalize rollback", (
        Step(-2, (redeem, stake, buy)), Step(0, (yes, Finalize(3)), 6412),
        Step(0, (yes,)), Step(1, (Finalize(3), Enroll(4, 1)), 6411), Step(2, (Finalize(3),))))
    yield Scenario("redeposit after rollback", (
        Step(-2, (redeem, stake, Call(1, 201)), 6468),
        Step(-1, (redeem, stake, Call(1, 200))), Step(0, (buy,), 6468),
        Step(1, (Finalize(1),))))
    yield Scenario("binding and guards", tuple(Step(0, (c,), error) for c, error in (
        (stake, 6468), (Enroll(0, 0, signed=False), 3), (Enroll(1, 0, wrong_actor=True), 6410),
        (Enroll(0, 0, wrong_actor=True), 6417), (Enroll(0, 10, wrong_book=True), 6462),
        (Enroll(0, 0), 6503), (Enroll(0, 1), 6507), (Enroll(0, 1, 2), 6507),
        (Enroll(0, 2, 2), 6507), (Enroll(0, 100, index=2), 13), (Enroll(0, 100, index=MAX), 13))))
    for target, code in (("desk", 6500), ("reserve", 6501), ("ballot", 6416)):
        yield Scenario(f"wrong {target}", (Step(0, (Enroll(0, 0),), code),), mismatch=target)
    yield Scenario("deadline", (Step(1, (Enroll(0, 1),), 6415), Step(2, (Finalize(0),), 6413)))
    yield Scenario("late version overflow", (Step(-1, (redeem, replace(stake, revision=MAX)), 11),),
                   version=MAX)
    yield Scenario("inventory overflow", (Step(0, (Enroll(0, 10),), 11),), x=MAX)
    yield Scenario("bad fees", (Step(0, (Enroll(0, 10),), 6505),
                               Step(0, (Enroll(0, 10, 2),), 6505)), trade_bps=10000, mint_bps=10001)
    yield Scenario("large pool product", (Step(0, (Enroll(0, 450), Enroll(1, 500, 2))),),
                   x=2**60, y=2**61, backing=2**62, trade_bps=0, mint_bps=0)
    for n in (1, 4, limit):
        calls = batch(n)
        yield Scenario(f"batch {n}", (Step(0, calls[:-1]+(replace(calls[-1], minimum=MAX),), 6508),
                                      Step(0, calls)), capacity=1000)


def records(h):
    initial = lending.History(h.label, (), available=1000, shares=(500, 500), capacity=h.capacity)
    state = lending.records(initial)
    reserve = PROPOSAL if h.mismatch == "reserve" else POOL
    election = POOL if h.mismatch == "desk" else PROPOSAL
    target = POOL if h.mismatch == "ballot" else PROPOSAL
    state[DESK] = (bytes(reserve)+bytes(election)+pack("<5QHH", h.x, h.y, h.backing, h.y, 0,
                                                      h.trade_bps, h.mint_bps)+bytes(range(1, 13)))
    state[PROPOSAL] = pack("<5QBBQ", h.version, DEADLINE, 0, 0, 0, 50, 0, 0)+bytes(range(1, 15))
    for i, actor in enumerate((A, B)):
        state[ballot(i)] = bytes(target)+bytes(actor.pubkey())+pack("<QB", 0, 0)+b"opaque!"
    return state


def book(c):
    return BOOKS[c.user ^ int(c.wrong_book)]


def transaction(calls, blockhash):
    signers, instructions = [PAYER], []
    for c in calls:
        if isinstance(c, Call):
            roles = [POOL, BOOKS[c.user]]
            data = pack("<BQBQQQ", 0, c.revision, c.op, c.index, c.amount, c.minimum)
        elif isinstance(c, Enroll):
            roles = [DESK, PROPOSAL, ballot(c.user), book(c)]
            data = pack("<B4Q", c.tag, c.revision, c.index, c.amount, c.minimum)
        elif isinstance(c, Vote):
            roles = [PROPOSAL, ballot(c.voter)]
            data = pack("<BQB", 3, c.revision, c.choice)
        else:
            roles = [PROPOSAL]
            data = pack("<BQ", 4, c.revision)
        metas = [AccountMeta(k, False, True) for k in roles]
        if not isinstance(c, Finalize):
            i = c.voter if isinstance(c, Vote) else c.user
            who = (A, B)[i ^ int(c.wrong_actor)]
            if c.signed and who not in signers:
                signers.append(who)
            metas.append(AccountMeta(who.pubkey(), c.signed, False))
        instructions.append(Instruction(PROGRAM, data, metas))
    return Transaction.new_signed_with_payer(instructions, PAYER.pubkey(), signers, blockhash)


def require(ok, code):
    if not ok:
        raise Reject(code)


def transition(state, c, slot):
    """Price a purchase by solving for the least inventory retaining the product."""
    if isinstance(c, Call):
        return lending.transition(state, c)
    desk, proposal = state[DESK], state[PROPOSAL]
    version, end, power, yes, deny, threshold, status = unpack_from("<5QBB", proposal)
    weights = tuple(unpack_from("<Q", state[ballot(i)], 64)[0] for i in (0, 1))
    choices = {i: state[ballot(i)][72] for i in (0, 1) if state[ballot(i)][72]}
    require(isinstance(c, Finalize) or c.signed, 3)
    require(c.revision == version, 6410)
    require(status == 0, 6411)
    if isinstance(c, Finalize):
        require(slot > end, 6412)
        require(power > 0, 6413)
    else:
        require(slot <= end, 6415)
    if isinstance(c, (Vote, Finalize)):
        if isinstance(c, Vote):
            require(c.voter not in choices, 6418)
            require(weights[c.voter] > 0, 6420)
        model = governance.History("", (), weights, power, threshold, version-len(choices))
        return governance.transition(model, state, choices, [c])[0]
    account, ticket = state[book(c)], state[ballot(c.user)]
    require(desk[32:64] == bytes(PROPOSAL), 6500)
    require(desk[:32] == account[:32], 6501)
    require(ticket[:32] == bytes(PROPOSAL), 6416)
    actor = bytes(lending.actor(c).pubkey())
    require(ticket[32:64] == actor, 6417)
    require(account[32:64] == actor, 6462)
    require(not (yes or deny), 6502)
    require(c.amount > 0, 6503)
    offset = 64+24*c.index
    require(offset+24 <= len(account), 13)
    cash, = unpack_from("<Q", account, offset)
    require(cash >= c.amount, 6468)
    x, y, backing, supply, manager, trade, mint = unpack_from("<5QHH", desk, 64)
    if c.tag == 1:
        require(x and y, 6504)
        require(trade < 10000, 6505)
        charge = max(int(trade > 0), trade*c.amount//10000)
        require(x+c.amount <= MAX, 11)
        retained = -(-(x*y) // (x+c.amount-charge))
        output = y-retained
        after = updated(desk, x=(64, 8, x+c.amount), y=(72, 8, retained))
    else:
        require(backing and supply, 6504)
        require(mint < 10000, 6505)
        minted = c.amount*supply//backing
        output = minted*(10000-mint)//10000
        require(max(backing+c.amount, supply+minted) <= MAX, 11)
        after = updated(desk, backing=(80, 8, backing+c.amount), supply=(88, 8, supply+minted),
                        manager=(96, 8, manager+minted-output))
    require(output > 0, 6507)
    require(max(power+output, version+1) <= MAX, 11)
    require(output >= c.minimum, 6508)
    result = state.copy()
    result[book(c)] = updated(account, cash=(offset, 8, cash-c.amount))
    result[DESK] = after
    result[ballot(c.user)] = updated(ticket, weight=(64, 8, weights[c.user]+output))
    result[PROPOSAL] = updated(proposal, power=(16, 8, power+output), version=(0, 8, version+1))
    return result


def invariants(h, before, state):
    cash, shares = zip(*(pair for k in BOOKS for pair in iter_unpack("<QQ8x", state[k][64:])))
    available, collateral = unpack_from("<Q16xQ", state[POOL], 8)
    x, y, backing, supply, manager = unpack_from("<5Q", state[DESK], 64)
    prior_x, prior_y = unpack_from("<QQ", before[DESK], 64)
    power, yes, deny = unpack_from("<3Q", state[PROPOSAL], 16)
    votes = [unpack_from("<QB", state[ballot(i)], 64) for i in (0, 1)]
    if (sum(cash)+available+x+backing != 3000+h.x+h.backing or sum(shares) != collateral
            or x*y < prior_x*prior_y or y+manager+power != supply
            or power != sum(w for w, _ in votes)
            or (yes, deny) != tuple(sum(w for w, v in votes if v == side) for side in (1, 2))):
        raise ValueError((h.label, "conservation or tally"))


def expected(h, state, step):
    pending = state
    for i, action in enumerate(step.calls):
        try:
            next_state = transition(pending, action, DEADLINE+step.slot)
        except Reject as exc:
            if i == len(step.calls)-1 and exc.args == (step.error,):
                return state
            raise ValueError((h.label, "unexpected oracle rejection", i, step.error, exc.args)) from exc
        invariants(h, pending, next_state)
        pending = next_state
    if step.error is not None:
        raise ValueError((h.label, "missing oracle rejection", step.error))
    return pending


def replay(h, image):
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    state, fees = records(h), 0
    for key, data in state.items():
        vm.set_account(key, Account(FUNDS, data, PROGRAM))
    for key in PAYER, A, B:
        vm.set_account(key.pubkey(), Account(FUNDS, b"", SYSTEM))
    for i, step in enumerate(h.steps):
        vm.warp_to_slot(DEADLINE+step.slot)
        vm.expire_blockhash()
        tx = transaction(step.calls, vm.latest_blockhash())
        initial = lending.digest(state)
        state = expected(h, state, step)
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        actual = result.err() if failed else None
        wanted = None
        if step.error is not None:
            wanted = TransactionErrorInstructionError(len(step.calls)-1, InstructionErrorCustom(step.error))
        if actual != wanted:
            raise ValueError((h.label, i, actual, wanted))
        meta = result.meta() if failed else result
        fees += meta.fee()
        for key, data in state.items():
            if vm.get_account(key) != Account(FUNDS, data, PROGRAM):
                raise ValueError((h.label, i, key, "unexpected write"))
        if (vm.get_account(PAYER.pubkey()) != Account(FUNDS-fees, b"", SYSTEM)
                or any(vm.get_account(k.pubkey()) != Account(FUNDS, b"", SYSTEM) for k in (A, B))
                or any(meta.inner_instructions()) or meta.return_data().data
                or any(s.startswith("Program log:") for s in meta.logs())):
            raise ValueError((h.label, i, "unexpected effect"))
        power, yes, deny = unpack_from("<3Q", state[PROPOSAL], 16)
        receipt = dict(label=h.label, step=i, capacity=h.capacity, slot=DEADLINE+step.slot,
                       tags=[ix.data[0] for ix in tx.message.instructions],
                       tx_sha256=sha256(bytes(tx)).hexdigest(), wire_bytes=len(bytes(tx)),
                       initial_sha256=initial, final_sha256=lending.digest(state),
                       power=power, yes=yes, deny=deny, status=state[PROPOSAL][41],
                       fee=meta.fee(), error=step.error)
        yield receipt, meta.compute_units_consumed()


def build():
    names = ("lending", "composed", "composed", "governance", "governance_finalize")
    routes = [(i, Path(__file__).with_name(name+".root").read_text(encoding="utf8"))
              for i, name in enumerate(names)]
    profiles = dict(control={}, optimized=dict(register_alloc=True, compact_scan=True,
                    compact_predicates=True, signed_word=True, reuse_literals=True, word_proofs=True))
    profiles["packed"] = dict(profiles["optimized"], packed_loads=True, prefix_loops=True)
    profiles["ratio"] = dict(profiles["packed"], wide_ratio=True)
    images, builds = {}, {}
    for name, flags in profiles.items():
        options = dict(typed_ranges=True, compact_math=True, decode_first=True, **flags)
        image = images[name] = bundle(routes, **options)
        proof = check_bundle(routes, image, records=True, reads=True, **options)
        evidence = []
        for handler in proof["handlers"]:
            assignments, reads = handler["assignments"], handler["scalar_reads"]
            if ([(m["field"], m["offset"], m["stride"]) for m in assignments]
                    != [("cash", 0, 24), ("shares", 8, 24)][:len(assignments)]
                    or [(s["account"], s["header"], [s["pc"]]) for s in handler["sites"]]
                    != [("book", 64, m["pcs"]) for m in assignments]
                    or [(s["account"], s["kind"], s["width"]) for s in reads]
                    != [("book", "guarded", 8)]*len(assignments)):
                raise ValueError("unexpected dynamic book effects")
            evidence.append(dict(tags=handler["selectors"], assignments=assignments, reads=reads))
        if [(item["tags"], len(item["assignments"])) for item in evidence] != [
                ([0], 2), ([1, 2], 1), ([3], 0), ([4], 0)]:
            raise ValueError("unexpected linked entry inventory")
        builds[name] = dict(elf_bytes=len(image), sha256=proof["elf_sha256"], options=options,
                            handlers=evidence)
    return images, builds


def measure():
    images, builds = build()
    from rb.checks.effect_cli import review
    checked, contract = review(Path(__file__).with_suffix(".json"))
    if checked != images["ratio"] or contract["elf_sha256"] != builds["ratio"]["sha256"]:
        raise ValueError("CLI effects contract does not reproduce the measured ELF")
    builds["ratio"]["contract"] = contract
    sizes = [len(bytes(transaction(batch(i), Hash.default()))) for i in range(1, 33)]
    limit = next(i for i, size in enumerate(sizes) if size > 1232)
    rows = []
    for h in histories(limit):
        for results in zip(*(replay(h, im) for im in images.values()), strict=True):
            receipt = results[0][0]
            if any(other != receipt for other, _ in results):
                raise ValueError((h.label, "profile mismatch"))
            rows.append(dict(receipt, cu={key: cost for key, (_, cost) in zip(images, results, strict=True)}))
    for step in range(5):
        probes = [r for r in rows if r["label"].startswith("capacity ") and r["step"] == step]
        if ([r["capacity"] for r in probes] != [2, 32, 1000]
                or any((r["cu"], r["tx_sha256"]) != (probes[0]["cu"], probes[0]["tx_sha256"]) for r in probes)):
            raise ValueError("unexpected change with supplied capacity")
    return dict(builds=builds, cases=rows, max_batch=limit, first_over_bytes=sizes[limit])


def summary(report):
    rows = report["cases"]
    accepted = [r for r in rows if r["error"] is None]
    late = sum(len(r["tags"]) > 1 and r["error"] is not None for r in rows)
    lines = ["### Reserve, staking, swaps and governance", "",
             f'{len(set(r["label"] for r in rows))} histories, {len(accepted)} successes, '
             f'{len(rows)-len(accepted)} rejections including {late} multi-instruction rollbacks. '
             "Identical CU for the same signed transactions with 2, 32 and 1,000 supplied positions. "
             "Five selectors share one ELF per profile. Synthetic balances, outside the matrix score.", "",
             "| Profile | ELF bytes | Success CU | Rejection CU | Higher CU vs control |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for name, build_info in report["builds"].items():
        ok = sum(r["cu"][name] for r in accepted)
        bad = sum(r["cu"][name] for r in rows)-ok
        slower = sum(r["cu"][name] > r["cu"]["control"] for r in rows)
        lines.append(f'| {name} | {build_info["elf_bytes"]} | {ok} | {bad} | {slower} |')
    saved = sum(r["cu"]["ratio"] < r["cu"]["packed"] for r in rows)
    extra = sum(r["cu"]["ratio"] > r["cu"]["packed"] for r in rows)
    lines += ["", f"Adding wide_ratio to packed makes {saved} transactions cheaper and {extra} more expensive.",
              "", "One holder, 1,000 positions, alternating swaps and staking, ratio profile", "",
              "| Calls | Wire bytes | Success CU | Late minimum failure CU |", "| ---: | ---: | ---: | ---: |"]
    for n in (1, 4, report["max_batch"]):
        fail, ok = (r for r in rows if r["label"] == f"batch {n}")
        if (fail["error"] != 6508 or ok["error"] is not None or fail["wire_bytes"] != ok["wire_bytes"]
                or ok["wire_bytes"] > 1232 or len(ok["tags"]) != n or fail["tags"] != ok["tags"]):
            raise ValueError("unexpected batch outcome")
        lines.append(f'| {n} | {ok["wire_bytes"]} | {ok["cu"]["ratio"]} | {fail["cu"]["ratio"]} |')
    lines += ["", f'The next signed transaction measures {report["first_over_bytes"]} '
              "bytes offline, over the 1,232-byte transaction budget."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    report = measure()
    out.mkdir(parents=True, exist_ok=True)
    (out / "composed.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / "composed.md").write_text(summary(report), encoding="utf8")
    for prior, name in (("control", "packed"), ("packed", "ratio")):
        if (report["builds"][name]["elf_bytes"] > report["builds"][prior]["elf_bytes"]
                or any(r["cu"][name] > r["cu"][prior] for r in report["cases"])):
            raise SystemExit(f"Composed profile regression in {name}. See composed.json for individual receipts.")
