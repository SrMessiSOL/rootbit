# Door contract

One local venue admits two people. Three registered guests start with empty
tickets. Each ticket stores the venue and its holder. A trusted initializer
preallocates the accounts, binds one ticket per guest and sets the gate key.
The demo operates all signing roles in one process. There are no payments,
identity checks, registration instructions or persistent storage.

| Action | Required signer | Initial ticket | Final ticket | Venue effect |
| --- | --- | --- | --- | --- |
| Reserve | Holder | Free | Reserved | Occupy a free place |
| Cancel | Holder | Reserved | Free | Release the place |
| Admit | Gate attendant | Reserved | Admitted | Convert that reservation to one admission |

Admission is final. Admitted guests count against capacity. A successful
instruction advances the venue revision once. Every caller supplies the
revision they saw. A rejected transaction leaves every ticket and venue
field unchanged, even after an earlier successful instruction. A separate
payer covers each signature fee on either outcome.

For an otherwise well-formed instruction the program checks ticket-to-venue
binding, signer identity, revision, terminal admission, initial ticket state
and finally capacity, in that order. The fee payer alone cannot act for the
holder or gate. The fixture includes a second empty venue to check binding.
The model assumes valid preallocation and no outside writers.

Each request carries a one-byte action and a little-endian u64 revision.
The three ordered accounts are the read-only signer, writable venue and
writable ticket. The venue packs the gate public key and four u64 fields
(capacity, reservations, admissions and revision). Each ticket packs the
venue key, holder key and a u64 phase (free 0, reserved 1, admitted 2).
Tests compare the generated client against this layout and compare all
committed accounts with independently specified outcomes.
