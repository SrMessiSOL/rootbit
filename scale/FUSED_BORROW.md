# Subtract a product using one bounded intermediate

For `mul_div_floor(x, y, d[, extra])`, keep the exact unsigned product,
the full denominator sum, error 11 on zero or quotient overflow, and
the original evaluation order. A later rejection must still undo all
writes. Checked Rootbit already expresses this with the ordinary call.
The application needs no new syntax or preconditions.

With `word_quotients=True`, each digit of the normalized denominator
is multiplied by a quotient estimate, split at the radix, and subtracted
from a dividend digit. The existing code splits the resulting difference
again. The experiment `fused_borrow=True` uses the following invariant
to split just one temporary. It applies only to that inner loop. The
native-word path, quotient fit test, correction loop, final check, fixed
scale and deep nesting fallbacks retain their original rules.

## Local arithmetic argument

Let B = 2^32. The estimate q has already been clamped to [0, B-1].
The source digit w and normalized divisor digit d are in the same range.
The incoming borrow b starts at zero and satisfies 0 <= b <= q. Evaluate
the following expression in the order shown, before overwriting w.

~~~text
t = ((B - d) * q + w) - b
next_digit = t % B
next_borrow = q - t / B
~~~

Since 1 <= B - d <= B, the product lies in [q, B^2-B]. Adding w fits
in u64 and the subsequent subtraction cannot underflow. Thus
0 <= t < B(q+1), which preserves 0 <= next_borrow <= q. Splitting t
gives next_digit - B * next_borrow = w - d*q - b. The digit range makes
this representation unique. The proof only covers the indicated step,
assuming the previous normalization and estimate bounds. It makes no
assumption about the values of external fields.

## Evidence

Use the GitHub Actions workflow `quotient-prefix.yml` with the candidate
head. The arithmetic tests include the full-width boundary, a solver
model and a deliberately wrong update. Independently, the VM replays
check three- and four-argument quotients, high products, a 129-bit
denominator, saturation, addbacks, failed fit and late rollback. Signed
ledger, vault and payout comparisons use the prior register profile.
The cost comparison covers each input separately. All controls retain
the previous options. The model proof and the finite VM observations
make separate claims. Neither certifies an arbitrary linked program.
