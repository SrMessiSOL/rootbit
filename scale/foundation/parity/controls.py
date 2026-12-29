"""Negative contract examples outside the published compute sample."""
from dataclasses import replace

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair

from .. import extra, rates, token_config


def base_cases(kind):
    if kind == "unblock":
        return list(token_config.unblock_cases())
    if kind == "rates":
        return list(rates.trials("core"))
    raise ValueError(kind)


def guard_cases(kind):
    template = base_cases(kind)[0]
    call, = template.calls

    def check(label, status, index, *, edit=None, owner=None, address=None, readonly=False):
        accounts = dict(template.accounts)
        metas = list(call.accounts)
        meta = metas[index]
        if edit is not None or owner is not None:
            a = accounts[meta.pubkey]
            data = edit(a.data) if edit else a.data
            accounts[meta.pubkey] = Account(a.lamports, data, owner or a.owner, a.executable, a.rent_epoch)
        if address is not None and meta.pubkey in accounts:
            accounts[address] = accounts.pop(meta.pubkey)
        metas[index] = AccountMeta(address or meta.pubkey, meta.is_signer, meta.is_writable and not readonly)
        ix = Instruction(call.program_id, call.data, metas)
        return extra.Case(label, accounts, [ix], {}, status)

    def flip(offset):
        return lambda b: b[:offset] + bytes([b[offset] ^ 1]) + b[offset+1:]

    if kind == "unblock":
        for i, role in enumerate(("authority", "config", "entry")):
            yield check("readonly " + role, 4 if i == 0 else 8, i, readonly=True)
        for i, role in ((1, "config"), (2, "entry")):
            yield check(role + " owner", 7 if i == 1 else 9, i, owner=extra.SYSTEM)
            yield check(role + " size", 6, i, edit=lambda b: b[:-1])
            yield check(role + " address", 10, i, address=extra.OTHER)
        yield check("config marker", 4, 1, edit=flip(0))
        yield check("entry seed", 10, 2, edit=flip(1))
        yield check("system target", 5, 3, address=extra.OTHER)
        yield check("address before marker", 10, 1, edit=flip(0), address=extra.OTHER)
    else:
        for i, role in ((1, "vault"), (2, "source"), (3, "destination")):
            yield check("readonly " + role, 4, i, readonly=True)
            yield check(role + " size", 6, i, edit=lambda b: b[:-1])
            yield check(role + " owner", 9 if i == 1 else 7, i, owner=extra.SYSTEM)
            if i != 1:
                yield check(role + " initialized", 7, i, edit=flip(108))
                yield check(role + " mint", 13, i, edit=flip(0))
        signer = Keypair.from_seed(bytes([88])*32)
        admin = check("vault admin", 71, 0, address=signer.pubkey())
        yield replace(admin, additional_signers=(signer,))
        yield check("token target", 5, 4, address=extra.OTHER)
        yield check("source authority", 13, 2, edit=flip(32))
        yield check("stored bump", 10, 1, edit=flip(2))
        yield check("bucket A kind", 13, 1, edit=lambda b: b[:83]+b"\x02"+b[84:])
        yield check("bucket B kind", 13, 1, edit=lambda b: b[:116]+b"\x02"+b[117:])
        yield check("bump before marker", 10, 1, edit=lambda b: flip(0)(flip(2)(b)))
