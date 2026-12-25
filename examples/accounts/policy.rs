//! Host reference for one controller and a single fixed candidate.
//! Input pairs are (action, actor). 0 = controller, 1 = candidate, 2 = observer.
use std::env;

fn main() {
    let mut delegate = None;
    let mut enabled = false;
    let mut count = 0u64;
    for request in env::args().skip(1) {
        let (action, actor) = request.split_once(',').unwrap();
        let status = match (action, actor) {
            ("0", "0") => {
                delegate = Some("1");
                enabled = true;
                0
            }
            ("1", "0") => {
                enabled = false;
                0
            }
            ("2", who) if enabled && delegate == Some(who) => {
                count = count.checked_add(1).unwrap();
                0
            }
            ("0" | "1" | "2", _) => 210,
            (_, "0") => 211,
            _ => 210,
        };
        println!("{status} {} {} {count}", delegate.is_some() as u8, enabled as u8);
    }
}
