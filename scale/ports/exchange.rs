const LABEL: &[u8] = b"token-escrow-authority";
macro_rules! validate {
    ($pid:ident,$ac:ident,$d:ident,$k:ident,$ty:ident,$borrow:ident,$q:ident,$dec:ident,$b:ident) => {
        let bad = ProgramError::InvalidAccountData;
        if $d != [0] || $k[6].as_ref() != OLD || $k[7].as_ref() != NEW {
            return Err(bad);
        }
        for i in 0..9 {
            let x = &$ac[i];
            #[cfg(feature = "pin")]
            let flags = (x.is_writable(), x.is_signer(), x.executable());
            #[cfg(not(feature = "pin"))]
            let flags = (x.is_writable, x.is_signer, x.executable);
            if $k[..i].contains(&$k[i])
                || i < 4 && !flags.0
                || i == 8 && !flags.1
                || (i == 6 || i == 7) && !flags.2
            {
                return Err(bad);
            }
            if i < 5 {
                let program = $k[if i < 2 { 6 } else { 7 }];
                #[cfg(feature = "pin")]
                if !x.owned_by(program) {
                    return Err(bad);
                }
                #[cfg(not(feature = "pin"))]
                if x.owner != program {
                    return Err(bad);
                }
                let bytes = x.$borrow()?;
                let mint = i == 1 || i == 4;
                let len = if mint { 82 } else { 165 };
                if bytes.len() != len
                    && (i < 2
                        || bytes.len() < 166
                        || bytes.len() == 355
                        || bytes[165] != if mint { 1 } else { 2 })
                {
                    return Err(bad);
                }
                if if mint {
                    bytes[45] != 1
                } else {
                    !matches!(bytes[108], 1 | 2)
                } {
                    return Err(bad);
                }
            }
        }
        let (vault, $b) = $ty::find_program_address(&[LABEL, $k[1].as_ref(), $k[4].as_ref()], $pid);
        if &vault != $k[5] {
            return Err(ProgramError::Custom(0));
        }
        let $q = u64::from_le_bytes($ac[0].$borrow()?[64..72].try_into().unwrap());
        if u64::from_le_bytes($ac[2].$borrow()?[64..72].try_into().unwrap()) < $q {
            return Err(ProgramError::InsufficientFunds);
        }
        let $dec = $ac[1].$borrow()?[44];
        if $dec != $ac[4].$borrow()?[44] {
            return Err(ProgramError::Custom(1));
        }
    };
}
#[cfg(feature = "pin")]
use pinocchio::{
    cpi::{Seed, Signer},
    entrypoint,
    error::ProgramError,
    AccountView, Address,
};
#[cfg(feature = "pin")]
entrypoint!(process);
#[cfg(feature = "pin")]
fn process(pid: &Address, accounts: &mut [AccountView], data: &[u8]) -> Result<(), ProgramError> {
    let [a, b, c, d, e, v, t, u, o] = &*accounts else {
        return Err(ProgramError::InvalidArgument);
    };
    let keys = [
        a.address(),
        b.address(),
        c.address(),
        d.address(),
        e.address(),
        v.address(),
        t.address(),
        u.address(),
        o.address(),
    ];
    validate!(pid, accounts, data, keys, Address, try_borrow, amount, dec, bump);
    use pinocchio_token::instructions::{BurnChecked, TransferChecked};
    BurnChecked::new(a, b, o, amount, dec).invoke_with_program(t.address())?;
    let bump = [bump];
    let seeds = [
        Seed::from(LABEL),
        Seed::from(b.address().as_ref()),
        Seed::from(e.address().as_ref()),
        Seed::from(&bump[..]),
    ];
    TransferChecked::new(c, e, d, v, amount, dec)
        .invoke_signed_with_program(&[Signer::from(&seeds)], u.address())
}
#[cfg(not(feature = "pin"))]
use solana_program_error::ProgramError;
#[cfg(not(feature = "pin"))]
solana_program_entrypoint::entrypoint!(process);
#[cfg(not(feature = "pin"))]
fn process<'a>(
    pid: &solana_pubkey::Pubkey,
    accounts: &'a [solana_account_info::AccountInfo<'a>],
    data: &[u8],
) -> Result<(), ProgramError> {
    use solana_cpi::invoke_signed;
    use solana_instruction::{AccountMeta as M, Instruction};
    use solana_pubkey::Pubkey;
    #[cfg(feature = "anchor")]
    checked::validate(pid, accounts, data)?;
    let [a, b, c, d, e, v, t, u, o] = accounts else {
        return Err(ProgramError::InvalidArgument);
    };
    let keys = [
        a.key, b.key, c.key, d.key, e.key, v.key, t.key, u.key, o.key,
    ];
    validate!(
        pid,
        accounts,
        data,
        keys,
        Pubkey,
        try_borrow_data,
        amount,
        dec,
        bump
    );
    let args = |tag: u8| [&[tag][..], &amount.to_le_bytes(), &[dec]].concat();
    invoke_signed(
        &Instruction {
            program_id: *t.key,
            accounts: vec![
                M::new(*a.key, false),
                M::new(*b.key, false),
                M::new_readonly(*o.key, true),
            ],
            data: args(15),
        },
        &[a.clone(), b.clone(), o.clone()],
        &[],
    )?;
    invoke_signed(
        &Instruction {
            program_id: *u.key,
            accounts: vec![
                M::new(*c.key, false),
                M::new_readonly(*e.key, false),
                M::new(*d.key, false),
                M::new_readonly(*v.key, true),
            ],
            data: args(12),
        },
        &[c.clone(), e.clone(), d.clone(), v.clone()],
        &[&[LABEL, b.key.as_ref(), e.key.as_ref(), &[bump]]],
    )
}
#[cfg(feature = "anchor")]
mod checked {
    use anchor_lang::prelude::*;
    #[derive(Accounts)]
    pub struct Exchange<'info> {
        #[account(mut)]
        pub source: UncheckedAccount<'info>,
        #[account(mut)]
        pub mint: UncheckedAccount<'info>,
        #[account(mut)]
        pub escrow: UncheckedAccount<'info>,
        #[account(mut)]
        pub dest: UncheckedAccount<'info>,
        pub replacement: UncheckedAccount<'info>,
        pub vault: UncheckedAccount<'info>,
        #[account(executable)]
        pub old: UncheckedAccount<'info>,
        #[account(executable)]
        pub new: UncheckedAccount<'info>,
        pub owner: Signer<'info>,
    }
    pub fn validate<'a>(pid: &Pubkey, mut accounts: &'a [AccountInfo<'a>], d: &[u8]) -> Result<()> {
        Exchange::try_accounts(
            pid,
            &mut accounts,
            d,
            &mut ExchangeBumps::default(),
            &mut Default::default(),
        )?;
        Ok(())
    }
}
