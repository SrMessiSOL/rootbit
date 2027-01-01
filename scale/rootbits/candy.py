"""Offline Core Candy Machine and Guard fixtures for the paid mint benchmark.

Only the pre-sale state is serialized here. Each purchase runs Guard MintV1,
including the real counter, payment and Machine -> Core CPI chain. Layouts
follow mpl-core-candy-machine f3df373339a16ee647a4cbb6cf79ef6815e81283.
"""

from dataclasses import dataclass
from hashlib import sha256
from struct import pack, unpack, unpack_from

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.pubkey import Pubkey


GUARD = Pubkey.from_string("CMAGAKJ67e9hRZgfC5SFTbZH8MgEmtqazKXjmkaJjWTJ")
MACHINE = Pubkey.from_string("CMACYFENjoBMHzapRXyo1JZkVS6EtaDDzkjMrmQLvr4J")
CORE = Pubkey.from_string("CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d")
TOKEN = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
ATA = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
INSTRUCTIONS = Pubkey.from_string("Sysvar1nstructions1111111111111111111111111")
SLOT_HASHES = Pubkey.from_string("SysvarS1otHashes111111111111111111111111111")
LIMIT_ID = 1
HIDDEN_SECTION = 652
COMMITMENT = bytes.fromhex(
    "fda2c0be38be35b43cc4ed414469f8a268e788cae4e58e6032bc104c9c808064"
)


def _discriminator(name):
    return sha256(name.encode()).digest()[:8]


def _string(value):
    return pack("<I", len(value)) + value


def _install(vm, key, owner, data):
    rent = vm.minimum_balance_for_rent_exemption(len(data))
    vm.set_account(key, Account(rent, data, owner))


def _delegate_collection(vm, collection, delegate):
    # As in approve_asset_collection_delegate, the machine PDA is an
    # additional delegate of a new UpdateDelegate plugin. Preserve the
    # existing collection authority, supply and full royalties plugin.
    account = vm.get_account(collection)
    data = bytes(account.data)
    if (account.owner != CORE or len(data) != 272 or data[0] != 5
            or data[103:112] != pack("<BQ", 3, 253)
            or data[253:] != pack("<BIBBQI", 4, 1, 0, 2, 112, 0)):
        raise ValueError("expected Rootbits Core collection with one royalties plugin")
    plugin = pack("<BI", 4, 1) + bytes(delegate)
    header = pack("<BQ", 3, 253 + len(plugin))
    record = pack("<BBQ", 4, 2, 253)  # UpdateDelegate, UpdateAuthority, offset
    registry = pack("<BI", 4, 2) + data[258:268] + record + pack("<I", 0)
    _install(vm, collection, CORE, data[:103] + header + data[112:253] + plugin + registry)


@dataclass(frozen=True)
class Candy:
    buyer: Pubkey
    collection: Pubkey
    currency: Pubkey
    source: Pubkey
    destination: Pubkey
    machine: Pubkey
    authority: Pubkey
    guard: Pubkey
    counter: Pubkey

    @property
    def keys(self):
        return [self.machine, self.guard, self.counter]

    def purchases(self, vm):
        account = vm.get_account(self.counter)
        if account is None:
            return 0
        if account.owner != GUARD:
            raise ValueError("unexpected MintCounter owner")
        return unpack("<H", account.data)[0]

    def redeemed(self, vm):
        return unpack_from("<Q", vm.get_account(self.machine).data, 104)[0]

    def mint(self, asset):
        # Empty guard mint arguments and no group label. The buyer signs
        # as payer and minter and is also the explicit owner of the asset.
        data = _discriminator("global:mint_v1") + pack("<IB", 0, 0)
        return Instruction(GUARD, data, [
            AccountMeta(self.guard, False, False),
            AccountMeta(MACHINE, False, False),
            AccountMeta(self.machine, False, True),
            AccountMeta(self.authority, False, True),
            AccountMeta(self.buyer, True, True),
            AccountMeta(self.buyer, True, True),
            AccountMeta(self.buyer, False, False),
            AccountMeta(asset, True, True),
            AccountMeta(self.collection, False, True),
            AccountMeta(CORE, False, False),
            AccountMeta(Pubkey.default(), False, False),
            AccountMeta(INSTRUCTIONS, False, False),
            AccountMeta(SLOT_HASHES, False, False),
            # MintLimit then Token2022Payment, in GuardSet evaluation order.
            AccountMeta(self.counter, False, True),
            AccountMeta(self.source, False, True),
            AccountMeta(self.destination, False, True),
            AccountMeta(self.currency, False, False),
            AccountMeta(TOKEN, False, False),
        ])


def prepare(vm, buyer, collection, currency, destination, sold, prior, paused):
    machine = Keypair.from_seed(sha256(b"rootbits:machine").digest()).pubkey()
    admin = Keypair.from_seed(sha256(b"rootbits:admin").digest()).pubkey()
    authority, _ = Pubkey.find_program_address([b"candy_machine", bytes(machine)], MACHINE)
    guard, bump = Pubkey.find_program_address([b"candy_guard", bytes(machine)], GUARD)
    counter, _ = Pubkey.find_program_address(
        [b"mint_limit", bytes([LIMIT_ID]), bytes(buyer), bytes(guard), bytes(machine)], GUARD
    )
    source, _ = Pubkey.find_program_address([bytes(buyer), bytes(TOKEN), bytes(currency)], ATA)

    # Wrapped CandyMachine with hidden settings. $ID$ expands to the
    # zero-based decimal mint number. The initial 0 yields the same two
    # suffix bytes in length as a Rootbits base32 index on the 0..7 runs.
    machine_data = (
        _discriminator("account:CandyMachine") + bytes(admin) + bytes(guard) + bytes(collection)
        + pack("<QQQBBB", sold, 1024, 0, 1, 0, 1)
        + _string(b"Unrevealed")
        + _string(b"https://rootbit.org/collection/unrevealed.json#0$ID$")
        + COMMITMENT
    )
    _install(vm, machine, MACHINE, machine_data.ljust(HIDDEN_SECTION, b"\x00"))
    _delegate_collection(vm, collection, authority)

    # StartDate, MintLimit, Token2022Payment. A future start models a
    # paused sale. Both cases use the same guard set, without a bot tax.
    mask = (1 << 3) | (1 << 9) | (1 << 20)
    start = (1 << 63) - 1 if paused else 0
    guard_data = (
        _discriminator("account:CandyGuard") + bytes(machine) + bytes([bump]) + bytes(admin)
        + pack("<QqBHQ", mask, start, LIMIT_ID, 8, 100_000_000_000)
        + bytes(currency) + bytes(destination) + pack("<I", 0)
    )
    _install(vm, guard, GUARD, guard_data)
    if prior:
        _install(vm, counter, GUARD, pack("<H", prior))
    return Candy(buyer, collection, currency, source, destination, machine, authority, guard, counter)
