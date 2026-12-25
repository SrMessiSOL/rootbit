# Rootbit language draft 0.1

M1 working draft for the next branch. This defines a small executable subset. The public 4.0.0 language and release process are unchanged.

## Try it

Run from experiments/ with Cargo, rustc (1.95 tested), Python 3.13 and solders 0.29.0.

```sh
python -m pip install solders==0.29.0
python check_core.py
cargo run --locked --offline --manifest-path compiler/Cargo.toml -- lower examples/quota.rbt
cargo run --locked --offline --manifest-path compiler/Cargo.toml -- build examples/quota.rbt quota.so
```

[Quota](examples/quota.rbt) moves units between two fields of one account. It deliberately has no authority check. Any caller can request an update. Use only in a local test bank.

## Grammar

Tokens use maximal runs of ASCII letters, digits and underscore. IDs match [A-Za-z_][A-Za-z_0-9]* excluding the seven word literals below. Nat is decimal digits in the u64 range. ASCII whitespace separates tokens and may be omitted where tokenization stays unchanged. Comparison and assignment operators are indivisible. Comments are outside this draft.

```ebnf
unit    = "program" ID "{" account entry "}" EOF ;
account = "account" ID "{" field { "," field } [ "," ] "}" ;
field   = ID ":" "u64" ;
entry   = "pub" "fn" ID "(" ID ":" "&" "mut" ID "," ID ":" "u64" ")"
          "{" stmt { stmt } "}" ;
stmt    = "require" "(" ID cmp Nat ")" ";"
        | ID "." ID ( "+=" | "-=" ) ID ";" ;
cmp     = "==" | "!=" | "<" | ">" | "<=" | ">=" ;
```

## Static rules

Exactly one account type with 1–64 distinct fields. The first parameter binds the only mutable reference and must name that type. The second binds a distinct immutable scalar. A comparison reads the scalar. A write must name the reference and a declared field, with the scalar on the right. All values are u64. No pointers, aliases, implicit conversions, recursion or calls. The wrapper name has no runtime identity. The handler name labels the core program.

Invalid source fails before code emission. The existing core's resource limits also apply, including stack allocation and instruction limits. A syntactically valid program can exceed them.

## Observable semantics

One nonduplicate writable account owned by the executing program. The account contains exactly 8 bytes per field, unsigned little endian in declaration order, without a discriminator. Instruction data is exactly one little-endian u64. No initialization, signer check, CPI or transfer of lamports. Two layouts of the same length have no runtime type distinction.

Let A be the original tuple, S initially A and x the immutable argument. Process statements in source order.

- A true requirement leaves S unchanged. A false one rejects.
- For an update at field i, compute S[i] plus or minus x over mathematical integers. Reject outside [0, 2^64). Otherwise replace only S[i].
- Reaching the end returns 0 and commits S. A generated guard failure returns custom error 1. A failed transaction leaves account data unchanged, including earlier updates. Runtime failures and transaction fees are separate from language errors.

The local tests compare the full target account and instruction error. They cover bounds, a failed second update, owner, write permission and truncated inputs. The rename test checks a single transformation. These checks provide no general proof of translation correctness.

## Decision 001 — reuse the existing backend

Language: .rbt selects a new typed frontend. Existing .root inputs retain their parser. The lower command exposes the generated scalar source.

IR: named fields lower to the existing scalar core, which constructs the scalar graph. The separate contract effect path remains open work. An extension must specify how an account update and a CPI observe each other, including rollback.

Machine: the existing generator emits sBPF and ELF. There is no example-specific backend path. Reconsider the boundary if typing a second account or a CPI requires silently changing statement order or duplicating an account rule.

## Acceptance gates

| Gate | Evidence still required |
| --- | --- |
| M1 specification (open) | Define signer identity, aliases, multiple account layouts, dispatch, function calls and ordered errors with negative examples. |
| M2 compiler | Exercise shared semantics across functions, branches and loops with an independent reference. |
| M3 Solana | Compose typed accounts, PDA and CPI in one handler with rollback tests. |
| M4 developer experience | Independent clean install, diagnostics and a documented local test workflow. |
| M5 applications | Compare complete applications and previously unseen programs against external references. |
| M6 verification | Record assumptions and link each claim to the exact source, IR and ELF tested. |
| M7 external validation | Independent reproduction and review of unresolved discrepancies. |

Next test: require a signer whose key equals a stored authority. Wrong key, missing signature and malformed state must reject before any writes. Keep the account owner check separate from caller authorization.
