# Selector order in a linked program

## Preserve errors when handlers reuse a role name

Adding a handler must preserve the first error of existing instructions,
even if two operations call a writable account `destination` and use
different error codes. A global mutation error changed an unrelated
read-only payout during the first integrated replay. The linker already
supports per-handler custom errors. Extend that map to permissions of
declared roles and explicit alias pairs. Validate the permission and
pair in that handler. Keep envelope errors global. Confirm the behavior
on two independent handlers sharing an account name, including a missing
signature and a read-only account. Re-run the original signed histories.

## Expected behavior

Adding a selector with a low numerical value should not force a dispatch
penalty on older selectors. Keep the Rootbit sources and instruction bytes
unchanged. Make the order part of the link recipe so builds and linked
checks reproduce the same ELF. Keep the ascending default byte for byte.

For a decode-first program with selectors 6 and 8, compare the original
build, adding selector 2 under the default policy, and adding it with
`bundle(routes, decode_first=True, dispatch_order=(6, 8, 2))`. Supply each
distinct selector once, even for multiple layouts. Reject missing, duplicate,
unknown and non-integer values, unordered containers and accounts-first recipes.
Do not infer the order from recent workload frequencies.

## Rationale and limits

The dispatcher currently emits equality tests in numerical order. A failed
test branches directly to the next candidate without changing any register.
An exact permutation therefore visits the same unique group before considering
wire lengths, account counts or handler checks. Keep every variant together,
retain rejection order within a group, and still validate branch reach.
Keep the original handler placement for a given list of routes.

Each preceding selector costs one comparison. Appending a new group preserves
the old dispatch costs while charging the new group for all preceding selectors.
An unknown nonempty selector still pays for a full scan. Empty input must fail
before the first selector. Ordering does not reduce the number of comparisons
in the worst case. With sufficient compute, check exact first errors, state
and rollback. Changing a path's cost can change budget exhaustion. Re-measure
the whole program when other link options or shared regions change.

## Signed LiteSVM measurements

Run `python -B -m unittest discover -s tests -p test_dispatch_order.py -v`
with solders 0.29.0 and z3-solver 4.13.4.0. The shop adds a new quota
handler. The meter adds a selector for an existing reset body and keeps
two wire layouts on the last old selector. Its number of selectors varies
independently of the sample count. Both orders use the same number of bytes.

| Program | Original bytes | Extended bytes | Existing success CU, original / ascending / appended | Rejection CU, same order | New selector CU, ascending / appended |
| --- | ---: | ---: | --- | --- | --- |
| Shop | 2,336 | 2,864 | 96 / 97 / 96 | 100 / 101 / 100 | 67 / 70 |
| Meter, 4 selectors | 3,064 | 3,096 | 272 / 273 / 272 | 32 / 33 / 32 | 63 / 67 |
| Meter, 16 selectors | 5,464 | 5,496 | 284 / 285 / 284 | 44 / 45 / 44 | 63 / 79 |
| Meter, 64 selectors | 15,064 | 15,096 | 332 / 333 / 332 | 92 / 93 / 92 | 63 / 127 |

The shop runs a job within quota and rolls back one over quota. The meter
accepts two samples and rejects a truncated message. The shop's unknown tag
costs 14 / 15 / 15 CU. A repeat check of the linked meter writes fails if
the recipe omits its non-default order. These observations justify an
explicit order when protecting frequent instructions. For a common new
selector or a tight budget on that path, compare alternative orders first.
