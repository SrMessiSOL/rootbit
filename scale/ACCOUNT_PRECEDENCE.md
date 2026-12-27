# Choosing the error for a malformed owned account

## Contract

An application reads a signed observation and credits a meter. A missing
record has both the wrong size and the wrong owner. Some ABIs require
the ownership error in that case. Other applications already depend on
the size error. A decoder must report one unambiguous failure and leave
all account effects rolled back, including a preceding successful write.

Preserve Rootbit's default size-first behavior. Allow a decode-first
bundle to request `owner_before_size=True` for a conflict at the **same
fixed or minimum-sized owned account**. Preserve the order of instruction, arity, alias,
signer and writable checks. A correct-size record still follows the
original validation path. Checks on different accounts retain their
relative order. A caller that needs different error semantics must
explicitly request them.

An untyped-length role with `account sensor owned` and an explicit
`require sensor.size == 8 else 60` before `load64(sensor, 0)` can already
express owner priority for a read. That changes the order of validation
against other roles and loses typed field writes. Keep the existing
typed account declaration and choose the conflict rule at the ABI boundary.

Short prefixes have the same conflict only when a minimum is enforced.
Accept longer records without changing their tail. Exclude growth, token layouts,
remaining groups, lookup records or CPI privilege propagation. Solana's
runtime privilege escalation and an application rejection of a missing
writable permission are distinct outcomes. Do not request invalid CPI
permissions to make the error codes match.

## Implementation and evidence

The loader supplies the aligned records and the program ID after the
instruction bytes. Under `decode_first` the dispatcher follows the actual
record lengths and duplicate markers before selecting the handler. On
entry, r3 points at the instruction length. The handler saves that address
in the existing input slot before a key comparison can reuse r3. On a fixed
size mismatch, r1 still points at the full record header. The failure path
reads the program ID at the saved address plus eight plus the actual
instruction length, compares the four owner words and exits with one of
the two mapped statuses. It never proceeds to a field read, write or CPI.

The first attempt saved r3 before the explicit lookup count checks. The
linked verifier correctly rejected the changed count prefix. Moving the
save past the prefix is safe because those five instructions only write
r2 and its separate count slot. The verifier stays unchanged. Tests alter the
count limit and the saved register in separate ELF copies. Direct opcode
inspection rejects the first copy and exact link replay rejects the second.
The verifier checks scalar read bounds and bounded lookup walks. It does
not independently prove the loader contract or owner error precedence.

Run `python -m unittest discover -s tests -p test_account_precedence.py -v`
with solders and z3-solver. The telemetry fixture submits signed LiteSVM
transactions. It checks the first error, instruction index, complete account
states, fee debit and inner instruction counts. Cases include an error in
the second instruction after a successful write, a static callee that
reuses r3, a read-only CPI recipient, a suffix containing a duplicate,
and an owner differing in only one of the four words.

| Faults at the same time | Default | Opt-in | Raw sensor with later size guard |
| --- | --- | --- | --- |
| Absent sensor | InvalidAccountData | IllegalOwner | IllegalOwner |
| Absent sensor and read-only meter | InvalidAccountData | IllegalOwner | Custom(67) |

An absent record here means a supplied account key without an initialized
account. A missing account meta still returns `NotEnoughAccountKeys`.
With a valid-size foreign sensor and a read-only meter, both fixed
layouts return `Custom(67)`. A read-only recipient in the reward variant
returns `Custom(4)` before CPI in both builds.

## Cost

The following signed runs keep one observation and one meter update.
The other owned accounts are unused fixed records. The rejected runs
omit the sensor's state. All owned roles use the same two error codes.
Each cell gives default and opt-in values in that order.

| Declared accounts | ELF bytes | Successful CU | Rejected CU |
| ---: | ---: | ---: | ---: |
| 3 | 1,304 / 1,448 | 132 / 133 | 63 / 71 |
| 8 | 2,056 / 2,200 | 276 / 277 | 113 / 121 |
| 32 | 5,704 / 5,848 | 972 / 973 | 353 / 361 |

The front end accepts 32 declared accounts and rejects the 33rd.
Each additional account still costs scan and validation work.
Roles with the same pair of status
codes share a single failure path within a handler. In this fixture
the policy adds 144 bytes and one CU on success at all three widths.
A correctly owned short sensor at width three costs 63 / 81 CU because
all four owner words must be compared. Distinct mappings can add more
paths. Identical size and owner statuses emit no extra code.

The separate tail build accepts extra accounts and trailing bytes,
enables compact scanning, long dispatch, register allocation and typed
ranges, and already saves r3. It grows from 1,264 to 1,400 bytes with
137 CU on both successful runs. These are local compiler and LiteSVM
measurements. Other ABIs and deployment costs require separate tests.
