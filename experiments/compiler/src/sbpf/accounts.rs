pub(crate) mod contract;
use super::*;
const NEW: i16 = 8;
const PAYER: i16 = NEW + 10336;
const SYSTEM: i16 = PAYER + 10336;
const INFO: i16 = -112;
const META: i16 = -144;
const IX: i16 = -184;
const DATA: i16 = -240;
const RENT: i16 = -272;
const SEED: i16 = -304;
const DESC: i16 = -336;
const FOUND: i16 = -368;
const BUMP: i16 = -376;
const SIGN: i16 = -392;
impl Code {
    fn mov(&mut self, d: u8, s: u8) {
        self.emit(0xbf, d | (s << 4), 0, 0)
    }
    fn imm(&mut self, d: u8, v: i32) {
        self.emit(0xb7, d, 0, v)
    }
    fn ptr(&mut self, d: u8, base: u8, delta: i16) {
        self.mov(d, base);
        self.emit(7, d, 0, delta.into())
    }
    fn save(&mut self, off: i16, r: u8) {
        self.emit(0x7b, 10 | (r << 4), off, 0)
    }
    fn number(&mut self, off: i16, v: i32) {
        self.imm(2, v);
        self.save(off, 2)
    }
    fn address(&mut self, off: i16, base: u8, delta: i16) {
        self.ptr(2, base, delta);
        self.save(off, 2)
    }
    pub(super) fn check_byte(&mut self, base: u8, off: i16, want: u8) {
        self.emit(0x71, 2 | (base << 4), off, 0);
        self.reject(0x55, 2, want.into())
    }
    pub(super) fn check_word(&mut self, base: u8, off: i16, want: i32) {
        self.emit(0x79, 2 | (base << 4), off, 0);
        self.reject(0x55, 2, want)
    }
    fn call_checked(&mut self, hash: u32) {
        self.emit(0x85, 0, 0, hash as i32);
        self.reject(0x55, 0, 0)
    }
    fn pda(&mut self, seed: &[u8]) {
        // r6 holds the loader buffer, r7 the executing program id.
        for (i, &v) in seed.iter().enumerate() {
            self.imm(2, v.into());
            self.emit(0x73, 0x2a, SEED + i as i16, 0)
        }
        self.address(DESC, 10, SEED);
        self.number(DESC + 8, seed.len() as i32);
        self.ptr(1, 10, DESC);
        self.imm(2, 1);
        self.mov(3, 7);
        self.ptr(4, 10, FOUND);
        self.ptr(5, 10, BUMP);
        self.call_checked(0x48504a38);
        for i in [0, 8, 16, 24] {
            self.emit(0x79, 0x62, NEW + 8 + i, 0);
            self.emit(0x79, 0xa3, FOUND + i, 0);
            self.reject(0x5d, 0x32, 0)
        }
        self.address(DESC + 16, 10, BUMP);
        self.number(DESC + 24, 1);
        self.address(SIGN, 10, DESC);
        self.number(SIGN + 8, 2);
    }
    pub(super) fn check_address(&mut self, seed: &[u8], pid: i16, trailing: bool) {
        self.mov(6, 1);
        if !trailing {
            self.ptr(7, 6, pid)
        }
        self.pda(seed);
        self.mov(1, 6)
    }
    fn info(&mut self, index: i16, base: i16) {
        let m = META + 16 * index;
        let a = INFO + 56 * index;
        self.address(m, 6, base + 8);
        self.number(m + 8, 257);
        for (field, off) in [(0, 8), (8, 72), (24, 88), (32, 40)] {
            self.address(a + field, 6, base + off)
        }
        self.emit(0x79, 0x62, base + 80, 0);
        self.save(a + 16, 2);
        self.number(a + 40, -1);
        self.emit(0x61, 0x62, base + 1, 0);
        self.emit(0x57, 2, 0, 0xffffff);
        self.save(a + 48, 2)
    }
    fn rent(&mut self, len: i16) {
        self.ptr(1, 10, RENT);
        self.call_checked(0xbf7188f6);
        // Only accept exact 1.0 and 2.0 thresholds. Multiplication stays in u64.
        self.emit(0x79, 0xa3, RENT + 8, 0);
        self.emit(0x79, 0xa4, RENT, 0);
        self.emit(0x77, 4, 0, 32);
        self.reject(0x55, 4, 0);
        self.emit(0x79, 0xa4, RENT, 0);
        self.imm(2, 0x3ff00000);
        self.emit(0x67, 2, 0, 32);
        self.emit(0x1d, 0x23, 4, 0);
        self.imm(2, 0x40000000);
        self.emit(0x67, 2, 0, 32);
        self.reject(0x5d, 0x23, 0);
        self.emit(0x67, 4, 0, 1);
        self.emit(0x27, 4, 0, i32::from(len) + 128);
        self.emit(0x55, 4, 1, 0);
        self.imm(4, 1);
    }
    fn patch_here(&mut self, pc: usize) {
        let offset = (self.words.len() - pc - 1) as i16;
        self.words[pc][2..4].copy_from_slice(&offset.to_le_bytes());
    }
    fn system_call(&mut self, bytes: i32, count: i32, signed: bool) {
        if count == 2 {
            self.info(0, PAYER);
        }
        self.info(count as i16 - 1, NEW);
        if count == 2 && bytes == 12 {
            self.number(META + 24, 1);
        }
        self.address(IX, 6, SYSTEM + 8);
        self.address(IX + 8, 10, META);
        self.number(IX + 16, count);
        self.address(IX + 24, 10, DATA);
        self.number(IX + 32, bytes);
        self.ptr(1, 10, IX);
        self.ptr(2, 10, INFO);
        self.imm(3, count);
        self.ptr(4, 10, SIGN);
        self.imm(5, i32::from(signed));
        self.call_checked(0xa22b9c85);
    }
    pub(super) fn initializer(&mut self, init: &Init, layout: &Layout, trailing: bool) {
        self.emit(0x79, 0x12, 0, 0);
        let skip = self.words.len();
        self.emit(0x55, 2, 0, 3);
        self.mov(6, 1);
        for base in [NEW, PAYER, SYSTEM] {
            self.check_byte(6, base, 255);
            if base != SYSTEM {
                self.check_byte(6, base + 2, 1);
                self.check_word(6, base + 80, 0);
                self.check_byte(6, base + 3, 0);
                for j in [0, 8, 16, 24] {
                    self.check_word(6, base + 40 + j, 0)
                }
            }
        }
        self.check_byte(6, PAYER + 1, 1);
        if init.seed.is_empty() {
            self.check_byte(6, NEW + 1, 1)
        }
        self.check_byte(6, SYSTEM + 3, 1);
        for j in [0, 8, 16, 24] {
            self.check_word(6, SYSTEM + 8 + j, 0)
        }
        self.emit(0x79, 0x62, SYSTEM + 80, 0);
        self.reject(0x25, 2, 1024);
        self.emit(7, 2, 0, 7);
        self.emit(0x57, 2, 0, -8);
        self.ptr(7, 6, SYSTEM + 10336);
        self.emit(0x0f, 0x27, 0, 0);
        self.emit(0x79, 0x78, 0, 0);
        self.reject(if trailing { 0xa5 } else { 0x55 }, 8, init.tag.len() as i32);
        self.reject(0x25, 8, 10485760);
        for (j, &v) in init.tag.iter().enumerate() {
            self.check_byte(7, 8 + j as i16, v)
        }
        self.emit(7, 7, 0, 8);
        self.emit(0x0f, 0x87, 0, 0);
        if !init.seed.is_empty() {
            self.pda(&init.seed)
        }
        self.rent(layout.size);
        self.mov(8, 4);
        self.emit(0x79, 0x63, NEW + 72, 0);
        let funded = self.words.len();
        self.emit(0x55, 3, 0, 0);
        self.number(DATA, 0);
        self.save(DATA + 4, 4);
        self.number(DATA + 12, layout.size.into());
        for j in [0, 8, 16, 24] {
            self.emit(0x79, 0x72, j, 0);
            self.save(DATA + 20 + j, 2)
        }
        self.system_call(52, 2, !init.seed.is_empty());
        let done = self.words.len();
        self.emit(5, 0, 0, 0);
        self.patch_here(funded);
        // Existing system-owned account: fund the shortfall, allocate, then assign.
        let enough = self.words.len();
        self.emit(0x3d, 0x43, 0, 0);
        self.emit(0x1f, 0x34, 0, 0);
        self.number(DATA, 2);
        self.save(DATA + 4, 4);
        self.system_call(12, 2, false);
        self.patch_here(enough);
        self.number(DATA, 8);
        self.number(DATA + 4, layout.size.into());
        self.system_call(12, 1, !init.seed.is_empty());
        self.check_word(6, NEW + 80, layout.size.into());
        self.number(DATA, 1);
        for j in [0, 8, 16, 24] {
            self.emit(0x79, 0x72, j, 0);
            self.save(DATA + 4 + j, 2)
        }
        self.system_call(36, 1, !init.seed.is_empty());
        self.patch_here(done);
        self.check_word(6, NEW + 80, layout.size.into());
        for j in [0, 8, 16, 24] {
            self.emit(0x79, 0x62, NEW + 40 + j, 0);
            self.emit(0x79, 0x73, j, 0);
            self.reject(0x5d, 0x32, 0)
        }
        self.emit(0x79, 0x62, NEW + 72, 0);
        self.reject(0xad, 0x82, 0);
        for (i, &v) in layout.prefix.iter().enumerate() {
            self.imm(2, v.into());
            self.emit(0x73, 0x26, NEW + 88 + i as i16, 0)
        }
        self.imm(0, 0);
        self.emit(0x95, 0, 0, 0);
        let delta = (self.words.len() - skip - 1) as i16;
        self.words[skip][2..4].copy_from_slice(&delta.to_le_bytes());
    }
}
