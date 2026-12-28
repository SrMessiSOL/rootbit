"""Single-route Anchor models for account creation, provisioning and PDA updates."""
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey

from rb.dispatch import bundle
from .extra import CASH, FUND, Case, discriminator
from .paired import HERE, OPTIONS, STATE, SYSTEM


# Path, declared program ID, instruction, account constraints used by each model.
ROUTES = {
    "new_system": ("create-account/anchor/programs/create-system-account",
                   "ARVNCsYKDQsCLHbwUTJLpFXVrJdjhWZStyzvxmKe2xHi", "create_system_account",
                   {"signer.payer": 3010, "signer.destination": 3010, "mut.destination": 2000}),
    "fund_vault": ("pda-rent-payer/anchor/programs/anchor-program-example",
                   "7Hm9nsYVuBZ9rf8z9AMUHreZRv8Q4vLhqwdVTCawRZtA", "init_rent_vault",
                   {"signer.payer": 3010, "pda.vault": 2006, "mut.vault": 2000}),
    "visits": ("program-derived-addresses/anchor/programs/anchor-program-example",
               "oCCQRZyAbVxujyd8m57MPmDzZDmy2FoKW4ULS7KofCE", "increment_page_visits",
               {"pda.page": 2006, "mut.page": 2000, "owner.page": 3007}),
    "preferences": ("favorites/anchor/programs/favorites", "ww9C83noARSQVBnqmCUmaVdbJjmiwcV9j2LkXYMoUCV",
                    "set_favorites", {"signer.user": 3010, "pda.prefs": 2006, "mut.prefs": 2000}),
}
DESTINATION = Keypair.from_seed(bytes([59])*32)


def target(name):
    path, address, _, _ = ROUTES[name]
    return "basics/" + path, "anchor", Pubkey.from_string(address)


def selector(name):
    return discriminator("global:" + ROUTES[name][2])


def build(name, *, compact_scan=False):
    src = (HERE / f"transition_{name}.root").read_text(encoding="utf8")
    errors = dict(ROUTES[name][3], accounts=3005, instruction=101)
    return bundle([(selector(name)[0], src)], errors=errors, compact_scan=compact_scan, **OPTIONS)


def cases(name):
    program = target(name)[2]
    tag = selector(name)
    new = name == "new_system"
    page = name == "visits"
    vault = name == "fund_vault"
    minimum = LiteSVM().minimum_balance_for_rent_exemption(8)
    if new:
        address = DESTINATION.pubkey()
    else:
        seeds = [b"rent_vault"] if vault else [b"page_visits" if page else b"favorites", bytes(FUND)]
        address, bump = Pubkey.find_program_address(seeds, program)

    def trial(label, values=(17,), error=None, *, missing=False, wrong=False, unsigned=False,
              readonly=False, start=0, bad_id=False, bad_tag=False, unsigned_destination=False):
        key = STATE if wrong else address
        metas = [AccountMeta(FUND, not (page or unsigned), not page),
                 AccountMeta(key, new and not unsigned_destination, not readonly)]
        if not page:
            metas.append(AccountMeta(SYSTEM, False, False))
        accounts = {FUND: Account(CASH, b"", SYSTEM)}
        changes, trace, calls = {}, [], []
        if not new:
            def state(number):
                if vault:
                    return Account(CASH+number, b"", SYSTEM)
                header = bytes(8) if bad_id else discriminator("account:PageVisits" if page else "account:Favorites")
                # A nonzero suffix makes collateral changes visible.
                data = pack("<IB", number, bump) if page else pack("<QII", number, 0, 0) + bytes([91])*320
                return Account(CASH, header + data, program)
            accounts[key] = state(start)
        for i, value in enumerate(values):
            last = i == len(values)-1
            body = tag[:-1] + bytes([tag[-1]^1]) if bad_tag and last else tag
            if new:
                body += bytes(8)
            elif not page:
                body += pack("<Q", value) + (b"" if vault else bytes(8))
            calls.append(Instruction(program, body, metas[:-1] if missing and last else metas))
            if (vault or new) and not (error and last):
                data = pack("<IQQ", 0, minimum, 8) + bytes(SYSTEM) if new else pack("<IQ", 2, value)
                trace.append((i, 2, SYSTEM, (FUND, key), data))
        if error is None:
            if new:
                changes[key] = Account(minimum, bytes(8), SYSTEM)
                changes[FUND] = Account(CASH-minimum, b"", SYSTEM)
            elif vault:
                changes[key] = state(sum(values))
                changes[FUND] = Account(CASH-sum(values), b"", SYSTEM)
            else:
                changes[key] = state(start+len(values) if page else values[-1])
        return Case(label, accounts, calls, changes, error, inner=tuple(trace),
                    additional_signers=(DESTINATION,) if new and not unsigned_destination else ())

    yield trial("single operation")
    if not new:
        yield trial("two operations", (1, 2))
        yield trial("wrong PDA", error=2006, wrong=True)
    if page:
        yield trial("increment to maximum", start=2**32-2)
        yield trial("wrong account discriminator", error=3002, bad_id=True)
    elif new:
        yield trial("unsigned destination", error=3010, unsigned_destination=True)
    elif vault:
        yield trial("zero amount", values=(0,))
    else:
        yield trial("maximum value", (2**64-1,))
        yield trial("wrong account discriminator", error=3002, bad_id=True)
    if not page:
        yield trial("unsigned user", error=3010, unsigned=True)
    yield trial("readonly destination", error=2000, readonly=True)
    yield trial("missing last account", error=3005, missing=True)
    yield trial("wrong instruction discriminator", error=101, bad_tag=True)
    yield trial("rollback missing account", (17, 1), 3005, missing=True)
    yield trial("rollback wrong discriminator", (17, 1), 101, bad_tag=True)
