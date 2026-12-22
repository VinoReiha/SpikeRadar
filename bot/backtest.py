"""Backtest filter tambahan SpikeRadar, 90 hari, candle 15m. Hanya membaca data; tidak mengubah paper trading."""
import json,urllib.request,time,os,datetime as D
from concurrent.futures import ThreadPoolExecutor
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S=json.load(open(os.path.join(ROOT,'docs','state.json')))
syms=[u['symbol'] for u in S['universe']]
for t in S['riwayat']:
    if t['symbol'] not in syms: syms.append(t['symbol'])
uni={u['symbol'] for u in S['universe']}
END=S['scan_terakhir']//900000*900000; DAYS=90; M=900000
START=END-(DAYS+5)*96*M
def get(s):
    out=[];c=START
    while c<END:
        u=f"https://data-api.binance.vision/api/v3/klines?symbol={s}&interval=15m&startTime={c}&endTime={END-1}&limit=1000"
        for i in range(4):
            try: r=json.load(urllib.request.urlopen(u,timeout=30));break
            except Exception as e: time.sleep(2);r=[]
        if not r: break
        out+=[(k[0],float(k[1]),float(k[2]),float(k[3]),float(k[4]),float(k[5]),float(k[7])) for k in r]
        c=r[-1][0]+M
    return out
with ThreadPoolExecutor(6) as ex: data=dict(zip(syms,ex.map(get,syms)))
if 'BTCUSDT' not in data: data['BTCUSDT']=get('BTCUSDT')
def ema(x,n):
    a=2/(n+1);o=[x[0]]
    for v in x[1:]:o.append(o[-1]+a*(v-o[-1]))
    return o
def features(k):
    t=[r[0] for r in k];o=[r[1] for r in k];h=[r[2] for r in k];l=[r[3] for r in k];c=[r[4] for r in k];v=[r[5] for r in k];q=[r[6] for r in k]
    e20,e50=ema(c,20),ema(c,50)
    ag=al=0;tr_=pd=md=adx=0;F={};cq=cv=0;day=None
    for i in range(1,len(k)):
        d=c[i]-c[i-1]
        ag+=(max(d,0)-ag)/14;al+=(max(-d,0)-al)/14
        rsi=100-100/(1+ag/al) if al else 100
        tr=max(h[i]-l[i],abs(h[i]-c[i-1]),abs(l[i]-c[i-1]))
        up,dn=h[i]-h[i-1],l[i-1]-l[i]
        tr_+=(tr-tr_)/14;pd+=((up if up>dn and up>0 else 0)-pd)/14;md+=((dn if dn>up and dn>0 else 0)-md)/14
        pdi=100*pd/tr_ if tr_ else 0;mdi=100*md/tr_ if tr_ else 0
        dx=100*abs(pdi-mdi)/(pdi+mdi) if pdi+mdi else 0
        adx+=(dx-adx)/14
        dd=t[i]//86400000
        if dd!=day: day=dd;cq=cv=0
        cq+=q[i];cv+=v[i]
        if i<200: continue
        avg=sum(v[i-20:i])/20
        rng=h[i]-l[i]
        F[t[i]]=dict(i=i,ratio=v[i]/avg if avg else 0,green=c[i]>o[i],
          max10=v[i]>max(v[i-10:i]),
          trend=c[i]>e50[i] and e20[i]>e50[i],
          brk=c[i]>max(h[i-20:i]),
          rsi=50<=rsi<=70,
          vwap=cv>0 and c[i]>cq/cv,
          candle=rng>0 and (c[i]-l[i])/rng>=0.75 and (c[i]-o[i])/rng>=0.5,
          adx=adx>=20 and pdi>mdi)
    return F
feat={s:features(k) for s,k in data.items() if len(k)>300}
btc=data['BTCUSDT'];be=ema([r[4] for r in btc],200);btcok={r[0]:r[4]>be[i] for i,r in enumerate(btc)}
for s,F in feat.items():
    for t,f in F.items(): f['btc']=btcok.get(t,False)
def outcome(s,i,tp,sl):
    k=data[s]
    if i+1>=len(k): return None
    e=k[i+1][1];T=e*(1+tp/100);L=e*(1-sl/100)
    for j in range(i+1,len(k)):
        _,o,h,l,c=k[j][:5]
        if j>i+1 and o<=L: x=o
        elif j>i+1 and o>=T: x=o
        elif l<=L: x=L
        elif h>=T: x=T
        else: continue
        q=100/e
        return q*x*0.999-100.1, k[j][0]+M
    return None
def run(flt,ratio=1.5,tp=3,sl=1,limit=3,t0=None,t1=None):
    t0=t0 or END-DAYS*86400000;t1=t1 or END
    sig={}
    for s,F in feat.items():
        if s not in uni: continue
        for t,f in F.items():
            if t0<=t<t1 and f['green'] and f['ratio']>=ratio and all(f[x] for x in flt):
                sig.setdefault(t,[]).append((f['ratio'],s,f['i']))
    open_={};cnt={};res=[]
    for t in sorted(sig):
        now=t+M;day=(now+8*3600000)//86400000
        for _,s,i in sorted(sig[t],reverse=True):
            if limit and cnt.get(day,0)>=limit: break
            if open_.get(s,0)>now: continue
            r=outcome(s,i,tp,sl)
            if r is None: continue
            open_[s]=r[1];cnt[day]=cnt.get(day,0)+1;res.append(r[0])
    n=len(res)
    if not n: return (0,0,0,0,0)
    w=sum(x for x in res if x>0);lo=-sum(x for x in res if x<=0)
    return (n,100*sum(x>0 for x in res)/n,sum(res),sum(res)/n,w/lo if lo else 99)
OUT=[]
def print_(*a):
    s=' '.join(str(x) for x in a);OUT.append(s);print(s,flush=True)
if len(feat)<20: raise SystemExit(f'data kurang: hanya {len(feat)} koin')
print_(len(feat),'koin', D.datetime.utcfromtimestamp((END-DAYS*86400000)/1000).date(),D.datetime.utcfromtimestamp(END/1000).date())
V=[('dasar',[],1.5),('vol2.5+max10',['max10'],2.5),('trend',['trend'],1.5),('breakout',['brk'],1.5),('rsi',['rsi'],1.5),('vwap',['vwap'],1.5),('candle',['candle'],1.5),('adx',['adx'],1.5),('btc',['btc'],1.5),
('brk+trend',['brk','trend'],1.5),('brk+btc',['brk','btc'],1.5),('trend+btc',['trend','btc'],1.5),('brk+candle',['brk','candle'],1.5),('brk+vol2.5',['brk'],2.5),('brk+candle+btc',['brk','candle','btc'],1.5),('trend+vwap+candle',['trend','vwap','candle'],1.5)]
mid=END-45*86400000
for lim in (0,3):
    print_('--- limit',lim or 'tanpa batas','| n, win%, total$, $/trade, PF || paruh1 $/trade | paruh2 $/trade')
    for name,f,r in V:
        a=run(f,r,limit=lim);b=run(f,r,limit=lim,t1=mid);c=run(f,r,limit=lim,t0=mid)
        print_(f"{name:18} {a[0]:6} {a[1]:5.1f} {a[2]:9.1f} {a[3]:+.3f} {a[4]:.2f} || {b[3]:+.3f} | {c[3]:+.3f}")
print_('--- TP/SL, limit 3')
for name,f in [('dasar',[]),('brk+trend',['brk','trend']),('brk+btc',['brk','btc'])]:
    for tp,sl in [(3,1),(3,1.5),(3,2),(5,3),(2,1.5)]:
        a=run(f,1.5,tp,sl);print_(name,tp,sl,a[0],round(a[1],1),round(a[2],1),round(a[3],3))
# filter pada 39 trade nyata
print_('--- trade nyata')
for name,f,r in V:
    keep=[t for t in S['riwayat'] if (x:=feat.get(t['symbol'],{}).get(t['candle_sinyal'])) and x['ratio']>=r and all(x[k] for k in f)]
    print_(f"{name:18} {len(keep):3} menang {sum(t['pnl']>0 for t in keep):3} kalah {sum(t['pnl']<=0 for t in keep):3} pnl {sum(t['pnl'] for t in keep):+.2f}")

p=os.environ.get('GITHUB_STEP_SUMMARY')
if p: open(p,'a').write('## Hasil backtest SpikeRadar\n```\n'+'\n'.join(OUT)+'\n```\n')
