"""Does model A know which way a line will move? Early consensus vs last pre-fight-day consensus, mid-2025 on."""
import sys,json,pickle,zipfile,numpy as np,pandas as pd,re,unicodedata
R=pickle.load(open(sys.argv[1],'rb')); z=np.load(sys.argv[2]); A=dict(zip([r['fid'] for r in R],z['A'])); b53=dict(zip([r['fid'] for r in R],z['b53']))
nm=lambda s:re.sub('[^a-z]','',unicodedata.normalize('NFKD',s).encode('ascii','ignore').decode().lower())
d=pd.read_csv(zipfile.ZipFile('data/raw/ufc_market_odds_2026_11_10_v1/kaggle-odds.zip').open('UFC_betting_odds.csv'),low_memory=False)
d['t']=pd.to_datetime(d.adding_date,utc=True,errors='coerce',format='mixed'); d['e']=pd.to_datetime(d.event_date,utc=True,errors='coerce')
d=d[(d.odds_1>1)&(d.odds_2>1)&d.t.notna()&d.e.notna()]; q1,q2=1/d.odds_1,1/d.odds_2; ov=q1+q2; d=d[(ov>.98)&(ov<1.15)]; d['p']=(1/d.odds_1)/(1/d.odds_1+1/d.odds_2); d['lead']=(d.e-d.t).dt.total_seconds()/86400
d=d[d.lead>0]; d['a'],d['b']=d.fighter_1.map(nm),d.fighter_2.map(nm); flip=d.a>d.b; d['p']=np.where(flip,1-d.p,d.p); d['k']=np.where(flip,d.b+'|'+d.a,d.a+'|'+d.b)
g={k:v for k,v in d.groupby('k')}; L=lambda p:np.log(p/(1-p)); rows=[]
for r in R:
    if r['day']<'2025-03' or r['y'] is None or np.isnan(A[r['fid']]): continue
    a,b=map(nm,r['names']); k='|'.join(sorted((a,b))); s=g.get(k)
    if s is None: continue
    s=s[(s.e-pd.Timestamp(r['day'],tz='UTC')).abs().dt.days<=2]
    if s.empty: continue
    lead=(pd.Timestamp(r['day'],tz='UTC')-s.t).dt.total_seconds()/86400; s=s.assign(lead=lead); s=s[s.lead>0]
    if s.empty or s.lead.max()-s.lead.min()<3: continue
    if len(sys.argv)>3:                      # same single book at both ends
        n=s.groupby('source').lead.agg(['max','min']); n=n[(n['max']-n['min'])>=3]
        if n.empty: continue
        pick=[x for x in ('Pinnacle','BetOnline.ag') if x in n.index] or [(n['max']-n['min']).idxmax()]; s=s[s.source==pick[0]]
    dd=s.groupby(s.lead.round()).p.median(); o,c=dd.loc[dd.index.max()],dd.loc[dd.index.min()]
    sg=1 if a<b else -1; rows.append((r['day'],r['y'],sg*L(o),sg*L(c),A[r['fid']],b53[r['fid']],dd.index.max(),dd.index.min()))
T=np.array([x[1:] for x in rows],float); days=np.array([x[0] for x in rows]); y,o,c,a,b,l0,l1=T.T
print('fights',len(T),'median days before: early',np.median(l0),'late',np.median(l1),min(days),max(days))
ll=lambda z:(np.logaddexp(0,z)-y*z).mean(); print('log loss early',ll(o).round(4),'late',ll(c).round(4),'A',ll(a).round(4),'5.3',ll(b).round(4))
rng=np.random.default_rng(0)
for n,f in(('A',a),('5.3',b)):
    x=f-o; mv=c-o; sl=(x@mv)/(x@x); u,ix=np.unique(days,return_inverse=True); bs=[]
    for _ in range(3000):
        w=np.bincount(rng.integers(0,len(u),len(u)),minlength=len(u))[ix]; bs.append((w*x*mv).sum()/(w*x*x).sum())
    k=np.abs(mv)>.05; print(n,'line moves this share of the way toward the model:',sl.round(3),np.percentile(bs,[2.5,97.5]).round(3),'direction right',(np.sign(x)==np.sign(mv))[k].mean().round(3),'of',k.sum(),'corr',np.corrcoef(x,mv)[0,1].round(3))
def reg(Xs,n):
    w=np.linalg.lstsq(Xs,mv,rcond=None)[0]; u,ix=np.unique(days,return_inverse=True); bs=[]
    for _ in range(3000):
        k=np.bincount(rng.integers(0,len(u),len(u)),minlength=len(u))[ix]; W=np.sqrt(k)[:,None]; bs.append(np.linalg.lstsq(Xs*W,mv*W[:,0],rcond=None)[0])
    print(n,w.round(3),np.percentile(bs,[2.5,97.5],axis=0).round(3).tolist())
mv=c-o; reg(np.c_[a,o],'move ~ A + early line'); reg(np.c_[b,o],'move ~ 5.3 + early line')
C_=c-(o+.127*(a-o)); 
k=np.abs(a-o)>.4; print('big disagreements',k.sum(),'moved toward A',(np.sign(a-o)==np.sign(c-o))[k&(np.abs(c-o)>.05)].mean().round(3),(k&(np.abs(c-o)>.05)).sum())
B=np.load(sys.argv[2]); e=B['el']&~np.isnan(B['y'])&~np.isnan(B['B'])&(B['day']>='2019'); h=lambda v:np.logaddexp(0,v)-B['y']*v; D=(h(B['B'])-h(B['lm']))[e]; print('B-market sd',D.std(),'fights to prove .005/.01',(2.8*D.std()/.005)**2,(2.8*D.std()/.01)**2)
print('EARLY-LINE BLEND with B weights from pre-2026 fit (.79,.43):',ll(.79*o+.43*a).round(4),'early',ll(o).round(4),'late',ll(c).round(4)); d=(np.logaddexp(0,.79*o+.43*a)-y*(.79*o+.43*a))-(np.logaddexp(0,o)-y*o)
u,ix=np.unique(days,return_inverse=True); s_,n_=np.bincount(ix,d),np.bincount(ix); k=rng.integers(0,len(u),(4000,len(u))); print('change',d.mean().round(4),np.percentile(s_[k].sum(1)/n_[k].sum(1),[2.5,97.5]).round(4))
