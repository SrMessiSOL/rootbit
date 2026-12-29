#![no_std]
use pinocchio::{error::ProgramError::Custom, no_allocator, nostd_panic_handler, program_entrypoint, AccountView, Address, ProgramResult};

program_entrypoint!(apply);
no_allocator!();
nostd_panic_handler!();

const N: usize = 4096;

#[inline(always)]
fn apply(pid: &Address, accounts: &mut [AccountView], input: &[u8]) -> ProgramResult {
    let size = match input {
        [3, ..] if input.len() == 17 => 8 + 16 * N,
        [7, ..] if input.len() == 10 => 1 + 17 * N,
        _ => return Err(Custom(8)),
    };
    let [account] = accounts else { return Err(Custom(1)) };
    if !account.is_writable() { return Err(Custom(4)) }
    if account.data_len() != size { return Err(Custom(6)) }
    if !account.owned_by(pid) { return Err(Custom(9)) }
    let slot = u64::from_le_bytes(input[1..9].try_into().unwrap()) as usize;
    if slot >= N { return Err(Custom(13)) }
    let mut data = account.try_borrow_mut()?;
    if input[0] == 3 {
        let delta = u64::from_le_bytes(input[9..17].try_into().unwrap());
        let offset = 8 + 16 * slot + 8;
        let field: &mut [u8; 8] = (&mut data[offset..offset + 8]).try_into().unwrap();
        let distance = u64::from_le_bytes(*field).checked_add(delta).ok_or(Custom(11))?;
        *field = distance.to_le_bytes();
        if delta == 17 { return Err(Custom(81)) }
    } else {
        let mark = input[9];
        data[1 + 17 * slot + 16] = mark;
        if mark == 0 { return Err(Custom(82)) }
    }
    Ok(())
}
