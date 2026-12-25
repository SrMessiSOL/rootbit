pub struct Counter {
    pub marker: u8,
    pub value: u64,
    pub updates: u16,
}

pub fn increment(mut counter: Counter, delta: u64, steps: u16) -> Option<Counter> {
    counter.value = counter.value.checked_add(delta)?;
    counter.updates = counter.updates.checked_add(steps)?;
    Some(counter)
}
