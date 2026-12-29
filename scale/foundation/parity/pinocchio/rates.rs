use crate::state::Vault;
use pinocchio::{account::Ref, error::ProgramError::InvalidAccountData};
use pinocchio_token::state::{Account, AccountState};

#[inline(always)]
fn token(account: &AccountView) -> Result<Ref<'_, Account>, ProgramError> {
    writable(account, 4)?;
    // Pinocchio checks exact length first and SPL ownership second.
    let data = Account::from_account_view(account).map_err(|error| match error {
        InvalidAccountData => Custom(6),
        ProgramError::IncorrectProgramId => Custom(7),
        other => other,
    })?;
    if !matches!(data.state(), Ok(AccountState::Initialized)) {
        return Err(Custom(7));
    }
    Ok(data)
}

// Preserve the caller's checked balance arithmetic and SPL invocation.
// Drop every data borrow before the CPI.
pub fn charge(
    pid: &Address, admin: &AccountView, vault: &mut AccountView, source: &AccountView,
    destination: &AccountView, spl: &AccountView, amount: u64,
) -> Result<([u8; 8], [u8; 1]), ProgramError> {
    use pinocchio::sysvars::{clock::Clock, Sysvar};

    if !admin.is_signer() {
        return Err(ProgramError::MissingRequiredSignature);
    }
    distinct(vault, &[*admin])?;
    writable(vault, 4)?;
    let vault_view = *vault;
    let mut state = Vault::layout_mut(vault)?;
    distinct(source, &[*admin, vault_view])?;
    let from = token(source)?;
    distinct(destination, &[*admin, vault_view, *source])?;
    let to = token(destination)?;
    distinct(spl, &[*admin, vault_view, *source, *destination])?;
    callee(spl, &pinocchio_token::ID)?;
    if !vault_view.owned_by(pid) {
        return Err(Custom(9));
    }
    let id = state.id_bytes();
    let bump = [state.bump()];
    let expected = Address::create_program_address(
        &[Vault::SEED_PREFIX, state.admin(), &id, &bump], pid,
    ).map_err(|_| Custom(10))?;
    if &expected != vault_view.address() {
        return Err(Custom(10));
    }
    canonical(source, &[vault_view.address().as_ref(), spl.address().as_ref(), state.mint()],
              &pinocchio_associated_token_account::ID, InvalidAccountData)?;
    state.check_header()?;
    if state.admin() != admin.address().as_array() {
        return Err(Custom(71));
    }
    if from.mint().as_array() != state.mint() || from.owner() != vault_view.address()
        || to.mint().as_array() != state.mint()
    {
        return Err(Custom(13));
    }
    if amount == 0 {
        return Err(crate::error::RateLimitError::InvalidAmount.into());
    }
    let costs = state.costs(amount)?;
    state.consume(Clock::get()?.unix_timestamp, costs)?;
    Ok((id, bump))
}
