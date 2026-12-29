"""Signed, local subsets of the pinned Solana Foundation examples.

Counters are program-owned writable u64s without overflow. Levers toggle
one boolean. Account checks use distinct read-only roles and isolate
failure causes apart from explicitly ordered cases. The validation program
uses the fixed test program ID for its ownership check. It must be rebuilt
for another ID. Logs and general parity are out of scope.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorFieldless, TransactionErrorInstructionError

from rb.dispatch import bundle


HERE = Path(__file__).resolve().parent
PROGRAM = Pubkey.from_string("Fg6PaFpoGXkYsidMpWTK6W2BeZ7FEfcYkg476zPFsLnS")
SYSTEM = Pubkey.default()
STATE, NEW, CHANGED, OTHER = (Pubkey.from_bytes(bytes([i])*32) for i in range(33, 37))
PAYER, ACTOR = (Keypair.from_seed(bytes([i])*32) for i in (37, 38))
OPTIONS = dict(compact_math=True, compact_predicates=True, register_alloc=True,
               typed_ranges=True, private_spills=True, field_ranges=True, decode_first=True)


def load_peer(elf_dir, path, allow_missing):
    if elf_dir is None:
        return None
    file = Path(elf_dir) / (path + ".so")
    return None if allow_missing and not file.exists() else file.read_bytes()


def certify_fields(image, routes, options, expected):
    """Verify the actual linked stores including split words on the supplied image."""
    from rb.checks.check_bundle import check_bundle
    report = check_bundle(routes, image, direct_fields=True, **options)
    writes = [dict(selectors=h["selectors"], **f)
              for h in report["handlers"] for f in h["direct_fields"] or ()]
    observed = [(w["selectors"], w["account"], w["field"], w["offset"], w["width"]) for w in writes]
    if observed != expected or report["elf_sha256"] != sha256(image).hexdigest():
        raise ValueError(("unexpected linked write inventory", observed))
    return writes


def compile_example(example, variant, fields=None):
    errors = {"accounts": "NotEnoughAccountKeys"}
    selector = 0
    if example == "counter":
        name = "counter.root"
    elif example == "lever":
        name = f"lever_{variant}.root"
        selector = 1
        errors["custom.18"] = "InvalidInstructionData"
    elif example == "checking-accounts":
        name = f"checking_accounts_{variant}.root"
        errors.update({"custom.16": "AccountAlreadyInitialized", "custom.17": "UninitializedAccount",
                       "owner.changed": "IncorrectProgramId", "target.system": "IncorrectProgramId"})
        if variant == "pinocchio":
            errors["signer.sender"] = "MissingRequiredSignature"
    else:
        raise ValueError(example)
    source = (HERE / name).read_text(encoding="utf8")
    routes = [(selector, source)]
    options = dict(OPTIONS, errors=errors)
    image = bundle(routes, **options)
    if fields is not None and example in ("counter", "lever"):
        expected = ([([0], "state", "count", 0, 8)] if example == "counter"
                    else [([1], "power", "is_on", 0, 1)] * 2)
        fields.extend(certify_fields(image, routes, options, expected))
    return image


def increments(variant):
    # The last case must undo the successful increment in the same transaction.
    accounts = [AccountMeta(STATE, False, True)]
    for value, count, late in ((0, 1, False), (2**64 - 2, 1, False), (9, 3, False),
                               (7, 0, True), (8, 1, True)):
        before = {STATE: Account(10**8, pack("<Q", value), PROGRAM)}
        calls = [Instruction(PROGRAM, b"\0", accounts)] * count
        if late:
            calls.append(Instruction(PROGRAM, b"\0", []))
        after = before if late else {STATE: Account(10**8, pack("<Q", value + count), PROGRAM)}
        yield f"{value} + {count}" + (" then missing" if late else ""), before, calls, after, (
            "NotEnoughAccountKeys" if late else None), False


def validations(variant):
    for name, expected in (
        ("valid", None), ("missing", "NotEnoughAccountKeys"),
        ("unsigned", "MissingRequiredSignature" if variant == "pinocchio" else None),
        ("funded", "AccountAlreadyInitialized"), ("empty", "UninitializedAccount"),
        ("funded and empty", "AccountAlreadyInitialized"),
        ("owner", "IncorrectProgramId"), ("system", "IncorrectProgramId"),
    ):
        signed = name != "unsigned"
        system = OTHER if name == "system" else SYSTEM
        before = {ACTOR.pubkey(): Account(10**8, b"", SYSTEM),
                  NEW: Account(10**8, b"", SYSTEM) if "funded" in name else None,
                  CHANGED: None if "empty" in name else Account(10**8, b"", SYSTEM if name == "owner" else PROGRAM)}
        if system == OTHER:
            before[OTHER] = Account(10**8, b"", SYSTEM)
        metas = [AccountMeta(ACTOR.pubkey(), signed, False)]
        metas.extend(AccountMeta(k, False, False) for k in (NEW, CHANGED, system))
        call = Instruction(PROGRAM, b"\0", metas[:3] if name == "missing" else metas)
        yield name, before, [call], before, expected, signed


def toggles(variant):
    # Native uses a Borsh length. Pinocchio uses a switch discriminator.
    prefix = pack("<I", 1) if variant == "native" else b"\1"
    for bit, names in ((0, b"A"), (1, b"B"), (1, b"AB"), (0, b"\xff"), (1, b"A\xff")):
        before = {STATE: Account(10**8, bytes([bit]), PROGRAM)}
        calls = [Instruction(PROGRAM, prefix + bytes([n]), [AccountMeta(STATE, False, True)]) for n in names]
        failure = names[-1] > 127
        after = before if failure else {STATE: Account(10**8, bytes([bit ^ (len(names) % 2)]), PROGRAM)}
        yield f"toggle {bit} with {names.hex()}", before, calls, after, (
            "InvalidInstructionData" if failure else None), False


def execute(image, case):
    name, before, calls, after, error, signed = case
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    vm.set_account(PAYER.pubkey(), Account(10**9, b"", SYSTEM))
    for key, account in before.items():
        if account is not None:
            vm.set_account(key, account)
    tx = Transaction.new_signed_with_payer(calls, PAYER.pubkey(), [PAYER, ACTOR] if signed else [PAYER],
                                          vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    actual = result.err() if failed else None
    expected = TransactionErrorInstructionError(len(calls)-1, getattr(InstructionErrorFieldless, error)) if error else None
    if actual != expected:
        raise ValueError((name, actual, expected))
    meta = result.meta() if failed else result
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError((name, key, vm.get_account(key), account))
    if (any(meta.inner_instructions()) or vm.get_balance(PAYER.pubkey()) != 10**9 - meta.fee()
            or meta.compute_units_consumed() <= 0):
        raise ValueError((name, "unexpected effects or cost"))
    return dict(name=name, error=error, fee=meta.fee(), tx_sha256=sha256(bytes(tx)).hexdigest()), meta.compute_units_consumed()


def run(elf_dir=None, allow_missing=False, *, verify=False):
    rows = []
    for example, folder, cases_for in (("counter", "counter/{}/program", increments),
                                       ("checking-accounts", "checking-accounts/{}/program", validations),
                                       ("lever", "cross-program-invocation/{}/programs/lever", toggles)):
        for variant in ("native", "pinocchio"):
            path = "basics/" + folder.format(variant)
            fields = []
            rootbit = compile_example(example, variant, fields if verify else None)
            peer = load_peer(elf_dir, path, allow_missing)
            cases = []
            for case in cases_for(variant):
                receipt, cost = execute(rootbit, case)
                peer_cost = None
                if peer is not None:
                    other, peer_cost = execute(peer, case)
                    if receipt != other:
                        raise ValueError((path, receipt, other))
                cases.append(dict(**receipt, rootbit_cu=cost, upstream_cu=peer_cost))
            rows.append(dict(path=path, fields=fields, status="paired" if peer is not None else "model-only",
                             rootbit_bytes=len(rootbit), rootbit_sha256=sha256(rootbit).hexdigest(),
                             upstream_bytes=len(peer) if peer is not None else None,
                             upstream_sha256=sha256(peer).hexdigest() if peer is not None else None, cases=cases))
    return rows


def full_suite(elf_dir=None, allow_missing=False, inventory=None):
    from . import hand, pda, system, token, vault
    from .catalog import COMMIT
    rows = (run(elf_dir, allow_missing, verify=True)
            + pda.run(elf_dir, allow_missing, verify=True) + token.run(elf_dir, allow_missing)
            + system.run(elf_dir, allow_missing) + hand.run(elf_dir, allow_missing)
            + vault.run(elf_dir, allow_missing))
    if len({row["path"] for row in rows}) != len(rows):
        raise ValueError("duplicate Foundation program")
    if inventory is not None:
        probes = json.loads(inventory.read_text(encoding="utf8"))
        lookup = {row["path"]: row for row in probes["rows"]}
        if probes["commit"] != COMMIT or len(lookup) != len(probes["rows"]):
            raise ValueError("unexpected upstream inventory")
        for row in rows:
            probe = lookup.get(row["path"], {})
            if (row["status"] != "paired" or not row["cases"]
                    or probe.get("elf_sha256") != row["upstream_sha256"]
                    or probe.get("elf_bytes") != row["upstream_bytes"]):
                raise ValueError(("unmatched upstream image", row["path"]))
            if "dependency_path" in row:
                dep = lookup.get(row["dependency_path"], {})
                if (row["dependency_origin"] != "upstream"
                        or dep.get("elf_sha256") != row["dependency_sha256"]
                        or dep.get("elf_bytes") != row["dependency_bytes"]):
                    raise ValueError(("unmatched CPI dependency", row["dependency_path"]))
    return rows


def totals(rows):
    matched = [r for r in rows if r["status"] == "paired"]
    cases = [c for r in matched for c in r["cases"]]
    return dict(paths=len(matched), cases=len(cases),
                distinct_transactions=len({c["tx_sha256"] for c in cases}),
                success=sum(c["error"] is None for c in cases),
                rejected=sum(c["error"] is not None for c in cases),
                cpis=sum(c.get("cpis", 0) for c in cases),
                less_cu=sum(c["rootbit_cu"] < c["upstream_cu"] for c in cases),
                equal_cu=sum(c["rootbit_cu"] == c["upstream_cu"] for c in cases),
                more_cu=sum(c["rootbit_cu"] > c["upstream_cu"] for c in cases))


def differences(elf_dir):
    """Replay pinned disagreements separately. A changed observation fails the run."""
    from . import pda, system
    return pda.differences(elf_dir) + system.differences(elf_dir)


def policy_cases(elf_dir):
    from . import pda, system, token, vault
    return (pda.policy_cases(elf_dir) + system.policy_cases(elf_dir)
            + token.policy_cases(elf_dir) + vault.policy_cases(elf_dir))


def save(rows, out, gaps=None, sweep=None, policies=None, hand_sweep=None):
    from .catalog import COMMIT
    out.mkdir(parents=True, exist_ok=True)
    stats = totals(rows)
    lines = ["### Solana Foundation signed subsets", "",
             f"{stats['paths']} paired paths, {stats['success']} successes, {stats['rejected']} rejections, "
             f"{stats['cpis']} inner instructions per side. Rootbit uses fewer CU in {stats['less_cu']}, "
             f"the same in {stats['equal_cu']} and more in {stats['more_cu']} cases.", "",
             f"These cases use {stats['distinct_transactions']} distinct signed messages. "
             "The same transaction may exercise multiple implementations or initial states. "
             "Bytes and summed CU show Rootbit / upstream for each scoped workload. "
             "Logs, validation policies and implementation coverage vary. Model-only rows "
             "have no upstream execution. Field counts cover linked direct assignments only. "
             "See PAIRS.md, PDA.md, SYSTEM.md, TOKENS.md, HAND.md and VAULT.md for exclusions.", "",
             "| Upstream path | Evidence | OK | Reject | ELF bytes | Success CU | Rejection CU | CPIs | Fields |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in rows:
        def costs(group):
            rb = sum(c["rootbit_cu"] for c in group)
            peer = sum(c["upstream_cu"] for c in group) if row["status"] == "paired" else "-"
            return f"{rb} / {peer}"

        passed = [c for c in row["cases"] if c["error"] is None]
        failed = [c for c in row["cases"] if c["error"] is not None]
        cpis = sum(c.get("cpis", 0) for c in row["cases"])
        lines.append(f"| {row['path']} | {row['status']} | {len(passed)} | {len(failed)} | "
                     f"{row['rootbit_bytes']} / {row['upstream_bytes'] or '-'} | {costs(passed)} | "
                     f"{costs(failed)} | {cpis} | {len(row.get('fields', []))} |")
    if gaps is None:
        lines.extend(["", "Known differences were not replayed in this partial run."])
    else:
        lines.extend(["", f"#### {len(gaps)} differences excluded from the matched CU counts", "",
                      "| Upstream path | Input | Rootbit error | Upstream error |",
                      "| --- | --- | --- | --- |"])
        for gap in gaps:
            left, right = gap["rootbit_error"], gap["upstream_error"]
            lines.append(f"| {gap['path']} | {gap['name']} | {left} | {right if right is not None else 'success'} |")
    if policies is not None:
        different = sum(p["rootbit_error"] != p["upstream_error"] for p in policies)
        lines.extend(["", f"#### Additional policy probes, {different} different outcomes in {len(policies)} cases",
                      "", "Excluded from the matched totals, including probes that agree.", "",
                      "| Upstream path | Input | Rootbit error | Upstream error |", "| --- | --- | --- | --- |"])
        for p in policies:
            lines.append(f"| {p['path']} | {p['name']} | {p['rootbit_error'] or 'success'} | "
                         f"{p['upstream_error'] or 'success'} |")
    for table, title in [(sweep, "CreateAccount, all 836 fitting payload lengths"),
                         (hand_sweep, "Hand to Lever, all 256 one-byte names")]:
        if table is None:
            continue
        lines.extend(["", f"#### {title} per program", "",
                      "Separate sweeps overlap the signed cases. CU include logging differences.", "",
                      "| Path | Lower | Equal | Higher |", "| --- | ---: | ---: | ---: |"])
        for path, counts in table.items():
            lines.append(f"| {path} | {counts['lower']} | {counts['equal']} | {counts['higher']} |")
    report = dict(commit=COMMIT, totals=stats, rows=rows, differences=gaps, system_sweep=sweep,
                  policy_cases=policies, hand_sweep=hand_sweep)
    (out / "foundation-pairs.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / "foundation-pairs.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf-dir", type=Path, help="pinned upstream ELFs under <path>/program.so")
    parser.add_argument("--allow-missing", action="store_true", help="report missing peers as model-only")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, help="require the hashes and sizes recorded in foundation.json")
    parser.add_argument("--sweep", action="store_true", help="also replay fitting CreateAccount sizes and Hand names")
    args = parser.parse_args()
    result = full_suite(args.elf_dir, args.allow_missing, args.inventory)
    gaps = differences(args.elf_dir) if all(r["status"] == "paired" for r in result) else None
    policies = policy_cases(args.elf_dir) if gaps is not None else None
    print(dict(**totals(result), differences=len(gaps) if gaps is not None else None,
               policy_cases=len(policies) if policies is not None else None))
    counts = names = None
    if args.sweep:
        from . import hand, system
        counts = system.sweep(args.elf_dir)
        names = hand.sweep(args.elf_dir)
        print(counts, names)
    save(result, args.out, gaps, counts, policies, names)
