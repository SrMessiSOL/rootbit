use anchor_lang::{prelude::*,solana_program::{entrypoint,entrypoint::ProgramResult}};
entrypoint!(process);
declare_id!("3qbR1eZRqXUWroWKKYhbDmR3FfqTHfqSU8zZSxtANzYh");
#[derive(Accounts)]
struct Run<'info>{
 /// CHECK: signer, owner and exact packed length checked before use
 #[account(mut,signer,owner=crate::ID)]
 state:UncheckedAccount<'info>
}
include!("common.rs");
fn process<'a>(pid:&Pubkey,accounts:&'a [AccountInfo<'a>],d:&[u8])->ProgramResult{
 if d.len()!=ARGS || accounts.len()!=1 || accounts[0].data_len()!=STATE{return Err(ProgramError::Custom(1))}
 let mut rem=accounts;
 let ctx=Run::try_accounts(pid,&mut rem,d,&mut RunBumps::default(),&mut Default::default())?;
 let mut data=ctx.state.try_borrow_mut_data()?;
 transition(&mut data,d).map_err(ProgramError::Custom)
}
