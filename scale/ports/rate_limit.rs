fn get(b:&[u8],p:usize)->u64{u64::from_le_bytes(b[p..p+8].try_into().unwrap())}
fn set(b:&mut[u8],p:usize,x:u64){b[p..p+8].copy_from_slice(&x.to_le_bytes())}
const STATE:usize=74;
const ARGS:usize=16;
fn transition(b:&mut[u8],d:&[u8])->core::result::Result<(),u32>{
 let amount=get(d,8);
 if amount==0{return Err(6002)}
 let now=get(d,0) as i64;
 let old=get(b,0) as i64;
 if now>old {
    let dt=now.abs_diff(old) as u128;
    for p in [8,41]{
       let cap=get(b,p+1) as u128;
       let window=get(b,p+9) as u128;
       let accrued=cap*dt+get(b,p+25) as u128;
       let available=get(b,p+17) as u128+accrued.checked_div(window).ok_or(6004u32)?;
       set(b,p+17,available.min(cap) as u64);
       set(b,p+25,if available>=cap{0}else{(accrued%window) as u64});
    }
    set(b,0,now as u64);
 }
 for p in [8,41]{
    let debit=if b[p]==1{1}else{amount};
    let left=get(b,p+17).checked_sub(debit).ok_or(6000u32)?;
    set(b,p+17,left);
 }
 Ok(())
}
