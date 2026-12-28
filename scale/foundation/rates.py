"""Rate-limited withdrawals with initialized, paired amount and count buckets."""
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey
from solders.token import ID as TOKEN
from solders.token.associated import get_associated_token_address
from solders.token.state import TokenAccount, TokenAccountState

from rb.dispatch import bundle
from . import extra
from .extra import CASH, FUND, Case, discriminator
from .paired import HERE, OPTIONS, OTHER, STATE, SYSTEM
from .token import MINT


def target(group):
    if group == "core":
        return "security/rate-limit/pinocchio/program", "pinocchio", extra.CORE_ID
    if group == "anchor":
        return ("security/rate-limit/anchor/programs/rate-limit", "anchor",
                Pubkey.from_string("8uuAoanxj1GtA2fS1fpkA4qA79w7se4cmuMvGH2zkWKr"))
    raise ValueError(group)


def build(group, *, compact_scan=False):
    anchor = group == "anchor"
    header = "disc:u64" if anchor else "disc:u16"
    prefix = "selector:u8 rest:u8[7]" if anchor else "selector:u8"
    tag = discriminator("global:withdraw")[0] if anchor else 1
    guard = "require wire64(0) == 2495396153584390839 else 101" if anchor else ""
    disc = int.from_bytes(discriminator("account:Vault"), "little") if anchor else 257
    fields = " ".join(f"kind_{i}:u8 cap_{i}:u64 window_{i}:u64 free_{i}:u64 carry_{i}:u64" for i in "ab")
    src = f"""program withdraw
checked integers
input {prefix} amount:u64
account admin signer
account vault mut owned {header} bump:u8 id:u64 admin:pubkey mint:pubkey last:i64 {fields}
account source mut token
account destination mut token
callee spl "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
pda vault = ["vault",vault.admin,le64(vault.id),explicit_bump(vault.bump)]
pda source = [program_id("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"),vault.key,spl.key,vault.mint]
{guard}
require vault.disc == {disc} else 74
""" + (HERE / "withdraw_buckets.root").read_text(encoding="utf8")
    if anchor:
        errors = {"instruction": 101, "accounts": 3005, "mut.vault": 2000,
                  "signer.admin": 3010, "custom.71": 6003, "custom.72": 6002, "custom.73": 6000,
                  "custom.74": 3002, "pda.vault": 2006, "pda.source": 2009}
    else:
        errors = {"instruction": "InvalidInstructionData", "accounts": "NotEnoughAccountKeys",
                  "signer.admin": "MissingRequiredSignature", "custom.72": 2, "custom.73": 0,
                  "custom.74": "InvalidAccountData", "pda.source": "InvalidAccountData"}
    return bundle([(tag, src)], errors=errors, compact_scan=compact_scan, **OPTIONS)


def refill(bucket, elapsed, amount):
    kind, limit, window, free, carry = bucket
    if elapsed:
        whole, carry = divmod(limit*elapsed + carry, window)
        free += whole
        if free >= limit:
            free, carry = limit, 0
    cost = amount if kind == 0 else 1
    if free < cost:
        return None
    return kind, limit, window, free-cost, carry


def trials(group):
    anchor = group == "anchor"
    program = target(group)[2]
    selector = discriminator("global:withdraw") if anchor else b"\x01"
    header = discriminator("account:Vault") if anchor else b"\x01\x01"
    ordinary = ((0, 50, 9, 13, 0), (1, 3, 8, 2, 0))
    limited = 6000 if anchor else 0

    def token(owner, amount):
        t = TokenAccount(MINT, owner, amount, None, TokenAccountState.Initialized, None, 0)
        return Account(CASH, bytes(t), TOKEN)

    def trial(name, values, *, start=ordinary, last=0, number=197, signed=True, failure=None,
              missing=False, damaged=False, wrong_address=False):
        vault, bump = Pubkey.find_program_address([b"vault", bytes(FUND), pack("<Q", number)], program)
        source = OTHER if wrong_address else get_associated_token_address(vault, MINT)
        metas = [AccountMeta(FUND, signed, False), AccountMeta(vault, False, True),
                 AccountMeta(source, False, True), AccountMeta(STATE, False, True), AccountMeta(TOKEN, False, False)]

        def record(timestamp, buckets):
            marker = bytes(len(header)) if damaged else header
            payload = pack("<BQ32s32sq", bump, number, bytes(FUND), bytes(MINT), timestamp)
            return Account(CASH, marker+payload+b"".join(pack("<B4Q", *b) for b in buckets), program)

        state = {FUND: Account(CASH, b"", SYSTEM), vault: record(last, start),
                 source: token(vault, 1000), STATE: token(OTHER, 1)}
        calls, trace = [], []
        buckets = start
        now = last
        spent = 0
        status = None
        for i, amount in enumerate(values):
            final = i == len(values)-1
            ix = Instruction(program, selector + pack("<Q", amount), metas[:-1] if missing and final else metas)
            calls.append(ix)
            if final and failure is not None:
                status = failure
                break
            if not amount:
                status = 6002 if anchor else 2
            else:
                # The pinned VM starts at Unix time zero. A future last_update stays unchanged.
                updated = tuple(refill(b, max(0, -now), amount) for b in buckets)
                if None in updated:
                    status = limited
                else:
                    buckets, now = updated, max(0, now)
            if status is not None:
                if not final:
                    raise ValueError((name, "rejected before final call"))
                break
            trace.append((i, 2, TOKEN, (source, STATE, vault), pack("<BQ", 3, amount)))
            if spent + amount > 1000:
                if not final:
                    raise ValueError((name, "insufficient token funds"))
                status = 1
                break
            spent += amount
        changed = {} if status is not None else {
            vault: record(now, buckets), source: token(vault, 1000-spent), STATE: token(OTHER, 1+spent)}
        return Case(name, state, calls, changed, status, inner=tuple(trace))

    yield trial("amount exactly exhausted", [13])
    yield trial("amount over", [14])
    yield trial("two withdrawals", [3, 10])
    yield trial("count over after two", [3, 3, 1])
    yield trial("amount over after one", [9, 5])
    yield trial("zero", [0])
    yield trial("rollback zero", [1, 0])
    yield trial("missing token program", [1], missing=True, failure=3005 if anchor else "NotEnoughAccountKeys")
    yield trial("rollback missing token program", [2, 1], missing=True,
                failure=3005 if anchor else "NotEnoughAccountKeys")
    yield trial("unsigned", [1], signed=False, failure=3010 if anchor else "MissingRequiredSignature")
    yield trial("wrong marker", [1], damaged=True, failure=3002 if anchor else "InvalidAccountData")
    yield trial("wrong ATA", [1], wrong_address=True, failure=2009 if anchor else "InvalidAccountData")
    yield trial("future clock", [8], last=321)
    yield trial("fractional refill", [16], last=-1)
    yield trial("exhaustion after refill", [19], last=-1)
    yield trial("saturation", [50], last=-200)
    yield trial("refill once", [4, 14, 1], last=-1)
    yield trial("reverse kinds and carry", [13, 1], last=-2,
                start=((1, 3, 4, 0, 3), (0, 55, 11, 4, 4)))
    maximum = (1 << 64)-1
    wide = ((0, maximum-1, maximum, 0, 2), (1, 5, 10, 2, 3))
    yield trial("wide product", [3], start=wide, last=-4, number=maximum)
    yield trial("wide product insufficient", [4], start=wide, last=-4, number=maximum)
    yield trial("token CPI insufficient", [1001], start=((0, 1200, 1, 1200, 0), ordinary[1]))
    yield trial("rollback token CPI", [1000, 1], start=((0, 1200, 1, 1200, 0), ordinary[1]))


def compare(group, peer):
    path, _, program = target(group)
    return extra.compare_cases(path, program, build(group), peer, trials(group), compact=build(group, compact_scan=True))
