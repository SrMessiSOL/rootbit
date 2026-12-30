import LeanSVM.CPI
open LeanSVM
set_option maxRecDepth 16384
set_option maxHeartbeats 8000000
namespace Peer
@[inline] def need (b : Bool) (err : UInt64) : SolanaM Unit := SolanaM.require b err
@[inline] def header (p : Ptr) (n : UInt64) (signer : Bool) : SolanaM Unit := do
  need ((← loadU8 p 0) == 255) 2
  if signer then
    need ((← loadU8 p 1) == 1) 3
  need ((← loadU8 p 2) == 1) 4
  need ((← loadU64 p 80) == n) 6
@[inline] def owner (p pid : Ptr) : SolanaM Unit := do
  need ((← loadU64 p 40) == (← loadU64 pid 0)) 9
  need ((← loadU64 p 48) == (← loadU64 pid 8)) 9
  need ((← loadU64 p 56) == (← loadU64 pid 16)) 9
  need ((← loadU64 p 64) == (← loadU64 pid 24)) 9
@[inline] def sub (proved : Bool) (a b : UInt64) : SolanaM UInt64 := do
  if !proved then need (b <= a) 11
  return a-b
@[inline] def add (proved : Bool) (a b : UInt64) : SolanaM UInt64 := do
  let c := a+b
  if !proved then need (b <= c) 11
  return c
@[inline] def refundBody (proved : Bool) (input : Ptr) : SolanaM Unit := do
  need ((← loadU64 input 0) == 1) 1
  let cell := input+8
  header cell 16 true
  let len := cell+10352
  need ((← loadU64 len 0) == 24) 8
  let ix := len+8
  let pid := ix+24
  owner cell pid
  let orig ← loadU64 ix 0
  let grant ← loadU64 ix 8
  let refund ← loadU64 ix 16
  need (grant <= orig) 200
  need (refund <= grant) 201
  let remainder ← sub proved orig grant
  let restored ← add proved remainder refund
  let outstanding ← sub proved grant refund
  storeU64 cell 88 restored
  storeU64 cell 96 outstanding
@[inline] def moveBody (proved : Bool) (input : Ptr) : SolanaM Unit := do
  need ((← loadU64 input 0) == 2) 1
  let src := input+8
  header src 8 true
  let dst := src+10344
  header dst 8 false
  let len := dst+10344
  need ((← loadU64 len 0) == 16) 8
  let ix := len+8
  let pid := ix+16
  owner src pid
  owner dst pid
  let amount ← loadU64 ix 0
  let cap ← loadU64 ix 8
  let fromBal ← loadU64 src 88
  let toBal ← loadU64 dst 88
  need (fromBal <= cap) 200
  let room ← sub proved cap fromBal
  need (toBal <= room) 201
  need (amount <= fromBal) 202
  let debit ← sub proved fromBal amount
  let credit ← add proved toBal amount
  storeU64 src 88 debit
  storeU64 dst 88 credit
def refundChecked (p : Ptr) : SolanaM Unit := refundBody false p
def refundProved (p : Ptr) : SolanaM Unit := refundBody true p
def moveChecked (p : Ptr) : SolanaM Unit := moveBody false p
def moveProved (p : Ptr) : SolanaM Unit := moveBody true p

-- Natural-number lemmas justify the manually selected modular operations
-- under the exact admitted bounds. These do NOT certify the emitted ELF.
theorem refund_no_wrap (orig grant refund : Nat)
    (h0 : orig < 2^64) (h1 : grant <= orig) (h2 : refund <= grant) :
    orig-grant+refund < 2^64 ∧ grant-refund < 2^64 ∧
    orig-grant+refund+(grant-refund)=orig := by omega
theorem move_no_wrap (src dst amount cap : Nat)
    (h0 : cap < 2^64) (h1 : src <= cap) (h2 : dst <= cap-src)
    (h3 : amount <= src) :
    dst+amount < 2^64 ∧ src-amount < 2^64 ∧
    src-amount+(dst+amount)=src+dst := by omega
end Peer
