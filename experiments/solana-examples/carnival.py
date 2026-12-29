"""Carnival menu. One checked Rootbit route per attraction."""
from pathlib import Path
import json
from rb.dispatch import bundle
from toggle import image,disc,Pubkey
from log_cases import simulate

MENU=[
 ('ride','Tilt-a-Whirl',3,48,False),('ride','Scrambler',3,48,False),
 ('ride','Ferris Wheel',5,55,False),('ride','Zero Gravity',5,60,True),
 ('game','Ring Toss',3,5,'teddy bear'),('game','I Got It!',3,12,'goldfish'),
 ('game','Ladder Climb',3,1,'popcorn bucket'),('food',"Larry's Pizza",3,'pizza',None),
 ('food','Taco Shack',2,'taco',None),('food',"Dough Boy's",1,'fried dough',None)]
def route(tag,item):
    kind,name,cost,x,y=item
    def log(msg):return 'log_text('+json.dumps(msg)+')'
    def sorry(msg):return 'log_ascii8("  Sorry ", visitor, '+json.dumps(', '+msg)+')'
    if kind=='ride':
        title=f"You're about to ride the {name}!"
        win=['if height >= '+str(x),log(f'  Welcome aboard the {name}!')]
        if y:win.append(log('  Btw, this ride goes upside down. Hold on tight!'))
        win+=['else',sorry(f'you need to be {x}" tall to ride the {name}!'),'end']
        lose=sorry(f'you need {cost} tickets to ride the {name}!')
    elif kind=='game':
        title=f"You're about to play {name}!"
        win=[log("  Let's see what you got!"),log(f'  You get {x} attempts and the prize is a {y}!')]
        lose=sorry(f'you need {cost} tickets to play {name}!')
    else:
        title=f'Welcome to {name}! What can I get you?'
        win=[log(f'  Enjoy your {x}!')]
        lose=sorry(f'our {x} is {cost} tickets!')
    # Emit each leaf's title before its first message.
    if kind=='ride':
        win.insert(1,log(title))
        win.insert(win.index('else')+1,log(title))
    else:win.insert(0,log(title))
    return '\n'.join([f'program attraction{tag}','checked integers','input tag:u8 visitor:u64 height:u32 tickets:u32',
                      f'require tag == {tag}',f'if tickets >= {cost}',*win,'else',log(title),lose,'end','accept'])+'\n'

def u32(n):return n.to_bytes(4,'little')
def string(text):
    raw=text.encode()
    return u32(len(raw))+raw
def wire(k,tag,item,h,n):
    kind,name,*_=item
    if k=='rootbit':return bytes([tag])+b'Explorer'+u32(h)+u32(n)
    if k in ('native','pinocchio'):return string('Explorer')+u32(h)+u32(n)+string(kind)+string(name)
    method={'ride':'go_on_ride','food':'eat_food','game':'play_game'}[kind]
    return disc('global:'+method)+string('Explorer')+(u32(h) if kind=='ride' else b'')+u32(n)+string(name)

def normalized(r):
    return [s[13:] for s in r['logs'] if s.startswith('Program log: ') and not s.startswith(('Program log: Instruction: ','Program log: Welcome to the carnival, '))]
def main():
    folder=Path('carnival')
    folder.mkdir(exist_ok=True)
    routes=[]
    for tag,item in enumerate(MENU):
        source=route(tag,item)
        (folder/f'{item[0]}_{tag}.root').write_text(source)
        routes.append((tag,source))
    images={'rootbit':bundle(routes,decode_first=True,typed_ranges=True,register_alloc=True,compact_math=True)}
    for k in ('anchor','native','pinocchio'):images[k]=image(k,'repository-layout','carnival')
    pid=Pubkey.from_string('8t94SEJh9jVjDwV7cbiuT6BvEsHo4YHP9x9a5rYH1NpP')
    rows=[]
    for tag,item in enumerate(MENU):
        category,name,cost,x,_=item
        height=x if category=='ride' else 0
        tests=[('admit',height,cost),('tickets',height,cost-1)]
        if category=='ride':tests.extend([('height',height-1,cost),('both',height-1,cost-1)])
        for case,h,n in tests:
            observed={k:simulate(pid,blob,wire(k,tag,item,h,n),include_payer=k=='anchor') for k,blob in images.items()}
            expected=normalized(observed['native'])
            for k,r in observed.items():
                want=expected
                if k=='pinocchio' and case=='height':
                    want=[s.replace(chr(34)+' tall',' tall') for s in expected]
                ok=not r['error'] and bool(expected) and normalized(r)==want
                if not ok:print(name,case,k,normalized(r),expected)
                rows.append(dict(operation=name,case=case,framework=k,match=ok,**r))
    Path('carnival-results.json').write_text(json.dumps(rows,indent=2))
    print('matched',sum(r['match'] for r in rows),len(rows))
    if not all(x['match'] for x in rows):raise ValueError('unexpected carnival behavior')
if __name__=='__main__':main()
