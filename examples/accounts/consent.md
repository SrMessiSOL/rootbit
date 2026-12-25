# Consent and instruction-specific permissions

## Behavior first

A preinitialized counter has a controller, one delegate slot and a value.
Grant replaces the delegate and requires both controller and candidate consent.
Only the active delegate may increment. Only the controller may revoke.
Revocation does not require cooperation from the former delegate.
All failures preserve both the counter and the participant accounts.
The fee payer is separate. All roles are distinct.

| Opcode | Controller signature | Delegate signature | Mutation |
| --- | --- | --- | --- |
| 0 grant | required | required | replace and enable |
| 1 revoke | required | optional | disable |
| 2 increment | optional | required | checked increment |

## Expression

An instruction should describe its minimum roles and signatures. A caller
should not need an unrelated account to revoke or increment. Extra effective
signatures are allowed. Signing does not substitute for key equality.

## Current implementation

[Source](consent.root) reads effective signer flags inside each branch.
The signed [test](../../tests/test_account_lifecycle.py) checks the full
three-action by four-signature matrix, wrong authorities, an invalid action
and a replacement/revocation sequence. Both compiler modes must agree.
The fee payer is deliberately excluded from the state comparison.

The static account list still forces callers to supply a controller on
increment and a delegate on revoke. The declaration alone does not tell
client generators who must sign. This program uses effective permissions
and makes no claim about whether signatures originated at the top level
or through CPI. Test independent instruction schemas before changing syntax.

## Client coverage is a separate result

The initial generated JavaScript plans requested neither authority on all
three actions. With a separate fee payer they produced error 212 on grant,
increment and revoke. Supplying just the signatures from the table gave
three successful transitions. The test runs the generated constructor with
stub web3 value containers, then submits the resulting bytes and account
flags through solders. It does not exercise web3 transport.

This is a characterization test. Passing it does not establish automatic
client support. The completion criterion is 3/3 unmodified generated plans,
including correct account order, minimum privileges and state changes.
Current observed result is 0/3. Do not infer signer obligations by scanning
arbitrary conditionals. Specify them in a shared instruction contract and
derive client and runtime checks from that contract.
