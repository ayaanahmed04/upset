import sys,re,unicodedata
src=open(sys.argv[0].replace('rank2','rank')).read(); exec(src[:src.index("e,x,ctx,el=")])
from itertools import groupby
ids=list(dict.fromkeys(u for f in F if f['day']>=V.JOINT_FROM for u in f['ids'])); e=V.Engine(prof,out,ids); lastdiv={}
def before(u,day):
    v=[s for s in R[u] if s[0]<day]; return v[-1] if v else None
M=['rating','strength','safe.5','safe1','safe1.5','safe2','blend']
def sc(u,day,d):
    i=e.joint.index[u]; ag=e.age(u,day) or 30; m=e.joint.mu[i]-(V.JOINT['ah'] if 'Heavy' in d else V.JOINT['al'])*max(0,ag-32); s=math.sqrt(e.joint.cov[i,i])
    r=before(u,day); r=r[2] if r else -3
    return [r,m,m-.5*s,m-s,m-1.5*s,m-2*s,.5*r+m]
res=[]
for day,b in groupby(F,key=lambda f:f['day']):
    b=[dict(f) for f in b]
    for f in b:
        if f['division'] is None: f['division']=next((lastdiv[u] for u in f['ids'] if lastdiv.get(u)),None)
    if '2014'<=day<'2026-11-08':
        bd={}
        for f in b:
            d=f['division']; h=[e.history[u] for u in f['ids']]
            if f['y'] is None or not d or min(q['w']+q['l'] for q in h)<1: continue
            if d not in bd:
                bd[d]=np.array([sc(u,day,d) for u,q in e.history.items() if q['div']==d and q['last'] and V.years(q['last'],day)<1.5 and q['w']+q['l']>=1 and u in e.joint.index]).reshape(-1,len(M))
            A,Bz=(sc(u,day,d) for u in f['ids']); rk=[[int((bd[d][:,k]>s[k]).sum())+1 for k in range(len(M))] for s in(A,Bz)]
            res.append((day,f['y'],np.nan if f['market'] is None else f['market'],A,Bz,rk))
    e.update_day(day,b)
    for f in b: lastdiv.update({u:f['division'] or lastdiv.get(u) for u in f['ids']})
Y=np.array([r[1] for r in res]); D=np.array([r[0] for r in res]); MK=np.array([r[2] for r in res]); S=np.array([[p-q for p,q in zip(r[3],r[4])] for r in res]); K=np.array([r[5] for r in res])
def ac(z,k): return f"{np.where(z[k]==0,.5,(z[k]>0)==(Y[k]==1)).mean():.3f}"
both=(K[:,:,0].max(1)<=15)&(K[:,:,1].max(1)<=15)
for nm,k in(('2014-18 all',D<'2019'),('2014-18 both top15',(D<'2019')&both),('2019+ all',D>='2019'),('2019+ both top15',(D>='2019')&both)):
    q=k&~np.isnan(MK); print(nm,'n',k.sum(),{m:ac(S[:,j],k) for j,m in enumerate(M)},'| market',ac(MK-.5,q),'n',q.sum())
# today's boards vs the official voted lists (check only)
OFF=json.load(open(sys.argv[1])); nz=lambda s:re.sub('[^a-z]','',unicodedata.normalize('NFKD',s.replace('ł','l')).encode('ascii','ignore').decode().lower())
AL={'sharabutdinmagomedov':'sharamagomedov','abusupiyanmagomedov':'abusmagomedov','sumudaerji':'sumudaerji','mizukiinoue':'mizuki','beatrizmesquita':'biamesquita','patriciopitbull':'patriciofreire'}
day='2026-12-28'; act=[u for u,q in e.history.items() if q['last'] and q['last']>='2025-06-28' and q['w']+q['l']>=1 and u in e.joint.index]
tot=defaultdict(int); nt=0
for d,l in OFF.items():
    o=[AL.get(nz(n),nz(n)) for n in l][:16]; bd=[(u,sc(u,day,d)) for u in act if e.history[u]['div']==d]; nt+=len(o); line=[]
    for j,m in enumerate(M):
        t=[nz(name[u]) for u,_ in sorted(bd,key=lambda z:-z[1][j])[:16]]; h=len(set(t)&set(o)); tot[m]+=h
        if m in('rating','safe1'): line.append((m,h))
    allp={nz(name[u]):e.history[u]['div'] for u in e.history}
    miss=[n for n in o if n not in {nz(name[u]) for u,_ in bd}]; print(d,line,'official but not on our division list:',[(n,allp.get(n)) for n in miss])
print({k:f'{v}/{nt}' for k,v in tot.items()})
j=M.index('safe1')
for d in('Lightweight','Heavyweight','Women\'s Strawweight'): print(d,[f"{name[u]}({e.history[u]['w']}-{e.history[u]['l']})" for u,_ in sorted([(u,sc(u,day,d)) for u in act if e.history[u]['div']==d],key=lambda z:-z[1][j])[:15]])
