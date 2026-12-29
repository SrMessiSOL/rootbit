"""Signed multi-account conversion histories complementing row 45. See LENDING.md."""
import argparse
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from struct import pack, unpack_from, iter_unpack

from solders.account import Account
from solders.hash import Hash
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
from tools.check_bundle import check_bundle
from tools.check_writes import decode


PROGRAM, POOL, LEFT, RIGHT = (Pubkey.from_bytes(bytes([i])*32) for i in range(121, 125))
PAYER, A, B = (Keypair.from_seed(bytes([i])*32) for i in range(125, 128))
BOOKS = (LEFT, RIGHT)
MAX, WAD, FUNDS = 2**64 - 1, 10**18, 10**9


@dataclass(frozen=True)
class Call:
    revision: int
    amount: int
    op: int = 0
    user: int = 0
    index: int = 0
    minimum: int = 0
    signed: bool = True
    wrong_actor: bool = False


@dataclass(frozen=True)
class History:
    label: str
    steps: tuple
    available: int = 0
    debt: int = 0
    shares: tuple = (0, 0)
    capacity: int = 2
    version: int = 0
    wrong_pool: bool = False
    malformed: bool = False


def batch(n, reject=False):
    return tuple(Call(i, 1, minimum=2 if reject and i == n-1 else 1) for i in range(n))


def histories(max_calls):
    first = Call(0, 100)
    second = Call(1, 50, user=1, index=1)
    for count in (2, 32, 1000):
        yield History(f"capacity {count}", (
            (first,), (Call(1, 10, op=1, minimum=11),), (Call(1, 100, op=1),),
            (Call(2, 7, index=MAX),)), capacity=count)
    yield History("last record", ((Call(0, 3, user=1, index=999),), (Call(1, 1, index=1000),)),
                  capacity=1000)
    yield History("shared reserve", ((first, second), (Call(2, 100, 1), Call(3, 50, 1, 1, 1))))
    yield History("restore prior commit", (
        (first,), (second, Call(2, 3, op=1, minimum=4)), (second,), (Call(3, 1),)))
    yield History("stale third instruction", ((first, second, Call(1, 0, op=2)), (first, second)))
    yield History("fractional debt", ((Call(0, 142),), (Call(1, 142, op=1),)),
                  available=500, debt=509*WAD + 1, shares=(500, 435))
    yield History("illiquid", ((Call(0, 501, op=1),), (Call(0, 500, op=1),)),
                  available=500, debt=500*WAD, shares=(1000, 0))
    yield History("wide conversion", ((Call(0, 2**48, op=1),),),
                  available=2**50, debt=2**50*WAD, shares=(2**50, 0))
    yield History("rounded to zero", ((Call(0, 1),),), available=1, debt=WAD, shares=(1, 0))
    yield History("debt after final share", ((Call(0, 1, op=1, minimum=2),),),
                  available=1, debt=1, shares=(1, 0))
    yield History("zero rate", ((first,),), available=MAX, shares=(1, 0))
    yield History("unbacked shares", ((first,),), shares=(1, 0))
    yield History("unassigned capital", ((first,),), available=1)
    yield History("wrong pool", ((Call(0, 0, wrong_actor=True),),), wrong_pool=True)
    yield History("malformed", ((first,),), malformed=True)
    yield History("overflow after writes", ((Call(MAX, 1),),), version=MAX)
    yield History("input checks", tuple((c,) for c in (
        Call(0, 1, signed=False), Call(0, 0, wrong_actor=True), Call(0, 0, op=2), Call(0, 0),
        Call(0, 1001), Call(0, 1, op=1), Call(0, 1, index=2))))
    for n in (1, 4, max_calls):
        yield History(f"batch {n}", (batch(n, True), batch(n)), capacity=1000)


def records(h):
    pool = (pack("<QQ", h.version, h.available) + h.debt.to_bytes(16, "little")
            + pack("<Q", sum(h.shares)) + b"padding!")
    state = {POOL: pool}
    for user, key in enumerate(BOOKS):
        header = bytes(RIGHT if h.wrong_pool else POOL) + bytes((A, B)[user].pubkey())
        rows = [pack("<QQQ", 0, 0, MAX - i) for i in range(h.capacity)]
        index = h.capacity-1 if user else 0
        rows[index] = pack("<QQQ", 1000, h.shares[user], MAX - index)
        state[key] = header + b"".join(rows) + (b"!" if h.malformed else b"")
    return state


def actor(c):
    return (A, B)[c.user ^ int(c.wrong_actor)]


def transaction(calls, blockhash):
    instructions, signers = [], [PAYER]
    for c in calls:
        holder = actor(c)
        if c.signed and holder not in signers:
            signers.append(holder)
        data = pack("<BQBQQQ", 0, c.revision, c.op, c.index, c.amount, c.minimum)
        instructions.append(Instruction(PROGRAM, data, [
            AccountMeta(POOL, False, True), AccountMeta(BOOKS[c.user], False, True),
            AccountMeta(holder.pubkey(), c.signed, False)]))
    return Transaction.new_signed_with_payer(instructions, PAYER.pubkey(), signers, blockhash)


def batch_limit():
    for n in range(1, 64):
        size = len(bytes(transaction(batch(n), Hash.default())))
        if size > 1232:
            return n-1, size
    raise ValueError("missing wire boundary")


class Reject(Exception):
    pass


def transition(state, c):
    """Derive the quote with exact rationals. Return new bytes only on success."""
    pool, book = state[POOL], state[BOOKS[c.user]]
    revision, available = unpack_from("<QQ", pool)
    supply, = unpack_from("<Q", pool, 32)
    total = available + Fraction(int.from_bytes(pool[16:32], "little"), WAD)
    if not c.signed:
        raise Reject(3)
    if revision != c.revision:
        raise Reject(6460)
    if book[:32] != bytes(POOL):
        raise Reject(6461)
    if book[32:64] != bytes(actor(c).pubkey()):
        raise Reject(6462)
    if c.op > 1:
        raise Reject(6463)
    if not c.amount:
        raise Reject(6464)
    if bool(supply) != bool(total):
        raise Reject(6465)
    rate = Fraction(int(supply*WAD / total), WAD) if supply else Fraction(1)
    if not rate:
        raise Reject(6466)
    output = int(c.amount / rate if c.op else c.amount * rate)
    if output > MAX:
        raise Reject(11)
    if not output:
        raise Reject(6467)
    n, tail = divmod(len(book)-64, 24)
    if tail or c.index >= n:
        raise Reject(13)
    start = 64 + c.index*24
    cash, shares = unpack_from("<QQ", book, start)
    # Net deltas from the holder's perspective. The pool takes the opposite side.
    money, tokens = (output, -c.amount) if c.op else (-c.amount, output)
    if cash + money < 0:
        raise Reject(6468)
    if shares + tokens < 0:
        raise Reject(6469)
    if max(cash + money, shares + tokens) > MAX:
        raise Reject(11)
    if available < money:
        raise Reject(6470)
    if max(available - money, supply + tokens) > MAX:
        raise Reject(11)
    if supply + tokens == 0 and total != money:
        raise Reject(6472)
    if output < c.minimum:
        raise Reject(6471)
    if revision == MAX:
        raise Reject(11)
    after = state.copy()
    after[BOOKS[c.user]] = updated(book, cash=(start, 8, cash + money), shares=(start+8, 8, shares + tokens))
    after[POOL] = updated(pool, revision=(0, 8, revision+1), available=(8, 8, available - money),
                          supply=(32, 8, supply + tokens))
    return after


def expected(h, state, calls):
    pending = state
    for i, c in enumerate(calls):
        try:
            pending = transition(pending, c)
        except Reject as exc:
            return state, i, exc.args[0]
        cash, shares = zip(*(entry for key in BOOKS for entry in iter_unpack("<QQ8x", pending[key][64:])))
        if (sum(cash) + unpack_from("<Q", pending[POOL], 8)[0] != h.available + 2000
                or sum(shares) != unpack_from("<Q", pending[POOL], 32)[0]):
            raise ValueError((h.label, i, "balance conservation"))
    return pending, None, None


def digest(state):
    return sha256(b"".join(bytes(key)+data for key, data in state.items())).hexdigest()


def replay(h, image):
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    state, fees = records(h), 0
    for key, data in state.items():
        vm.set_account(key, Account(FUNDS, data, PROGRAM))
    for key in PAYER, A, B:
        vm.set_account(key.pubkey(), Account(FUNDS, b"", SYSTEM))
    for index, calls in enumerate(h.steps):
        vm.expire_blockhash()
        tx = transaction(calls, vm.latest_blockhash())
        initial = digest(state)
        state, at, error = expected(h, state, calls)
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        actual = result.err() if failed else None
        wanted = None if error is None else TransactionErrorInstructionError(at, InstructionErrorCustom(error))
        if actual != wanted:
            raise ValueError((h.label, index, actual, wanted))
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
        revision, available, supply = unpack_from("<QQ16xQ", state[POOL])
        receipt = dict(label=h.label, step=index, capacity=h.capacity, instructions=len(calls),
                       tx_sha256=sha256(bytes(tx)).hexdigest(), wire_bytes=len(bytes(tx)),
                       initial_sha256=initial, final_sha256=digest(state),
                       revision=revision, available=available, supply=supply,
                       fee=meta.fee(), error=error, failed_at=at)
        yield receipt, meta.compute_units_consumed()


def build():
    source = Path(__file__).with_suffix(".root").read_text(encoding="utf8")
    routes = [(0, source)]
    common = dict(typed_ranges=True, compact_math=True, decode_first=True)
    profiles = dict(control={}, allocated=dict(register_alloc=True),
                    combined=dict(register_alloc=True, compact_scan=True, compact_predicates=True,
                                  signed_word=True, reuse_literals=True, word_proofs=True))
    images, builds = {}, {}
    for name, flags in profiles.items():
        options = dict(common, **flags)
        image = images[name] = bundle(routes, **options)
        proof = check_bundle(routes, image, records=True, reads=True, **options)
        handler, = proof["handlers"]
        assignments, reads = handler["assignments"], handler["scalar_reads"]
        if ([(m["field"], m["offset"], m["stride"]) for m in assignments]
                != [("cash", 0, 24), ("shares", 8, 24)]
                or [(s["account"], s["header"], [s["pc"]]) for s in handler["sites"]]
                != [("book", 64, m["pcs"]) for m in assignments]
                or [(s["account"], s["kind"], s["width"]) for s in reads] != [("book", "guarded", 8)]*2):
            raise ValueError("unexpected linked book effects")
        code = decode(image)
        builds[name] = dict(elf_bytes=len(image), sha256=proof["elf_sha256"], options=options,
                            assignments=assignments, reads=reads,
                            offset_registers=[code[s["pc"]-2][1] for s in reads])
    return images, builds


def measure():
    images, builds = build()
    limit, first_over = batch_limit()
    rows = []
    for h in histories(limit):
        for results in zip(*(replay(h, im) for im in images.values()), strict=True):
            receipt = results[0][0]
            if any(other != receipt for other, _ in results):
                raise ValueError((h.label, "profile mismatch"))
            rows.append(dict(receipt, cu={k: cost for k, (_, cost) in zip(images, results, strict=True)}))
    for i in range(4):
        probes = [r for r in rows if r["label"].startswith("capacity ") and r["step"] == i]
        if ([r["capacity"] for r in probes] != [2, 32, 1000]
                or any((r["cu"], r["tx_sha256"]) != (probes[0]["cu"], probes[0]["tx_sha256"]) for r in probes)):
            raise ValueError("unexpected change with book capacity")
    return dict(builds=builds, cases=rows, max_batch=limit, first_over_bytes=first_over)


def summary(report):
    rows = report["cases"]
    accepted = [r for r in rows if r["error"] is None]
    late = sum((r["failed_at"] or 0) > 0 for r in rows)
    lines = ["### Reserve conversion model", "",
             f'{len(set(r["label"] for r in rows))} histories, {len(accepted)} successful transactions, '
             f'{len(rows)-len(accepted)} rejections including {late} multi-instruction rollbacks. '
             "Matched CU at 2, 32 and 1,000 supplied positions under fixed work. "
             "Local ledger outside the 50-row sample. No token movement.", "",
             "| Profile | ELF bytes | Accepted CU | Rejected CU | Slower than control |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for name, build_info in report["builds"].items():
        ok = sum(r["cu"][name] for r in accepted)
        bad = sum(r["cu"][name] for r in rows) - ok
        slower = sum(r["cu"][name] > r["cu"]["control"] for r in rows)
        lines.append(f'| {name} | {build_info["elf_bytes"]} | {ok} | {bad} | {slower} |')
    lines += ["", "One depositor, 1,000 positions, combined profile", "",
              "| Calls | Wire bytes | Accepted CU | Last call rejected CU |", "| ---: | ---: | ---: | ---: |"]
    for count in (1, 4, report["max_batch"]):
        bad, ok = (r for r in rows if r["label"] == f"batch {count}")
        if bad["failed_at"] != count-1 or ok["error"] is not None:
            raise ValueError("unexpected batch outcome")
        lines.append(f'| {count} | {ok["wire_bytes"]} | {ok["cu"]["combined"]} | {bad["cu"]["combined"]} |')
    lines += ["", f'The next signed transaction is {report["first_over_bytes"]} bytes, '
              "over the 1,232-byte budget. Its size is measured offline."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    report = measure()
    out.mkdir(parents=True, exist_ok=True)
    (out / "lending.md").write_text(summary(report), encoding="utf8")
    (out / "lending.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    if (report["builds"]["combined"]["elf_bytes"] > report["builds"]["control"]["elf_bytes"]
            or any(r["cu"]["combined"] > r["cu"]["control"] for r in report["cases"])):
        raise SystemExit("Lending regression. See lending.json for per-case costs.")
