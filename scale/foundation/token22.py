"""Token-2022 signed comparisons. Keep identical wire inputs separate from adapted mint workflows."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.token.state import Mint, TokenAccount, TokenAccountState
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import (InstructionErrorCustom, InstructionErrorFieldless,
                                        TransactionErrorInstructionError)

from rb import ir
from rb.compiler import Compiler
from rb.dispatch import bundle
from rb.language import Program, SPL22
from .catalog import COMMIT
from .paired import OPTIONS, SYSTEM
from .token import cpi_trace


HERE = Path(__file__).resolve().parent / "token22"
TOKEN = Pubkey.from_string(SPL22)
RENT = Pubkey.from_string("SysvarRent111111111111111111111111111111111")
FEE, OWNER, NEW = [Keypair.from_seed(bytes([i]) * 32) for i in (40, 41, 42)]
WALLET, MINT = OWNER.pubkey(), NEW.pubkey()
ROOT = "tokens/token-2022/"
TARGETS = {
    "core": {
        "extensions/native/program": str(Pubkey.from_bytes(bytes([91]) * 32)),
        "extensions/pinocchio/program": str(Pubkey.from_bytes(bytes([91]) * 32)),
    },
    "anchor": {
        "extensions/anchor/programs/token-extensions": "2azoL1eEGd2yRM2Dxa6Rmt3JcHn4bDVokeRNFiHEGYEZ",
        "basics/anchor/programs/basics": "6qNqxkRF791FXFeQwqYQLEzAbGiqDULC5SSHVsfRoG89",
        "cpi-guard/anchor/programs/cpi-guard": "6tU3MEowU6oxxeDZLSxEwzcEZsZrhBJsfUR6xECvShid",
    },
}
NAMES = ("default_account_state", "interest_bearing", "mint_close_authority", "multiple",
         "non_transferable", "permanent_delegate", "transfer_fee")
ROUTES = ((0, 6, 7), (1, 6, 8), (2, 6), (2, 4, 6), (4, 6), (3, 6), (5, 6, 9))
ENABLED = {"native": (0, 2, 3, 4, 6), "pinocchio": tuple(range(7)), "anchor": (0, 1, 2, 4, 5, 6)}
# The Anchor init constraint funds only the shortfall on these instructions.
PREFUND = {"mint_close_authority", "permanent_delegate"}


def build(topic, *, chained=False, prefund=False):
    if topic == "extensions":
        files = sorted(p for p in HERE.glob("[0-9]*.root") if p.stem != "12_prefunded")
        expected = list(range(12))
        if chained:
            files = sorted((HERE / "chained").glob("*.root")) + [HERE / "10_allocate.root"]
            expected = [*range(9), 10]
        if prefund:
            files.append(HERE / "12_prefunded.root")
            expected.append(12)
        routes = [(int(p.stem[:2]), p.read_text(encoding="utf8")) for p in files]
        if [i for i, _ in routes] != expected:
            raise ValueError("unexpected Token-2022 route table")
        return bundle(routes, **OPTIONS)
    name = {"basics": "issue", "cpi-guard": "guard"}[topic]
    source = (HERE / (name + ".root")).read_text(encoding="utf8")
    compiler = Compiler(Program(ir.encode(source)), True)
    compiler.compact_math = compiler.typed_ranges = compiler.register_alloc = True
    # Both Anchor handlers declare the first writable account as Signer.
    # Keep the emitted privilege check and bind its account-specific ABI error.
    compiler.abi_errors = {"signer.sender": 3010}  # Anchor AccountNotSigner
    return compiler.build()[0]


def discriminator(name):
    return sha256(("global:" + name).encode()).digest()[:8]


def extension_data(tag, decimals, clock, freeze):
    """Independent model of the complete mint base, padding, account type and TLV sequence."""
    def tlv(kind, data=b""):
        return pack("<HH", kind, len(data)) + data

    def schedule(epoch, rate):
        return pack("<QQH", epoch, 5 * 10**decimals, rate)

    key = bytes(WALLET)
    now = pack("<q", clock.unix_timestamp)
    close, fixed = tlv(3, key), tlv(9)
    fields = (tlv(6, b"\1"), tlv(10, key + now + pack("<h", 0) + now + pack("<h", 100)),
              close, close + fixed, fixed, tlv(12, key),
              tlv(1, key * 2 + bytes(8) + schedule(clock.epoch, 100) + schedule(clock.epoch + 2, 1000)))
    base = Mint(WALLET, 0, decimals, True, WALLET if freeze else None)
    return bytes(base) + bytes(83) + b"\1" + fields[tag]


def readonly(key):
    return AccountMeta(key, False, False)


def mint_calls(pid, framework, tag, decimals, size, signed, freeze, prefund):
    fresh = AccountMeta(MINT, signed, True)
    payer = AccountMeta(WALLET, True, True)
    system, token, rent = map(readonly, (SYSTEM, TOKEN, RENT))
    cap = 5 * 10**decimals
    if framework in ("split", "chained"):
        # The caller selects the declared initialization policy independently
        # of the account balance. The handler observes the actual balance.
        allocation = 12 if prefund else 10
        yield Instruction(pid, pack("<BQ", allocation, size), [payer, fresh, system, token, rent])
        if framework == "chained":
            selector = tag if freeze else {2: 7, 5: 8}[tag]
            extra = bytes(WALLET) if tag in (2, 3, 5) else pack("<Q", cap) if tag == 6 else b""
            yield Instruction(pid, bytes([selector, decimals]) + extra, [fresh, payer, token])
            return
        for op in ROUTES[tag]:
            if op == 6 and not freeze:
                op = 11
            extra = b""
            if op in (2, 3):
                extra = bytes(WALLET)
            if op in (5, 9):
                extra = pack("<Q", cap)
            if op in (6, 11):
                extra = bytes([decimals])
            yield Instruction(pid, bytes([op]) + extra, [fresh, payer, token])
    elif framework == "anchor":
        accounts = [payer, fresh, token, system]
        extra = {1: bytes(2), 6: pack("<HQ", 100, cap)}.get(tag, b"")
        yield Instruction(pid, discriminator("initialize_" + NAMES[tag]) + extra, accounts)
        if tag == 0:
            yield Instruction(pid, discriminator("update_default_state") + b"\1", accounts)
        if tag == 1:
            yield Instruction(pid, discriminator("update_rate") + pack("<h", 100), accounts)
        if tag == 6:
            yield Instruction(pid, discriminator("update_fee") + pack("<HQ", 1000, cap), accounts[:3])
    else:
        extra = [readonly(WALLET)] if tag in (2, 3, 5) else []
        accounts = [fresh, readonly(WALLET), *extra, payer, rent, system, token]
        yield Instruction(pid, bytes([tag, decimals]), accounts)


def execute(vm, calls, signers, after, error, expected_index=0):
    tx = Transaction.new_signed_with_payer(calls, FEE.pubkey(), signers, vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    expected = None
    if error is not None:
        reason = InstructionErrorCustom(error) if isinstance(error, int) else getattr(InstructionErrorFieldless, error)
        expected = TransactionErrorInstructionError(expected_index, reason)
    actual = result.err() if failed else None
    if actual != expected:
        raise ValueError(("error drift", actual, expected, meta.logs()[-4:]))
    fee = 5000 * len(signers)
    if meta.fee() != fee or meta.compute_units_consumed() <= 0 or len(bytes(tx)) > 1232:
        raise ValueError("unexpected fee, execution cost or signed message size")
    after[FEE.pubkey()] = Account(10**9 - fee, b"", SYSTEM)
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError(("account drift", key, vm.get_account(key), account))
    trace = cpi_trace(meta, tx)
    steps = [[(depth, str(key), [str(a) for a in accounts], raw.hex())
              for depth, key, accounts, raw in group] for group in trace]
    state = {str(key): sha256(bytes(account)).hexdigest() if account is not None else None
             for key, account in after.items()}
    return dict(error=error, error_index=expected_index if failed else None, state=state,
                tx_sha256=sha256(bytes(tx)).hexdigest(), tx_bytes=len(bytes(tx)), instructions=len(calls),
                fee=fee, cu=meta.compute_units_consumed(), cpis=sum(map(len, trace)), trace=steps)


def bank(pid, image):
    vm = LiteSVM()
    vm.add_program(pid, image)
    vm.set_account(FEE.pubkey(), Account(10**9, b"", SYSTEM))
    vm.set_account(WALLET, Account(10**8, b"", SYSTEM))
    return vm


def mint_trial(pid, image, framework, tag, case, mode):
    vm = bank(pid, image)
    signed = case != "unsigned"
    freeze = framework != "anchor" or tag not in (2, 5)
    prefund = framework == "anchor" and NAMES[tag] in PREFUND
    decimals = 6 if case == "six" else 2
    data = extension_data(tag, decimals, vm.get_clock(), freeze)
    rent = vm.minimum_balance_for_rent_exemption(len(data))
    funding = {"occupied": 3_000_000, "nonempty": 3_000_000, "short": rent-1, "exact": rent}.get(case, 0)
    if funding:
        vm.set_account(MINT, Account(funding, b"x" if case == "nonempty" else b"", SYSTEM))
    after = {key: vm.get_account(key) for key in (WALLET, MINT)}
    calls = list(mint_calls(pid, mode or framework, tag, decimals, len(data), signed, freeze, prefund))
    error, index = None, 0
    if case in ("success", "six"):
        after = {WALLET: Account(10**8 - rent, b"", SYSTEM), MINT: Account(rent, data, TOKEN)}
    elif case == "unsigned":
        error = 3 if mode else (3010 if framework == "anchor" and freeze else "PrivilegeEscalation")
    elif case == "nonempty" and prefund:
        error = 0
    elif funding and prefund:
        after[MINT] = Account(max(funding, rent), data, TOKEN)
        after[WALLET] = Account(10**8 - max(0, rent-funding), b"", SYSTEM)
    elif case in ("occupied", "rollback"):
        if case == "rollback":
            index = len(calls)
            calls.append(calls[0])
        error = 13 if mode and not prefund else 0
    else:
        raise ValueError("unknown mint trial")
    result = execute(vm, calls, [FEE, OWNER] + ([NEW] if signed else []), after, error, index)
    result.update(mint_bytes=len(data), rent_debit=10**8 - after[WALLET].lamports,
                  freeze_authority=freeze, prefunding_allowed=prefund)
    return result


def direct_trial(pid, image, topic, case):
    vm = bank(pid, image)
    guard = topic == "cpi-guard"
    source = Pubkey.from_bytes(bytes([46]) * 32)
    dest = Pubkey.find_program_address([b"pda"], pid)[0]
    signed = case != "unsigned"
    actor = AccountMeta(WALLET, signed, True)
    mint = AccountMeta(MINT, False, not guard)
    receiver = AccountMeta(dest, False, True)
    amount = 1 if guard else (0 if case == "zero" else 42)
    authority = FEE.pubkey() if case == "wrong_authority" else WALLET

    def funded(data):
        return Account(vm.minimum_balance_for_rent_exemption(len(data)), data, TOKEN)

    def balances(delta):
        def token_account(owner, amount):
            return bytes(TokenAccount(MINT, owner, amount, None, TokenAccountState.Initialized, None, 0))
        mint_data = bytes(Mint(authority, 13 if guard else 13 + delta, 6, True, authority))
        extension = pack("<BHHB", 2, 11, 1, int(case == "enabled"))
        return {MINT: funded(mint_data), dest: funded(token_account(dest, 3 + delta)),
                source: funded(token_account(WALLET, 10 - delta if guard else 10) + extension),
                WALLET: Account(10**8, b"", SYSTEM)}

    for key, value in balances(0).items():
        vm.set_account(key, value)
    if guard:
        metas = [actor, AccountMeta(source, False, True), receiver, mint, readonly(TOKEN), readonly(SYSTEM)]
        ix = Instruction(pid, discriminator("cpi_transfer"), metas)
        inner = [source, MINT, dest, WALLET], pack("<BQB", 12, 1, 6)
    else:
        metas = [actor, mint, receiver, readonly(TOKEN)]
        ix = Instruction(pid, discriminator("mint_token") + pack("<Q", amount), metas)
        inner = [MINT, dest, WALLET], pack("<BQ", 7, amount)
    error = {"unsigned": 3010, "enabled": 42, "wrong_authority": 4}.get(case)
    after = balances(amount if error is None else 0)
    result = execute(vm, [ix], [FEE] + ([OWNER] if signed else []), after, error)
    expected = [[(2, str(TOKEN), list(map(str, inner[0])), inner[1].hex())]] if signed else [[]]
    if result["trace"] != expected:
        raise ValueError(("wrong CPI", result["trace"], expected))
    return result


def receipts_match(split, chain, case):
    """Only the setup instruction boundaries and resulting failure indices may differ."""
    for key in ("error", "fee", "state", "mint_bytes", "freeze_authority", "rent_debit", "prefunding_allowed"):
        if split[key] != chain[key]:
            raise ValueError(("split/chained difference", case, key))
    for row in (split, chain):
        expected = row["instructions"] - 1 if case == "rollback" else 0 if row["error"] is not None else None
        if row["error_index"] != expected:
            raise ValueError("unexpected failing setup instruction")
    a, b = ([item for group in row["trace"] for item in group] for row in (split, chain))
    if a != b or split["tx_sha256"] == chain["tx_sha256"]:
        raise ValueError("expected the same ordered CPIs in distinct signed transactions")


def mint_comparison(pid, framework, tag, case, image, chain, peer):
    split = mint_trial(pid, image, framework, tag, case, "split")
    rootbit = mint_trial(pid, chain, framework, tag, case, "chained")
    upstream = mint_trial(pid, peer, framework, tag, case, None)
    receipts_match(split, rootbit, case)
    if (rootbit["fee"] != upstream["fee"] or rootbit["tx_sha256"] == upstream["tx_sha256"]
            or rootbit["state"] != upstream["state"]
            or (rootbit["error"] is None) != (upstream["error"] is None)):
        raise ValueError("unexpected mint result")
    if rootbit["error"] is None or case == "rollback":
        for side in (split, rootbit, upstream):
            # Every setup, including one rolled back later, must reach System and the complete mint sequence.
            expected = [str(SYSTEM)] + [str(TOKEN)] * len(ROUTES[tag])
            calls = [item for group in side["trace"] for item in group]
            if case == "rollback" and (side is upstream or side["prefunding_allowed"]):
                expected.append(str(SYSTEM))
            if [item[1] for item in calls] != expected or any(item[0] != 2 for item in calls):
                raise ValueError(("mint CPI order", framework, tag, case, expected, calls))
        # Translate only the specified InitializeMint2 encoding to the
        # legacy InitializeMint encoding, which passes the Rent sysvar.
        expected_calls = [item for group in rootbit["trace"] for item in group]
        if framework != "anchor":
            index = 1 + ROUTES[tag].index(6)
            depth, program, keys, data = expected_calls[index]
            if keys != [str(MINT)] or not data.startswith("14"):
                raise ValueError("expected InitializeMint2")
            expected_calls[index] = (depth, program, keys + [str(RENT)], "00" + data[2:])
        if case == "rollback" and not rootbit["prefunding_allowed"]:
            expected_calls.append(expected_calls[0])
        if expected_calls != [item for group in upstream["trace"] for item in group]:
            raise ValueError(("mint CPI data or accounts", framework, tag, case))
    elif case == "nonempty":
        expected = [[(2, str(SYSTEM), [str(MINT)], (pack("<IQQ", 13, 0, rootbit["mint_bytes"]) + bytes(TOKEN)).hex())]]
        if any(side["trace"] != expected + [[]] * (side["instructions"] - 1)
               for side in (rootbit, split, upstream)):
            raise ValueError("wrong occupied account rejection")
    kind = "adapted rejection" if rootbit["error"] is not None else "adapted success"
    return dict(operation=NAMES[tag], case=case, comparison=kind, split=split, rootbit=rootbit, upstream=upstream)


def direct_comparison(pid, topic, case, image, peer):
    rootbit = direct_trial(pid, image, topic, case)
    upstream = direct_trial(pid, peer, topic, case)
    for key in ("tx_sha256", "tx_bytes", "fee", "state", "error", "error_index", "trace"):
        if rootbit[key] != upstream[key]:
            raise ValueError(("direct ABI difference", topic, case, key))
    return dict(operation="cpi_transfer" if topic == "cpi-guard" else "mint_token", case=case,
                comparison="strict", rootbit=rootbit, upstream=upstream)


def compare(path, address, peer):
    topic, framework = path[len(ROOT):].split("/")[:2]
    pid = Pubkey.from_string(address)
    image = build(topic, prefund=framework == "anchor")
    row = dict(path=path, program_id=address, upstream_bytes=len(peer), upstream_sha256=sha256(peer).hexdigest())
    if topic == "extensions":
        chain = build(topic, chained=True, prefund=framework == "anchor")
        row.update(split_bytes=len(image), split_sha256=sha256(image).hexdigest())
        names = ["success", "unsigned", "occupied", "rollback"]
        if framework != "anchor":
            names.append("six")
        cases = [mint_comparison(pid, framework, i, name, image, chain, peer)
                 for i in ENABLED[framework]
                 for name in (names + ["short", "exact", "nonempty"]
                              if framework == "anchor" and NAMES[i] in PREFUND else names)]
        row["not_compared"] = [name for i, name in enumerate(NAMES) if i not in ENABLED[framework]]
        image = chain
    else:
        names = (("enabled", "disabled", "unsigned") if topic == "cpi-guard" else
                 ("success", "zero", "wrong_authority", "unsigned"))
        cases = [direct_comparison(pid, topic, name, image, peer) for name in names]
    return dict(row, rootbit_bytes=len(image), rootbit_sha256=sha256(image).hexdigest(), cases=cases)


def run(group, inventory, elf_dir):
    data = json.loads(inventory.read_text(encoding="utf8"))
    probes = {r["path"]: r for r in data["rows"]}
    if data["commit"] != COMMIT or len(probes) != len(data["rows"]):
        raise ValueError("unexpected upstream inventory")
    rows = []
    for suffix, address in TARGETS[group].items():
        path = ROOT + suffix
        topic, framework = suffix.split("/")[:2]
        peer = (elf_dir / (path + ".so")).read_bytes()
        probe = probes.get(path, {})
        if (probe.get("elf_sha256") != sha256(peer).hexdigest() or probe.get("elf_bytes") != len(peer)
                or probe.get("framework") != framework or probe.get("topic") != ROOT + topic
                or probe.get("program_id") != address):
            raise ValueError(("unmatched upstream image", path))
        rows.append(compare(path, address, peer))
    return rows


def save(group, rows, out):
    out.mkdir(parents=True, exist_ok=True)
    counts = Counter(case["comparison"] for row in rows for case in row["cases"])
    lines = ["### Token-2022 signed trials", "",
             "Strict includes identical signed bytes, CPI records, fees, errors and modeled account effects. "
             "Logs are excluded. Mint workflows use different instructions. Each split and chained pair "
             "counts as one comparison against the original. No untested operation counts as covered.", "",
             "| Upstream path | Strict | Adapted success | Adapted rejection | State difference |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for row in rows:
        c = Counter(case["comparison"] for case in row["cases"])
        lines.append(f"| {row['path']} | {c['strict']} | {c['adapted success']} | {c['adapted rejection']} "
                     f"| {c['state difference']} |")
    lines.extend(["", "### Successful calls and mint setup", "",
                  "CU and signed sizes are totals across successful trials only. ELF bytes include all bundled routes. "
                  "The split profile covers mint workflows only. The Rootbit mint profile chains setup CPIs.", "",
                  "| Original | Variant | Successful trials | ELF bytes | CU | Signed bytes | Fees in lamports |",
                  "| --- | --- | ---: | ---: | ---: | ---: | ---: |"])
    for row in rows:
        for side in ("split", "rootbit", "upstream"):
            if side + "_bytes" not in row:
                continue
            successes = [c[side] for c in row["cases"] if c["comparison"] in ("strict", "adapted success")
                         and c[side]["error"] is None]
            totals = [sum(c[key] for c in successes) for key in ("cu", "tx_bytes", "fee")]
            lines.append(f"| {row['path']} | {side} | {len(successes)} | {row[side + '_bytes']} "
                         f"| {totals[0]} | {totals[1]} | {totals[2]} |")
    if group == "anchor":
        lines.extend(["", "Both programs preserve prefunding on close authority and permanent delegate. "
                      "The guard and mint handlers bind the sender signer check to Anchor error 3010."])
    else:
        lines.extend(["", "The native example has no aligned interest or permanent delegate selector. "
                      "The Pinocchio guard remains in the separate transfer suite."])
    body = dict(commit=COMMIT, group=group, counts=dict(counts), rows=rows)
    (out / "foundation-token22.json").write_text(json.dumps(body, indent=2) + "\n", encoding="utf8")
    (out / "foundation-token22.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print(group, dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", required=True, choices=TARGETS)
    for name in ("inventory", "elf-dir", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    save(args.group, run(args.group, args.inventory, args.elf_dir), args.out)
