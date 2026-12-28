"""Token configuration operations with full account, permission, fee and CPI comparisons."""
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.token import ID as TOKEN
from solders.token.state import Mint

from rb.dispatch import bundle
from . import extra
from .extra import CASH, FUND, Case, discriminator
from .paired import CHANGED, HERE, NEW, OPTIONS, OTHER, STATE, SYSTEM
from .token import MINT


ROUTES = {
    "delegate": ("external-delegate-token-master/anchor/programs/external-delegate-token-master",
                 "FYPkt5VWMvtyWZDMGCwoKFkE3wXTzphicTpnNGuHWVbD", "set_ethereum_address",
                 {"signer.authority": 3010, "owner.state": 3007, "mut.state": 2000}),
    "unblock": ("token-2022/transfer-hook/block-list/pinocchio/program",
                "BLoCKLSG2qMQ9YxEyrrKKAQzthvW4Lu8Eyv74axF6mf", None,
                {"accounts": 3, "instruction": "InvalidInstructionData", "signer.authority": 1,
                 "mut.entry": 8, "mut.config": 8, "owner.config": 7, "custom.71": 1, "custom.74": 4,
                 "custom.79": "ArithmeticOverflow"}),
    "tree": ("merkle-tree-token-claimer/anchor/programs/merkle-tree-token-claimer",
             "GTCPuHiGookQVSAgGc7CzBiFYPytjVAq6vdCV3NnZoHa", "update_tree",
             {"mut.state": 2000, "signer.authority": 3010, "owner.state": 3007, "owner.mint": 3007, "pda.state": 2006}),
    "remove": ("token-2022/transfer-hook/allow-block-list-token/anchor/programs/abl-token",
               "3ku1ZEGvBEEfhaYsAzBZuecTPEa58ZRhoVqHVGpGxVGi", "remove_wallet",
               {"signer.authority": 3010, "pda.config": 2006, "pda.entry": 2006,
                "mut.entry": 2000, "mut.authority": 2000}),
    "amm": ("token-swap/anchor/programs/token-swap",
            "UPxp2moQFWsGqfFd3ynqG2W9mj9CTjH68NN2bYUAqV1", "create_amm",
            {"signer.payer": 3010, "pda.amm": 2006}),
}


def target(name):
    path, address, _, _ = ROUTES[name]
    return "tokens/"+path, "pinocchio" if name == "unblock" else "anchor", Pubkey.from_string(address)


def build(name, *, compact_scan=False):
    source = (HERE/f"transition_{name}.root").read_text(encoding="utf8")
    _, _, method, errors = ROUTES[name]
    if name == "unblock":
        return bundle([(243, source)], errors=errors, compact_scan=compact_scan, **OPTIONS)
    tag = discriminator("global:"+method)[0]
    return bundle([(tag, source)], errors=dict(errors, accounts=3005, instruction=101),
                  compact_scan=compact_scan, **OPTIONS)


def tree_cases():
    program = target("tree")[2]
    address, bump = Pubkey.find_program_address([b"merkle_tree", bytes(MINT)], program)
    selector = discriminator("global:update_tree")

    def trial(name, roots=(NEW,), error=None, *, claimed=0, admin=FUND, mint=MINT, key=address, readonly=False,
              signed=True, missing=False, bad_selector=False, mint_owner=TOKEN, state_owner=program):
        def account(root):
            data = (discriminator("account:AirdropState") + bytes(root) + bytes(admin) + bytes(mint)
                    + pack("<QQB", 1000, claimed, bump))
            return Account(CASH, data, state_owner)

        before = {FUND: Account(CASH, b"", SYSTEM), key: account(STATE),
                  MINT: Account(CASH, bytes(Mint(FUND, 1000, 2, True, None)), mint_owner)}
        metas = [AccountMeta(key, False, not readonly), AccountMeta(MINT, False, False),
                 AccountMeta(FUND, signed, False)]
        calls = []
        for i, root in enumerate(roots):
            last = i == len(roots)-1
            prefix = bytes(8) if bad_selector and last else selector
            calls.append(Instruction(program, prefix+bytes(root), metas[:-1] if missing and last else metas))
        return Case(name, before, calls, {} if error is not None else {key: account(roots[-1])}, error)

    yield trial("new root")
    yield trial("same root", (STATE,))
    yield trial("replace twice", (NEW, CHANGED))
    yield trial("first claim", error=6004, claimed=1)
    yield trial("unauthorized", error=2001, admin=OTHER)
    yield trial("mismatched mint", error=2001, mint=OTHER)
    yield trial("unsigned", error=3010, signed=False)
    yield trial("wrong state", error=2006, key=OTHER)
    yield trial("wrong owner", error=3007, state_owner=OTHER)
    yield trial("wrong mint owner", error=3007, mint_owner=OTHER)
    yield trial("readonly state", error=2000, readonly=True)
    yield trial("rollback missing authority", (NEW, CHANGED), 3005, missing=True)
    yield trial("rollback unknown selector", (NEW, CHANGED), 101, bad_selector=True)


def remove_cases():
    program = target("remove")[2]
    config, bump = Pubkey.find_program_address([b"config"], program)
    entry = Pubkey.find_program_address([b"ab_wallet", bytes(STATE)], program)[0]
    selector = discriminator("global:remove_wallet")

    def trial(name, error=None, *, allowed=0, signed=True, admin=FUND, stored=STATE, key=entry,
              cfg=config, balance=CASH, readonly=False, foreign=False, late=False):
        conf = discriminator("account:Config") + bytes(admin) + bytes([bump])
        body = discriminator("account:ABWallet") + bytes(stored) + bytes([allowed])
        state = {FUND: Account(CASH, b"", SYSTEM), cfg: Account(CASH, conf, program),
                 STATE: Account(CASH, b"", OTHER if foreign else SYSTEM), key: Account(balance, body, program)}
        metas = [AccountMeta(FUND, signed, True), AccountMeta(cfg, False, False), AccountMeta(STATE, False, False),
                 AccountMeta(key, False, not readonly), AccountMeta(SYSTEM, False, False)]
        calls = [Instruction(program, selector, metas)]
        if late:
            calls.append(Instruction(program, bytes(8), metas))
        changes = {} if error is not None else {FUND: Account(CASH+balance, b"", SYSTEM), key: None}
        return Case(name, state, calls, changes, error)

    yield trial("remove blocked")
    yield trial("remove allowed", allowed=1, balance=CASH*2+27)
    yield trial("seeded wallet identity", stored=OTHER)
    yield trial("unauthorized", 2001, admin=OTHER)
    yield trial("unsigned", 3010, signed=False)
    yield trial("readonly", 2000, readonly=True)
    yield trial("wrong entry", 2006, key=OTHER)
    yield trial("wrong config", 2006, cfg=OTHER)
    yield trial("wallet not system", 3011, foreign=True)
    yield trial("rollback after close", 101, late=True)


def amm_cases():
    program = target("amm")[2]
    selector = discriminator("global:create_amm")
    minimum = LiteSVM().minimum_balance_for_rent_exemption(74)

    def trial(name, fees, error=None, *, signed=True, missing=False, wrong=False):
        state = {FUND: Account(CASH, b"", SYSTEM), OTHER: Account(CASH, b"", SYSTEM)}
        changes, trace, calls = {}, [], []
        for i, fee in enumerate(fees):
            identity = [STATE, CHANGED][i]
            key = NEW if wrong else Pubkey.find_program_address([bytes(identity)], program)[0]
            metas = [AccountMeta(key, False, True), AccountMeta(OTHER, False, False),
                     AccountMeta(FUND, signed, True), AccountMeta(SYSTEM, False, False)]
            omit = missing and i == len(fees)-1
            wire = selector + bytes(identity) + pack("<H", fee)
            calls.append(Instruction(program, wire, metas[:-1] if omit else metas))
            if signed and not wrong and not omit:
                data = pack("<IQQ", 0, minimum, 74) + bytes(program)
                trace.append((i, 2, SYSTEM, (FUND, key), data))
            if error is None:
                body = discriminator("account:Amm") + bytes(identity) + bytes(OTHER) + pack("<H", fee)
                changes[key] = Account(minimum, body, program)
        if error is None:
            changes[FUND] = Account(CASH - minimum*len(fees), b"", SYSTEM)
        return Case(name, state, calls, changes, error, inner=tuple(trace))

    yield trial("zero fee", [0])
    yield trial("max fee", [9999])
    yield trial("two markets", [100, 3])
    yield trial("invalid fee", [10000], 6000)
    yield trial("wrong address", [30], 2006, wrong=True)
    yield trial("unsigned", [1], 3010, signed=False)
    yield trial("rollback fee", [100, 65535], 6000)
    yield trial("rollback missing system", [100, 1], 3005, missing=True)


def delegate_cases():
    program = target("delegate")[2]
    selector = discriminator("global:set_ethereum_address")
    value = bytes(range(20))

    def trial(name, fields=(value,), error=None, *, nonce=12, admin=FUND, signed=True, owner=program,
              writable=True, missing=False):
        def account(address):
            data = discriminator("account:UserAccount") + bytes(admin) + address + pack("<Q", nonce)
            return Account(CASH, data, owner)
        before = {FUND: Account(CASH, b"", SYSTEM), STATE: account(bytes([4])*20)}
        metas = [AccountMeta(STATE, False, writable), AccountMeta(FUND, signed, False)]
        calls = [Instruction(program, selector+v, metas[:-1] if missing and i == len(fields)-1 else metas)
                 for i, v in enumerate(fields)]
        return Case(name, before, calls, {} if error is not None else {STATE: account(fields[-1])}, error)

    yield trial("set address")
    yield trial("clear address", (bytes(20),))
    yield trial("replace twice", (value, value[::-1]), nonce=(1 << 64)-1)
    yield trial("unsigned", error=3010, signed=False)
    yield trial("unauthorized", error=2001, admin=OTHER)
    yield trial("wrong owner", error=3007, owner=OTHER)
    yield trial("readonly", error=2000, writable=False)
    yield trial("rollback missing authority", (value, bytes(20)), 3005, missing=True)


def unblock_cases():
    program = target("unblock")[2]
    config = Pubkey.find_program_address([b"config"], program)[0]
    entry = Pubkey.find_program_address([b"wallet_block", bytes(STATE)], program)[0]

    def trial(name, error=None, *, admin=FUND, count=1, signed=True, writable=True, damaged=False,
              balance=CASH, late=False):
        def settings(total):
            return Account(CASH, bytes([1])+bytes(admin)+pack("<Q", total), program)
        payload = bytes([0 if damaged else 2]) + bytes(STATE)
        before = {FUND: Account(CASH, b"", SYSTEM), config: settings(count), entry: Account(balance, payload, program)}
        metas = [AccountMeta(FUND, signed, True), AccountMeta(config, False, writable),
                 AccountMeta(entry, False, writable), AccountMeta(SYSTEM, False, False)]
        calls = [Instruction(program, bytes([243]), metas)]
        if late:
            calls.append(Instruction(program, bytes([7]), metas))
        changes = {} if error is not None else {
            config: settings(count-1), FUND: Account(CASH+balance, b"", SYSTEM), entry: None}
        return Case(name, before, calls, changes, error)

    yield trial("last entry")
    yield trial("surplus", count=18, balance=CASH+213)
    yield trial("counter underflow", "ArithmeticOverflow", count=0)
    yield trial("wrong admin", 1, admin=OTHER)
    yield trial("unsigned", 1, signed=False)
    yield trial("readonly", 8, writable=False)
    yield trial("wrong entry marker", 4, damaged=True)
    yield trial("rollback after removal", "InvalidInstructionData", late=True)


def cases(name):
    return {"amm": amm_cases, "tree": tree_cases, "remove": remove_cases,
            "unblock": unblock_cases, "delegate": delegate_cases}[name]()


def compare(name, peer):
    path, _, program = target(name)
    return extra.compare_cases(path, program, build(name), peer, cases(name),
                               compact=build(name, compact_scan=True))
