"""Run original Rust Reserve methods over stdin without RPC or instruction emulation."""

from pathlib import Path
import sys, shutil, subprocess

src, out = [Path(p).resolve() for p in sys.argv[1:3]]
work = out / "lending-oracle"
shutil.copytree(src / "src", work / "src", dirs_exist_ok=True)
(work / "Cargo.toml").write_text(
    (src / "Cargo.toml").read_text().split("[dev-dependencies]")[0] + "\n[workspace]\n"
)
lock = Path(__file__).parent / "ports/locks/lending.lock"
shutil.copyfile(lock if lock.exists() else src.parents[1] / "Cargo.lock", work / "Cargo.lock")
(work / "src/main.rs").write_text(r"""
use spl_token_lending::{math::Decimal,state::Reserve};
use std::io::{self,BufRead};
fn main(){
 for line in io::stdin().lock().lines(){
 let v:Vec<u128>=line.unwrap().split_whitespace().map(|s|s.parse().unwrap()).collect();
 let mut r=Reserve::default();
 r.liquidity.available_amount=v[0] as u64;
 r.liquidity.borrowed_amount_wads=Decimal::from_scaled_val(v[1]);
 r.collateral.mint_total_supply=v[2] as u64;
 if v[3]==2 {
    r.config.optimal_utilization_rate=v[4] as u8;
    r.config.min_borrow_rate=v[5] as u8;
    r.config.optimal_borrow_rate=v[6] as u8;
    r.config.max_borrow_rate=v[7] as u8;
    match (r.liquidity.utilization_rate(),r.current_borrow_rate()){
      (Ok(u),Ok(rate))=>println!("{} {}",u.to_scaled_val(),rate.to_scaled_val()),
      _=>println!("err")
    }
    continue;
 }
 let result=if v[3]==0{r.deposit_liquidity(v[4] as u64)}else{r.redeem_collateral(v[4] as u64)};
 match result {Ok(n)=>println!("{} {} {}",r.liquidity.available_amount,r.collateral.mint_total_supply,n),Err(_)=>println!("err")}
 }
}
""")
subprocess.run(
    [
        "cargo",
        "build",
        "--offline",
        "--features",
        "no-entrypoint",
        "--target-dir",
        out / "lending-target",
    ]
    + (["--locked"] if lock.exists() else []),
    cwd=work,
    check=True,
)
