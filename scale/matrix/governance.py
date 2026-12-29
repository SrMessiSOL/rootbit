"""Multi-account companion to row 42. See GOVERNANCE.md for the contract."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

from rb.dispatch import bundle
from scale.matrix.frames import updated
from tools.check_bundle import _Layout, check_flow
from tools.check_writes import decode, entrances


PROGRAM, PROPOSAL, OTHER = (Pubkey.from_bytes(bytes([i])*32) for i in range(109, 112))
PAYER, A, B = (Keypair.from_seed(bytes([i])*32) for i in range(112, 115))
DEADLINE = 100_000
MAX = 2**64 - 1
FUNDS = 10**8


@dataclass(frozen=True)
class Vote:
    revision: int
    voter: int
    choice: int
    wrong_actor: bool = False
    signed: bool = True


@dataclass(frozen=True)
class Finalize:
    revision: int


@dataclass(frozen=True)
class Step:
    slot: int  # Relative to the inclusive voting deadline.
    calls: tuple
    error: int | None = None  # Fixtures reject at the last instruction.


@dataclass(frozen=True)
class History:
    label: str
    steps: tuple
    weights: tuple = (51, 50)
    power: int = 101
    threshold: int = 50
    version: int = 0
    other_target: bool = False
    capacity: int = 2


def histories():
    first, second = Vote(0, 0, 1), Vote(1, 1, 2)
    end = Finalize(2)
    for count in (2, 32, 1000):
        yield History(f"threshold {count}", (
            Step(-1, (first,)), Step(0, (second,)), Step(0, (end,), 6412),
            Step(1, (end,)), Step(2, (Finalize(3),), 6411),
            Step(3, (Vote(3, 0, 2),), 6411), Step(4, (Finalize(0),), 6410),
        ), capacity=count)
    yield History("tie", (Step(0, (first, second)), Step(1, (end,))),
                  weights=(50, 50), power=100, threshold=40)
    yield History("below ceiling", (Step(0, (first,)), Step(1, (Finalize(1),))), weights=(50, 51))
    yield History("wide numerator", (Step(0, (first,)), Step(1, (Finalize(1),))),
                  weights=(MAX, 0), power=MAX, threshold=100)
    yield History("empty turnout", (Step(1, (Finalize(0),)),))
    yield History("repeat ballot", (
        Step(-1, (first,)), Step(0, (Vote(1, 0, 2),), 6418), Step(1, (Finalize(1),))))
    yield History("stale rollback", (
        Step(-1, (first, Vote(0, 1, 2)), 6410), Step(0, (first, second)), Step(1, (end,))))
    yield History("third call rollback", (
        Step(0, (first, second, Vote(2, 0, 2)), 6418), Step(1, (Finalize(0),))))
    yield History("finalize rollback", (
        Step(0, (first, second)), Step(1, (end, Vote(3, 1, 1)), 6411), Step(2, (end,))))
    yield History("overweight", (Step(0, (first, second), 6414),), power=100)
    yield History("zero weight", (Step(0, (first,), 6420),), weights=(0, 50))
    yield History("wrong proposal", (Step(0, (Vote(0, 0, 0, True),), 6416),), other_target=True)
    yield History("wrong voter", (Step(0, (Vote(0, 0, 0, True),), 6417),))
    yield History("signature", (Step(0, (Vote(0, 0, 1, signed=False),), 3),))
    yield History("choice bounds", (Step(0, (Vote(0, 0, 0),), 6419),
                                   Step(0, (Vote(0, 0, 3),), 6419)))
    yield History("closed", (Step(1, (first,), 6415),))
    for percent in (0, 101):
        yield History(f"bad threshold {percent}", (Step(1, (Finalize(0),), 6413),), threshold=percent)
    yield History("revision overflow after writes", (Step(0, (Vote(MAX, 0, 1),), 11),), version=MAX)


def records(h):
    proposal = pack("<5QBBQ", h.version, DEADLINE, h.power, 0, 0, h.threshold, 0, 0)
    state = {PROPOSAL: proposal + bytes(range(1, 15))}
    for i in range(h.capacity):
        active = i < 2
        voter = (A, B)[i].pubkey() if active else Pubkey.from_bytes(sha256(pack("<I", i)).digest())
        weight = h.weights[i] if active else 0
        target = OTHER if h.other_target else PROPOSAL
        state[ballot(i)] = bytes(target) + bytes(voter) + pack("<QB", weight, 0) + b"opaque!"
    return state


def ballot(i):
    return Pubkey.from_bytes(sha256(b"ballot" + pack("<I", i)).digest())


def transition(h, previous, votes, calls):
    """Only committed votes count. Derive totals from the voter set, never the VM's tally."""
    state, choices = previous.copy(), votes.copy()
    for action in calls:
        if isinstance(action, Vote):
            choices[action.voter] = action.choice
            key = ballot(action.voter)
            state[key] = updated(state[key], choice=(72, 1, action.choice))
        yes, deny = (sum(h.weights[i] for i in choices if choices[i] == side) for side in (1, 2))
        fields = dict(version=(0, 8, h.version + len(choices) + int(isinstance(action, Finalize))))
        if isinstance(action, Finalize):
            passed = yes * 100 >= h.power * h.threshold and yes > deny
            fields.update(status=(41, 1, 1 if passed else 2), required=(42, 8, -(-h.power*h.threshold // 100)))
        elif action.choice == 1:
            fields["yes"] = (24, 8, yes)
        else:
            fields["deny"] = (32, 8, deny)
        state[PROPOSAL] = updated(state[PROPOSAL], **fields)
    return state, choices


def transaction(step, blockhash):
    calls, signers = [], [PAYER]
    for action in step.calls:
        metas = [AccountMeta(PROPOSAL, False, True)]
        if isinstance(action, Vote):
            actor = (A, B)[action.voter ^ int(action.wrong_actor)]
            metas.extend([AccountMeta(ballot(action.voter), False, True),
                          AccountMeta(actor.pubkey(), action.signed, False)])
            if action.signed and actor not in signers:
                signers.append(actor)
            data = pack("<BQB", 0, action.revision, action.choice)
        else:
            data = pack("<BQ", 1, action.revision)
        calls.append(Instruction(PROGRAM, data, metas))
    return Transaction.new_signed_with_payer(calls, PAYER.pubkey(), signers, blockhash)


def digest(state):
    return sha256(b"".join(bytes(key)+value for key, value in state.items())).hexdigest()


def replay(h, image):
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    state, votes = records(h), {}
    for key, data in state.items():
        vm.set_account(key, Account(FUNDS, data, PROGRAM))
    for actor in (PAYER, A, B):
        vm.set_account(actor.pubkey(), Account(FUNDS, b"", SYSTEM))
    fees = 0
    for index, step in enumerate(h.steps):
        vm.warp_to_slot(DEADLINE + step.slot)
        vm.expire_blockhash()
        tx = transaction(step, vm.latest_blockhash())
        initial = digest(state)
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        actual = result.err() if failed else None
        expected = None
        if step.error is not None:
            expected = TransactionErrorInstructionError(len(step.calls)-1, InstructionErrorCustom(step.error))
        if actual != expected:
            raise ValueError((h.label, index, actual, expected))
        if not failed:
            state, votes = transition(h, state, votes, step.calls)
        meta = result.meta() if failed else result
        fees += meta.fee()
        for key, data in state.items():
            if vm.get_account(key) != Account(FUNDS, data, PROGRAM):
                raise ValueError((h.label, index, key, "unexpected write"))
        if (vm.get_account(PAYER.pubkey()) != Account(FUNDS-fees, b"", SYSTEM)
                or any(vm.get_account(k.pubkey()) != Account(FUNDS, b"", SYSTEM) for k in (A, B))
                or any(meta.inner_instructions()) or meta.return_data().data
                or any(s.startswith("Program log:") for s in meta.logs())):
            raise ValueError((h.label, index, "unexpected effect"))
        receipt = dict(label=h.label, step=index, slot=DEADLINE+step.slot, capacity=h.capacity,
                       tx_sha256=sha256(bytes(tx)).hexdigest(), initial_sha256=initial,
                       final_sha256=digest(state), status=state[PROPOSAL][41],
                       required=int.from_bytes(state[PROPOSAL][42:50], "little"),
                       instructions=len(step.calls), fee=meta.fee(), error=step.error)
        yield receipt, meta.compute_units_consumed()


def build():
    routes = [(i, Path(__file__).with_name(name + ".root").read_text(encoding="utf8"))
              for i, name in enumerate(("governance", "governance_finalize"))]
    common = dict(typed_ranges=True, compact_math=True, register_alloc=True, decode_first=True)
    profiles = dict(control={}, scan=dict(compact_scan=True),
                    combined=dict(compact_scan=True, compact_predicates=True, signed_word=True,
                                  reuse_literals=True, word_proofs=True))
    images, builds = {}, {}
    for name, flags in profiles.items():
        options = dict(common, **flags)
        trace = _Layout()
        image = images[name] = bundle(routes, _trace=trace, **options)
        code = decode(image)
        flow = check_flow(trace, code, entrances(code))
        if len(flow["handler_entries"]) != 2 or image != bundle(routes, **options):
            raise ValueError("linked handlers differ")
        builds[name] = dict(elf_bytes=len(image), sha256=sha256(image).hexdigest(), options=options)
    return images, builds


def measure():
    images, builds = build()
    rows = []
    for h in histories():
        for results in zip(*(replay(h, im) for im in images.values()), strict=True):
            receipt = results[0][0]
            if any(other != receipt for other, _ in results):
                raise ValueError((h.label, "profile mismatch"))
            rows.append(dict(receipt, cu={key: cost for key, (_, cost) in zip(images, results, strict=True)}))
    for index in range(7):
        probes = [r for r in rows if r["label"].startswith("threshold ") and r["step"] == index]
        if ([r["capacity"] for r in probes] != [2, 32, 1000]
                or any((r["cu"], r["tx_sha256"]) != (probes[0]["cu"], probes[0]["tx_sha256"]) for r in probes)):
            raise ValueError("unexpected change with unused ballots")
    return dict(builds=builds, cases=rows)


def summary(report):
    rows = report["cases"]
    accepted = [r for r in rows if r["error"] is None]
    late = sum(r["error"] is not None and r["instructions"] > 1 for r in rows)
    lines = ["### Single-choice governance model", "",
             f'{len(set(r["label"] for r in rows))} histories, {len(accepted)} successful transactions, '
             f'{len(rows)-len(accepted)} rejections including {late} multi-instruction rollbacks. '
             "The totals include repeated probes at 2, 32 and 1,000 provisioned ballots. "
             "Unused records are off the transaction. Local model only, outside the 50-row sample.", "",
             "| Profile | ELF bytes | Accepted CU | Rejected CU | Slower than control |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for name, build_info in report["builds"].items():
        ok = sum(r["cu"][name] for r in accepted)
        bad = sum(r["cu"][name] for r in rows) - ok
        slower = sum(r["cu"][name] > r["cu"]["control"] for r in rows)
        lines.append(f'| {name} | {build_info["elf_bytes"]} | {ok} | {bad} | {slower} |')
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    report = measure()
    out.mkdir(parents=True, exist_ok=True)
    (out / "governance.md").write_text(summary(report), encoding="utf8")
    (out / "governance.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    if (report["builds"]["combined"]["elf_bytes"] > report["builds"]["control"]["elf_bytes"]
            or any(r["cu"]["combined"] > r["cu"]["control"] for r in report["cases"])):
        raise SystemExit("Governance regression. See governance.json for per-case costs.")
