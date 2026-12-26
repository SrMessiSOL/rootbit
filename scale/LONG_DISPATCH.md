# Linking distant checked handlers

A repair shop records work reports, receipts and quotas in one program.
Dispatch must still reach a handler beyond a signed 16-bit branch, including
when two layouts share a selector. A failed requirement must preserve the
selected handler's own error and roll back all writes. An earlier proposal
to put the longest body last stops working when several bodies are large.
Reordering also cannot resolve two modules assigning different meanings
to the same local error number.

Keep ordinary checked source, with no program-specific switches.
The caller can opt into a different link layout and map application
errors by exact checked source.

~~~python
bundle(routes, decode_first=True, long_dispatch=True,
       errors={"custom.72": 60}, handler_errors={receipt: {"custom.72": 71}})
~~~

Branch to a short local stub per distinct body. The stub calls the body
using a signed 32-bit relative call and immediately exits with its return
value. The instruction input pointer stays in r1. Calls to shared routines
and native sections still use their ordinary relative offsets. The cost is
two more instructions and one stack frame per selected handler, plus two
instruction slots per distinct body in the file. This option cannot extend
a branch inside a body or the dispatch table itself. It does not relax
stack depth or transaction limits. Existing layouts remain the default.

Local maps apply to explicit custom errors only, across all tags using the
same body. The default for unmapped errors remains global. Reject unknown
sources, local overrides of decoder errors and invalid values. A check
must never become an acceptance through a zero error mapping.
