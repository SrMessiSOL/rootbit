"""Signed Foundation transfers and Anchor account operations, including error ordering."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError

from rb.dispatch import bundle
from .catalog import COMMIT
from .paired import ACTOR, CHANGED, HERE, NEW, OPTIONS, OTHER, PAYER, STATE, SYSTEM


CORE_ID = Pubkey.from_bytes(bytes([91]) * 32)
ANCHOR = {
    "counter": ("counter/anchor/programs/counter_anchor", "BmDHboaj1kBUoinJKKSRqKfMeRKJqQqEbUj1VgzeQe4A"),
    "lever": ("cross-program-invocation/anchor/programs/lever", "A6GUsa5Ej8iWzMMP3B6otFVB5aaUckVm8a31Y5TMLYRV"),
    "checking": ("checking-accounts/anchor/programs/anchor-program-example", "ECWPhR3rJbaPfyNFgphnjxSEexbTArc7vxD8fnW6tgKw"),
}
GROUPS = {"core": ("native", "pinocchio"), "anchor": tuple(ANCHOR)}
FEE, FUND = PAYER.pubkey(), ACTOR.pubkey()
CASH = 10**8


def target(example):
    if example in ANCHOR:
        path, address = ANCHOR[example]
        return "basics/" + path, "anchor", Pubkey.from_string(address)
    return f"basics/transfer-sol/{example}/program", example, CORE_ID


def build(example):
    def source(name):
        return (HERE / f"extra_{name}.root").read_text(encoding="utf8")

    if example in GROUPS["core"]:
        # This bundle is the entry point. It validates the opcode before
        # dispatch, so neither transfer handler needs a second comparison.
        errors = {"accounts": "NotEnoughAccountKeys", "signer.payer": "MissingRequiredSignature",
                  "instruction": "BorshIoError" if example == "native" else "InvalidInstructionData"}
        return bundle([(0, source("transfer_cpi")), (1, source("transfer_direct"))], errors=errors, **OPTIONS)
    errors = {"accounts": 3005, "instruction": 101}
    if example == "checking":
        errors.update({"signer.payer": 3010, "mut.candidate": 2000, "mut.changed": 2000,
                       "owner.changed": 2004, "target.system": 3008})
    else:
        errors.update({"owner.state": 3007, "size.state": 3003, "mut.state": 2000})
    tag = {"counter": 11, "lever": 226, "checking": 183}[example]
    return bundle([(tag, source(example))], errors=errors, owner_before_size=True,
                  writable_after_guards=True, **OPTIONS)


@dataclass(frozen=True)
class Case:
    name: str
    accounts: dict
    calls: list
    changes: dict
    error: int | str | None = None
    peer_error: int | str | None = None
    transfers: tuple = ()
    inner: tuple = ()
    additional_signers: tuple = ()

    def expected_trace(self):
        if self.inner and self.transfers:
            raise ValueError("ambiguous inner instruction model")
        return self.inner or tuple((i, 2, SYSTEM, (FUND, STATE), pack("<IQ", 2, amount))
                                   for i, amount in enumerate(self.transfers))


def transfers(example, program):
    for op, route in enumerate(("system", "direct")):
        owner = program if op else SYSTEM
        accounts = {FUND: Account(CASH, b"", owner), STATE: Account(CASH, b"", SYSTEM)}

        def case(name, amounts, error=None, peer_error=None, *, missing=False, signed=True):
            metas = [AccountMeta(FUND, signed, True), AccountMeta(STATE, False, True)]
            if not op:
                metas.append(AccountMeta(SYSTEM, False, False))
            calls = [Instruction(program, pack("<BQ", op, value), metas[:-1] if missing and i == len(amounts)-1
                                 else metas) for i, value in enumerate(amounts)]
            changes = {} if error is not None else {
                FUND: Account(CASH-sum(amounts), b"", owner), STATE: Account(CASH+sum(amounts), b"", SYSTEM)}
            cpis = () if op or not signed else amounts[:-1] if missing else amounts
            return Case(f"{route} {name}", accounts, calls, changes, error, peer_error, cpis)

        yield case("zero", (0,))
        yield case("one lamport", (1,))
        yield case("two transfers", (1000, 999999))
        yield case("missing account", (1,), "NotEnoughAccountKeys", missing=True)
        yield case("rollback missing account", (10, 20), "NotEnoughAccountKeys", missing=True)
        if op:
            yield case("unsigned", (1,), "MissingRequiredSignature", signed=False)
        else:
            yield case("insufficient funds", (CASH+1,), 1)
            yield case("rollback insufficient funds", (10, CASH), 1)
            yield case("unsigned", (1,), "MissingRequiredSignature", "PrivilegeEscalation", signed=False)
    invalid = "BorshIoError" if example == "native" else "InvalidInstructionData"
    yield Case("unknown operation", {}, [Instruction(program, b"\xff"+bytes(8), [])], {}, invalid)


def discriminator(name):
    return sha256(name.encode("ascii")).digest()[:8]


def state_cases(example, program):
    counter = example == "counter"
    call_id = discriminator("global:increment" if counter else "global:switch_power")
    account_id = discriminator("account:Counter" if counter else "account:PowerStatus")

    def account(value, wrong_owner=False, bad_id=False, short=False):
        # Nonzero padding makes unrequested writes to the unused bytes observable.
        body = pack("<Q", value) if counter else bytes([value]) + b"padding"
        data = (bytes(8) if bad_id else account_id) + (b"" if short else body)
        return Account(CASH, data, SYSTEM if wrong_owner else program)

    def case(name, error=None, peer_error=None, *, start=0, count=1, readonly=False,
             invalid_call=False, missing=False, invalid_utf8=False, **layout):
        calls = []
        for i in range(count):
            last = i == count-1
            tag = call_id[:-1] + bytes([call_id[-1] ^ 1]) if last and invalid_call else call_id
            visitor = b"\xff" if last and invalid_utf8 else bytes([65+i])
            data = tag if counter else tag + pack("<I", len(visitor)) + visitor
            metas = [] if last and missing else [AccountMeta(STATE, False, not readonly)]
            calls.append(Instruction(program, data, metas))
        final = start + count if counter else start ^ (count % 2)
        changes = {} if error is not None else {STATE: account(final)}
        return Case(name, {STATE: account(start, **layout)}, calls, changes, error, peer_error)

    yield case("initial")
    yield case("boundary", start=2**64-2 if counter else 1)
    yield case("two updates", start=1, count=2)
    yield case("missing state", 3005, missing=True)
    yield case("rollback missing state", 3005, count=2, missing=True)
    yield case("readonly", 2000, readonly=True)
    yield case("owner", 3007, wrong_owner=True)
    yield case("account discriminator", 3002, bad_id=True)
    yield case("short state", 3003, short=True)
    yield case("owner and short state", 3007, wrong_owner=True, short=True)
    yield case("instruction discriminator", 101, invalid_call=True)
    yield case("rollback wrong instruction", 101, count=2, invalid_call=True)
    yield case("readonly and wrong owner", 3007, readonly=True, wrong_owner=True)
    yield case("readonly and wrong discriminator", 3002, readonly=True, bad_id=True)
    if not counter:
        yield case("invalid boolean", 3003, start=2)
        yield case("invalid UTF-8", 102, invalid_utf8=True)
        yield case("rollback invalid UTF-8", 102, invalid_utf8=True, count=2)


def checks(program):
    data = discriminator("global:check_accounts")
    for name, error, peer_error in (
        ("valid", None, None), ("funded candidate", None, None), ("unsigned", 3010, None),
        ("readonly candidate", 2000, None), ("readonly changed", 2000, None), ("owner", 2004, None),
        ("missing system", 3005, None), ("wrong system", 3008, None),
        ("unsigned and readonly", 3010, None), ("readonly and wrong system", 3008, None),
    ):
        accounts = {FUND: Account(CASH, b"", SYSTEM),
                    CHANGED: Account(CASH, b"unchanged", SYSTEM if name == "owner" else program)}
        if name == "funded candidate":
            accounts[NEW] = Account(CASH, b"", SYSTEM)
        metas = [AccountMeta(FUND, "unsigned" not in name, False),
                 AccountMeta(NEW, False, name != "readonly candidate"),
                 AccountMeta(CHANGED, False, "readonly" not in name or name == "readonly candidate")]
        if name != "missing system":
            metas.append(AccountMeta(OTHER if "wrong system" in name else SYSTEM, False, False))
        yield Case(name, accounts, [Instruction(program, data, metas)], {}, error, peer_error)


def cases(example):
    _, _, program = target(example)
    if example in GROUPS["core"]:
        return transfers(example, program)
    return checks(program) if example == "checking" else state_cases(example, program)


def signed(case):
    signers = [PAYER, *case.additional_signers]
    if any(m.pubkey == FUND and m.is_signer for ix in case.calls for m in ix.accounts):
        signers.append(ACTOR)
    return Transaction.new_signed_with_payer(case.calls, FEE, signers, LiteSVM().latest_blockhash())


def state_hash(accounts):
    # The same message can run against different initial account states.
    # Keep a separate digest of the fixture accounts, excluding the ELF and fee.
    entries = sorted((str(k), None if v is None else bytes(v).hex()) for k, v in accounts.items())
    return sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()


def replay(image, case, tx, error, *, dependencies=()):
    program = case.calls[0].program_id
    vm = LiteSVM()
    vm.add_program(program, image)
    for key, elf in dependencies:
        vm.add_program(key, elf)
    vm.set_account(FEE, Account(CASH, b"", SYSTEM))
    for key, account in case.accounts.items():
        vm.set_account(key, account)
    keys = tx.message.account_keys
    after = {k: vm.get_account(k) for k in set(keys) | case.accounts.keys() | {k for k, _ in dependencies}}
    fee = 5000 * len(tx.signatures)
    after[FEE] = Account(CASH-fee, b"", SYSTEM)
    if error is None:
        after.update(case.changes)
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    expected = None
    if error is not None:
        reason = InstructionErrorCustom(error) if isinstance(error, int) else getattr(InstructionErrorFieldless, error)
        expected = TransactionErrorInstructionError(len(case.calls)-1, reason)
    actual = result.err() if failed else None
    if actual != expected or meta.fee() != fee or meta.compute_units_consumed() <= 0:
        raise ValueError((case.name, "unexpected result", actual, expected, meta.fee()))
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError((case.name, "account drift", key))
    trace = []
    for outer, group in enumerate(meta.inner_instructions()):
        for item in group:
            ix = item.instruction()
            trace.append((outer, item.stack_height(), keys[ix.program_id_index],
                          tuple(keys[i] for i in ix.accounts), bytes(ix.data)))
    if tuple(trace) != case.expected_trace():
        raise ValueError((case.name, "unexpected transfer trace", trace))
    return meta.compute_units_consumed()


def compare(example, peer):
    path, _, program = target(example)
    return compare_cases(path, program, build(example), peer, cases(example))


def compare_cases(path, program, image, peer, trials, *, compact=None, dependencies=()):
    """Replay the same signed input and model twice per build, including optional scan trials."""
    matched, differences = [], []
    for case in trials:
        tx = signed(case)
        peer_error = case.error if case.peer_error is None else case.peer_error
        costs = []
        variants = [(image, case.error), (peer, peer_error)]
        if compact is not None:
            variants.append((compact, case.error))
        for binary, error in variants:
            cost = replay(binary, case, tx, error, dependencies=dependencies)
            if cost != replay(binary, case, tx, error, dependencies=dependencies):
                raise ValueError((path, case.name, "compute drift"))
            costs.append(cost)
        row = dict(name=case.name, tx_sha256=sha256(bytes(tx)).hexdigest(), fee=5000 * len(tx.signatures),
                   before_sha256=state_hash(case.accounts), after_sha256=state_hash(case.accounts | case.changes),
                   input_hex=[ix.data.hex() for ix in case.calls], cpis=len(case.expected_trace()),
                   transfers=list(case.transfers), error_index=len(case.calls)-1 if case.error is not None else None,
                   rootbit_error=case.error, upstream_error=peer_error, rootbit_cu=costs[0], upstream_cu=costs[1])
        if case.inner:
            row["inner"] = [[i, height, str(pid), list(map(str, keys)), data.hex()]
                            for i, height, pid, keys, data in case.inner]
        if compact is not None:
            row["compact_cu"] = costs[2]
        (matched if case.error == peer_error else differences).append(row)
    result = dict(path=path, program_id=str(program), rootbit_bytes=len(image), rootbit_sha256=sha256(image).hexdigest(),
                  upstream_bytes=len(peer), upstream_sha256=sha256(peer).hexdigest(), cases=matched, differences=differences)
    if compact is not None:
        result.update(compact_bytes=len(compact), compact_sha256=sha256(compact).hexdigest())
    return result


def run(group, inventory, elf_dir):
    return run_examples(GROUPS[group], target, compare, inventory, elf_dir)


def inventory_loader(inventory, elf_dir):
    data = json.loads(inventory.read_text(encoding="utf8"))
    probes = {row["path"]: row for row in data["rows"]}
    if data["commit"] != COMMIT or len(probes) != len(data["rows"]):
        raise ValueError("unexpected upstream inventory")

    def load(path, framework, program):
        probe = probes.get(path, {})
        peer = (elf_dir / (path + ".so")).read_bytes()
        if (probe.get("elf_sha256") != sha256(peer).hexdigest() or probe.get("elf_bytes") != len(peer)
                or probe.get("framework") != framework or probe.get("topic") != path.split("/" + framework + "/")[0]
                or probe.get("program_id") != str(program)):
            raise ValueError(("unmatched upstream image", path))
        return peer
    return load


def run_examples(examples, target, compare, inventory, elf_dir):
    load = inventory_loader(inventory, elf_dir)
    return [compare(example, load(*target(example))) for example in examples]


def save(group, rows, out, *, report="extra", description=None):
    out.mkdir(parents=True, exist_ok=True)
    cases = [c for row in rows for c in row["cases"]]
    differences = [c for row in rows for c in row["differences"]]
    totals = dict(paths=len(rows), matched=len(cases), differences=len(differences),
                  distinct_transactions=len({c["tx_sha256"] for c in cases}),
                  success=sum(c["rootbit_error"] is None for c in cases),
                  rejected=sum(c["rootbit_error"] is not None for c in cases),
                  cpis=sum(c["cpis"] for c in cases),
                  lower=sum(c["rootbit_cu"] < c["upstream_cu"] for c in cases),
                  equal=sum(c["rootbit_cu"] == c["upstream_cu"] for c in cases),
                  higher=sum(c["rootbit_cu"] > c["upstream_cu"] for c in cases))
    body = dict(commit=COMMIT, group=group, totals=totals, rows=rows)
    scope = ("System and direct SOL transfers on funded, distinct accounts. "
             "Native and Pinocchio reuse signed messages." if group == "core" else
             "Increment, switch with one-byte names and account validation. Initialization is excluded.")
    lines = [f"### Foundation account operations ({group})", "", description or scope, "",
             f"{len(cases)} matched comparisons across {totals['distinct_transactions']} distinct signed messages. "
             f"{totals['success']} successful and {totals['rejected']} rejected. "
             f"{totals['cpis']} inner calls on each side. Each side ran twice in fresh LiteSVM banks. "
             "CU per matched pair uses one execution including logging costs. Log text is outside the comparison.", "",
             "| Original path | Matched | Bytes Rootbit / original | CU lower / equal / higher | "
             "Success CU Rootbit / original | Rejection CU Rootbit / original |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in rows:
        items = row["cases"]
        delta = [c["rootbit_cu"] - c["upstream_cu"] for c in items]
        outcomes = " / ".join(str(n) for n in (sum(d < 0 for d in delta), delta.count(0), sum(d > 0 for d in delta)))
        costs = [" / ".join(str(sum(c[key] for c in items if (c["rootbit_error"] is None) == success))
                            for key in ("rootbit_cu", "upstream_cu")) for success in (True, False)]
        lines.append(f"| {row['path']} | {len(items)} | {row['rootbit_bytes']} / {row['upstream_bytes']} | "
                     f"{outcomes} | {costs[0]} | {costs[1]} |")
    lines.extend(["", f"#### {len(differences)} first-error differences excluded from matched counts", "",
                  "Numeric values denote custom errors. Both banks must preserve all application accounts, "
                  "charge the expected fee and reject at the same instruction.", "",
                  "| Original path | Fault | Rootbit | Original |", "| --- | --- | --- | --- |"])
    for row in rows:
        for case in row["differences"]:
            lines.append(f"| {row['path']} | {case['name']} | {case['rootbit_error']} | {case['upstream_error']} |")
    if rows and all("compact_bytes" in row for row in rows):
        costs = [c["compact_cu"] - c["rootbit_cu"] for c in cases]
        totals.update(compact_lower=sum(c < 0 for c in costs), compact_equal=costs.count(0),
                      compact_higher=sum(c > 0 for c in costs), compact_cu_delta=sum(costs),
                      compact_bytes_delta=sum(r["compact_bytes"] - r["rootbit_bytes"] for r in rows))
        lines.extend(["", "#### Compact scan against the same Rootbit builds", "",
                      f"{totals['compact_lower']} lower, {totals['compact_equal']} equal, "
                      f"{totals['compact_higher']} higher. Net change {sum(costs):+} CU and "
                      f"{totals['compact_bytes_delta']:+} ELF bytes. Only matched cases enter the totals."])
    (out / f"foundation-{report}.json").write_text(json.dumps(body, indent=2) + "\n", encoding="utf8")
    (out / f"foundation-{report}.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print(group, totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=GROUPS, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--elf-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    save(args.group, run(args.group, args.inventory, args.elf_dir), args.out)
