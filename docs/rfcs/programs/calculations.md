# Reproducible design calculations

Run the JavaScript block in a console supporting BigInt. No packages, RPC or wallet required. These are finite checks of selected rules and examples. The scripts construct their own assumptions. They cannot establish compiler correctness, token behavior, signature validity or host rollback.

| Exercise | Domain | Result | Limitation |
| --- | --- | --- | --- |
| Counter | 65,536 pairs, reduced u8 | Positive checked increment predicate agrees with remaining capacity | No role resolution or u64 execution |
| Vesting | 4,864 schedules, start 0, totals 1–32, end 1–16, every cliff | Cumulative amount monotone, full entitlement at end | Immediate claims assumed. No independent clock |
| Escrow | 12 combinations of time and two leg outcomes | Expected balances under assumed atomic commit | Rollback is an input assumption. Some combinations describe an unreachable second leg |
| Multisig | 27 length-three sequences | Fixed bits match a distinct-index set for quorum | Repeats modeled as ignored. No sequence change, privilege or expiry test |
| Market | 35,840 quotes across both ordered reserve axes | 3,717 zero outputs, 32,123 positive outputs, minimum positive-quote product gain 1 | No actual token movements, slippage or budget measurement |

The quote grid uses small reserves with extra samples at fee boundaries. Four additional examples check one expected quote, a donated reserve, a rejected overflow and a near-limit quote. A one-unit input on the chosen domain never yields a positive quote. No totals across rows are meaningful.

```js
const eq = (a,b) => { if (a !== b) throw Error(String(a)+" != "+String(b)); };
const counts = {};
function count(k) { counts[k] = (counts[k] || 0) + 1; }
for (let v=0; v<256; v++) for (let n=0; n<256; n++) {
  const accepted = n>0 && v+n<=255;
  eq(accepted, n>=1 && n<=255-v);
  count("counter");
}
for (let total=1; total<=32; total++)
for (let end=1; end<=16; end++)
for (let cliff=0; cliff<=end; cliff++) {
  let paid=0;
  for (let t=0; t<=end; t++) {
    const cumulative=t<cliff?0:Math.floor(total*t/end);
    if (cumulative<paid || cumulative>total) throw Error("vesting");
    paid+=cumulative-paid;
  }
  eq(paid,total);
  count("schedules");
}
for (const t of [49,50,51]) for (const leg1 of [false,true])
for (const leg2 of [false,true]) {
  const before=[6,2,9,1], working=before.slice();
  if (t<50 && leg1) { working[2]-=4; working[3]+=4; }
  if (t<50 && leg1 && leg2) { working[0]-=6; working[1]+=6; }
  const commit=t<50 && leg1 && leg2;
  const final=commit?working:before;
  eq(String(final),commit?"0,8,5,5":"6,2,9,1");
  eq(working[0]+working[1],8);
  eq(working[2]+working[3],10);
  if (t<50 && leg1 && !leg2) {
    eq(String(working),"6,2,5,5");
    eq(String(final),"6,2,9,1");
  }
  count("escrowFill");
}
for (let a=0; a<3; a++) for (let b=0; b<3; b++) for (let c=0; c<3; c++) {
  const yes=[false,false,false];
  for (const i of [a,b,c]) yes[i]=true;
  eq(yes.filter(Boolean).length>=2,new Set([a,b,c]).size>=2);
  count("approvalSequences");
}
let minDelta;
for (let x=1n; x<=32n; x++) for(let y=1n; y<=32n; y++)
for (const n of [...Array.from({length:32},(_,i)=>BigInt(i+1)),333n,334n,1000n]) {
  const fee=(3n*n+999n)/1000n, net=n-fee;
  const out=y*net/(x+net);
  count("swapQuotes");
  eq(net,997n*n/1000n);
  if (!out) { count("zeroOutput"); continue; }
  const delta=(x+n)*(y-out)-x*y;
  if (out>=y || delta<0n) throw Error("pool");
  if (minDelta===undefined || delta<minDelta) minDelta=delta;
  count("positiveOutput");
}
const max=(1n<<64n)-1n;
function quote(x,y,n) {
  if (x+n>max) return "overflow";
  const net=n-(3n*n+999n)/1000n;
  return y*net/(x+net);
}
eq(quote(1000n,2000n,100n),180n);
eq(quote(1020n,2000n,100n),176n);
eq(quote(max,2000n,2n),"overflow");
eq(quote(max-2n,max,2n),1n);
console.log(counts,String(minDelta));
```

## Challenges for an independent reviewer

Derive the quote from a separately specified fee policy. Try a vesting schedule with sparse claims and two instructions in one slot. Replay a duplicate council vote and a failed second transfer in a separate reference environment. Compare observed token-account metadata as well as amounts. Publish disagreements even when the intended final totals happen to match.
