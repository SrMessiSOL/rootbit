//! Entry checks shared by both Pinocchio comparison handlers.
use pinocchio::{error::ProgramError, AccountView, Address, ProgramResult};
use ProgramError::Custom;

// A duplicate in the runtime ABI reuses the same backing account.
#[inline(always)]
fn distinct(account: &AccountView, earlier: &[AccountView]) -> ProgramResult {
    if earlier.iter().any(|a| a.account_ptr() == account.account_ptr()) {
        return Err(Custom(2));
    }
    Ok(())
}

#[inline(always)]
fn writable(account: &AccountView, error: u32) -> ProgramResult {
    if !account.is_writable() {
        return Err(Custom(error));
    }
    Ok(())
}

#[inline(always)]
fn callee(account: &AccountView, program: &Address) -> ProgramResult {
    if account.address() != program || !account.executable() {
        return Err(Custom(5));
    }
    Ok(())
}

#[inline(always)]
fn canonical(account: &AccountView, seeds: &[&[u8]], program: &Address, error: ProgramError) -> ProgramResult {
    if !matches!(Address::try_find_program_address(seeds, program), Some((a, _)) if &a == account.address()) {
        return Err(error);
    }
    Ok(())
}
