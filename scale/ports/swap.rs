// Common packed adapter for SPL Token Swap constant product transitions.
const STATE: usize = 64;
const ARGS: usize = 16;
fn get(b: &[u8], p: usize) -> u128 {
    u64::from_le_bytes(b[p..p + 8].try_into().unwrap()) as u128
}
fn transition(b: &mut [u8], d: &[u8]) -> core::result::Result<(), u32> {
    let (q, min, x, y, n, t, o, r) = (
        get(d, 0),
        get(d, 8),
        get(b, 0),
        get(b, 8),
        get(b, 16),
        get(b, 24),
        get(b, 32),
        get(b, 40),
    );
    if q == 0 || x == 0 || y == 0 || (n != 0 && n >= t) || (o != 0 && o >= r) {
        return Err(6000);
    }
    let fees = calculate_fee(q, n, t).unwrap() + calculate_fee(q, o, r).unwrap();
    if fees >= q {
        return Err(6001);
    }
    let trade = swap(q - fees, x, y).ok_or(6002u32)?;
    let ny = y - trade.destination_amount_swapped;
    let nx = x + trade.source_amount_swapped + fees;
    if y - ny < min {
        return Err(6003);
    }
    if nx > u64::MAX as u128 {
        return Err(6004);
    }
    for (p, v) in [(0, nx), (8, ny), (48, nx - x), (56, y - ny)] {
        b[p..p + 8].copy_from_slice(&(v as u64).to_le_bytes())
    }
    Ok(())
}
