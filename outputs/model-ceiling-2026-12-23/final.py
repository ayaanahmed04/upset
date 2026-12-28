import sys,json,pickle,numpy as np
exec(open('dev.py').read().split("ev=ok&el")[0].replace("R=[r for r in R if r['day']<'2019']","R=[r for r in R if r['day']<'2027']"))
drop=('v53','lr','ln','lr_g','joint'); full=[k for k in c if k not in drop]; YE=[str(z) for z in range(2014,2027)]
A=np.full(len(R),np.nan)
for yy in YE:
    tr=np.where((day>='2010')&(day<yy)&ok&el)[0]; te=np.where((day>=yy)&(day<str(int(yy)+1))&el)[0]
    A[te]=(lin(full,tr,te,.7,60)+gbm(full,tr,te,1,lv=4,it=400))/2
lm=np.log(np.clip(m,1e-4,1-1e-4)/(1-np.clip(m,1e-4,1-1e-4))); B=np.full(len(R),np.nan); M=B.copy(); W={}
def fit(Q,t): return minimize(lambda w:np.logaddexp(0,-(2*t-1)*(Q@w)).sum()+.5*((w-np.eye(len(w))[0])**2).sum(),np.eye(Q.shape[1])[0]).x
for yy in YE[2:]:
    tr=(day>='2014')&(day<yy)&ok&el&~np.isnan(m); te=(day>=yy)&(day<str(int(yy)+1))&el&~np.isnan(m)
    w=fit(np.c_[lm,A][tr],y[tr]); B[te]=np.c_[lm,A][te]@w; s=fit(lm[tr][:,None],y[tr]); M[te]=lm[te]*s[0]; W[yy]=[*w.round(3),s.round(3)[0]]
b53=X[:,ci['v53']]; H=lambda z:np.logaddexp(0,z)-y*z; rng=np.random.default_rng(7)
def boot(d,ds):
    u,ix=np.unique(ds,return_inverse=True); s=np.bincount(ix,d); n=np.bincount(ix); k=rng.integers(0,len(u),(4000,len(u))); return np.percentile(s[k].sum(1)/n[k].sum(1),[2.5,97.5]).round(4)
WIN={'2019+':('2019','9'),'2019-22':('2019','2023'),'2023-24':('2023','2025'),'2025-26':('2025','9')}
out={}
def cmp(t,za,zb,mask):
    for n,(s,e) in WIN.items():
        k=mask&(day>=s)&(day<e); d=(H(za)-H(zb))[k]; ci_=boot(d,day[k]); acc=lambda z:((z>0)==y)[k].mean()
        print(f"{t:26s} {n:8s} n={k.sum():4d} {H(za)[k].mean():.4f} vs {H(zb)[k].mean():.4f} change {d.mean():+.4f} [{ci_[0]:+.4f},{ci_[1]:+.4f}] acc {acc(za):.4f} vs {acc(zb):.4f}"); out[t+'|'+n]=[int(k.sum()),H(za)[k].mean(),H(zb)[k].mean(),*ci_.tolist(),acc(za),acc(zb)]
e=ok&el; pr=e&~np.isnan(m)
cmp('A vs 5.3',A,b53,e); cmp('A vs market',A,lm,pr); cmp('5.3 vs market',b53,lm,pr); cmp('B vs market',B,lm,pr); cmp('slope-only vs market',M,lm,pr); cmp('B vs slope-only',B,M,pr)
print(W); k=pr&(day>='2019'); print('corr A',np.corrcoef(A[k],lm[k])[0,1],'5.3',np.corrcoef(b53[k],lm[k])[0,1])
json.dump(out,open('final.json','w'),indent=1); np.savez(sys.argv[4],A=A,B=B,M=M,lm=lm,b53=b53,y=y,day=day,el=el)
