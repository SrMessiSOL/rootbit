use anchor_lang::{
    prelude::*,
    solana_program::{
        entrypoint, entrypoint::ProgramResult, instruction::{AccountMeta, Instruction},
        program::invoke_signed,
    },
};

include!("../../common.rs");
// Use the same one-byte router as the native port. Anchor's default 8-byte
// selector would change both the signed packet and the Instructions sysvar.
entrypoint!(process);

#[derive(Accounts)]
struct Initialize<'info> {
    #[account(mut)]
    buyer: Signer<'info>,
    /// CHECK: uninitialized PDA; owner and length are checked before creation.
    #[account(mut, seeds = [LIMIT, buyer.key.as_ref()], bump)]
    counter: UncheckedAccount<'info>,
    /// CHECK: fixed system program.
    #[account(address = SYSTEM, executable)]
    system: UncheckedAccount<'info>,
}

#[derive(Accounts)]
struct Payment<'info> {
    #[account(mut)]
    buyer: Signer<'info>,
    /// CHECK: Token-2022 state and authority validated in payment.
    #[account(mut, owner = TOKEN)]
    source: UncheckedAccount<'info>,
    /// CHECK: TransferChecked validates mint decimals.
    #[account(address = CURRENCY)]
    currency: UncheckedAccount<'info>,
    /// CHECK: Token-2022 state and authority validated in payment.
    #[account(mut, owner = TOKEN, seeds = [treasury.key.as_ref(), token.key.as_ref(), currency.key.as_ref()], bump, seeds::program = ATA)]
    destination: UncheckedAccount<'info>,
    /// CHECK: fixed sale recipient.
    #[account(address = TREASURY)]
    treasury: UncheckedAccount<'info>,
    /// CHECK: fixed token program.
    #[account(address = TOKEN, executable)]
    token: UncheckedAccount<'info>,
    /// CHECK: fixed instructions sysvar, parsed in payment.
    #[account(address = TXLOG)]
    txlog: UncheckedAccount<'info>,
    /// CHECK: single byte, no Anchor account discriminator.
    #[account(mut, owner = PROGRAM, seeds = [LIMIT, buyer.key.as_ref()], bump)]
    counter: UncheckedAccount<'info>,
}

#[derive(Accounts)]
struct CreateAsset<'info> {
    #[account(mut)]
    buyer: Signer<'info>,
    #[account(mut)]
    asset: Signer<'info>,
    /// CHECK: Core owner, exact layout, and membership checked in mint.
    #[account(mut)]
    collection: UncheckedAccount<'info>,
    /// CHECK: exact sale PDA, signs the Core CPI.
    #[account(address = AUTHORITY, seeds = [SEED, collection.key.as_ref(), team.key.as_ref(), LEFT, RIGHT], bump)]
    authority: UncheckedAccount<'info>,
    /// CHECK: fixed signer seed account.
    #[account(address = TEAM)]
    team: UncheckedAccount<'info>,
    /// CHECK: fixed Core program.
    #[account(address = CORE, executable)]
    core: UncheckedAccount<'info>,
    /// CHECK: fixed system program.
    #[account(address = SYSTEM, executable)]
    system: UncheckedAccount<'info>,
    /// CHECK: Core's absent owner placeholder.
    #[account(address = CORE, executable)]
    omitted_one: UncheckedAccount<'info>,
    /// CHECK: Core's absent update authority placeholder.
    #[account(address = CORE, executable)]
    omitted_two: UncheckedAccount<'info>,
    /// CHECK: Core's absent log wrapper placeholder.
    #[account(address = CORE, executable)]
    omitted_three: UncheckedAccount<'info>,
    /// CHECK: fixed instructions sysvar, parsed in mint.
    #[account(address = TXLOG)]
    txlog: UncheckedAccount<'info>,
    /// CHECK: matched to the collection's royalty recipient.
    #[account(address = TREASURY)]
    treasury: UncheckedAccount<'info>,
    /// CHECK: exact sale control account, owner and state checked in mint.
    #[account(address = CONTROL)]
    control: UncheckedAccount<'info>,
}

fn validate<'a>(pid: &Pubkey, a: &'a [AccountInfo<'a>], data: &[u8]) -> Checked<u8> {
    let mut remaining = a;
    let mut reallocs = Default::default();
    let result = match data[0] {
        0 => {
            let mut bumps = CreateAssetBumps::default();
            CreateAsset::try_accounts(pid, &mut remaining, data, &mut bumps, &mut reallocs)
                .map(|_| bumps.authority)
        }
        2 => {
            let mut bumps = PaymentBumps::default();
            Payment::try_accounts(pid, &mut remaining, data, &mut bumps, &mut reallocs)
                .map(|_| bumps.counter)
        }
        _ => {
            let mut bumps = InitializeBumps::default();
            Initialize::try_accounts(pid, &mut remaining, data, &mut bumps, &mut reallocs)
                .map(|_| bumps.counter)
        }
    };
    // An Anchor rejection is always final. Map a failed constraint back to
    // its wire error without rerunning the native checks on the success path.
    result.map_err(|err| match validate_native(pid, a, data[0]) {
        Err(code) => code,
        Ok(_) => err.into(),
    })
}
