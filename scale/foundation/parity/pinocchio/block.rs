#[inline(always)]
fn record(account: &AccountView, length: usize) -> ProgramResult {
    if account.data_len() != length {
        return Err(Custom(6));
    }
    Ok(())
}

use crate::{Config, Discriminator, Transmutable, WalletBlock};

pub fn unblock(pid: &Address, accounts: &mut [AccountView], tail: &[u8]) -> ProgramResult {
    if !tail.is_empty() {
        return Err(ProgramError::InvalidInstructionData);
    }
    let [authority, config, entry, system_program] = accounts else {
        return Err(Custom(3));
    };
    if !authority.is_signer() {
        return Err(Custom(1));
    }
    writable(authority, 4)?;
    distinct(config, &[*authority])?;
    writable(config, 8)?;
    record(config, Config::LEN)?;
    distinct(entry, &[*authority, *config])?;
    writable(entry, 8)?;
    record(entry, WalletBlock::LEN)?;
    distinct(system_program, &[*authority, *config, *entry])?;
    callee(system_program, &pinocchio_system::ID)?;
    if !config.owned_by(pid) {
        return Err(Custom(7));
    }
    if !entry.owned_by(pid) {
        return Err(Custom(9));
    }
    canonical(config, &[Config::SEED_PREFIX], pid, Custom(10))?;
    {
        let wallet = entry.try_borrow()?;
        canonical(entry, &[WalletBlock::SEED_PREFIX, &wallet[1..]], pid, Custom(10))?;
        let mut cfg = config.try_borrow_mut()?;
        if cfg[0] != Config::DISCRIMINATOR {
            return Err(Custom(4));
        }
        if &cfg[1..33] != authority.address().as_ref() {
            return Err(Custom(1));
        }
        if wallet[0] != WalletBlock::DISCRIMINATOR {
            return Err(Custom(4));
        }
        // One checked debit. Commit only if refund and close also succeed.
        let raw = <&mut [u8; 8]>::try_from(&mut cfg[33..]).map_err(|_| Custom(6))?;
        let count = u64::from_le_bytes(*raw).checked_sub(1).ok_or(ProgramError::ArithmeticOverflow)?;
        *raw = count.to_le_bytes();
    }
    let refund = authority.lamports().checked_add(entry.lamports()).ok_or(ProgramError::ArithmeticOverflow)?;
    authority.set_lamports(refund);
    entry.close()
}
