"""Signed, local two-program and account initialization replays."""
from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile

from replay import (Account, AccountMeta, DIGEST, FailedTransactionMetadata, HERE,
                    Instruction, Keypair, LiteSVM, PAYER, PID, Pubkey, STATE,
                    Transaction, account)

MASTER = Pubkey.from_string("HmbTLCmaGvZhKnn1Zfa1JVnp7vkMV4DYVxPLWBVoN65L")
MASTER_HASH = "d7e034ec9d458b0fb1df4684844c0dc47be2f3485bfc28f365ea1043a612bea2"
PREFIX = bytes.fromhex("ce9c3bbc124ff0e8")
INIT = bytes.fromhex("afaf6d1f0d989bed")
PULL = bytes.fromhex("0dfcf3957884bd91")


def send(bank, pid, data, metas, signers):
    ix = Instruction(pid, data, metas)
    tx = Transaction.new_signed_with_payer([ix], PAYER.pubkey(), signers, bank.latest_blockhash())
    r = bank.send_transaction(tx)
    return r.err().to_json() if isinstance(r, FailedTransactionMetadata) else None


def setup(puppet, master=None):
    bank = LiteSVM().with_transaction_history(0)
    bank.add_program(PID, puppet)
    if master:
        bank.add_program(MASTER, master)
    bank.set_account(PAYER.pubkey(), Account(10**9, b"", Pubkey.default()))
    return bank


def pull(bank, value, writable=True, owner=PID, prefix=PREFIX):
    before = account(prefix + bytes(8), owner)
    bank.set_account(STATE, before)
    metas = [AccountMeta(STATE, False, writable), AccountMeta(PID, False, False)]
    err = send(bank, MASTER, PULL + value.to_bytes(8, "little"), metas, [PAYER])
    return err, bank.get_account(STATE)


def initialize(binary, key, funded, pda=False, wrong=False):
    bank = setup(binary)
    address = Pubkey.find_program_address([b"vault"], PID)[0] if pda and not wrong else key.pubkey()
    if funded:
        bank.set_account(address, Account(funded, b"", Pubkey.default()))
    metas = [AccountMeta(address, not pda, True), AccountMeta(PAYER.pubkey(), True, True),
             AccountMeta(Pubkey.default(), False, False)]
    signers = [PAYER] if pda else [PAYER, key]
    before = bank.get_account(address)
    err = send(bank, PID, INIT, metas, signers)
    created = bank.get_account(address)
    if wrong:
        if not err or created != before:
            raise AssertionError("wrong PDA accepted or changed")
        return
    if err or created.data != PREFIX + bytes(8) or created.owner != PID:
        raise AssertionError((err, created))
    if created.lamports != max(funded, bank.minimum_balance_for_rent_exemption(16)):
        raise AssertionError("unexpected funding")
    cost = bank.get_balance(PAYER.pubkey())
    bank.expire_blockhash()
    retry = send(bank, PID, INIT, metas, signers)
    if not retry or bank.get_account(address) != created:
        raise AssertionError("retry must fail without changing state")
    return created, cost, retry


def main(compiler, directory):
    def fixture(name, digest):
        blob = (Path(directory) / (name + ".so")).read_bytes()
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError(name)
        return blob

    def build(name):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"app.so"
            subprocess.run([compiler, "build", HERE / (name + ".root"), out], check=True)
            return out.read_bytes()

    original = fixture("puppet", DIGEST)
    master = fixture("puppet_master", MASTER_HASH)
    migrated = build("pull_strings")
    banks = setup(original, master), setup(original, migrated), setup(build("anchor8"), migrated)
    for value in [0, 1, 2**63, 2**64-1]:
        for bank in banks:
            result = pull(bank, value)
            if result != (None, account(PREFIX + value.to_bytes(8, "little"))):
                raise AssertionError(result)
    print("CPI writes: 4 inputs across 3 configurations")
    for kwargs, codes in [
        (dict(writable=False), [2000, 1, 1]),
        (dict(owner=Pubkey.default()), [3007]*3),
        (dict(prefix=bytes(8)), [3002]*3),
        (dict(writable=False, owner=Pubkey.default()), [3007, 1, 1]),
        (dict(writable=False, prefix=bytes(8)), [3002, 1, 1]),
        (dict(owner=Pubkey.default(), prefix=bytes(8)), [3007]*3),
    ]:
        before = account(kwargs.get("prefix", PREFIX) + bytes(8), kwargs.get("owner", PID))
        for bank, code in zip(banks, codes, strict=True):
            result = pull(bank, 42, **kwargs)
            if result != (f"[0,{code}]", before):
                raise AssertionError((kwargs, result))
        print("CPI rejection", list(kwargs), codes)
    signer, pda = build("signer"), build("pda")
    for funded in [0, 900000, 2000000]:
        key = Keypair()
        a, b = [initialize(blob, key, funded) for blob in (original, signer)]
        if a[:2] != b[:2] or (a[2], b[2]) != ("[0,0]", "[0,1]"):
            raise AssertionError((a,b))
        print(funded, a[2], b[2])
        initialize(pda, key, funded, True)
        initialize(pda, key, funded, True, True)


if __name__ == "__main__":
    main(*sys.argv[1:])