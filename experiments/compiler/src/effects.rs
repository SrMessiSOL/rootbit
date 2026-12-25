//! Structured handler syntax lowered to the shared CFG. One state token
//! conservatively orders all reads, CPI, checks and writes.
use super::*;

#[derive(Clone, Debug)]
pub(crate) enum Effect<'a> {
    If(&'a str, &'a str, &'a str),
    Else,
    End,
    Derive(Vec<&'a str>),
    Assert(&'a str, &'a str, &'a str),
    Let(&'a str, Vec<&'a str>),
    Store(&'a str, &'a str, Vec<&'a str>),
    Create(&'a str, &'a str, &'a str, &'a str),
    TokenSend(&'a str, &'a str, &'a str, &'a str, Option<&'a str>),
    Transfer(&'a str, &'a str, &'a str, &'a str, &'a str, &'a str),
    Owner(&'a str, &'a str, &'a str, &'a str),
    Ata(
        &'a str,
        &'a str,
        &'a str,
        &'a str,
        &'a str,
        &'a str,
        &'a str,
    ),
    While(&'a str, &'a str, &'a str, &'a str, Vec<Effect<'a>>),
    Loop(&'a str, &'a str, Vec<Effect<'a>>),
    InvokeLoop(&'a str, &'a str, &'a str, &'a str, Vec<&'a str>),
    Resize(&'a str, &'a str, &'a str),
    Invoke(&'a str, &'a str, Vec<&'a str>),
    Close(&'a str, &'a str),
}
impl<'a> Effect<'a> {
    fn parse(line: &'a str) -> R<Self> {
        Ok(
            match line.split_whitespace().collect::<Vec<_>>().as_slice() {
                ["if", l, o, r] if matches!(*o, "==" | "!=" | "<" | ">" | "<=" | ">=") => {
                    Self::If(l, o, r)
                }
                ["else"] => Self::Else,
                ["end"] => Self::End,
                ["derive", s @ ..] => Self::Derive(s.to_vec()),
                ["assert", l, o, r] => Self::Assert(l, o, r),
                ["let", id, "=", parts @ ..] if name(id) && !parts.is_empty() => {
                    Self::Let(id, parts.to_vec())
                }
                ["store", a, k, s @ ..] => Self::Store(a, k, s.to_vec()),
                ["create", s, p, a, n] => Self::Create(s, p, a, n),
                ["token_send", p, m, a, d] => Self::TokenSend(p, m, a, d, None),
                ["token_send", p, m, a, d, "fee", q] => Self::TokenSend(p, m, a, d, Some(q)),
                ["transfer_checked", p, f, m, t, a, v] => Self::Transfer(p, f, m, t, a, v),
                ["set_owner", p, t, a, o] => Self::Owner(p, t, a, o),
                ["ata_idempotent", p, t, s, f, d, w, m] => Self::Ata(p, t, s, f, d, w, m),
                ["while", l, op, r, "limit", cap]
                    if matches!(*op, "==" | "!=" | "<" | ">" | "<=" | ">=") =>
                {
                    Self::While(l, op, r, cap, vec![])
                }
                ["loop", count, "limit", cap] => Self::Loop(count, cap, vec![]),
                ["invoke_loop", count, "limit", cap, p, m, s @ ..] => {
                    Self::InvokeLoop(count, cap, p, m, s.to_vec())
                }
                ["resize", id, size, "limit", cap] => Self::Resize(id, size, cap),
                ["invoke", p, m, s @ ..] => Self::Invoke(p, m, s.to_vec()),
                ["close", a, b] => Self::Close(a, b),
                _ => return Err(format!("invalid effect {line}")),
            },
        )
    }
    pub(crate) fn record(&self) -> String {
        match self {
            Self::If(l, o, r) => format!("if {l} {o} {r}"),
            Self::Else => "else".into(),
            Self::End => "end".into(),
            Self::Derive(s) => format!("derive {}", s.join(" ")),
            Self::Assert(l, o, r) => format!("assert {l} {o} {r}"),
            Self::Let(id, parts) => format!("let {id} = {}", parts.join(" ")),
            Self::Store(a, k, s) => format!("store {a} {k} {}", s.join(" ")),
            Self::Create(s, p, a, n) => format!("create {s} {p} {a} {n}"),
            Self::TokenSend(p, m, a, d, q) => match q {
                None => format!("invoke {p} {m} hex:0c {a} {d}"),
                Some(fee) => format!("invoke {p} {m} hex:1a01 {a} {d} {fee}"),
            },
            Self::Transfer(p, f, m, t, a, v) => format!("transfer_checked {p} {f} {m} {t} {a} {v}"),
            Self::Owner(p, t, a, o) => format!("set_owner {p} {t} {a} {o}"),
            Self::Ata(p, t, s, f, d, w, m) => format!("ata_idempotent {p} {t} {s} {f} {d} {w} {m}"),
            Self::While(l, op, r, cap, _) => format!("while {l} {op} {r} limit {cap}"),
            Self::Loop(count, cap, _) => format!("loop {count} limit {cap}"),
            Self::InvokeLoop(count, cap, p, m, s) => {
                format!("invoke_loop {count} limit {cap} {p} {m} {}", s.join(" "))
            }
            Self::Resize(id, size, cap) => format!("resize {id} {size} limit {cap}"),
            Self::Invoke(p, m, s) => format!("invoke {p} {m} {}", s.join(" ")),
            Self::Close(a, b) => format!("close {a} {b}"),
        }
    }
}
pub(crate) struct Handler<'a> {
    pub tag: &'a str,
    pub size: &'a str,
    pub roles: Vec<&'a str>,
    pub nodes: Vec<Effect<'a>>,
}
pub(crate) struct Contract<'a>(pub Vec<Handler<'a>>);
impl<'a> Contract<'a> {
    pub fn parse(src: &'a str) -> R<Self> {
        let mut lines = src
            .lines()
            .map(str::trim)
            .filter(|s| !s.is_empty() && !s.starts_with('#'));
        if !matches!(lines.next().unwrap_or("").split_whitespace().collect::<Vec<_>>().as_slice(),["contract",id] if name(id))
        {
            return Err("expected contract".into());
        }
        let mut handlers = vec![];
        while let Some(line) = lines.next() {
            let args = line.split_whitespace().collect::<Vec<_>>();
            let ["entry", tag, size, roles @ ..] = args.as_slice() else {
                return Err("expected entry".into());
            };
            let mut nodes = vec![];
            // Expand a statically bounded region before building memory SSA.
            let mut repeats = Vec::new();
            let mut depth = 0usize;
            let mut regions = Vec::new();
            let mut expanded = 0usize;
            loop {
                let line = lines.next().ok_or("missing accept")?;
                if line == "accept" {
                    if !regions.is_empty() {
                        return Err("unterminated loop".into());
                    }
                    if !repeats.is_empty() {
                        return Err("unterminated repeat".into());
                    }
                    break;
                }
                if matches!(line, "endloop" | "endwhile") {
                    let (start, level) = regions.pop().ok_or("unexpected endloop")?;
                    if repeats
                        .last()
                        .is_some_and(|r: &(usize, usize, usize, usize, usize)| r.3 > regions.len())
                        || depth != level
                        || nodes.len() == start + 1
                    {
                        return Err("empty or unbalanced loop".into());
                    }
                    let body = nodes.split_off(start + 1);
                    let inner = match (&mut nodes[start], line) {
                        (Effect::Loop(_, _, inner), "endloop")
                        | (Effect::While(_, _, _, _, inner), "endwhile") => inner,
                        _ => return Err("mismatched loop terminator".into()),
                    };
                    *inner = body;
                    continue;
                }
                let mut words = line.split_whitespace();
                if words.next() == Some("repeat") {
                    let count = words
                        .next()
                        .and_then(|s| s.parse::<usize>().ok())
                        .filter(|n| (1..=64).contains(n))
                        .ok_or("repeat count must be 1..64")?;
                    if words.next().is_some() || repeats.len() >= 8 {
                        return Err("invalid repeat or nesting limit".into());
                    }
                    repeats.push((nodes.len(), count, depth, regions.len(), expanded));
                    continue;
                }
                if line == "endrepeat" {
                    let (start, count, level, nesting, before) =
                        repeats.pop().ok_or("unexpected endrepeat")?;
                    let end = nodes.len();
                    if start >= end
                        || depth != level
                        || nesting != regions.len()
                        || expanded - before > (4096 - before) / count
                    {
                        return Err("empty, unbalanced or oversized repeat".into());
                    }
                    expanded = before + (expanded - before) * count;
                    for _ in 1..count {
                        nodes.extend_from_within(start..end);
                    }
                    continue;
                }
                expanded += 1;
                if expanded > 4096 {
                    return Err("handler exceeds effect budget".into());
                }
                let effect = Effect::parse(line)?;
                match effect {
                    Effect::Loop(..) | Effect::While(..) => {
                        if regions.len() >= 8 {
                            return Err("loop nesting limit".into());
                        }
                        regions.push((nodes.len(), depth));
                    }
                    Effect::If(..) => depth += 1,
                    Effect::Else | Effect::End => {
                        if depth <= regions.last().map_or(0, |r| r.1)
                            || depth <= repeats.last().map_or(0, |r| r.2)
                        {
                            return Err("conditional crosses region".into());
                        }
                        if matches!(effect, Effect::End) {
                            depth -= 1;
                        }
                    }
                    _ => {}
                }
                nodes.push(effect);
            }
            handlers.push(Handler {
                tag,
                size,
                roles: roles.to_vec(),
                nodes,
            })
        }
        Ok(Self(handlers))
    }
}
