fn get(b:&[u8],p:usize)->u64{u64::from_le_bytes(b[p..p+8].try_into().unwrap())}
fn set(b:&mut[u8],p:usize,x:u64){b[p..p+8].copy_from_slice(&x.to_le_bytes())}
const STATE:usize=66;
const ARGS:usize=41;
fn transition(b:&mut[u8],d:&[u8])->core::result::Result<(),u32>{
 let (op,now,qty,delay,target,floor)=(d[0],get(d,1) as i64,get(d,9),get(d,17) as i64,get(d,25),get(d,33));
 if op<2{
    if b[24]!=0{return Err(6100)}
    if op==0{
        if qty==0{return Err(6004)}
        if target<=1{return Err(6005)}
    }else if !(1..=2592000).contains(&delay){return Err(6000)}
    let eta=now.checked_add(get(b,0) as i64).ok_or(11u32)?;
    let n=get(b,8).checked_add(1).ok_or(11u32)?;
    set(b,8,n); b[24]=1;set(b,25,eta as u64);b[33]=op;set(b,34,qty);set(b,42,delay as u64);set(b,50,target);
 }else{
    if b[24]!=1{return Err(6101)}
    match op{
      2=>{
        if now<(get(b,25) as i64){return Err(6001)}
        if b[33]==0{
            if target!=get(b,50){return Err(6002)}
            let qty=get(b,34);
            let left=get(b,16).checked_sub(qty).filter(|v|*v>=floor).ok_or(6003u32)?;
            let new=get(b,58).checked_add(qty).ok_or(11u32)?;
            set(b,16,left);set(b,58,new)
        }else{
            if target!=0{return Err(6008)}
            let next=get(b,42);set(b,0,next)
        }
      },
      3=>{},
      _=>return Err(6102)
    }
    b[24]=0
 }
 Ok(())
}
