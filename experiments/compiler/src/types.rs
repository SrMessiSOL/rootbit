use super::*;
use std::collections::HashSet;

#[derive(Default)]
pub(super) struct Types {
    pub(super) extra: std::collections::BTreeMap<String, String>,
    pub(super) enums: HashMap<String, Vec<String>>,
    structs: HashMap<String, Vec<(String, String)>>,
    objects: HashMap<String, String>,
    arrays: HashMap<String, usize>,
    functions: HashMap<String, Function>,
}
struct Function {
    count: usize,
    members: Vec<String>,
    body: E,
}
fn scalar(t: &str) -> bool {
    matches!(t, "u8" | "u16" | "u32" | "u64")
}
fn array(t: &str) -> R<Option<(&str, usize)>> {
    if let Some((base, len)) = t.split_once('[') {
        let n = len
            .strip_suffix(']')
            .ok_or("missing ]")?
            .parse()
            .map_err(|_| "invalid array length")?;
        if !(1..=64).contains(&n) {
            return Err("array size must be 1..64".into());
        }
        Ok(Some((base, n)))
    } else {
        Ok(None)
    }
}
impl Types {
    pub(super) fn enumeration(&mut self, line: &str) -> R<()> {
        let mut words = line.split_whitespace().skip(1);
        let k = words.next().ok_or("expected enum name")?;
        let variants: Vec<String> = words.map(String::from).collect();
        if !name(k)
            || self.known(k)
            || !(1..=256).contains(&variants.len())
            || variants.iter().any(|v| !name(v))
            || variants.iter().collect::<HashSet<_>>().len() != variants.len()
        {
            return Err("invalid enum".into());
        }
        self.enums.insert(k.into(), variants);
        Ok(())
    }
    fn known(&self, t: &str) -> bool {
        scalar(t)
            || self.structs.contains_key(t)
            || self.enums.contains_key(t)
            || extended::wide(t).is_some()
            || payload(t).is_some()
    }

    pub(super) fn structure(&mut self, line: &str) -> R<()> {
        let mut words = line.split_whitespace().skip(1);
        let id = words.next().ok_or("missing struct name")?;
        if !name(id) || self.known(id) {
            return Err("invalid struct name".into());
        }
        let mut fields = vec![];
        let mut seen = HashSet::new();
        for w in words {
            let (k, t) = w.split_once(':').ok_or("missing member type")?;
            let base = array(t)?.map_or(t, |x| x.0);
            if !name(k) || !seen.insert(k) || !self.known(base) {
                return Err(format!("invalid member {w}"));
            }
            fields.push((k.to_owned(), t.to_owned()))
        }
        if !(1..=64).contains(&fields.len()) {
            return Err("expected 1..64 members".into());
        }
        self.structs.insert(id.to_owned(), fields);
        Ok(())
    }
    fn expand(&mut self, path: String, t: &str, depth: usize, out: &mut Vec<String>) -> R<()> {
        if depth > 16 || out.len() >= 64 {
            return Err("aggregate exceeds depth or field limit".into());
        }
        if let Some((base, n)) = array(t)? {
            self.arrays.insert(path.clone(), n);
            for i in 0..n {
                self.expand(format!("{path}[{i}]"), base, depth + 1, out)?
            }
        } else if let Some(count) = extended::wide(t) {
            self.extra.insert(path.clone(), t.into());
            for i in 0..count {
                out.push(format!("{path}.$w{i}:u32"))
            }
        } else if self.enums.contains_key(t) || payload(t).is_some() {
            self.extra.insert(path.clone(), t.into());
            out.push(format!("{path}.$tag:u8"));
            if let Some(inner) = payload(t) {
                out.push(format!("{path}.$data:{inner}"))
            }
        } else if scalar(t) {
            out.push(format!("{path}:{t}"))
        } else {
            let members = self
                .structs
                .get(t)
                .ok_or_else(|| format!("unknown type {t}"))?
                .clone();
            self.objects.insert(path.clone(), t.to_owned());
            for (k, v) in members {
                self.expand(format!("{path}.{k}"), &v, depth + 1, out)?
            }
        }
        Ok(())
    }
    pub(super) fn layout(
        &mut self,
        words: &[&str],
        prefix: &str,
    ) -> R<(HashMap<String, usize>, Layout)> {
        let mut out = vec![];
        let mut seen = HashSet::new();
        for w in words {
            let (k, t) = w.split_once(':').ok_or("missing type")?;
            if !name(k) || !seen.insert(k) {
                return Err("invalid or repeated field".into());
            }
            self.expand(format!("{prefix}{k}"), t, 0, &mut out)?
        }
        fields(&out.iter().map(String::as_str).collect::<Vec<_>>(), "")
    }
    pub(super) fn function(&mut self, line: &str) -> R<()> {
        let (head, expr) = line[3..].split_once('=').ok_or("missing function body")?;
        let (id, params) = head
            .trim()
            .strip_suffix(')')
            .and_then(|s| s.split_once('('))
            .ok_or("expected fn name(args) = expression")?;
        let mut scope = Names::default();
        let mut count = 0;
        if !params.trim().is_empty() {
            for k in params.split(',').map(str::trim) {
                if !name(k) || k == "self" || scope.input.insert(k.into(), count).is_some() {
                    return Err("invalid parameter".into());
                }
                count += 1;
            }
        }
        let mut members = vec![];
        let label = if let Some((ty, m)) = id.split_once('.') {
            for (k, t) in self.structs.get(ty).ok_or("unknown receiver type")? {
                if scalar(t) {
                    scope
                        .input
                        .insert(format!("self.{k}"), count + members.len());
                    members.push(k.clone())
                }
            }
            m
        } else {
            id
        };
        if !name(label) || label == "old" || self.functions.contains_key(id) {
            return Err("invalid function name".into());
        }
        let mut parser = Parser::new(&scope, expr)?;
        let body = parser.expr(1)?;
        parser.end()?;
        let mut used = vec![false; count + members.len()];
        body.mark(&mut used);
        if used[..count].contains(&false) {
            return Err("unused parameter".into());
        }
        self.functions.insert(
            id.into(),
            Function {
                count,
                members,
                body,
            },
        );
        Ok(())
    }
    pub(super) fn slice(&mut self, line: &str, n: &mut Names) -> R<()> {
        let (alias, view) = line[6..]
            .split_once('=')
            .ok_or("expected slice name = path[start..end]")?;
        let alias = alias.trim();
        let (path, range) = view
            .trim()
            .strip_suffix(']')
            .and_then(|v| v.rsplit_once('['))
            .ok_or("missing slice range")?;
        let (a, b) = range.split_once("..").ok_or("expected start..end")?;
        let index = |x: &str| x.parse::<usize>().map_err(|_| "invalid slice index");
        let (a, b) = (index(a)?, index(b)?);
        if !name(alias)
            || n.reserved.contains(alias)
            || a >= b
            || b > *self.arrays.get(path).ok_or("unknown array")?
        {
            return Err("invalid slice".into());
        }
        for i in a..b {
            let key = format!("{path}[{i}]");
            let v = n.read(&key).ok_or("slice requires scalar elements")?;
            n.views.insert(format!("{alias}[{}]", i - a), v);
        }
        self.arrays.insert(alias.into(), b - a);
        n.reserved.insert(alias.into());
        Ok(())
    }
}
impl Names {
    pub(super) fn index(&self, expr: &str) -> R<E> {
        let (path, key) = expr
            .strip_suffix(']')
            .and_then(|v| v.rsplit_once('['))
            .ok_or("invalid array access")?;
        if !name(key) {
            return Err("index out of range or invalid".into());
        }
        let count = *self
            .types
            .arrays
            .get(path)
            .ok_or("expected array or slice")?;
        let idx = self
            .locals
            .get(key)
            .map(|&i| E::Field(i, false))
            .or_else(|| self.read(key))
            .ok_or("unknown index")?;
        let values = (0..count)
            .map(|i| {
                self.read(&format!("{path}[{i}]"))
                    .ok_or_else(|| "expected scalar elements".to_string())
            })
            .collect::<R<Vec<_>>>()?;
        Ok(E::Index(Box::new(idx), values))
    }

    fn read(&self, key: &str) -> Option<E> {
        if let Some(&i) = self.input.get(key) {
            Some(E::Input(i))
        } else if let Some(&i) = self.field.get(key) {
            Some(E::Field(i, false))
        } else {
            self.views.get(key).cloned()
        }
    }
}
impl E {
    fn mark(&self, used: &mut [bool]) {
        match self {
            E::Input(i) => used[*i] = true,
            E::Bin(_, l, r) => {
                l.mark(used);
                r.mark(used)
            }
            _ => (),
        }
    }
    fn substitute(&self, args: &[E], budget: &mut usize) -> R<E> {
        *budget = budget.checked_sub(1).ok_or("function expansion limit")?;
        Ok(match self {
            E::Input(i) => args[*i].substitute_leaf(budget)?,
            E::Bin(o, l, r) => E::Bin(
                o.clone(),
                Box::new(l.substitute(args, budget)?),
                Box::new(r.substitute(args, budget)?),
            ),
            _ => self.clone(),
        })
    }
    fn substitute_leaf(&self, budget: &mut usize) -> R<E> {
        *budget = budget.checked_sub(1).ok_or("function expansion limit")?;
        Ok(match self {
            E::Bin(o, l, r) => E::Bin(
                o.clone(),
                Box::new(l.substitute_leaf(budget)?),
                Box::new(r.substitute_leaf(budget)?),
            ),
            _ => self.clone(),
        })
    }
}
impl Parser<'_> {
    pub(super) fn call(&mut self, id: &str) -> R<E> {
        let (receiver, key) = if let Some((obj, m)) = id.rsplit_once('.') {
            let ty = self.n.types.objects.get(obj).ok_or("unknown receiver")?;
            (obj, format!("{ty}.{m}"))
        } else {
            ("", id.to_owned())
        };
        let f = self
            .n
            .types
            .functions
            .get(&key)
            .ok_or_else(|| format!("unknown function {key}"))?;
        self.take();
        let mut args = vec![];
        for i in 0..f.count {
            if i > 0 && self.take() != "," {
                return Err("expected comma".into());
            }
            args.push(self.expr(1)?)
        }
        if self.take() != ")" {
            return Err("wrong arity".into());
        }
        for k in &f.members {
            args.push(
                self.n
                    .read(&format!("{receiver}.{k}"))
                    .ok_or("unknown member")?,
            )
        }
        f.body.substitute(&args, &mut 512)
    }
}

fn payload(t: &str) -> Option<&str> {
    let text = t.strip_suffix('>')?;
    if let Some(inner) = text.strip_prefix("Option<") {
        return scalar(inner).then_some(inner);
    }
    let (a, b) = text.strip_prefix("Result<")?.split_once(',')?;
    (a == b && scalar(a)).then_some(a)
}
