"""Two scoped Anchor instructions with fixed, independent authority and CPI models."""
from dataclasses import replace
from hashlib import sha256

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey

from rb.dispatch import bundle
from . import extra
from .extra import CASH, FUND, Case, discriminator
from .paired import HERE, OPTIONS, STATE, OTHER, SYSTEM


HAND = "basics/cross-program-invocation/anchor/programs/hand"
SWITCH = "tokens/token-2022/transfer-hook/transfer-switch/anchor/programs/transfer-switch"
LEVER = extra.target("lever")[2]


def target(example):
    if example == "hand":
        return HAND, "anchor", Pubkey.from_string("59c3ER1YrnnnezUVH7ix4WDUw9TQ9k7xH6wQyAmWvc52")
    if example == "switch":
        return SWITCH, "anchor", Pubkey.from_string("FjcHckEgXcBhFmSGai3FRpDLiT6hbpV893n8iTxVd81g")
    raise ValueError(example)


def build(example, *, compact_scan=False):
    src = (HERE / f"transition_{example}.root").read_text(encoding="utf8")
    errors = {"accounts": 3005, "instruction": 101}
    if example == "hand":
        name = "pull_lever"
        errors.update({"target.lever": 3008, "mut.power": 2000, "size.power": 3003, "owner.power": 3007})
    else:
        name = "switch"
        errors.update({"signer.admin": 3010, "pda.config": 2006, "pda.entry": 2006, "mut.wallet": 2000})
    tag = discriminator("global:" + name)[0]
    return bundle([(tag, src)], errors=errors, compact_scan=compact_scan, **OPTIONS)


def hand_cases():
    # Derive an independently signed outer Hand call from each Lever fixture.
    # Anchor validates the typed PowerStatus and name before calling Lever.
    program = target("hand")[2]
    tag = discriminator("global:pull_lever")
    for trial in extra.state_cases("lever", LEVER):
        if " and " in trial.name:
            continue
        outer, trace = [], []
        for i, call in enumerate(trial.calls):
            valid = call.data[:8] == discriminator("global:switch_power")
            payload = tag if valid else tag[:-1] + bytes([tag[-1]^1])
            metas = [*call.accounts, AccountMeta(LEVER, False, False)] if call.accounts else []
            outer.append(Instruction(program, payload + call.data[8:], metas))
            if trial.error is None or i < len(trial.calls)-1:
                trace.append((i, 2, LEVER, (STATE,), call.data))
        yield replace(trial, calls=outer, inner=tuple(trace))


def switch_cases():
    program = target("switch")[2]
    config = Pubkey.find_program_address([b"admin-config"], program)[0]
    switch = Pubkey.find_program_address([bytes(STATE)], program)[0]
    tag = discriminator("global:switch")

    def trial(name, values=(1,), error=None, *, signed=True, owner=FUND, wallet=STATE, stored=STATE,
              cfg=config, key=switch, readonly=False, missing=False, bad_tag=False):
        admin = discriminator("account:AdminConfig") + bytes([1]) + bytes(owner)
        header = discriminator("account:TransferSwitch")
        before = {FUND: Account(CASH, b"", SYSTEM), wallet: Account(CASH, b"", SYSTEM),
                  cfg: Account(CASH, admin, program),
                  key: Account(CASH, header + bytes(stored) + bytes(1), program)}
        metas = [AccountMeta(FUND, signed, True), AccountMeta(wallet, False, not readonly),
                 AccountMeta(cfg, False, False), AccountMeta(key, False, True), AccountMeta(SYSTEM, False, False)]
        calls = []
        for i, value in enumerate(values):
            last = i == len(values)-1
            selector = tag[:-1] + bytes([tag[-1]^1]) if bad_tag and last else tag
            calls.append(Instruction(program, selector + bytes([value]), metas[:-1] if missing and last else metas))
        changes = {} if error else {key: Account(CASH, header + bytes(wallet) + bytes([values[-1]]), program)}
        return Case(name, before, calls, changes, error)

    yield trial("switch on")
    yield trial("switch on then off", (1, 0))
    yield trial("replace wallet and switch", stored=OTHER)
    yield trial("unsigned admin", error=3010, signed=False)
    yield trial("other admin", error=2001, owner=OTHER)
    yield trial("wrong admin config", error=2006, cfg=OTHER)
    yield trial("wrong switch address", error=2006, key=OTHER)
    yield trial("readonly wallet", error=2000, readonly=True)
    yield trial("invalid boolean", (2,), 102)
    yield trial("rollback invalid boolean", (1, 2), 102)
    yield trial("rollback missing system", (1, 0), 3005, missing=True)
    yield trial("rollback wrong instruction", (1, 0), 101, bad_tag=True)


def cases(example):
    return hand_cases() if example == "hand" else switch_cases()


def compare(example, peer, *, lever=None):
    path, _, program = target(example)
    if example == "hand" and not lever:
        raise ValueError("the original Lever ELF is required")
    dependencies = ((LEVER, lever),) if example == "hand" else ()
    result = extra.compare_cases(path, program, build(example), peer, cases(example),
                                 compact=build(example, compact_scan=True), dependencies=dependencies)
    if dependencies:
        result["dependency"] = dict(path=extra.target("lever")[0], program_id=str(LEVER),
                                    elf_bytes=len(lever), elf_sha256=sha256(lever).hexdigest())
    return result
