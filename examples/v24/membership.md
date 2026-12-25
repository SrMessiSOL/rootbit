# Account design experiment: membership

## Expected behavior

A registry and a membership are distinct program-owned records of identical
length. A trusted provisioner has already bound a pending membership to one
registry and one holder. Only the registry administrator can activate it.
Only its holder can retire it. Retirement is terminal. The registry is
read-only in this operation. A successful transition changes exactly one
byte of membership state. Rejection leaves all three roles unchanged.

| Request | Initial state | Required signer | Result |
| --- | --- | --- | --- |
| Activate | Pending | Registry administrator | Active |
| Retire | Active | Member | Retired |
| Any other transition or unknown request | Any | Any | Reject |

Reject a repeated account key, a foreign program owner, a missing required
permission, a mismatched role tag or a different registry. Check role tags
and registry binding before interpreting operation-specific fields.
The repeated-key case checks the runtime duplicate error before role checks.
Other combinations of failures have no specified precedence here.

## Desired expression

A reader should see two record identities, the registry relationship and
each transition's authorization next to the state change. Keep the holder
and administrator separate even when one person performs both functions.
A single account-wide authority attribute would describe the wrong policy.

| Role | Packed fields in order | Access |
| --- | --- | --- |
| Registry | tag 1, reserved byte, administrator key, reserved key | read |
| Membership | tag 2, state (0 pending, 1 active, 2 retired), holder key, registry key | write |
| Actor | signing key | sign |

The request is one byte (1 activate, 2 retire). Reserved bytes are ignored.
These tags are local to this example. Reordering enum variants changes the wire format.

## Existing implementation

[Source](membership.root) uses ordinary enums, explicit guards and conditional
writes. The compiler accepts the program. The author must maintain tag checks,
binding, authority and legal transitions. The runtime rejects duplicate keys
even when only one of the two roles requests write access. This example needs
distinct roles and gives no evidence for allowing two read-only aliases.

[Tests](../../tests/test_membership.py) exercise the policy offline and encode
the two 66-byte records independently for a signed LiteSVM sequence. Run from
the repository root in a Python 3.13 virtual environment.

```sh
python -m pip install solders==0.29.0
python -m unittest discover -s tests -p test_membership.py -v
```

Require both tests to run. The signed test is skipped without solders.
Both modes compile the same source. They share a compiler and cannot establish
general correctness. The sequence checks complete account snapshots after
each instruction except the fee payer.

## Decision and open work

Keep explicit transition guards for now. Before adding syntax, try the same
policy in an independently authored program with delegated authority. Measure
which checks an author must repeat and which omissions the compiler diagnoses.

Pending is a provisioned state. This experiment does not create accounts,
authenticate a provisioner, close accounts, reclaim rent or prevent address
reuse after closure. Retired is a logical state only. Next specify creation,
reinitialization and closure separately, including who may receive lamports.
