#![no_std]
#![no_main]

// Direct sBPFv3 implementation of the reserve ledger. No allocator, SDK,
// external calls, or floating-point arithmetic. The VM supplies an aligned,
// structurally valid loader buffer and rolls back all writes on failure.
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {}
}

const ARITH: u64 = 11;
const WAD: u64 = 1_000_000_000_000_000_000;
const SQUARED: u128 = (WAD as u128) * (WAD as u128);
const PAR: Pair = Pair(WAD, 0);
const WAD2: Pair = Pair(SQUARED as u64, (SQUARED >> 64) as u64);

// Limbs are least significant first. Only the constant WAD² uses Rust u128.
#[derive(Clone, Copy)]
struct Pair(u64, u64);

#[derive(Clone, Copy)]
struct Wide(u64, u64, u64);

// Each intermediate is bounded by (2^32 - 1)^2 + 2*(2^32 - 1).
#[inline(always)]
fn product(a: u64, b: u64) -> Pair {
    const MASK: u64 = 0xffff_ffff;
    let (a0, a1) = (a & MASK, a >> 32);
    let (b0, b1) = (b & MASK, b >> 32);
    let lo = a0 * b0;
    let t = a1 * b0 + (lo >> 32);
    let m = a0 * b1 + (t & MASK);
    Pair((lo & MASK) | (m << 32), a1 * b1 + (t >> 32) + (m >> 32))
}

#[inline(always)]
fn multiply(x: u64, y: Pair) -> Wide {
    let Pair(lo, carry) = product(x, y.0);
    let Pair(mid, hi) = product(x, y.1);
    let (mid, overflow) = mid.overflowing_add(carry);
    // The high limb of a 64×64 product is at most 2^64 - 2.
    Wide(lo, mid, hi + overflow as u64)
}

#[inline(always)]
fn sum(a: Pair, b: Pair) -> Wide {
    let (lo, carry) = a.0.overflowing_add(b.0);
    let (mid, c1) = a.1.overflowing_add(b.1);
    let (mid, c2) = mid.overflowing_add(carry as u64);
    Wide(lo, mid, (c1 || c2) as u64)
}

#[inline(always)]
fn at_least(x: Wide, y: Wide) -> bool {
    x.2 > y.2 || (x.2 == y.2 && (x.1 > y.1 || (x.1 == y.1 && x.0 >= y.0)))
}

// Consume a dividend limb from the high bit down. Each round starts with
// r < den <= 2^129 - 2, so the trial remainder fits in 130 bits. One
// subtraction suffices. Bits shifted out of the limb are replaced by the
// quotient bits, including leading zeroes.
#[inline(always)]
fn divide_limb(mut r: Wide, mut limb: u64, den: Wide) -> (Wide, u64) {
    let mut bits = 64u64;
    while bits != 0 {
        r = Wide((r.0 << 1) | (limb >> 63),
                 (r.1 << 1) | (r.0 >> 63),
                 (r.2 << 1) | (r.1 >> 63));
        limb <<= 1;
        if at_least(r, den) {
            let (lo, borrow) = r.0.overflowing_sub(den.0);
            let (mid, b1) = r.1.overflowing_sub(den.1);
            let (mid, b2) = mid.overflowing_sub(borrow as u64);
            r = Wide(lo, mid, r.2 - den.2 - (b1 || b2) as u64);
            limb |= 1;
        }
        bits -= 1;
    }
    (r, limb)
}

// Exact floor of the full 192-bit product divided by the full denominator.
// Reject zero division and quotients that cannot be represented by u128.
#[inline(always)]
fn quote(x: u64, y: Pair, den: Wide) -> Result<Pair, u64> {
    let n = multiply(x, y);
    // floor(n / den) fits iff (n >> 128) < den. Also excludes den = 0.
    if (den.2 | den.1) == 0 && n.2 >= den.0 {
        return Err(ARITH);
    }
    if (n.2 | n.1 | den.2 | den.1) == 0 {
        return Ok(Pair(n.0 / den.0, 0));
    }
    let upper = Wide(n.1, n.2, 0);
    let (remainder, high) = if at_least(upper, den) {
        divide_limb(Wide(n.2, 0, 0), n.1, den)
    } else {
        (upper, 0)
    };
    let (_, low) = divide_limb(remainder, n.0, den);
    Ok(Pair(low, high))
}

#[inline(always)]
unsafe fn word(p: *const u8, off: usize) -> u64 {
    u64::from_le(p.add(off).cast::<u64>().read())
}

#[inline(always)]
unsafe fn packed(p: *const u8, off: usize) -> u64 {
    u64::from_le(p.add(off).cast::<u64>().read_unaligned())
}

#[inline(always)]
unsafe fn put(p: *mut u8, off: usize, x: u64) {
    p.add(off).cast::<u64>().write(x.to_le());
}

// Account keys and owners are aligned. The program ID after the packed
// instruction is not necessarily aligned.
#[inline(always)]
unsafe fn same_key(a: *const u8, b: *const u8) -> bool {
    word(a, 0) == packed(b, 0) && word(a, 8) == packed(b, 8)
        && word(a, 16) == packed(b, 16) && word(a, 24) == packed(b, 24)
}

#[inline(always)]
unsafe fn next_record(p: *mut u8) -> *mut u8 {
    // A duplicate has only one word. A full record has an 88-byte header,
    // the padded account data, 10 KiB growth space, and the rent epoch.
    let stride = if *p == 255 {
        10336 + ((word(p, 80) as usize + 7) & !7usize)
    } else {
        8
    };
    p.wrapping_add(stride)
}

#[inline(always)]
unsafe fn ledger(input: *mut u8) -> Result<(), u64> {
    // Decode the selector and exact payload size before role validation.
    // As in the bundled handler, only arity > 255 precedes that decoding.
    let count = word(input, 0);
    if count > 255 { return Err(1); }
    let pool = input.add(8);
    let book = if count >= 1 { next_record(pool) } else { pool };
    let actor = if count >= 2 { next_record(book) } else { book };
    let mut length = actor;
    let mut i = 2u64;
    while i < count {
        length = next_record(length);
        i += 1;
    }
    if word(length, 0) != 34 || *length.add(8) != 0 { return Err(8); }
    if count != 3 { return Err(1); }
    if *pool != 255 { return Err(2); }
    if *pool.add(2) != 1 { return Err(4); }
    if word(pool, 80) != 48 { return Err(6); }
    if *book != 255 { return Err(2); }
    if *book.add(2) != 1 { return Err(4); }
    let book_len = word(book, 80);
    if book_len < 64 { return Err(6); }
    if *actor != 255 { return Err(2); }
    if *actor.add(1) != 1 { return Err(3); }
    let ix = length.add(8);
    let program = ix.add(34);
    if !same_key(pool.add(40), program) || !same_key(book.add(40), program) {
        return Err(9);
    }

    let reserve = pool.add(88);
    let header = book.add(88);
    let revision = word(reserve, 0);
    if revision != packed(ix, 1) { return Err(6460); }
    if !same_key(header, pool.add(8)) { return Err(6461); }
    if !same_key(header.add(32), actor.add(8)) { return Err(6462); }
    let op = *ix.add(9);
    if op > 1 { return Err(6463); }
    let amount = packed(ix, 18);
    if amount == 0 { return Err(6464); }

    let available = word(reserve, 8);
    let debt = Pair(word(reserve, 16), word(reserve, 24));
    let supply = word(reserve, 32);
    let total = sum(product(available, WAD), debt);
    let empty = (total.0 | total.1 | total.2) == 0;
    if (supply == 0) != empty { return Err(6465); }
    let rate = if supply == 0 { PAR } else { quote(supply, WAD2, total)? };
    if (rate.0 | rate.1) == 0 { return Err(6466); }
    let out = if op == 0 {
        quote(amount, rate, Wide(WAD, 0, 0))?
    } else {
        quote(amount, PAR, Wide(rate.0, rate.1, 0))?
    };
    if out.1 != 0 { return Err(ARITH); }
    let output = out.0;
    if output == 0 { return Err(6467); }

    // The selected position must exist in a whole number of records.
    // The capacity test also bounds the byte multiplication and addition.
    let tail = book_len - 64;
    let index = packed(ix, 10);
    if tail % 24 != 0 || index >= tail / 24 { return Err(13); }
    let item = header.add(64 + index as usize * 24);
    let cash = word(item, 0);
    let shares = word(item, 8);
    if op == 0 {
        if cash < amount { return Err(6468); }
        let next_shares = shares.checked_add(output).ok_or(ARITH)?;
        put(item, 0, cash - amount);
        put(item, 8, next_shares);
        put(reserve, 8, available.checked_add(amount).ok_or(ARITH)?);
        put(reserve, 32, supply.checked_add(output).ok_or(ARITH)?);
    } else {
        if shares < amount { return Err(6469); }
        let next_cash = cash.checked_add(output).ok_or(ARITH)?;
        put(item, 0, next_cash);
        put(item, 8, shares - amount);
        if available < output { return Err(6470); }
        put(reserve, 8, available - output);
        let remaining = supply.checked_sub(amount).ok_or(ARITH)?;
        put(reserve, 32, remaining);
        if remaining == 0 && (debt.0 | debt.1) != 0 { return Err(6472); }
    }
    if output < packed(ix, 26) { return Err(6471); }
    put(reserve, 0, revision.checked_add(1).ok_or(ARITH)?);
    Ok(())
}

#[no_mangle]
pub unsafe extern "C" fn entrypoint(input: *mut u8) -> u64 {
    match ledger(input) {
        Ok(()) => 0,
        Err(code) => code,
    }
}
