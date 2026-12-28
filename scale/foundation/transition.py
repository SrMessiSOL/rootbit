"""Signed profile operations and Anchor SOL transfers on the pinned Foundation programs."""
import argparse
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey
from solders.token import ID as TOKEN
from solders.token.associated import get_associated_token_address
from solders.token.state import Mint, TokenAccount, TokenAccountState

from rb.dispatch import bundle
from . import anchor_basics, anchor_callbacks, extra, rates, token_config
from .extra import CASH, CORE_ID, Case, FUND, discriminator
from .paired import HERE, OPTIONS, OTHER, STATE, SYSTEM
from .token import ATA, MINT, RECIPIENT


GROUPS = {"core": ("native", "pinocchio", "favorites_native", "favorites_pinocchio"), "anchor": ("anchor", "transfer", "token", *anchor_basics.ROUTES)}


def target(example):
    if example in anchor_basics.ROUTES:
        return anchor_basics.target(example)
    if example.startswith("favorites_"):
        framework = example.removeprefix("favorites_")
        return f"basics/favorites/{framework}/program", framework, CORE_ID
    if example == "token":
        return ("tokens/transfer-tokens/anchor/programs/transfer-tokens", "anchor",
                Pubkey.from_string("nHi9DdNjuupjQ3c8AJU9sChB5gLbZvTLsJQouY4hU67"))
    if example == "transfer":
        return ("basics/transfer-sol/anchor/programs/transfer-sol", "anchor",
                Pubkey.from_string("4fQVnLWKKKYxtxgGn7Haw8v2g2Hzbu8K61JvWKvqAi7W"))
    if example == "anchor":
        return ("basics/account-lifecycle/anchor/programs/account-lifecycle", "anchor",
                Pubkey.from_string("BHBPyVoMppXAFcJDiuZ4Pr7J6fq4Si6ihAJ1omvFkd6Q"))
    return f"basics/account-lifecycle/{example}/program", example, CORE_ID


def build(example, *, compact_scan=False, inline_bump=False):
    def source(name):
        return (HERE / f"transition_{name}.root").read_text(encoding="utf8")

    if inline_bump and example != "favorites_pinocchio":
        raise ValueError("explicit bump requires the fixed Favorites payload")
    if example in anchor_basics.ROUTES:
        return anchor_basics.build(example, compact_scan=compact_scan)
    if example.startswith("favorites_"):
        tag = int(example == "favorites_pinocchio")
        errors = {"accounts": "NotEnoughAccountKeys", "pda.favorite": "IncorrectProgramId"}
        return bundle([(tag, source(example))], errors=errors, compact_scan=compact_scan,
                      inline_bump=inline_bump, **OPTIONS)
    if example == "token":
        errors = {"accounts": 3005, "instruction": 101, "signer.sender": 3010, "mut.sender": 2000,
                  "pda.source": 2009, "pda.destination": 3014}
        routes = [(54, source("send")), (172, source("issue"))]
    elif example == "transfer":
        errors = {"accounts": 3005, "instruction": 101, "signer.payer": 3010, "mut.payer": 2000,
                  "mut.recipient": 2000, "target.system": 3008, "owner.recipient": 3011, "owner.payer": 2004}
        routes = [(209, source("cpi")), (90, source("direct"))]
    elif example == "anchor":
        errors = {"accounts": 3005, "instruction": 101, "signer.user": 3010, "owner.profile": 3007,
                  "mut.profile": 2000, "mut.user": 2000, "pda.profile": 2006, "size.profile": 3003}
        routes = [(98, source("close_anchor"))]
    else:
        errors = {"accounts": "NotEnoughAccountKeys", "signer.user": "MissingRequiredSignature",
                  "instruction": "InvalidInstructionData", "target.system": "IncorrectProgramId",
                  "owner.profile": "IllegalOwner", "pda.profile": "InvalidSeeds",
                  "size.profile": "InvalidAccountData", "custom.16": "InvalidAccountData"}
        routes = ([(1, source("update")), (4, source("close_pinocchio"))]
                  if example == "pinocchio" else [(3, source("close_native"))])
    return bundle(routes, errors=errors, compact_scan=compact_scan, **OPTIONS)


def profile_cases(example, program):
    anchor = example == "anchor"
    profile = Pubkey.find_program_address([b"profile", bytes(FUND)], program)[0]
    if anchor:
        # Profile with an empty name, street, city and message.
        payload = discriminator("account:Profile") + bytes(FUND) + pack("<IBIII", 0, 42, 0, 0, 0)
        close = discriminator("global:close")
    elif example == "native":
        # Borsh enum Address. Name, street and city each contain 16 ASCII bytes.
        payload = b"\0" + pack("<I16sBI16sI16s", 16, b"a"*16, 77, 16, b"b"*16, 16, b"c"*16)
        close = b"\x03"
    else:
        payload = b"n"*16 + b"\xff" + b"s"*16 + b"c"*16
        close = b"\x04"

    def trial(name, calls, error=None, *, data=payload, balance=CASH, address=profile, owner=program,
              system=SYSTEM, signed=True, missing=False, readonly=False, updated=None):
        accounts = {FUND: Account(CASH, b"", SYSTEM), address: Account(balance, data, owner)}
        user = AccountMeta(FUND, signed, True)
        state = AccountMeta(address, False, not readonly)
        metas = [user, state] if anchor else [state, user, AccountMeta(system, False, False)]
        tx = [Instruction(program, body, metas[:-1] if missing and i == len(calls)-1 else metas)
              for i, body in enumerate(calls)]
        changes = {}
        if error is None:
            if updated is None:
                changes = {FUND: Account(CASH + balance, b"", SYSTEM), address: None}
            else:
                changes = {address: Account(balance, updated, program)}
        return Case(name, accounts, tx, changes, error)

    short = 3005 if anchor else "NotEnoughAccountKeys"
    yield trial("close", [close])
    yield trial("close with surplus", [close], balance=CASH*2+37)
    yield trial("unsigned", [close], 3010 if anchor else "MissingRequiredSignature", signed=False)
    yield trial("wrong PDA", [close], 2006 if anchor else "InvalidSeeds", address=STATE)
    yield trial("foreign owner", [close], 3007 if anchor else "IllegalOwner", owner=OTHER)
    yield trial("missing account", [close], short, missing=True)
    yield trial("rollback after close", [close, close], short, missing=True)
    if anchor:
        yield trial("other stored user", [close], 2001, data=payload[:8] + bytes(OTHER) + payload[40:])
        yield trial("wrong discriminator", [close], 3002, data=bytes(8) + payload[8:])
        yield trial("malformed message", [close], 3003, data=payload[:-4] + pack("<I", 27))
        yield trial("wrong instruction", [close[:-1] + bytes([close[-1] ^ 1])], 101)
        yield trial("readonly profile", [close], 2000, readonly=True)
    else:
        yield trial("wrong system", [close], "IncorrectProgramId", system=OTHER)
    if example == "pinocchio":
        a, b = bytes(range(49)), bytes(range(255, 206, -1))
        suffix = pack("<8sI", b"province", 12345)
        first, second = b"\x01" + a, b"\x01" + b
        yield trial("update", [first], updated=a)
        yield trial("update twice", [first, second], updated=b)
        yield trial("preserve region", [first, second], data=payload+suffix, updated=b+suffix)
        yield trial("update then close", [first, close])
        yield trial("unrecognized extension", [first], "InvalidAccountData", data=payload+b"x")
        yield trial("short address", [first], "InvalidAccountData", data=payload[:-1])
        yield trial("rollback after update", [first, close], short, missing=True)


def transfer_cases(program):
    for route in ("cpi", "program"):
        cpi = route == "cpi"
        selector = discriminator("global:transfer_sol_with_" + route)
        payer = SYSTEM if cpi else program

        def trial(name, amounts, error=None, *, signed=True, missing=False, wrong_tag=False,
                  readonly=False, recipient=SYSTEM, owner=payer, target=SYSTEM):
            accounts = {FUND: Account(CASH, b"", owner), STATE: Account(CASH, b"", recipient)}
            metas = [AccountMeta(FUND, signed, True), AccountMeta(STATE, False, not readonly)]
            if cpi:
                metas.append(AccountMeta(target, False, False))
            calls = []
            for i, value in enumerate(amounts):
                last = i == len(amounts) - 1
                tag = selector[:-1] + bytes([selector[-1] ^ 1]) if last and wrong_tag else selector
                calls.append(Instruction(program, tag + pack("<Q", value), metas[:-1] if last and missing else metas))
            changes = {} if error is not None else {
                FUND: Account(CASH-sum(amounts), b"", owner), STATE: Account(CASH+sum(amounts), b"", recipient)}
            transfers = () if not cpi else amounts if error in (None, 1) else amounts[:-1]
            return Case(f"{route} {name}", accounts, calls, changes, error, transfers=transfers)

        yield trial("zero", (0,))
        yield trial("one", (1,))
        yield trial("twice", (5000, 281))
        yield trial("unsigned", (1,), 3010, signed=False)
        yield trial("readonly recipient", (1,), 2000, readonly=True)
        yield trial("wrong recipient owner", (1,), 3011, recipient=program)
        yield trial("missing account", (1,), 3005, missing=True)
        yield trial("rollback missing account", (50, 25), 3005, missing=True)
        yield trial("rollback wrong discriminator", (50, 25), 101, wrong_tag=True)
        if cpi:
            yield trial("wrong System", (1,), 3008, target=OTHER)
            yield trial("insufficient funds", (CASH+1,), 1)
            yield trial("rollback insufficient funds", (50, CASH), 1)
        else:
            yield trial("wrong source owner", (1,), 2004, owner=SYSTEM)


def token_cases(program):
    src = get_associated_token_address(FUND, MINT, TOKEN)
    dst = get_associated_token_address(RECIPIENT, MINT, TOKEN)

    def trial(name, operations, error=None, *, signed=True, authority=FUND, source=src, receiver=dst,
              missing=False, recipient_owner=SYSTEM):
        def balances(minted, sent):
            def token(owner, units):
                state = TokenAccount(MINT, owner, units, None, TokenAccountState.Initialized, None, 0)
                return Account(CASH, bytes(state), TOKEN)

            mint = Mint(authority, 1000 + minted, 2, True, None)
            return {FUND: Account(CASH, b"", SYSTEM), MINT: Account(CASH, bytes(mint), TOKEN),
                    RECIPIENT: Account(CASH, b"", recipient_owner), source: token(FUND, 700 - sent),
                    receiver: token(RECIPIENT, 300 + sent + minted)}

        calls, inner = [], []
        minted = sent = 0
        for i, (op, amount) in enumerate(operations):
            transfer = op == "transfer_tokens"
            metas = [AccountMeta(FUND, signed, True), AccountMeta(RECIPIENT, False, False),
                     AccountMeta(MINT, False, True)]
            if transfer:
                metas.append(AccountMeta(source, False, True))
            metas.append(AccountMeta(receiver, False, True))
            metas.extend(AccountMeta(key, False, False) for key in (TOKEN, ATA, SYSTEM))
            last = i == len(operations)-1
            data = discriminator("global:" + op) + pack("<Q", amount)
            calls.append(Instruction(program, data, metas[:-1] if last and missing else metas))
            if last and error is not None and error not in (1, 4):
                continue
            units = amount * 100
            keys = (source if transfer else MINT, receiver, FUND)
            inner.append((i, 2, TOKEN, keys, pack("<BQ", 3 if transfer else 7, units)))
            if transfer:
                sent += units
            else:
                minted += units
        return Case(name, balances(0, 0), calls, balances(minted, sent) if error is None else {}, error,
                    inner=tuple(inner))

    send, issue = "transfer_tokens", "mint_token"
    yield trial("transfer zero", [(send, 0)])
    yield trial("transfer all", [(send, 7)])
    yield trial("transfer twice", [(send, 1), (send, 2)])
    yield trial("mint", [(issue, 3)])
    yield trial("mint then transfer", [(issue, 2), (send, 6)])
    yield trial("unsigned", [(send, 1)], 3010, signed=False)
    yield trial("wrong authority", [(issue, 1)], 4, authority=OTHER)
    yield trial("wrong source address", [(send, 1)], 2009, source=OTHER)
    yield trial("wrong recipient address", [(send, 1)], 3014, receiver=OTHER)
    yield trial("wrong recipient owner", [(send, 1)], 3011, recipient_owner=program)
    yield trial("insufficient", [(send, 8)], 1)
    yield trial("rollback previous mint", [(issue, 5), (send, 8)], 1)
    yield trial("rollback transfer missing account", [(send, 5), (issue, 1)], 3005, missing=True)


def favorite_cases(example, program):
    """Only signed, correctly sized creates with empty Borsh strings or fixed fields."""
    pin = example == "favorites_pinocchio"
    address, bump = Pubkey.find_program_address([b"favorite", bytes(FUND)], program)
    rent = extra.LiteSVM().minimum_balance_for_rent_exemption(80 if pin else 16)
    create = pack("<IQQ", 0, rent, 80 if pin else 16) + bytes(program)
    trace = ((0, 2, SYSTEM, (FUND, address), create),)

    def trial(name, number=17, *, missing=False, wrong=False, rollback=False):
        suffix = b"blue    " + b"rock climbing   " * 4 if pin else bytes(8)
        state = pack("<Q", number) + suffix
        data = (bytes((1, bump)) if pin else b"\0") + state
        key = STATE if wrong else address
        metas = [AccountMeta(FUND, True, True), AccountMeta(key, False, True), AccountMeta(SYSTEM, False, False)]
        full = Instruction(program, data, metas)
        short = Instruction(program, data, metas[:-1])
        calls = [full, short] if rollback else [short if missing else full]
        error = "NotEnoughAccountKeys" if missing or rollback else "IncorrectProgramId" if wrong else None
        changes = {} if error else {FUND: Account(CASH-rent, b"", SYSTEM), key: Account(rent, state, program)}
        return Case(name, {FUND: Account(CASH, b"", SYSTEM)}, calls, changes, error,
                    inner=trace if rollback or not error else ())

    yield trial("zero", 0)
    yield trial("nonzero")
    yield trial("maximum", 2**64-1)
    yield trial("missing System", missing=True)
    yield trial("wrong PDA", wrong=True)
    yield trial("rollback after creation", rollback=True)


def cases(example):
    if example in anchor_basics.ROUTES:
        return anchor_basics.cases(example)
    program = target(example)[2]
    if example.startswith("favorites_"):
        return favorite_cases(example, program)
    if example == "token":
        return token_cases(program)
    return transfer_cases(program) if example == "transfer" else profile_cases(example, program)


def compare(example, peer):
    path, _, program = target(example)
    return extra.compare_cases(path, program, build(example), peer, cases(example),
                               compact=build(example, compact_scan=True))


def run(group, inventory, elf_dir):
    load = extra.inventory_loader(inventory, elf_dir)
    rows = [compare(example, load(*target(example))) for example in GROUPS[group]]
    if group == "anchor":
        lever = load(*extra.target("lever"))
        for name in ("hand", "switch"):
            peer = load(*anchor_callbacks.target(name))
            rows.append(anchor_callbacks.compare(name, peer, lever=lever))
    rows.append(rates.compare(group, load(*rates.target(group))))
    for name in token_config.ROUTES:
        route = token_config.target(name)
        if route[1] == ("anchor" if group == "anchor" else "pinocchio"):
            rows.append(token_config.compare(name, load(*route)))
    return rows


def save(group, rows, out):
    scope = ("Favorites PDA creation, fixed-layout profile close and Pinocchio address updates. Native and Pinocchio share a program ID."
             if group == "core" else "Anchor account creation, vault funding, PDA updates, profile close, "
             "SOL and SPL operations, Hand CPI and transfer-switch configuration. "
             "SPL trials require two decimals and existing associated token accounts.")
    scope += " Rate-limited SPL withdrawals on two initialized buckets and permission-list entry retirement."
    if group == "anchor":
        scope += " Also AMM creation, pre-claim root changes and external delegate address updates."
    extra.save(group, rows, out, report="transition", description=scope)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=GROUPS, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--elf-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    save(args.group, run(args.group, args.inventory, args.elf_dir), args.out)
