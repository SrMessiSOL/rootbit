mod checked {
    use anchor_lang::prelude::*;
    #[derive(Accounts)]
    pub struct Trade<'info> {
        pub pool: UncheckedAccount<'info>,
        pub authority: UncheckedAccount<'info>,
        pub trader: Signer<'info>,
        #[account(mut)]
        pub source: UncheckedAccount<'info>,
        #[account(mut)]
        pub left: UncheckedAccount<'info>,
        #[account(mut)]
        pub right: UncheckedAccount<'info>,
        #[account(mut)]
        pub dest: UncheckedAccount<'info>,
        #[account(executable)]
        pub token: UncheckedAccount<'info>,
    }
    #[derive(Accounts)]
    pub struct Liquidity<'info> {
        pub pool: UncheckedAccount<'info>,
        pub authority: UncheckedAccount<'info>,
        pub trader: Signer<'info>,
        #[account(mut)]
        pub ua: UncheckedAccount<'info>,
        #[account(mut)]
        pub ub: UncheckedAccount<'info>,
        #[account(mut)]
        pub left: UncheckedAccount<'info>,
        #[account(mut)]
        pub right: UncheckedAccount<'info>,
        #[account(mut)]
        pub shares: UncheckedAccount<'info>,
        #[account(mut)]
        pub mint: UncheckedAccount<'info>,
        #[account(executable)]
        pub token: UncheckedAccount<'info>,
    }
    pub fn validate<'a>(pid: &Pubkey, mut accounts: &'a [AccountInfo<'a>], d: &[u8]) -> Result<()> {
        if accounts.len() == 10 {
            Liquidity::try_accounts(
                pid,
                &mut accounts,
                d,
                &mut LiquidityBumps::default(),
                &mut Default::default(),
            )?;
            return Ok(());
        }
        Trade::try_accounts(
            pid,
            &mut accounts,
            d,
            &mut TradeBumps::default(),
            &mut Default::default(),
        )?;
        Ok(())
    }
}
