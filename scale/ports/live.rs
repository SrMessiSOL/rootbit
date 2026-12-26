use solana_account_info::AccountInfo;
use solana_cpi::invoke_signed;
use solana_instruction::{AccountMeta, Instruction};
use solana_program_error::ProgramError;
use solana_pubkey::Pubkey;
solana_program_entrypoint::entrypoint!(process);
fn get(b: &[u8], i: usize) -> u64 {
    u64::from_le_bytes(b[i..i + 8].try_into().unwrap())
}
fn process<'a>(
    pid: &Pubkey,
    accounts: &'a [AccountInfo<'a>],
    d: &[u8],
) -> Result<(), ProgramError> {
    if matches!(d.first(), Some(2 | 3)) {
        return liquidity(pid, accounts, d);
    }
    let [pool, authority, trader, src, left, right, dst, token] = accounts else {
        return Err(ProgramError::InvalidArgument);
    };
    // VALIDATE_ACCOUNTS
    let bad = ProgramError::InvalidAccountData;
    if d.first() != Some(&1) {
        return Err(bad);
    }
    let d = &d[1..];
    if d.len() != 17
        || pool.owner != pid
        || !trader.is_signer
        || !token.executable
        || token.key.to_bytes() != TOKEN
    {
        return Err(bad);
    }
    for (i, k) in accounts.iter().enumerate() {
        if accounts[..i].iter().any(|a| a.key == k.key) {
            return Err(bad);
        }
    }
    let (key, bump) = Pubkey::find_program_address(&[pool.key.as_ref()], pid);
    let p = pool.try_borrow_data()?;
    if key != *authority.key
        || p.len() != 324
        || p[..3] != [1, 1, bump]
        || p[291] != 0
        || p[3..35] != TOKEN
        || get(&p, 243) != 0
    {
        return Err(bad);
    }
    let reverse = p[35..67] == right.key.to_bytes();
    if d[16] != reverse as u8 {
        return Err(bad);
    }
    let (a, b) = if reverse {
        (right, left)
    } else {
        (left, right)
    };
    if p[35..67] != a.key.to_bytes() || p[67..99] != b.key.to_bytes() {
        return Err(bad);
    }
    let check = |k: &AccountInfo, m: usize, owner: Option<&Pubkey>| -> Result<u64, ProgramError> {
        let v = k.try_borrow_data()?;
        if !k.is_writable
            || k.owner != token.key
            || v.len() != 165
            || v[108] != 1
            || v[..32] != p[m..m + 32]
            || owner.is_some_and(|z| v[32..64] != z.to_bytes())
        {
            return Err(ProgramError::InvalidAccountData);
        }
        Ok(get(&v, 64))
    };
    let (i, j) = if reverse { (163, 131) } else { (131, 163) };
    check(src, i, Some(trader.key))?;
    let x = check(left, i, Some(authority.key))? as u128;
    let y = check(right, j, Some(authority.key))? as u128;
    let bal = check(dst, j, None)?;
    let q = get(d, 0) as u128;
    let (n, t) = (get(&p, 227) as u128, get(&p, 235) as u128);
    if q == 0 || x == 0 || y == 0 || (n > 0 && n >= t) {
        return Err(ProgramError::Custom(6000));
    }
    let fee = calculate_fee(q, n, t).unwrap();
    if fee >= q {
        return Err(ProgramError::Custom(6001));
    }
    let result = swap(q - fee, x, y).ok_or(ProgramError::Custom(6002))?;
    let paid = result.destination_amount_swapped as u64;
    let used = (result.source_amount_swapped + fee) as u64;
    if paid < get(d, 8) {
        return Err(ProgramError::Custom(6003));
    }
    if bal.checked_add(paid).is_none() || x + used as u128 > u64::MAX as u128 {
        return Err(ProgramError::Custom(6004));
    }
    drop(p);
    let send = |from: &AccountInfo<'a>,
                to: &AccountInfo<'a>,
                who: &AccountInfo<'a>,
                amount: u64,
                seeds: &[&[&[u8]]]| {
        let mut data = vec![3];
        data.extend(amount.to_le_bytes());
        let ix = Instruction {
            program_id: *token.key,
            data,
            accounts: vec![
                AccountMeta::new(*from.key, false),
                AccountMeta::new(*to.key, false),
                AccountMeta::new_readonly(*who.key, true),
            ],
        };
        invoke_signed(
            &ix,
            &[from.clone(), to.clone(), who.clone(), token.clone()],
            seeds,
        )
    };
    send(src, left, trader, used, &[])?;
    send(
        right,
        dst,
        authority,
        paid,
        &[&[pool.key.as_ref(), &[bump]]],
    )
}
fn liquidity<'a>(
    pid: &Pubkey,
    accounts: &'a [AccountInfo<'a>],
    d: &[u8],
) -> Result<(), ProgramError> {
    let [pool, authority, trader, ua, ub, left, right, shares, mint, token] = accounts else {
        return Err(ProgramError::InvalidArgument);
    };
    // VALIDATE_ACCOUNTS
    let bad = ProgramError::InvalidAccountData;
    if d.len() != 25
        || pool.owner != pid
        || !trader.is_signer
        || !token.executable
        || token.key.to_bytes() != TOKEN
    {
        return Err(bad);
    }
    for (i, k) in accounts.iter().enumerate() {
        if accounts[..i].iter().any(|a| a.key == k.key) {
            return Err(bad);
        }
    }
    let (key, bump) = Pubkey::find_program_address(&[pool.key.as_ref()], pid);
    let p = pool.try_borrow_data()?;
    if key != *authority.key
        || p.len() != 324
        || p[..3] != [1, 1, bump]
        || p[291] != 0
        || p[3..35] != TOKEN
        || get(&p, 259) != 0
        || p[35..67] != left.key.to_bytes()
        || p[67..99] != right.key.to_bytes()
        || p[99..131] != mint.key.to_bytes()
    {
        return Err(bad);
    }
    let check = |k: &AccountInfo, m: usize, owner: &Pubkey| -> Result<u64, ProgramError> {
        let v = k.try_borrow_data()?;
        if !k.is_writable
            || k.owner != token.key
            || v.len() != 165
            || v[108] != 1
            || v[..32] != p[m..m + 32]
            || v[32..64] != owner.to_bytes()
        {
            return Err(ProgramError::InvalidAccountData);
        }
        Ok(get(&v, 64))
    };
    let a = check(ua, 131, trader.key)?;
    let b = check(ub, 163, trader.key)?;
    let x = check(left, 131, authority.key)?;
    let y = check(right, 163, authority.key)?;
    let h = check(shares, 99, trader.key)?;
    let m = mint.try_borrow_data()?;
    if !mint.is_writable
        || mint.owner != token.key
        || m.len() != 82
        || m[..4] != [1, 0, 0, 0]
        || m[4..36] != authority.key.to_bytes()
        || m[45] != 1
    {
        return Err(bad);
    }
    let s = get(&m, 36);
    let q = get(d, 1);
    if q == 0 || s == 0 {
        return Err(bad);
    }
    let deposit = d[0] == 2;
    let amounts = pool_tokens_to_trading_tokens(
        q as u128,
        s as u128,
        x as u128,
        y as u128,
        if deposit {
            RoundDirection::Ceiling
        } else {
            RoundDirection::Floor
        },
    )
    .ok_or(ProgramError::InvalidArgument)?;
    let l = u64::try_from(amounts.token_a_amount).map_err(|_| ProgramError::InvalidArgument)?;
    let r = u64::try_from(amounts.token_b_amount).map_err(|_| ProgramError::InvalidArgument)?;
    if l == 0 || r == 0 {
        return Err(ProgramError::Custom(6010));
    }
    let (ba, bb) = (get(d, 9), get(d, 17));
    if if deposit {
        l > ba || r > bb
    } else {
        l < ba || r < bb
    } {
        return Err(ProgramError::Custom(6003));
    }
    if if deposit {
        s > u64::MAX - q || x > u64::MAX - l || y > u64::MAX - r || h > u64::MAX - q
    } else {
        s < q || a > u64::MAX - l || b > u64::MAX - r
    } {
        return Err(bad);
    }
    drop(m);
    drop(p);
    let send = |tag: u8,
                from: &AccountInfo<'a>,
                to: &AccountInfo<'a>,
                who: &AccountInfo<'a>,
                amount: u64,
                seeds: &[&[&[u8]]]| {
        let mut data = vec![tag];
        data.extend(amount.to_le_bytes());
        let ix = Instruction {
            program_id: *token.key,
            data,
            accounts: vec![
                AccountMeta::new(*from.key, false),
                AccountMeta::new(*to.key, false),
                AccountMeta::new_readonly(*who.key, true),
            ],
        };
        invoke_signed(
            &ix,
            &[from.clone(), to.clone(), who.clone(), token.clone()],
            seeds,
        )
    };
    let bump_bytes = [bump];
    let seeds: &[&[&[u8]]] = &[&[pool.key.as_ref(), &bump_bytes]];
    if deposit {
        send(3, ua, left, trader, l, &[])?;
        send(3, ub, right, trader, r, &[])?;
        send(7, mint, shares, authority, q, seeds)
    } else {
        send(8, shares, mint, trader, q, &[])?;
        send(3, left, ua, authority, l, seeds)?;
        send(3, right, ub, authority, r, seeds)
    }
}
