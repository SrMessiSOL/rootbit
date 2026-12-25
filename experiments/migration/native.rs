mod counter;
use counter::{Counter, increment};
use std::io::{self, BufRead};
fn main() {
    for row in io::stdin().lock().lines() {
        let row = row.unwrap();
        let mut v = row.split_whitespace();
        let c = Counter {
            marker: v.next().unwrap().parse().unwrap(),
            value: v.next().unwrap().parse().unwrap(),
            updates: v.next().unwrap().parse().unwrap(),
        };
        let result = increment(
            c,
            v.next().unwrap().parse().unwrap(),
            v.next().unwrap().parse().unwrap(),
        );
        match result {
            Some(c) => println!("{} {} {}", c.marker, c.value, c.updates),
            None => println!("reject"),
        }
    }
}
