#![no_std]
use pinocchio::{
    account_info::AccountInfo as A,
    cpi::invoke_signed,
    instruction::{AccountMeta as M, Instruction, Seed, Signer},
    program_error::ProgramError as E,
    pubkey::{find_program_address, Pubkey},
    ProgramResult,
};
pinocchio::program_entrypoint!(process);
pinocchio::no_allocator!();
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { pinocchio::syscalls::abort() }
}
const TOKEN: Pubkey = [
    6, 221, 246, 225, 238, 117, 143, 222, 24, 66, 93, 188, 228, 108, 205, 218, 182, 26, 252, 77,
    131, 185, 13, 39, 254, 189, 249, 40, 216, 161, 139, 252,
];
const CLOCK: Pubkey = [
    6, 167, 213, 23, 24, 199, 116, 201, 40, 86, 99, 152, 105, 29, 94, 182, 139, 94, 184, 163, 155,
    75, 109, 92, 115, 85, 91, 33, 0, 0, 0, 0,
];
macro_rules! check {
    ($c:expr) => {
        if !($c) {
            return Err(E::InvalidArgument);
        }
    };
}
fn get(d: &[u8], i: usize) -> u64 {
    u64::from_le_bytes(d[i..i + 8].try_into().unwrap())
}
fn put(d: &mut [u8], i: usize, v: u64) {
    d[i..i + 8].copy_from_slice(&v.to_le_bytes())
}
fn process(id: &Pubkey, a: &[A], data: &[u8]) -> ProgramResult {
    let [w, p, u, v, r, h, c, s] = a else {
        return Err(E::InvalidArgument);
    };
    check!(
        data.len() == 10
            && w.is_signer()
            && p.is_writable()
            && p.is_owned_by(id)
            && p.data_len() == 1928
            && s.key() == &TOKEN
            && s.executable()
            && c.key() == &CLOCK
    );
    for (i, x) in a.iter().enumerate() {
        for y in &a[..i] {
            check!(x.key() != y.key());
        }
    }
    let (key, bump) = find_program_address(&[b"stake", p.key()], id);
    check!(&key == h.key());
    let mut mint = [0u8; 32];
    for (i, x) in [u, v, r].iter().enumerate() {
        check!(
            x.is_writable()
                && x.is_owned_by(&TOKEN)
                && (x.data_len() == 165 || x.data_len() == 170)
        );
        let d = x.try_borrow_data()?;
        if d.len() == 170 {
            check!(d[165] == 2);
        }
        if i == 0 {
            mint.copy_from_slice(&d[..32]);
        }
        check!(
            d[108] == 1 && d[..32] == mint && &d[32..64] == if i == 0 { w.key() } else { h.key() }
        );
    }
    let now = get(&c.try_borrow_data()?, 32);
    let op = data[0];
    let i = data[1] as usize;
    let qty = get(data, 2);
    check!(i < 32);
    let mut db = p.try_borrow_mut_data()?;
    let d = &mut db[..];
    let start = get(d, 96);
    if op == 0 {
        check!(p.is_signer() && start == 0 && now > 0 && now < 4102444800 && qty <= 1);
        check!(get(&r.try_borrow_data()?, 64) >= if qty == 0 { 500000000 } else { 5000000000 });
        d[..32].copy_from_slice(w.key());
        d[32..64].copy_from_slice(v.key());
        d[64..96].copy_from_slice(r.key());
        put(d, 96, now);
        put(d, 128, qty);
        return Ok(());
    }
    check!(start > 0 && now >= start && &d[32..64] == v.key() && &d[64..96] == r.key());
    if op == 4 {
        check!(&d[..32] == w.key() && qty <= 1);
        put(d, 120, qty);
        return Ok(());
    }
    let n = get(d, 112) as usize;
    check!(op <= 3 && i <= n);
    let k = 136 + 32 * i;
    if i == n {
        check!(op == 1);
        for j in 0..i {
            check!(&d[136 + j * 32..168 + j * 32] != w.key());
        }
        put(d, 112, n as u64 + 1);
        d[k..k + 32].copy_from_slice(w.key());
    }
    check!(&d[k..k + 32] == w.key());
    let (dur, wcap, gcap) = if get(d, 128) == 1 {
        (1209600, 10000000000, 250000000000)
    } else {
        (604800, 5000000000, 50000000000)
    };
    let bi = 1160 + i * 8;
    let t = bi + 256;
    let ci = t + 256;
    let bal = get(d, bi);
    let total = get(d, 104);
    let until = now.min(start + dur);
    let credit = get(d, ci) + bal * (until - get(d, t));
    put(d, t, until);
    put(d, ci, credit);
    let (from, to, auth, value) = if op == 1 {
        check!(
            get(d, 120) == 0
                && now < start + dur
                && qty > 0
                && qty <= wcap - bal
                && qty <= gcap - total
        );
        put(d, 104, total + qty);
        put(d, bi, bal + qty);
        (u, v, w, qty)
    } else if op == 2 {
        check!(qty > 0 && qty <= bal);
        put(d, 104, total - qty);
        put(d, bi, bal - qty);
        (v, u, h, qty)
    } else {
        let pay = credit / 60480000;
        check!(pay > 0);
        put(d, ci, credit % 60480000);
        (r, u, h, pay)
    };
    drop(db);
    let mut ix = [3u8; 9];
    ix[1..].copy_from_slice(&value.to_le_bytes());
    let metas = [
        M::writable(from.key()),
        M::writable(to.key()),
        M::readonly_signer(auth.key()),
    ];
    let b = [bump];
    let seeds = [Seed::from(b"stake"), Seed::from(p.key()), Seed::from(&b)];
    let sig = [Signer::from(&seeds)];
    invoke_signed(
        &Instruction {
            program_id: &TOKEN,
            data: &ix,
            accounts: &metas,
        },
        &[from, to, auth],
        if op == 1 { &[] } else { &sig },
    )
}
