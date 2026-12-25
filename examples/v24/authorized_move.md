# Who may move points?

[authorized_move.root](authorized_move.root) moves internal points between
two preinitialized records. No SOL or tokens move. Only the source authority
may debit. Anyone may credit a valid destination without its holder signing.

| Role | What must hold | Why |
| --- | --- | --- |
| source | writable, owned by this program | its balance decreases |
| destination | writable, owned by this program, distinct from source | its balance increases |
| actor | signer, key equals source.authority | the stored authority approves the debit |

The Solana owner identifies the program controlling the data. The authority
is a public key stored inside that data. A signature alone establishes no
relationship to a particular record. The explicit equality check supplies it.
The actor needs no write permission. The fee payer in the test is separate.

The example assumes one trusted record layout and initialization process.
Ownership and length cannot distinguish two record types of the same size.
A multi-type application must validate the record kind and domain on both
sides and specify how authority is initialized and changed. A restricted
recipient policy would also require an explicit destination check.

## Reproduce from the repository root

In a fresh Python 3.13 virtual environment run

```sh
python -m pip install solders==0.29.0
python -m unittest discover -s tests -p test_account_roles.py -v
```

Both tests must run for runtime evidence. Without solders only the offline
policy test runs. It uses synthetic keys and cannot demonstrate rollback.
The LiteSVM test signs local transactions and checks complete ledger and
actor accounts after execution, excluding the fee payer. The overflow case
requires the original source balance to survive a failed destination credit.
The repeated-key case covers the same account in both balance roles.
These observations cover one instruction with and without optimization.
They do not establish general alias safety or behavior across CPI.
