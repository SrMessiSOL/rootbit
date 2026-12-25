// Independent oracle. Rust chooses the checked operations and conversion boundaries.
use std::io::{self, BufRead};

macro_rules! checked {
    ($ty:ty, $row:expr) => {{
        let r = $row;
        let a = r[2].parse::<$ty>().unwrap();
        let b = r[3].parse::<$ty>().unwrap();
        match r[1] {
            "add" => a.checked_add(b).map(|x| x.to_string()),
            "sub" => a.checked_sub(b).map(|x| x.to_string()),
            "mul" => a.checked_mul(b).map(|x| x.to_string()),
            "neg" => a.checked_neg().map(|x| x.to_string()),
            "div" | "rem" if b == 0 => Some("zero".to_string()),
            "div" => a.checked_div(b).map(|x| x.to_string()),
            "rem" => a.checked_rem(b).map(|x| x.to_string()),
            "cmp" => Some((a.cmp(&b) as i8).to_string()),
            "u8" => u8::try_from(a).ok().map(|x| x.to_string()),
            "u16" => u16::try_from(a).ok().map(|x| x.to_string()),
            "u32" => u32::try_from(a).ok().map(|x| x.to_string()),
            "u64" => u64::try_from(a).ok().map(|x| x.to_string()),
            "u128" => u128::try_from(a).ok().map(|x| x.to_string()),
            "i8" => i8::try_from(a).ok().map(|x| x.to_string()),
            "i16" => i16::try_from(a).ok().map(|x| x.to_string()),
            "i32" => i32::try_from(a).ok().map(|x| x.to_string()),
            "i64" => i64::try_from(a).ok().map(|x| x.to_string()),
            "i128" => i128::try_from(a).ok().map(|x| x.to_string()),
            _ => panic!("unknown operation"),
        }
    }};
}

fn main() {
    for line in io::stdin().lock().lines() {
        let line = line.unwrap();
        let row: Vec<_> = line.split_whitespace().collect();
        let result = match row[0] {
            "u8" => checked!(u8, row),
            "u16" => checked!(u16, row),
            "u32" => checked!(u32, row),
            "u64" => checked!(u64, row),
            "u128" => checked!(u128, row),
            "i8" => checked!(i8, row),
            "i16" => checked!(i16, row),
            "i32" => checked!(i32, row),
            "i64" => checked!(i64, row),
            "i128" => checked!(i128, row),
            _ => panic!("unknown type"),
        };
        println!("{}", result.as_deref().unwrap_or("overflow"));
    }
}
