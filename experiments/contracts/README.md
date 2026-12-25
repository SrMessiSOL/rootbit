# One signer policy for the program and the client

## Expected behavior

Grant needs controller and delegate consent, revoke needs the controller,
and increment needs the active delegate. A separate fee payer signs each
transaction independently of those roles. The client must request exactly
the minimum roles. The program accepts additional effective signatures.
A missing required signature returns 212 and leaves the counter unchanged.

## Design under test

[example.py](example.py) defines explicit instruction tags, required signers
and Rootbit bodies. The adapter emits ordinary Rootbit guards, a versioned
experimental description, and a JavaScript wrapper around the existing SDK.
Only use trusted source. No inference from arbitrary control flow is attempted.
Stored key equality and state transitions remain explicit in the bodies.

The static account list and writable flags still apply to every operation.
In particular the unused delegate on revoke and controller on increment
remain mandatory accounts. Do not confuse the signer set with a complete
description of account access. The inner wire.mjs alone does not select a
signer plan. Use client.mjs for this experiment.

From the repository root with Python, Node and solders 0.29.0:

```sh
python -m experiments.contracts.example /tmp/consent
python -m unittest discover -s tests -p test_instruction_contract.py -v
```

The three generated plans must work unmodified. The test uses stub web3
containers, then real signed LiteSVM transactions. A second pass omits
each required signature individually. The legacy example remains unchanged
and its client cannot derive these roles from its static ABI.

An optional local integration uses real web3.js transaction serialization
and signing. Use a fresh output directory. No RPC or persistent keys are used.

```sh
npm install --prefix /tmp/consent --ignore-scripts @solana/web3.js@1.98.4
python -m experiments.contracts.web3_check /tmp/consent
```

## Integer wire contract

The adapter accepts i8 through i128 and u8 through u128 at power-of-two
widths. The wrapper requires a BigInt or safe integer, checks bounds, then
encodes two's complement little-endian bytes using existing u8 and u64
fields. A logical parameter has an offset and ordered physical parts.
Tests compare with Python integer encoding, then copy valid bytes through
compiled sBPF to a prefilled account. This demonstrates representation and
storage only. It implements no new arithmetic, casts, signed comparisons,
overflow policy or compiler types.

## Decision before adoption

One declaration removes duplication but can reproduce the same policy
mistake in the client and program. Keep independent expected signer sets
and state assertions. Before promoting this experiment, exercise a second
program with different writable sets, optional accounts, additional transports,
Rust and TypeScript bindings and authority changes across CPI.
The same-version ABI must have a single source of truth across all targets.
