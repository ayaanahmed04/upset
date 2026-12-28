import sys,copy,math
src=open('final.py').read(); exec(src[:src.index("lm=np.log")])
lm=np.log(np.clip(m,1e-4,1-1e-4)/(1-np.clip(m,1e-4,1-1e-4))); b53=X[:,ci['v53']]
# 1 leak tests on the feature builder
import joint
i0=[i for i,r in enumerate(R) if r['day']<'2023']; Xa,_,_=build([R[i] for i in i0],par,q); print('LEAK history cut at 2023: max feature change',np.abs(Xa-X[i0]).max())
rng=np.random.default_rng(3); t=rng.choice(np.where((day>='2015')&(day<'2020')&~np.isnan(m)&el)[0],12,replace=False); worst=0
for i in t:
    e_=np.searchsorted(day,day[i],side='right'); R2=list(R[:e_]); r=dict(R[i]); r['market']=1-r['market']; r['y']=None if r['y'] is None else 1-r['y']; r['perf']=[-z for z in r['perf']]; R2[i]=r
    d,_=joint.run(R2,q,True); worst=max(worst,abs(d[i]-X[i,ci['joint']]))
print('LEAK flip own price/result/stats of 12 fights: max change in own prediction',worst)
print('part',PART:=(sys.argv[5] if len(sys.argv)>5 else 'all'))
# 2 residual gap of A by segment
H=lambda z:np.logaddexp(0,z)-y*z; pr=ok&el&~np.isnan(m)&(day>='2019'); gA=H(A)-H(lm); g5=H(b53)-H(lm)
mn=C[:,0]; f=np.maximum(m,1-m)
def seg(n,k): k=k&pr; print(f"{n:34s} n={k.sum():4d} gap 5.3 {g5[k].mean():+.4f} -> A {gA[k].mean():+.4f} (se {gA[k].std()/k.sum()**.5:.4f})")
seg('all',pr)
for a,b in((1,2),(3,4),(5,8),(9,99)): seg(f'min UFC fights {a}-{b}',(mn>=a)&(mn<=b))
for a,b in((.5,.6),(.6,.7),(.7,1)): seg(f'market fav {a}-{b}',(f>=a)&(f<b))
seg('women',C[:,3]==1); seg('HW/LHW',C[:,2]==1); seg('layoff>1.25y',C[:,4]>1.25)
dc=np.array([any(s['divchg'] for s in r['s']) for r in R]); seg('weight class change',dc)
hp=np.array([sum(1 for _ in ()) for _ in R]); k=pr
z=(A>0)!=(lm>0); print('A picks differ from market',(z&pr).sum(),'A right',((A>0)==y)[z&pr].mean().round(3)); z=(b53>0)!=(lm>0); print('5.3 differ',(z&pr).sum(),((b53>0)==y)[z&pr].mean().round(3))
fz=lambda P:np.where(m>.5,P,1-P)[pr&(f>=.75)].mean().round(3); print('market 75%+ favourites: n',(pr&(f>=.75)).sum(),'won',np.where(m>.5,y,1-y)[pr&(f>=.75)].mean().round(3),'market',f[pr&(f>=.75)].mean().round(3),'5.3',fz(S(b53)),'A',fz(S(A)))
# 3 learning curve: does more history help?
te=np.where((day>='2023')&ok&el)[0]
allt=np.where((day>='2010')&(day<'2023')&ok&el)[0]
for n in(500,1000,2000,3000,len(allt)):
    v=[]
    for s in range(3 if n<len(allt) else 1):
        tr=np.random.default_rng(s).choice(allt,n,replace=False); p_=((lin(full,tr,te,.7,60)+gbm(full,tr,te,1,lv=4,it=400))/2); v.append((np.logaddexp(0,p_)-y[te]*p_).mean())
    print('train fights',n,'2023+ log loss',np.mean(v).round(4))
# 4 what each information source is worth (2019+, same protocol, one group removed)
def score(cols):
    out=np.full(len(R),np.nan)
    for yy in range(2019,2027):
        tr=np.where((day>='2010')&(day<str(yy))&ok&el)[0]; tt=np.where((day>=str(yy))&(day<str(yy+1))&el)[0]; out[tt]=(lin(cols,tr,tt,.7,60)+gbm(cols,tr,tt,1,lv=4,it=400))/2
    e=ok&el&(day>='2019'); return H(out)[e].mean()
base=score(full); print('A',round(base,4))
GRP={'past prices':['joint_g'],'age':[k for k in full if k.startswith('age')],'v4/v5 skill rating':['v51','v4s','v4w','v4g'],'raw fight stats':[k for k in full if k.startswith(('net_','def_','mtd'))],'size/stance':['reach','height','south'],'record/form/layoff':['wr','form3','streak','off','koL','subL','rko','fin','n','mins','nov'],'pre-UFC mileage':['pre','proy'],'division move':['up','down']}
for n,g in GRP.items(): print(f'without {n:22s} {score([k for k in full if k not in g])-base:+.4f}')
# 5 power
e=ok&el&(day>='2019'); d1=(H(A)-H(b53))[e]; d2=gA[pr]
for n,d in(('A better than 5.3',d1),('A behind market',d2)): print(n,'mean',d.mean().round(4),'sd',d.std().round(3),'fights for 80% power',int((2.8*d.std()/d.mean())**2))
for tgt in(.005,.01): print('to prove an edge of',tgt,'over market with sd',d2.std().round(3),':',int((2.8*d2.std()/tgt)**2))
