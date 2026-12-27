#![no_std]
include!("common.rs");
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! { loop{} }
/// Safety: the runtime supplies one aligned Solana account serialization.
/// Check account count and length before deriving the instruction offset.
#[no_mangle]
pub unsafe extern "C" fn entrypoint(p:*mut u8)->u64 {
 let load=|i|p.add(i).cast::<u64>().read_unaligned();
 if load(0)!=1 || *p.add(9)!=1 || *p.add(10)!=1 || load(88)!=STATE as u64 {return 1}
 let offset=10344+((STATE+7)&!7);
 if load(offset)!=ARGS as u64{return 1}
 for i in 0..4{if load(48+8*i)!=load(offset+8+ARGS+8*i){return 2}}
 let data=core::slice::from_raw_parts_mut(p.add(96),STATE);
 let ix=core::slice::from_raw_parts(p.add(offset+8),ARGS);
 match transition(data,ix){Ok(())=>0,Err(e)=>e as u64}
}
