use super::*;
use E::{Field, Num};

pub(super) fn wide(t: &str) -> Option<usize> {
    match t {
        "u128" | "i128" => Some(4),
        "u256" | "i256" => Some(8),
        _ => None,
    }
}
fn bin(a: E, op: &str, b: E) -> E {
    E::Bin(op.into(), Box::new(a), Box::new(b))
}
fn read(n: &Names, path: &str) -> R<E> {
    if let Some(i) = n.input.get(path) {
        Ok(E::Input(*i))
    } else {
        Ok(Field(*n.field.get(path).ok_or("unknown field")?, false))
    }
}
fn set(n: &Names, path: &str, e: E) -> R<St> {
    let i = *n.field.get(path).ok_or("expected writable field")?;
    Ok(St::Set(i, e, n.account.slots[i].width.max()))
}
pub(super) fn validate(n: &mut Names) -> R<Vec<St>> {
    let mut checks = vec![];
    for (k, t) in &n.types.extra {
        if wide(t).is_some() {
            continue;
        }
        let tag = read(n, &format!("{k}.$tag"))?;
        let max = n.types.enums.get(t).map_or(1, |vs| vs.len() - 1);
        checks.push(St::Check((tag.clone(), "<=".into(), Num(max as u64))));
        n.views.insert(format!("{k}.tag"), tag.clone());
        if let Some(vs) = n.types.enums.get(t) {
            for (i, v) in vs.iter().enumerate() {
                n.views.insert(
                    format!("{k}.is_{v}"),
                    bin(
                        Num(1),
                        "/",
                        bin(Num(1), "+", bin(tag.clone(), "^", Num(i as u64))),
                    ),
                );
            }
        } else {
            let data = read(n, &format!("{k}.$data"))?;
            let inv = bin(Num(1), "-", tag.clone());
            if t.starts_with("Option<") {
                checks.push(St::Check((
                    bin(data.clone(), "*", inv),
                    "==".into(),
                    Num(0),
                )));
                n.views.insert(format!("{k}.unwrap"), bin(data, "/", tag));
            } else {
                n.views
                    .insert(format!("{k}.unwrap"), bin(data.clone(), "/", inv));
                n.views
                    .insert(format!("{k}.unwrap_err"), bin(data, "/", tag));
            }
        }
    }
    Ok(checks)
}
pub(super) fn assign(n: &Names, k: &str, text: &str, t: &str) -> R<Vec<St>> {
    if let Some(count) = wide(t) {
        return arithmetic(n, k, text, t, count);
    }
    let mut out = vec![];
    let tag = if let Some(vs) = n.types.enums.get(t) {
        vs.iter()
            .position(|v| format!("{t}.{v}") == text)
            .ok_or("unknown enum variant")? as u64
    } else {
        let option = t.starts_with("Option<");
        let (tag, e) = if option && text == "None" {
            (0, Num(0))
        } else {
            let (ctor, body) = text
                .strip_suffix(')')
                .and_then(|s| s.split_once('('))
                .ok_or("expected constructor")?;
            let tag = match (option, ctor) {
                (true, "Some") | (false, "Err") => 1,
                (false, "Ok") => 0,
                _ => return Err("wrong constructor".into()),
            };
            let mut p = Parser::new(n, body)?;
            let e = p.expr(1)?;
            p.end()?;
            (tag, e)
        };
        // Evaluate payload while the previous tag is still live.
        out.push(set(n, &format!("{k}.$data"), e)?);
        tag
    };
    out.push(set(n, &format!("{k}.$tag"), Num(tag))?);
    Ok(out)
}
fn arithmetic(n: &Names, k: &str, text: &str, t: &str, count: usize) -> R<Vec<St>> {
    let words = text.split_whitespace().collect::<Vec<_>>();
    let (x, op, y) = match words.as_slice() {
        [x] => (*x, "", *x),
        [x, op @ ("+" | "-" | "&" | "|" | "^"), y] => (*x, *op, *y),
        _ => return Err("expected wide operand or binary expression".into()),
    };
    for a in [x, y] {
        if n.types.extra.get(a).map(String::as_str) != Some(t) {
            return Err("wide type mismatch".into());
        }
    }
    let base = n.field.len() + n.locals.len();
    let mut out = vec![];
    let mut carry = Num(0);
    let mut writes = vec![];
    for i in 0..count {
        let a = read(n, &format!("{x}.$w{i}"))?;
        let b = read(n, &format!("{y}.$w{i}"))?;
        let raw = match op {
            "+" => bin(bin(a.clone(), "+", b.clone()), "+", carry.clone()),
            "-" => bin(
                bin(bin(Num(1 << 32), "+", a.clone()), "-", b.clone()),
                "-",
                carry.clone(),
            ),
            "" => a.clone(),
            _ => bin(a.clone(), op, b.clone()),
        };
        out.push(St::Bind(raw));
        let tmp = Field(base + i, false);
        let low = bin(tmp.clone(), "&", Num(u32::MAX as u64));
        writes.push(set(n, &format!("{k}.$w{i}"), low.clone())?);
        if matches!(op, "+" | "-") {
            carry = bin(tmp, ">>", Num(32));
            if op == "-" {
                carry = bin(Num(1), "-", carry)
            }
            if i + 1 == count {
                let overflow = if t.starts_with('i') {
                    let other = if op == "-" { a.clone() } else { low.clone() };
                    bin(
                        bin(bin(a, "^", low), "&", bin(b, "^", other)),
                        ">>",
                        Num(31),
                    )
                } else {
                    carry.clone()
                };
                out.push(St::Check((overflow, "==".into(), Num(0))));
            }
        }
    }
    out.extend(writes);
    out.push(St::Leave(base));
    Ok(out)
}

pub(super) fn compare(n: &Names, x: &str, op: &str, y: &str, t: &str, count: usize) -> R<Pred> {
    if n.types.extra.get(y).map(String::as_str) != Some(t) {
        return Err("wide comparison type mismatch".into());
    }
    if !matches!(op, "==" | "!=" | "<" | "<=" | ">" | ">=") {
        return Err("expected comparison".into());
    }
    let (x, y) = if matches!(op, ">" | "<=") {
        (y, x)
    } else {
        (x, y)
    };
    let equality = matches!(op, "==" | "!=");
    let mut acc = Num(0);
    for i in 0..count {
        let limb = |path: &str| -> R<E> {
            let e = read(n, &format!("{path}.$w{i}"))?;
            Ok(if !equality && t.starts_with('i') && i + 1 == count {
                bin(e, "^", Num(1 << 31))
            } else {
                e
            })
        };
        let (a, b) = (limb(x)?, limb(y)?);
        acc = if equality {
            bin(acc, "|", bin(a, "^", b))
        } else {
            // Borrow from the most significant word determines unsigned ordering.
            let diff = bin(bin(bin(Num(1 << 32), "+", a), "-", b), "-", acc);
            bin(Num(1), "-", bin(diff, ">>", Num(32)))
        };
    }
    let test = if matches!(op, "!=" | "<" | ">") {
        "!="
    } else {
        "=="
    };
    Ok((acc, test.into(), Num(0)))
}
