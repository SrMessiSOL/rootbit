# Account checks before exact instruction length

A receipt service expects a live record of the right type, then a
writable signing beneficiary and an exact instruction payload. If the
record has the wrong type and the beneficiary is unsigned, the ABI
returns the type error. With two recipient faults, writability precedes
signature. Existing eager width and signature checks cannot express
that order. Accepting a suffix or omitting a signature check would
change the valid input set.

Keep these conditions in ordinary checked source.

```text
require receipt.lamports != 0 else 41
require receipt.kind == 7 else 42
```

An explicit bundle option `header_guards={source: 2}` promotes two
leading checks to decoding. Only fixed fields on the first owned role
and literal comparisons are eligible. Require a unique selector route,
exact accounts, a positive guard count, compact predicates and the
owner-before-size policy. Validate the source predicates against the
physical word expressions before skipping their original instructions.
Reject unsupported shapes during compilation.

Dispatch still requires a selector. Check arity, the first role's
permissions, size and owner, then its specified header guards. Preserve
the following roles' permissions and the exact input length check
before any body input read, CPI or write. The PID must be located using
the actual input length even on a malformed transaction. The option
changes error priority on combined faults. It is disabled by default.
