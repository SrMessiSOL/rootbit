"""Static instruction counts and control-flow bounds for bounded Rootbit."""
from .sbpf import FIND_PDA, INVOKE, SHA256, CURVE_POINT, MEMSET, LOG_TEXT, LOG_PUBKEY, LOG64

SYSCALLS = {SHA256: "sha256", CURVE_POINT: "curve_validate", FIND_PDA: "find_pda",
            INVOKE: "invoke_signed", MEMSET: "memset", LOG64: "log_64", LOG_TEXT: "log", LOG_PUBKEY: "log_pubkey",
            0xd56b5fe9: "get_clock_sysvar", 0xbf7188f6: "get_rent_sysvar"}


def analyze(compiler):
    insns = compiler.insns
    lower, upper, retries = {}, {}, {}
    order=list(reversed(range(len(insns))))
    # Power calls the preceding leaf. Account for it before the loop bound.
    if "scaled" in compiler.labels:
        lo,hi=compiler.labels["scaled"],compiler.labels["power"]
        order=list(reversed(range(lo,hi)))+[i for i in order if not lo<=i<hi]
    # A last iteration can succeed or fail before reaching its back edge.
    # Budget earlier full iterations at the header shared by all exits.
    headers = {}
    for end in compiler.repeat_bounds:
        headers.setdefault(compiler.labels[insns[end][3]], []).append(end)

    def retry_cost(end):
        # Reverse CFG traversal encounters an outer latch before its
        # children. Compute inner retry costs on demand, not in visit order.
        if end not in retries:
            start = compiler.labels[insns[end][3]]
            extra = 0
            for j in range(start, end):
                if j in compiler.repeat_bounds:
                    extra += retry_cost(j)
                if insns[j][0] == 0x85 and insns[j][2] == 1:
                    extra += upper[j+1+insns[j][4]]
            retries[end] = compiler.repeat_bounds[end] * (end-start+1+extra)
        return retries[end]

    for pc in order:
        op, _, _, offset, imm, _ = insns[pc]
        if op == 0x95:
            lower[pc] = upper[pc] = 1
            continue
        if op == 0:
            continue  # high word of lddw
        successors = [] if op == 0x05 else [pc + (2 if op == 0x18 else 1)]
        if isinstance(offset, str):
            target=compiler.labels[offset]
            if target>pc:successors.append(target)
        lower[pc] = 1 + min(lower[x] for x in successors)
        upper[pc] = 1 + max(upper[x] for x in successors)
        if op==0x85 and insns[pc][2]==1:
            lower[pc]+=lower[pc+1+imm]
            upper[pc]+=upper[pc+1+imm]
        for end in headers.get(pc, ()):
            upper[pc] += retry_cost(end)
    sections = []
    ends = [pc for _,pc in compiler.sections[1:]] + [len(insns)]
    for (name, start), end in zip(compiler.sections, ends):
        block = insns[start:end]
        if block:
            sections.append(dict(section=name, first_pc=start, slots=end-start,
                                 instructions=sum(op[0]!=0 for op in block),
                                 syscalls=[SYSCALLS[i[4]]
                                           for i in block if i[0]==0x85 and i[2]==0]))
    return dict(optimized=compiler.optimize, stack_bytes=compiler.peak,
                elf_bytes=120 + 8*len(insns), min_instructions=lower[0],
                max_instructions=upper[0], sections=sections,
                note="Static paths include error returns. Excludes syscall charges and callees.")


def enforce_budget(compiler, limit, allowance=None):
    """Bound local instructions plus an explicit aggregate external CU allowance."""
    if limit < 0 or (allowance is not None and allowance < 0):
        raise ValueError("CU budgets must be nonnegative")
    report = analyze(compiler)
    external = any(s["syscalls"] for s in report["sections"])
    if external and not allowance:
        raise ValueError("syscalls require a positive --external-cu allowance covering all calls and retries")
    total = report["max_instructions"] + (allowance or 0)
    if total > limit:
        raise ValueError(f"modeled cost {total} exceeds budget {limit} CU")
    return total
