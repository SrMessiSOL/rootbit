# Rootbit 3.5 language guide

See the [integration guide](INTEGRATION.md) for supported experimental
profiles. Checked fixed CPI lists can use `read_again(role)` to repeat
a previously supplied account as a read-only meta. It requests no new
privileges. Solana may combine privileges for repeated keys. The original
role still determines the account information and any signer check.
Variable tails and implicit duplicates remain unsupported for this form.

For fixed CPI payloads `keccak256([u8(...), u64(...), pubkey(...)])`
serializes one to sixteen exact-width fields in order, without padding,
using little-endian integers. The VM syscall writes the 32-byte digest
to the instruction data. It does not validate any application proof.
See [checked CPI transitions](scale/CPI_TRANSITIONS.md) for the admitted
allocation and retirement sequences.

See [verification](verified/README.md) for invariant, ensures, old, safe and the verify command.
Rootbit compiles trusted .root source into binary IR and direct sBPFv3 ELF. No interpreter or project runtime is deployed. See [binary architecture](BINARY.md).

~~~text
program accrue
enum Kind Empty Portfolio
struct Portfolio kind:Kind balances:u64[4]
account state signer mut owned :Portfolio
require state.kind == Kind.Portfolio
for i in 0..4
    state.balances[i] = state.balances[i] + 2
done
accept
~~~

## Layout and control flow

Place program first, followed by declarations and then statements. u8, u64 and pubkey occupy 1, 8 and 32 bytes with packed little-endian integers. Structs describe flat named account or instruction layouts. A declaration such as input :Args or account state mut owned :Portfolio expands a previously declared struct. Enums assign zero-based u8 constants in order. Explicitly check allowed discriminants with require. Stored u8 values are not automatically restricted to declared variants.

Arrays have fixed lengths from 1 through 64. Use constant indices or a loop index. for i in 0..4 repeats the body for 0, 1, 2 and 3. Loops are statically unrolled, at most 64 iterations and eight nested levels, with expansion and instruction limits. Use a var declared outside the loop for accumulators. Declarations in a repeated body can conflict. Recursive structs and while loops are unavailable. Numeric arrays also support a named runtime index as described below.

### Checked data and functions in 2.4

See [portfolio.root](examples/v24/portfolio.root) and its [test inputs](examples/v24/portfolio.json).

```text
error TooLarge = 200
checked enum Side Buy Sell
input index:u8 side:Side amount:u64
account book mut owned amounts:u64[4] last:Side
fn double(x)
    require x <= 500 else TooLarge
    let result = x * 2
    return result
end
let credit:u64 = double(amount)
book.amounts[index] = book.amounts[index] + credit
book.last = side
```

- Declare errors before statements. A named error has the same status as its number. Compact builds merge failures into code 1.
- Plain enums preserve the raw byte ABI. A checked enum adds entry and write checks for valid tags, including existing account data. Direct assignments between different checked domains are rejected. Arithmetic still operates on integers. Annotate locals with `let` or `var` and a type such as `u8`, `u64` or `Side`.
- Use a named index on numeric arrays of 1 to 64 elements. Each dynamic access checks bounds and selects among statically expanded fields. Cost grows with array length. Inputs are read-only.
- Call non-generic multiline numeric functions in assignments, including conversions like `Bps(add_bps(x, y))`, arithmetic expressions, `require` guards and `if` conditions. Short-circuit expressions are unsupported. Keep generic calls as the entire right side of an assignment. Arguments are evaluated once. Use straight-line local bindings, guards and a final return. Recursion and nested control flow are unsupported. Import a local module with `use math as m` and refer to its members with `m::double`.
- Generate the IDL and clients from source to preserve names, enum information and array layouts. Lowered IR alone lacks this metadata. JavaScript and TypeScript clients reject duplicate keys. In Rust use `checked_metas` and `checked_encode` for validation. The program also checks account duplication at runtime.
- The [playground](https://rootbit.org/playground.html) shows register values before each instruction for up to 4,096 local trace steps. LiteSVM measures execution separately.

let binds an immutable number and var a mutable one. fn declarations are inline numeric expressions. Checked u64 operations reject overflow, underflow and division by zero. require accepts an optional else error number of at least 16. if, else and end form conditional blocks. Finish with accept.

## Named errors (2.4)

Declare a source-level error before executable statements. For example, use
`error InvalidAmount = 100` and `require amount > 0 else InvalidAmount`.
Names have a separate namespace in the error suffix. Each declared name and
decimal code must be unique after expanding libraries. Codes range from 16
through 2147483647. Explicit numeric errors remain supported.

The compiler replaces names with numbers before binary IR encoding. The
wire format and generated ELF stay the same as for numeric guards, including
with `--compact-errors`. Clients still receive numbers. See the
[deposit example](examples/v24/deposit.root).

## Checked wide integers (1.7)

The Python compiler accepts `u128` fields in packed inputs and accounts. A wide field occupies 16 little-endian bytes. The compiler lowers it to two u64 fields suffixed `__rb17lo` and `__rb17hi`, in that order. These names appear in generated clients, IR and local test fixtures. The prefix `__rb17` is reserved in wide programs.

~~~text
program prorata
input amount:u64 shares:u64 supply:u64
account state mut owned value:u128
let product:u128 = amount * shares
state.value = product / supply
accept
~~~

A wide destination or explicit `let name:u128` promotes the complete expression to checked unsigned 128-bit arithmetic. Operands can be unsigned fields, locals or integer literals. Addition, subtraction, multiplication, division and remainder reject overflow, underflow and zero divisors. Write `state.small = narrow(product / supply)` for a scalar destination. Narrowing rejects a nonzero high word.

The lowering targets ordinary sBPF instructions. Division and remainder use a bounded sBPF loop of at most 64 iterations with short paths for smaller operands. The two-u128 division fixture measures 1,136 bytes in 1.8, down from 84,160 in 1.7. Large expressions can hit the compiler instruction limit. Wide comparisons, mutable wide locals, direct wide contract syntax and the native C++ frontend are outside this subset. The ten-way study keeps its original scalar workloads. Run the separate [wide checks](compare/README.md#wide-arithmetic-checks) for these operators.

## Compact errors

Use `python3 rootbit.py --compact-errors file.root -o file.so` to map built-in failure codes below 16 to 1 and allow the fixed scalar backend to share terminal code. Explicit `require ... else 99` errors remain distinct. This changes the error ABI. Keep the default if clients rely on detailed diagnostics. Pass the same flag when verifying against a compact ELF.

## Solana operations

Account order follows declarations. signer, mut and owned check signature, write privilege and program ownership. Supplied accounts must be distinct. A pda declaration verifies a canonical address and retains the signer seeds for CPI. A callee pins an executable address. invoke uses read, write, sign or write_sign and explicitly encoded payloads. CPI and closure must terminate the path.

* [create](examples/v08/create.root) uses the System Program, two writable signers (or eligible PDA signers), supplied funding and a bounded data size up to 10,240 bytes. It sets the owner to the current program. Supply adequate rent funding.
* [init](examples/v08/init.root) takes a signed, writable, owned state with zero kind and sets every field in order. A nonzero kind prevents repeat initialization. Use a separate instruction after creation.
* [close](examples/v08/close.root) requires a signed, writable, owned, fixed-size layout up to 4,096 bytes. It clears the data, length and owner and moves lamports to a distinct writable recipient with checked addition.
* [transfer_checked](examples/v08/spl.root) and [Token-2022](examples/v08/spl22.root) validate source and destination token owners, initialized state, matching mint and authority. The selected token program checks mint decimals during CPI. The Token-2022 parser accepts the base account and extended accounts with account type 2. See [security limitations](SECURITY.md).

## Local packages

~~~sh
rootbit new demo
cd demo
printf 'fn twice(x) = x + x\n' > math.root
rootbit add math.root
printf 'program demo\nuse math\naccount state signer mut owned amount:u64\nstate.amount = twice(state.amount)\naccept\n' > src/main.root
rootbit deps
rootbit check
rootbit build
rootbit build --emit asm
~~~

Commit Rootbit.json, Rootbit.lock and vendor. add snapshots a local file under its SHA-256 digest. Only fn, struct and enum declarations and comments are accepted. use imports pinned declarations at that line. Re-add to update the snapshot. rootbit remove math drops its lock entry. There is no registry, network resolution, install hook or transitive dependency resolver.

## New in 0.9

Use rootbit packages to list the bundled modules and rootbit install fixed@0.9.0 in a project to vendor one. Add use fixed after the program declaration. See [registry instructions](registry/README.md).

An account declared with mint2022 exposes supply and decimals. has_extension(account, Name) tests a named extension. extension_u8 and extension_u64 take an additional constant byte offset inside its payload. A missing payload or out-of-bounds read rejects the instruction. [Token-2022 details](token22/README.md) include scope checks and the fee-bearing transfer example.

account time clockvar checks the real Solana Clock sysvar key (`SysvarC1ock11111111111111111111111111111111`) and its layout, exposing time.slot. Two consecutive terminal classic SPL Transfer calls support atomic payment and PDA-signed delivery. The [reference protocols](protocols/README.md) show this restricted pattern.

Clock accounts expose unix_timestamp as raw u64 bits. See protocols/pyth.root for a price validation example. Both `rootbit verify` (Z3) and `--equivalence` constrain a `clockvar` account's key to the canonical Clock sysvar address (matching the compiled entry check) and model `time.slot` and `time.unix_timestamp` as raw unsigned 64-bit bitvectors (`u64`). Because `unix_timestamp` is modeled as raw `u64` bits rather than signed `i64`, treat negative signed timestamps (`>= 2^63`) as invalid when interpreting external data or comparing deadlines.

## Compile-time budget check

Run python3 rootbit.py check integrated/swap.root --budget-cu 10000 --external-cu 4000. The compiler rejects a model exceeding the requested limit before writing the output. The model adds the static worst-case instruction count to the supplied total allowance for all syscalls and nested calls. Programs with syscalls require a positive allowance. This is an assumption supplied by the developer. Actual costs depend on runtime configuration and callee behavior. Measure real workloads separately.

See [the 1.1 guide](V11.md) for prove, mint_to_checked, burn_checked, interface output and editor support. New statement tags require the 1.1 decoder.

## Shared wide arithmetic (Python compiler, 1.9)

For u64 inputs, use `muldiv(a,b,d)` to compute floor(a × b / d) with an exact 128-bit product and a checked u64 result. For example, `muldiv(5,3,2)` returns 7. `muldiv_up` rounds up to 8. `muldiv_strict` returns floor((a × b − 1) / d), rejecting a zero product. A zero divisor or out-of-range result fails the invocation. Eligible `narrow(a*b/d)` expressions with scalar operands use the same floor routine.

`pow_scaled(base,exponent)` uses scale S = 10^18. It accepts 0 ≤ base ≤ S and 0 ≤ exponent ≤ 65535. Starting at S, process exponent bits from least significant to most significant, multiplying the accumulator by the current factor for set bits and squaring the factor between rounds. Each multiply or square divides by S and rounds down. Exponent zero returns S.

## Named integer ranges in 2.5

Define a range before its first use. Both endpoints are included. The base is `u8` or `u64`, and both decimal bounds must fit it. The storage layout matches the base integer.

```text
type Bps = u64 0..10000
input requested:u64
account config mut owned fee:Bps
let rate:Bps = Bps(requested)
config.fee = rate
```

Scalar inputs and existing account fields are checked on entry. Typed declarations and writes also validate their values. Assign a literal in range, a value of the same named type or an explicit conversion such as `Bps(rate + 1)` as the whole right side. Arithmetic results are ordinary integers. Conversion rejects invalid values without truncating them. An invalid runtime range returns status 13, or 1 in compact mode. Arrays of named ranges are unsupported. The IDL stores the bounds as decimal strings to keep full u64 precision in JavaScript.

[Try the example](https://rootbit.org/playground.html#fees) · [Source](examples/v25/fees.root) · [Test cases](examples/v25/fees.json)

## Generic layouts and matching in 2.6

[Run the example](https://rootbit.org/playground.html#orders) or execute
`python3 rootbit.py test examples/v26/orders.root examples/v26/orders.json`.

```rootbit
program orders
checked enum Side Buy Sell
struct Position amount:u64
struct Pair<T> bid:T ask:T
input side:Side size:u64
account book mut owned :Pair<Position>
match side
case Side.Buy
    book.bid.amount = size
case _
    book.ask.amount = size
end
accept
```

A product may have a single type parameter. Use a named argument such as
`Pair<u64>` or `Pair<Position>`. Declare layouts before use. The compiler expands
fields in declaration order without runtime type tags. In fixtures and the
lowered interface, `book.bid.amount` becomes `book.bid__amount`. Layout expansion
allows up to eight levels, forbids cycles and reserves double underscores
in member names. Generic functions and dynamic containers are outside this subset.

Match a single scalar name or field. Arms are tested in order and accept decimal
integers or enum variants. End with a required `case _`. A checked enum rejects
invalid input tags before matching. This release supports up to 32 arms including
the fallback, with straight-line bodies. It does not infer exhaustiveness or
destructure values. Pattern comparisons use numeric tags after lowering.

### Build controls

Optimized fixed-layout builds can inline wide arithmetic returns. Use
`--no-fast-returns` to disable that pass and the following dispatch and zero-store
passes. Use `--no-specialize` to disable bounded division, dispatch shortening
and zero-store reuse. Both switches together with `--compact-errors` reproduce
the previous financial ELF. `--budget-bytes 4096` rejects output over 4 KiB.

## Generic functions and exhaustive matching in 2.7

[Run orders](https://rootbit.org/playground.html#orders) or read [the source](examples/v27/orders.root).

```rootbit
fn add<T>(x:T, y:T) -> T
    return x + y
end
match exhaustive side
case Side.Buy
    book.bid.amount = add<u64>(book.bid.amount, size)
case Side.Sell
    book.ask.amount = add<u64>(book.ask.amount, size)
end
```

Specify one numeric type explicitly. Arguments and return values use the same type, u8 or u64. The compiler guards u8 boundaries while intermediate expressions use u64 arithmetic. Use calls as complete assignment expressions. An exhaustive match requires a checked enum input or account field, covers each declared variant exactly once and rejects a wildcard. Ordinary match retains its required fallback.

## Paired ratios in 2.8

Compile with `python3 rootbit.py --compact-errors --pair-ratios compare/full.root -o finance.so`. This enables live allocation and requires optimized compact code with fast returns. The pass only rewrites eligible terminal pairs of checked floor divisions. It can increase code size. See the [eligibility, measurements and proof scope](compare/PAIRED.md). Use `--live-alloc` alone with compact errors to retain the 2.7 finance lowering.

## Solana library in 3.0

These line-oriented calls lower to ordinary declarations and invocations before type checking. Arguments must be identifiers. No import, dependency download or external build step is needed.

| Form | Expansion |
|---|---|
| `solana.custody_state(state)` | Writable owned account with kind and value as u64 and authority, custody and recipient as pubkeys, in the [template layout](rb/solana.py) |
| `solana.token_program(spl)` | Callee pinned to the classic SPL Token program |
| `solana.authority_pda(state, vault, authority)` | PDA with the literal ASCII domain vault and authority key. Domain length is limited to 32 bytes. |
| `solana.token_transfer(spl, source, destination, authority, amount)` | Classic transfer CPI with writable token accounts, signing authority and u64 amount |

Use the pinned callee declaration with this CPI. The program must separately enforce mint, ownership and authorization rules. See the [two projects](examples/v30/README.md).

## Record arrays and default arguments in 3.4

The [quotes example](examples/v34/quotes.root) uses a packed array of records and a reusable fee function.

~~~text
struct Quote amount:u64 fee:u64
struct Book bids:Quote[2]
input :Book
account out mut owned first:u64 second:u64
fn net(amount, fee=0)
    require amount >= fee
    return amount-fee
end
out.first = net(bids[0].amount)
out.second = net(bids[1].amount,bids[1].fee)
~~~

Declare the element struct before the layout that embeds it. Record arrays hold 1 to 64 elements. Use a literal zero-based index. Each record expands in field order before the next begins. Here the 32-byte input has four u64 fields. The generated client sees `bids__0__amount`, `bids__0__fee`, `bids__1__amount` and `bids__1__fee`. Invalid indexed paths report the source line and the offending field.

Scalar arithmetic operands, comparison operands and positional arguments containing multiline calls evaluate from left to right. A function runs its guards after evaluating its arguments. The first failure determines the status when using detailed errors. For example, if `valid(0)` rejects with status 6000, `x / y + valid(x)` fails with division status 11 at `x = y = 0`, while `valid(x) + x / y` fails with 6000. An unselected `if` branch runs neither its arithmetic nor its guards.

Non-generic multiline functions accept trailing decimal u64 defaults. Calls supply positional arguments in order and can omit any suffix with defaults. Explicit and omitted defaults generate identical IR. Diagnostics identify invalid defaults and give the function name, expected argument range and actual count for arity errors. Function diagnostics count lines after layout expansion.

## Finance verification in 3.5

Compile the full example with `python3 rootbit.py --compact-errors --range-opt compare/full.root -o full.so`. The range profile is opt-in. It implies the fused arithmetic profile. Compact errors merge built-in failures, while explicit user error codes remain distinct.

Run `python3 compare/proof34.py --range-opt` from the source checkout with the verification dependencies installed. The command checks all fourteen selectors against the compiled ELF and prints one JSON report. Read the [assumptions and replay instructions](compare/RANGE35.md) before interpreting the results.

## Bounded arrays, views and dynamic ranges (experimental)

~~~text
program portfolio
input start:u64 endAt:u64
account book signer mut owned count:u64 positions:u64[count<=128] total:u64
slice window = book.positions[start..endAt]
var sum = 0
for i in 0..len(window)
    sum = sum + window[i]
done
book.total = sum
accept
~~~

The layout reserves one u64 length and 128 packed u64 slots in this example.
The active length may be zero. Read and write only indices below the current
length. Bind the length to a preceding u64 in the same record, once per array.
Use `push(book.positions, amount)` to append and `truncate(book.positions, n)`
to reduce the length. A full push or length increase via truncate fails.
Only a mutable program-owned account supports these operations. Inactive
bytes remain in the account. No reallocation occurs. Inputs have the same
fixed-capacity representation and are read-only.

Use u8 or u64 elements and a literal capacity from 1 through 1024 subject
to ABI, transaction and resource limits. Index and slice endpoints use a
scalar name, field or literal. Evaluate complex expressions in a local first.
A slice captures a half-open range and refers to the same storage. It may
be empty. It may be sliced again. Writes are visible through all overlapping
views. If the original span no longer fits the active array, using the view
fails. A slice cannot resize its backing array.

Use `for i in 0..n limit 128` for an independent runtime count. A bounded
length supplies its own cap. The loop captures the count once, skips zero
and rejects a value above its cap before the first iteration. The nested
cap product must fit 65535. Bounds errors return 13 in the standard build.
The active index is immutable. Use the standard compiler error settings
when preserving precise error codes. Formal proof requests for the new
indexed operations and runtime loops remain unsupported.
See [evidence and limitations](scale/COLLECTIONS.md).

## Native counted loops (experimental branch)

~~~text
program count
account cell signer mut owned value:u64
for i in 0..100
    cell.value = cell.value + i
done
accept
~~~

The index is an immutable local u64. A successful instruction adds 4950.
A checked overflow rejects the transaction. Unlike expanded loops, the index
is a runtime value. Array capacity is specified separately. Native bodies may contain
scalar operations, local variables, guards and branches. CPI, close and
formal verification are unsupported inside native loops. The compiler
rejects proof requests for programs using this mode. The ELF may be much
smaller at the cost of more CU. See [decisions and evidence](scale/NATIVE_LOOPS.md).

## Experimental checked account growth and logging

A migration may require one exact input size. An ordinary grow declaration still allows any starting length under its existing rules. The optional qualifier in the following example requires exactly two bytes on entry and extends to three. Wrong sizes fail during account parsing, before the new byte is written.

    program inventory
    checked integers
    account item mut owned grow from 2 stock:u16 category:u8
    item.category = 9
    accept

Only owned mutable layouts with a larger declared size qualify. Account funding remains the application's responsibility. The normal Solana rent rules still apply.

The amount in `move_lamports(source, destination, amount)` may also be an immutable `u64` local. This lets a handler capture a checked debit once before moving funds. The balance, ownership and overflow checks still apply.

Terminal logs let a checked handler expose literal text or the current program ID. Text literals have a 120-byte UTF-8 limit. The ASCII form takes a direct u64 input as eight little-endian bytes, checks all bytes for ASCII and inserts them between two literal fragments, each limited to 120 bytes. It does not decode variable-length strings.

    program greeting
    checked integers
    input visitor:u64
    log_ascii8("Hello ", visitor, "!")
    log_text("Welcome aboard")
    log_program_id()
    accept

Logging is a terminal effect. Only additional terminal text logs, branch delimiters and accept may follow. No loops, groups or proof contracts. The checked IR uses a separate capability bit and validates the literal encodings. These additions are experimental. The static profiler counts instructions and identifies the syscalls. Measure execution in a VM to include syscall costs.

## Fixed-layout token setup

Checked programs can group adjacent calls to a fixed Token-2022 target
after allocation. The compiler recognizes [exact roles, discriminants
and operand widths](rb/token_setup.py) for operations that preserve
account layouts. Allocation remains a separate instruction. A transfer
that can invoke an extension hook, classic account closure or revocation
of the mint authority must end its respective supported chain.
Unsupported sequences fail compilation. See the [signed examples](scale/foundation/TOKEN22.md)
for successful setup and rollback. CPI ordering, instruction grouping,
executable size and signed transaction size are measured separately.

The optional [explicit bump profile](scale/INLINE_BUMP.md) changes code
generation for an existing declaration. It does not change which keys
or signatures the program requires.
