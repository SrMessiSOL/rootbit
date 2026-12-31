"""Run the historical Draft 2 vectors and isolated entry checks in LiteSVM."""
from base64 import b64encode
from hashlib import sha256
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

from . import pilot
from .runtime import ACTOR, OTHER, PAYER, PROGRAM, STATE, SYSTEM, snapshot

# A distinct fee payer keeps Solana from implicitly elevating the authority.
FEE_PAYER = Keypair.from_seed(bytes([39]) * 32)
OWNER = bytes([0x42]) * 32
ENTRIES = ("authority_unsigned", "delegate_unsigned", "authority_readonly", "vault_readonly",
           "vault_wrong_owner", "duplicate_mint", "short_vault", "long_vault",
           "short_instruction", "long_instruction", "missing_mint", "extra_account")


def run(image, case, entry=None):
    authority, delegate, payer = PAYER.pubkey(), ACTOR.pubkey(), FEE_PAYER.pubkey()
    holder = OWNER if case["holderMatchesOwner"] else bytes([0x43]) * 32
    raw = pack("<QB", int(case["balance"]), 0) + holder
    wire = pack("<QB", int(case["amount"]), 0) + OWNER
    owner = OTHER if entry == "E05" else PROGRAM
    keys = [payer, authority, delegate, STATE, OTHER]
    metas = [AccountMeta(authority, entry != "E01", entry != "E03"),
             AccountMeta(delegate, entry != "E02", False),
             AccountMeta(STATE, False, entry != "E04"),
             AccountMeta(delegate if entry == "E06" else OTHER, False, False)]
    if entry == "E07":
        raw = raw[:-1]
    elif entry == "E08":
        raw += b"\xaa"
    elif entry == "E09":
        wire = wire[:-1]
    elif entry == "E10":
        wire += b"\xaa"
    elif entry == "E11":
        metas.pop()
    elif entry == "E12":
        keys.append(Keypair.from_seed(bytes([40]) * 32).pubkey())
        metas.append(AccountMeta(keys[-1], False, False))

    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    state = {key: Account(10**9, b"", SYSTEM) for key in keys}
    state[STATE] = Account(10**8, raw, owner)
    for key, account in state.items():
        vm.set_account(key, account)
    initial = snapshot(vm, keys)
    signers = [FEE_PAYER]
    if entry != "E01":
        signers.append(PAYER)
    if entry != "E02":
        signers.append(ACTOR)
    tx = Transaction.new_signed_with_payer([Instruction(PROGRAM, wire, metas)], payer, signers,
                                           vm.latest_blockhash())
    tx.verify()
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    observed = result.err() if failed else None
    meta = result.meta() if failed else result
    invoked = f"Program {PROGRAM} invoke [1]" in meta.logs()
    label = entry or case["id"]
    print(f"{label} invoked={invoked} error={observed}")
    if not invoked or (failed and (not isinstance(observed, TransactionErrorInstructionError)
                                  or observed.index != 0)):
        raise ValueError(f"{label} did not reach the expected program instruction")
    if failed and not isinstance(observed.err, InstructionErrorCustom):
        raise ValueError(f"{label} unexpected VM failure {observed}")
    if meta.fee() != 5000 * len(signers) or any(meta.inner_instructions()):
        raise ValueError(f"{label} unexpected fee or inner call")
    if entry is None:
        code = case["expected"]["customError"]
        expected = None if code is None else TransactionErrorInstructionError(0, InstructionErrorCustom(code))
        if observed != expected:
            raise ValueError(f"{label} expected {expected}, received {observed}")
    elif not failed and entry not in ("E08", "E10", "E12"):
        raise ValueError(f"{label} accepted malformed input")

    # Failed entry checks preserve every byte. Accepted extensions must still
    # perform the partial debit and retain any trailing account bytes.
    if not failed:
        state[STATE] = Account(10**8, pack("<Q", int(case["expected"]["balance"])) + raw[8:], owner)
    state[payer] = Account(10**9 - meta.fee(), b"", SYSTEM)
    for key, expected_account in state.items():
        if vm.get_account(key) != expected_account:
            raise ValueError(f"{label} unexpected change to {key}")
    balance = str(int.from_bytes(vm.get_account(STATE).data[:8], "little"))
    if entry is None and balance != case["expected"]["balance"]:
        raise ValueError(f"{label} wrong balance")
    return dict(id=label, invoked=invoked, accepted=not failed, balance=balance,
                error=observed.err.code if failed else None, raw_error=str(observed) if failed else None,
                failed_instruction=observed.index if failed else None,
                fee=meta.fee(), inner_calls=0, cu=meta.compute_units_consumed(), logs=meta.logs(),
                signed_tx_b64=b64encode(bytes(tx)).decode(), transaction_sha256=sha256(bytes(tx)).hexdigest(),
                initial_accounts=initial, final_accounts=snapshot(vm, keys))


def replay(out, image, provenance, vectors):
    rows = vectors["cases"]
    assumptions = dict(validAccountMetadata=True, validSignatures=True, validProgramOwnership=True, bump=0)
    if (vectors["sourceBlob"] != provenance["source_blob"] or vectors["profile"] != "rootbit-abi-1"
            or pilot.canonical(vectors["assumptions"]) != pilot.canonical(assumptions)
            or len(rows) != 11 or len({r["id"] for r in rows}) != 11):
        raise ValueError("incorrect Draft 2 runtime input")
    common = dict(**provenance, program_id=str(PROGRAM), vm="LiteSVM",
                  vectors_sha256=sha256((out / "runtime-vectors.json").read_bytes()).hexdigest())
    pilot.write(out / "runtime.json", dict(**common, cases=[run(image, row) for row in rows]))
    partial = next(row for row in rows if row["id"] == "partial")
    observations = [dict(mutation=name, **run(image, partial, f"E{i:02d}"))
                    for i, name in enumerate(ENTRIES, start=1)]
    pilot.write(out / "entry.json", dict(**common, control="partial", cases=observations))
    print(f"Rootbit Draft 2 only. {len(rows)} runtime matches, {len(observations)} entry observations.")
