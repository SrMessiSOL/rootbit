# Private frame words in typed handlers

## Promise

* **OnlyIf**. Discard a full aligned spill only when no reachable use
  can observe it before redefinition or return. Keep the same input
  checks, error order, account changes and call payloads.
* **Works**. A scalar value can survive a write to a different aligned
  frame word. An account or instruction load in the Solana input buffer
  cannot observe the private stack. For example, a source expression
  such as `load64(sample, pos)` needs no new annotation from the author.
* **Effect**. Reduce temporary traffic. Do not remove input bounds
  checks or move reads across external effects. A lower compute cost
  can change the result under a binding CU limit. Compare successful
  execution and rejection with sufficient budget separately.

## Scope and evidence

`compile_program` and `bundle` accept `private_spills=True` alongside
`register_alloc=True, typed_ranges=True`. The default stays off. Outlining
is excluded. Input provenance comes from typed emission and the loader
ABI. Only intact instruction objects carry the additional facts.
An indirect load with unknown origin makes the entire frame live.
A call, unknown write, overlapping word or partial store stops reuse.
The existing liveness analysis covers normal, failure and loop edges.
If it cannot converge, it skips the affected optimization.

An earlier variant retained pointer reloads across joins and prevented
the linked checker from reconstructing field addresses. Keep the
original address reloads and end frame reuse at joins. Run
`python -m unittest discover -s tests -p "test_private_spills.py"` with
solders and Z3. The two independent fixtures cover checked division,
a late rejection, two runtime offsets, overflow and out-of-range inputs.
The division ELF changes from 1,248 to 1,232 bytes and the sensor from
1,184 to 1,176 bytes. The sensor succeeds in 106 CU versus 107 with
offset 8 and gain 4. These are local VM observations. The linked
field checker verifies the write footprint, not the optimizer itself.
