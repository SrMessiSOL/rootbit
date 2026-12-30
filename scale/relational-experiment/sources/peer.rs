#![no_std]
#![no_main]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! { loop {} }
#[inline(always)]
unsafe fn u64_at(p: *const u8, off: usize) -> u64 { p.add(off).cast::<u64>().read() }
#[inline(always)]
unsafe fn u8_at(p: *const u8, off: usize) -> u8 { p.add(off).read() }
#[inline(always)]
unsafe fn store(p: *mut u8, off: usize, v: u64) { p.add(off).cast::<u64>().write(v) }
#[inline(always)]
unsafe fn header(p: *const u8, len: u64, signer: bool) -> u64 {
    if u8_at(p,0)!=255 { return 2 }
    if signer && u8_at(p,1)!=1 { return 3 }
    if u8_at(p,2)!=1 { return 4 }
    if u64_at(p,80)!=len { return 6 }
    0
}
#[inline(always)]
unsafe fn owner(p:*const u8,pid:*const u8) -> bool {
    u64_at(p,40)==u64_at(pid,0) && u64_at(p,48)==u64_at(pid,8) &&
    u64_at(p,56)==u64_at(pid,16) && u64_at(p,64)==u64_at(pid,24)
}
#[inline(always)]
fn add(a:u64,b:u64)->Option<u64> {
    #[cfg(proved)]
    { Some(a.wrapping_add(b)) }
    #[cfg(not(proved))]
    { a.checked_add(b) }
}
#[inline(always)]
fn sub(a:u64,b:u64)->Option<u64> {
    #[cfg(proved)]
    { Some(a.wrapping_sub(b)) }
    #[cfg(not(proved))]
    { a.checked_sub(b) }
}
#[no_mangle]
pub unsafe extern "C" fn entrypoint(input:*mut u8)->u64 {
    #[cfg(refund)]
    {
        if u64_at(input,0)!=1 {return 1}
        let cell=input.add(8);
        let e=header(cell,16,true);if e!=0{return e}
        let ix_len=cell.add(10352);
        if u64_at(ix_len,0)!=24 {return 8}
        let ix=ix_len.add(8);let pid=ix.add(24);
        if !owner(cell,pid){return 9}
        let orig=u64_at(ix,0);let grant=u64_at(ix,8);let refund=u64_at(ix,16);
        if grant>orig{return 200}if refund>grant{return 201}
        let Some(remainder)=sub(orig,grant) else{return 11};
        let Some(restored)=add(remainder,refund) else{return 11};
        let Some(outstanding)=sub(grant,refund) else{return 11};
        store(cell,88,restored);store(cell,96,outstanding);
        return 0
    }
    #[cfg(move_balance)]
    {
        if u64_at(input,0)!=2{return 1}
        let src=input.add(8);let e=header(src,8,true);if e!=0{return e}
        let dst=src.add(10344);let e=header(dst,8,false);if e!=0{return e}
        let len=dst.add(10344);if u64_at(len,0)!=16{return 8}
        let ix=len.add(8);let pid=ix.add(16);
        if !owner(src,pid)||!owner(dst,pid){return 9}
        let amount=u64_at(ix,0);let cap=u64_at(ix,8);
        let from=u64_at(src,88);let to=u64_at(dst,88);
        if from>cap{return 200}
        let Some(room)=sub(cap,from) else{return 11};
        if to>room{return 201}
        if amount>from{return 202}
        let Some(debit)=sub(from,amount) else{return 11};
        let Some(credit)=add(to,amount) else{return 11};
        store(src,88,debit);store(dst,88,credit);
        return 0
    }
}
