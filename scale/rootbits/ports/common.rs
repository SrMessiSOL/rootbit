include!("constants.rs");

type Checked<T> = std::result::Result<T, ProgramError>;

#[inline(always)]
fn check(ok: bool, code: u32) -> ProgramResult {
    if ok { Ok(()) } else { Err(ProgramError::Custom(code)) }
}

fn process<'a>(pid: &Pubkey, a: &'a [AccountInfo<'a>], data: &[u8]) -> ProgramResult {
    let (count, width) = match data.first() {
        Some(0) => (13, 2),
        Some(2) => (8, 2),
        Some(5) => (3, 1),
        _ => return Err(ProgramError::Custom(8)),
    };
    check(a.len() == count, 1)?;
    check(data.len() == width, 8)?;
    // Only Core's three optional placeholders may repeat an account.
    for (i, info) in a.iter().enumerate() {
        if data[0] == 0 && (7..=9).contains(&i) {
            check(info.key == a[5].key, 2)?;
        } else {
            check(!a[..i].iter().any(|prev| prev.key == info.key), 2)?;
        }
    }
    let bump = validate(pid, a, data)?;
    match data[0] {
        0 => mint(a, data[1], bump),
        2 => payment(a, data[1]),
        _ => initialize(a, bump),
    }
}

fn validate_native(pid: &Pubkey, a: &[AccountInfo], op: u8) -> Checked<u8> {
    check(a[0].is_signer, 3)?;
    check(a[0].is_writable, 4)?;
    if op == 0 {
        check(a[1].is_signer, 3)?;
        check(a[1].is_writable && a[2].is_writable, 4)?;
        check(a[3].key == &AUTHORITY && a[4].key == &TEAM, 5)?;
        check(a[5].key == &CORE && a[5].executable, 5)?;
        check(a[6].key == &SYSTEM && a[6].executable, 5)?;
        check(a[10].key == &TXLOG && a[11].key == &TREASURY && a[12].key == &CONTROL, 5)?;
        let seeds = &[SEED, a[2].key.as_ref(), a[4].key.as_ref(), LEFT, RIGHT];
        let (key, bump) = Pubkey::find_program_address(seeds, pid);
        check(a[3].key == &key, 10)?;
        return Ok(bump);
    }
    check(a[1].is_writable, 4)?;
    let counter = if op == 2 {
        check(a[1].owner == &TOKEN, 7)?;
        check(a[2].key == &CURRENCY, 5)?;
        check(a[3].is_writable, 4)?;
        check(a[3].owner == &TOKEN, 7)?;
        check(a[4].key == &TREASURY, 5)?;
        check(a[5].key == &TOKEN && a[5].executable, 5)?;
        check(a[6].key == &TXLOG, 5)?;
        check(a[7].is_writable, 4)?;
        check(a[7].owner == pid, 9)?;
        &a[7]
    } else {
        check(a[2].key == &SYSTEM && a[2].executable, 5)?;
        &a[1]
    };
    let (key, bump) = Pubkey::find_program_address(&[LIMIT, a[0].key.as_ref()], pid);
    check(counter.key == &key, 10)?;
    if op == 2 {
        let seeds = &[a[4].key.as_ref(), a[5].key.as_ref(), a[2].key.as_ref()];
        check(a[3].key == &Pubkey::find_program_address(seeds, &ATA).0, 10)?;
    }
    Ok(bump)
}

// Borrow the real Instructions sysvar. All offsets are u16 on the wire.
// Check lengths before indexing; don't deserialize unrelated instructions.
fn read16(bytes: &[u8], at: usize) -> Checked<usize> {
    let raw = bytes.get(at..at + 2).ok_or(ProgramError::Custom(6130))?;
    Ok(u16::from_le_bytes([raw[0], raw[1]]) as usize)
}

fn position(log: &[u8]) -> Checked<(usize, usize)> {
    check(log.len() >= 4, 6130)?;
    let at = read16(log, log.len() - 2)?;
    let count = read16(log, 0)?;
    check(at < count, 6130)?;
    Ok((at, count))
}

fn inspect(
    log: &[u8], at: usize, tag: u8, buyer: &Pubkey, asset: Option<&Pubkey>,
) -> Checked<u8> {
    let offset = read16(log, 2 + 2 * at)?;
    let n = if tag == 0 { 13 } else { 8 };
    check(read16(log, offset)? == n, 6140)?;
    let program = 2 + 33 * n;
    let ix = log.get(offset..offset + program + 36).ok_or(ProgramError::Custom(6144))?;
    check(&ix[3..35] == buyer.as_ref(), 6142)?;
    check(&ix[program..program + 32] == PROGRAM.as_ref(), 6141)?;
    check(read16(ix, program + 32)? == 2, 6144)?;
    check(ix[program + 34] == tag, 6145)?;
    if tag == 0 {
        check(&ix[69..101] == COLLECTION.as_ref(), 6146)?;
        if let Some(key) = asset {
            check(&ix[36..68] == key.as_ref(), 6143)?;
        }
    }
    Ok(ix[program + 35])
}

#[inline(never)]
fn initialize(a: &[AccountInfo], bump: u8) -> ProgramResult {
    check(a[1].owner == a[2].key, 6182)?;
    check(a[1].data_is_empty(), 6183)?;
    let topup = Rent::get()?.minimum_balance(1).saturating_sub(a[1].lamports());
    let mut data = Vec::with_capacity(52);
    data.extend_from_slice(&13u32.to_le_bytes()); // CreateAccountAllowPrefund
    data.extend_from_slice(&topup.to_le_bytes());
    data.extend_from_slice(&1u64.to_le_bytes());
    data.extend_from_slice(PROGRAM.as_ref());
    let instruction = Instruction {
        program_id: SYSTEM,
        accounts: vec![AccountMeta::new(*a[1].key, true), AccountMeta::new(*a[0].key, true)],
        data,
    };
    let seeds: &[&[u8]] = &[LIMIT, a[0].key.as_ref(), &[bump]];
    invoke_signed(&instruction, &[a[1].clone(), a[0].clone(), a[2].clone()], &[seeds])
}

fn token_layout(bytes: &[u8]) -> ProgramResult {
    check(bytes.len() >= 165 && bytes.len() != 355 && bytes[108] == 1, 7)?;
    check(bytes.len() == 165 || bytes[165] == 2, 7)
}

#[inline(never)]
fn payment(a: &[AccountInfo], quantity: u8) -> ProgramResult {
    let total = u64::from(quantity) * 100_000_000_000;
    {
        let source = a[1].try_borrow_data()?;
        let destination = a[3].try_borrow_data()?;
        token_layout(&source)?;
        token_layout(&destination)?;
        check(a[7].data_len() == 1, 6)?;
        let log = a[6].try_borrow_data()?;
        let (at, count) = position(&log)?;
        check((1..=8).contains(&quantity), 6184)?;
        check(at + (quantity as usize) < count, 6130)?;
        check(inspect(&log, at, 2, a[0].key, None)? == quantity, 6185)?;
        for distance in 1..=quantity {
            let tag = inspect(&log, at + distance as usize, 0, a[0].key, None)?;
            check(tag == distance, 6186)?;
        }
        check(a[0].key != a[4].key, 6147)?;
        check(a[1].key != a[3].key, 6148)?;
        check(&source[32..64] == a[0].key.as_ref(), 6114)?;
        check(&source[..32] == a[2].key.as_ref(), 6115)?;
        check(&destination[..32] == a[2].key.as_ref(), 6116)?;
        check(&destination[32..64] == a[4].key.as_ref(), 6117)?;
        let balance = u64::from_le_bytes(source[64..72].try_into().unwrap());
        check(balance >= total, 6118)?;
        let mut purchases = a[7].try_borrow_mut_data()?;
        check(purchases[0] <= 8 - quantity, 6180)?;
        purchases[0] += quantity;
    }
    let mut data = Vec::with_capacity(10);
    data.push(12); // TransferChecked
    data.extend_from_slice(&total.to_le_bytes());
    data.push(6);
    let instruction = Instruction {
        program_id: TOKEN,
        accounts: vec![
            AccountMeta::new(*a[1].key, false),
            AccountMeta::new_readonly(*a[2].key, false),
            AccountMeta::new(*a[3].key, false),
            AccountMeta::new_readonly(*a[0].key, true),
        ],
        data,
    };
    invoke_signed(&instruction, &[
        a[1].clone(), a[2].clone(), a[3].clone(), a[0].clone(), a[5].clone(),
    ], &[])
}

#[inline(never)]
fn mint(a: &[AccountInfo], distance: u8, bump: u8) -> ProgramResult {
    let sold = {
        let collection = a[2].try_borrow_data()?;
        check(collection.len() >= 272, 6)?;
        check(a[2].owner == a[5].key, 6101)?;
        check(collection.len() == 272, 6102)?;
        check(collection[0] == 5, 6103)?;
        check(&collection[1..33] == a[3].key.as_ref(), 6104)?;
        check(&collection[33..95] == LABEL, 6105)?;
        check(&collection[103..272] == PLUGINS, 6107)?;
        let sold = u32::from_le_bytes(collection[95..99].try_into().unwrap());
        let size = u32::from_le_bytes(collection[99..103].try_into().unwrap());
        check(size <= sold, 6108)?;

        let control = a[12].try_borrow_data()?;
        check(a[12].owner == &PROGRAM && control.len() == 34, 6156)?;
        check(control[0] == 1, 6157)?;
        check(control[1] == 0, 6160)?;
        check(sold < 1024, 6112)?;
        check(&collection[119..151] == a[11].key.as_ref(), 6113)?;

        let log = a[10].try_borrow_data()?;
        let (at, _) = position(&log)?;
        check((1..=8).contains(&distance), 6186)?;
        check(at >= distance as usize, 6131)?;
        let quantity = inspect(&log, at - distance as usize, 2, a[0].key, None)?;
        check(quantity >= distance && quantity <= 8, 6185)?;
        check(inspect(&log, at, 0, a[0].key, Some(a[1].key))? == distance, 6186)?;
        check(a[1].data_is_empty(), 6119)?;
        sold as usize
    };

    let alphabet = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ012345";
    let mut data = Vec::with_capacity(71);
    data.extend_from_slice(CREATE_PREFIX);
    data.extend_from_slice(&[alphabet[sold / 32], alphabet[sold % 32], 0, 0]);
    let instruction = Instruction {
        program_id: CORE,
        accounts: vec![
            AccountMeta::new(*a[1].key, true),
            AccountMeta::new(*a[2].key, false),
            AccountMeta::new_readonly(*a[3].key, true),
            AccountMeta::new(*a[0].key, true),
            AccountMeta::new_readonly(*a[7].key, false),
            AccountMeta::new_readonly(*a[8].key, false),
            AccountMeta::new_readonly(*a[6].key, false),
            AccountMeta::new_readonly(*a[9].key, false),
        ],
        data,
    };
    let seeds: &[&[u8]] = &[SEED, a[2].key.as_ref(), a[4].key.as_ref(), LEFT, RIGHT, &[bump]];
    invoke_signed(&instruction, &[
        a[1].clone(), a[2].clone(), a[3].clone(), a[0].clone(), a[5].clone(), a[6].clone(),
    ], &[seeds])
}
