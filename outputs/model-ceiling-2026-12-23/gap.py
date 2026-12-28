import pickle,sys,numpy as np
from scipy.optimize import minimize
R=pickle.load(open(sys.argv[1],'rb'))
L=lambda p:np.log(np.clip(p,1e-4,1-1e-4)/(1-np.clip(p,1e-4,1-1e-4)))
S=lambda x:1/(1+np.exp(-x))
ll=lambda p,y:-(y*np.log(p)+(1-y)*np.log(1-p))
rng=np.random.default_rng(0)
def boot(d,days,n=2000):
    u,ix=np.unique(days,return_inverse=True); s=np.bincount(ix,d); c=np.bincount(ix)
    k=rng.integers(0,len(u),(n,len(u))); return np.percentile(s[k].sum(1)/c[k].sum(1),[2.5,97.5])
T=[r for r in R if r['day']>='2019' and r['y'] is not None and r['market'] is not None and r['elig']]
g=lambda k,T=T:np.array([r[k] for r in T],float)
y,m,p,p1=g('y'),g('market'),g('v53'),g('v51'); days=np.array([r['day'] for r in T])
print('priced eligible since 2019',len(T))
for n,q in(('coin',np.full(len(y),.5)),('5.1',p1),('5.3',p),('market',m)): print(n,round(ll(q,y).mean(),4),'acc',round(((q>.5)==y).mean(),4),'sd logit',round(L(q).std(),3))
print('gap 95%',boot(ll(p,y)-ll(m,y),days))
print('corr logits',np.corrcoef(L(p),L(m))[0,1],'captured of market gain',(0.6931-ll(p,y).mean())/(0.6931-ll(m,y).mean()))
def fit(X,y,l=0):
    f=lambda w:np.logaddexp(0,-(2*y-1)*(X@w)).sum()+l*w@w
    return minimize(f,np.zeros(X.shape[1])).x
print('y ~ market + 5.3 (2019+, descriptive):',fit(np.c_[L(m),L(p)],y)); print('slope 5.3 alone',fit(L(p)[:,None],y),'market alone',fit(L(m)[:,None],y))
def seg(name,mask):
    if mask.sum()<60: return
    a,b=ll(p,y)[mask],ll(m,y)[mask]; lo,hi=boot(a-b,days[mask])
    print(f"{name:42s} n={mask.sum():5d} 5.3={a.mean():.4f} mkt={b.mean():.4f} gap={a.mean()-b.mean():+.4f} [{lo:+.3f},{hi:+.3f}] share={(a-b)[mask[mask]].sum()/(ll(p,y)-ll(m,y)).sum():.0%} acc {((p>.5)==y)[mask].mean():.3f}/{((m>.5)==y)[mask].mean():.3f}")
mn=np.array([min(s['n'] for s in r['s']) for r in T]); 
for a,b in((1,2),(3,4),(5,8),(9,99)): seg(f'least-experienced has {a}-{b} UFC fights',(mn>=a)&(mn<=b))
for yy in range(2019,2027): seg(str(yy),np.array([d[:4]==str(yy) for d in days]))
f=np.maximum(m,1-m)
for a,b in((.5,.6),(.6,.7),(.7,.8),(.8,1)): seg(f'market fav {a}-{b}',(f>=a)&(f<b))
dis=np.abs(L(p)-L(m))
for a,b in((0,.3),(.3,.6),(.6,1),(1,9)): seg(f'disagreement {a}-{b} logits',(dis>=a)&(dis<b))
seg('pick different fighters',(p>.5)!=(m>.5)); seg('same pick',(p>.5)==(m>.5))
off=np.array([max(s['off'] or 0 for s in r['s']) for r in T]); seg('layoff >1.25y either',off>1.25)
seg('women',np.array(["Women" in (r['div'] or '') for r in T])); seg('HW/LHW',np.array(["Heavy" in (r['div'] or '') for r in T]))
seg('division change',np.array([any(s['divchg'] for s in r['s']) for r in T]))
N=[r for r in R if r['day']>='2019' and r['y'] is not None and r['market'] is not None and not r['elig']]
y2,m2=g('y',N),g('market',N); print('DEBUT fights (model gives no pick):',len(N),'market ll',ll(m2,y2).mean(),'acc',((m2>.5)==y2).mean())
# who is right when they disagree
z=(p>.5)!=(m>.5); print('when picks differ n',z.sum(),'5.3 right',((p>.5)==y)[z].mean())
fav=np.where(m>.5,1,0); pf=np.where(m>.5,p,1-p); w=np.where(m>.5,y,1-y)
for a,b in((.5,.6),(.6,.7),(.7,.8),(.8,1)):
    k=(f>=a)&(f<b); print('fav bucket',a,b,'won',w[k].mean().round(3),'market',f[k].mean().round(3),'5.3',pf[k].mean().round(3))
