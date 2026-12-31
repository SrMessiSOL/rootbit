# Public cleanup bounty

A program can explicitly designate the entire balance of an abandoned
record as a reward for retiring it. A caller can choose **any** distinct
writable destination. This includes a party unrelated to the original
depositor. Competing callers may collect the reward first.

~~~text
account ticket mut owned retired:u8 pending:u64
account keeper mut
require ticket.pending == 0 else 61
close(ticket, keeper, public_bounty(ticket.retired))
accept
~~~

The third argument is a policy on this terminal effect only. Its argument
must be a direct u8 field of this fixed, program-owned source (1 to 4096
bytes). No previous mutation or invocation is allowed. The close itself
reads that byte and rejects every value except 1 with error 9. Explicit
role constraints, including any additional signature, still apply.
For a designated refund address use [public_refund](PUBLIC_REFUND.md).
The existing signature and stored-key policies are unchanged.

* OnlyIf requires a writable, owned, enabled record and a disjoint writable
  destination. The amount must fit after credit.
* Works assumes validated accounts, successful application guards,
  sufficient compute, successful zero fill and valid runtime postconditions.
* Effect credits all lamports, clears the source data, length and funds,
  and resets its owner. Overflow rejects before either account changes.

The linked checker verifies this local effect under the fixed close
assumptions in [CLOSE_EFFECTS.md](CLOSE_EFFECTS.md). It does not prove
that the program set the flag legitimately, that all obligations have
expired or that the account represents the intended type. The author
must check these conditions, including any wider discriminator bytes.
Do not use this policy if any funds must be returned to a specific party.
