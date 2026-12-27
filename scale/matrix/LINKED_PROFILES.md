# Measure each change on the same histories

Keep the pinned score and the previous single-close candidate. Compare
a fresh link against the owner-first image, using these steps in order.

1. Add both closure instructions after the existing selector tests.
   Confirm how often prior paths pay more, including unknown tags. Check
   every signed result and the entire existing dynamic inventory.
2. Keep the linked routes and skip only provably inactive loop suffixes.
3. Keep the loop policy and fuse exact little-endian field reads.
   Count every improvement and regression separately, including first
   errors. Inspect single-instruction 13 and 17 histories separately.
4. Recheck both closure effects and replay both signed closure suites
   for each image. Report the tradeoff on the new paths. Preserve the
   reference and three unsupported trades as independent controls.
5. Keep the packed policy and try [wide arithmetic](../WIDE_RATIO.md),
   then [bounded tail clears](../TAIL_ZERO.md). Reject any individual
   increase on either step. Track positive gaps against Lean by exact
   selector sequence, including rejections and multi-instruction calls.
   Exercise the final image on [additional trades](LEAN_TRADING.md).

Program 50 continues to represent the original subset. No application
source or reference ELF in the external repository changes.

## Results at the pinned revision

| Link policy | ELF bytes | Lower CU | Higher CU | Change in CU |
| --- | ---: | ---: | ---: | ---: |
| Owner-first control | 152,504 | | | |
| Append 19 and 26 | 155,480 | 0 | 1 | +2 |
| Also skip inactive suffixes | 155,480 | 73 | 0 | −5,318 |
| Also load packed fields | 141,992 | 708 | 0 | −103,540 |
| Also specialize wide arithmetic | 141,560 | 245 | 0 | -24,731 |
| Also clear bounded word ranges | 141,240 | 52 | 0 | -15,084 |

Each line compares with the one above across 866 measured histories.
Compared with the owner-first control, 708 improve, 157 tie, and the
unknown selector 255 costs two more comparisons. Reject any increased
cost for an existing selector. The 45 portfolio and 50 market cases
remain independent of this denominator. The linked direct portfolio
close costs 512 versus 471 Lean CU. The direct market close costs
427 versus 461 CU. Both new operations run later in dispatch.

On the original 830 strict matches the packed ELF consumes 1,333,542 CU
against 2,333,239 for the larger Lean implementation. Rootbit costs
more in 65 histories, down from 101 on the scored image. The excess
on single-instruction 13 and 17 histories falls from 8,118 to 4,910 CU.
Selector 11 has 128 single-instruction strict matches but the three
known unsupported trades remain outside that cohort. The extended
image exercises 19 of 23 selectors within their tested domains plus
partial trading. Selectors 0, 15 and 23 remain absent. These counts
do not measure proof completeness or production readiness.

Relative to packed, 254 of the 866 transactions use fewer CU, the
remaining 612 tie. The 830 strict matches use 1,293,727 CU, including
955,558 on 386 commits and 338,169 on 444 rejections. Only these
matches enter the comparison against 2,333,239 Lean CU. There are
25 higher-cost matches, with 2,178 CU of positive excess, down from
8,564. Single-selector 13 and 17 account for 160 and zero respectively.
The largest remaining cohorts are eight rejections on 12 (1,038 CU)
and five commits on 2 (611 CU). These are whole transactions. The
costs alone cannot identify the checks responsible.

The first clear experiment saved CU in aggregate but increased 53
trading histories by up to four CU. Removing the loop left the old
values of private temporary words live in register allocation. Keep
their lifetime boundary even when no loop body remains. The independent
two-branch fixture checks the alternative path as well as the clear.
The guarantee assumes sufficient compute and observable rollback.

The row 50 source pin, control costs and coverage do not change. The
report retains 14 read-only CPI differences and the three trade gaps.
The first link attempt changed the error code of an existing payout
because two handlers shared a destination role name. A handler-local
permission mapping restores the expected first error. See
[dispatch order](../DISPATCH_ORDER.md) for the independent regression.

For the other 49 programs, `python -B -m scale.matrix.portable --out report`
compares exact bytes under each policy. With packed loads and loop exits,
ten images shrink and 39 stay
identical. Of 53 replays on changed images, 44 use fewer CU and nine tie.
Only packed reads change those images. The loop improvements appear in
the linked workload and the separate [capacity tests](../PREFIX_LOOPS.md).
Wide arithmetic alone shrinks 11 images. Bounded clears alone leave all
49 identical. With all four options 19 shrink and 30 stay identical.
Of the 115 cases in the 19 changed images, 57 of 60 successes and 30
of 55 rejections cost less. All other cases tie.
