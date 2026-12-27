# Fixed fields in ordered account groups

## Promise to the reviewer

* **OnlyIf** — In a linked bundle checked with `direct_fields=True`, a write
  such as `sensor.reading = value` in `for i in 0..len(sensors)` can receive
  a fixed-field certificate only inside the corresponding verified pass.
  The group, member, capacity, extent and field must agree with the source,
  typed declaration and physical account.
* **Works** — A handler can mix direct assignments, multiple verified
  passes and checked dynamic clears. A clear may emit several word stores
  or one zero-fill call. All emitted sites must be accounted for.
* **Effect** — Each certified assignment addresses exactly the declared
  bytes of the bound member. Distinct assignments may update the same
  field. Verification changes neither the program nor its execution cost.

## Scope

The frame is conditional on reaching the assignment, the serialized
account ABI and the linked ordered-pass checks. Permission checks, traversal,
slot preservation and the first complete validation belong to that pass
checker. This does not certify the arithmetic result, business authorization,
external program behavior, history across transactions or rollback.
Outlined direct writes remain unsupported. Fixed close effects have a
separate checker.

Previously a member was resolved as a static account and a checked clear
call was counted as a single store. Ignoring missing PCs would also drop
coverage for multi-store windows. The checker must reconcile every emitted
store and clear call against its own instruction class.

## Reproduction

Run `python -m unittest discover -s tests -p "test_group_fields.py"` with
Z3 and solders. The independent sensor example has two passes and a
conditional assignment. Varying the declared capacity over 3, 16 and
253 with three actual members gave 1,456 bytes, 277 CU on success and
278 CU on late rejection for the two-selector bundle on LiteSVM. This
measures the specific fixture, with no claim about execution at capacity.

The original detector assumed every pointer reload targeted r5. Compact
predicates can retain the member pointer in a different register. The
checker now starts at the store's destination register for group members
and demands a dominating load of that exact register and the bound slot
inside the same pass. Alternate entries, clobbers and calls prevent reuse.
Tests also remove or duplicate a clear effect, exchange passes and change
offsets in the source or actual ELF. A checked window stays in `sites`,
separate from `direct_fields` and record `assignments`.
