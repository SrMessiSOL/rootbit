declare_id!("11111111111111111111111111111112");
pub fn set_data(ctx: Context<SetData>, data: u64) -> Result<()> {
    let puppet = &mut ctx.accounts.puppet;
    puppet.data = data;
    Ok(())
}
#[derive(Accounts)]
pub struct SetData<'info> {
    #[account(mut)]
    pub puppet: Account<'info, Data>,
}
#[account]
pub struct Data {
    pub data: u64,
}
