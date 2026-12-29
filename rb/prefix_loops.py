"""Prove that a failed leading guard excludes all later loop work."""
import ast

from .typed_ranges import comparison, literal


def guards(body, skipped):
    """Map single-arm, whole-body if statements to their fixed for index."""
    candidates, stack = {}, []
    previous = None
    for pos, (_, row) in enumerate(body):
        if pos in skipped:
            continue
        if row[0] == "if":
            fixed = previous and previous[0] == "for" and len(previous) == 7
            stack.append((pos, previous[1]) if fixed else None)
        elif row[0] == "else" and stack:
            stack[-1] = None
        elif row[0] == "end" and stack:
            pair = stack.pop()
            if pair and pos + 1 < len(body) and body[pos + 1][1] == ["done"]:
                candidates[pair[0]] = pair[1]
        previous = row
    return candidates


def permanent(c, test):
    """Check the actual binding at the guard, after lexical declarations."""
    index = c.prefix_guards.get(c.body_index)
    if not index or not c.loops or c.loops[-1][2] <= 1 or not comparison(test):
        return False
    if not isinstance(test.left, ast.Name):
        return False
    left, right = test.left.id, test.comparators[0]
    if left == index and isinstance(test.ops[0], ast.Lt) and isinstance(right, ast.Name):
        # The private index increases monotonically and cannot wrap.
        if right.id in c.locals:
            return right.id != index and not c.locals[right.id][1]
        return right.id in c.p.inputs and c.p.inputs[right.id][1] in ("u8", "u64")
    # A false arm changes only the private index. Even a mutable search
    # sentinel therefore keeps the same value until this loop terminates.
    return (isinstance(test.ops[0], ast.Eq) and literal(right)
            and left in c.locals and left != index)
