import sys,json,pickle,time,os,numpy as np
os.environ['OPENBLAS_NUM_THREADS']='1'
from multiprocessing import Pool
from joint import run,unpack,KEYS
R=[r for r in pickle.load(open(sys.argv[1],'rb')) if '2006'<=r['day']<'2019']
ix=[i for i,r in enumerate(R) if r['day']>='2012' and r['elig'] and r['y'] is not None and r['market'] is not None]
m=np.array([R[i]['market'] for i in ix]); y=np.array([R[i]['y'] for i in ix])
def f(x):
    d=run(R,unpack(x),True)[0][ix]; return (np.logaddexp(0,d)-m*d).mean(),(np.logaddexp(0,d)-y*d).mean()
if __name__=='__main__':
    q=json.load(open(sys.argv[2])); x=np.r_[np.log([max(q[k],1e-4) for k in KEYS]),q['m0'],q['wp']]; x[3]=np.log(.003)
    sc=np.r_[np.full(8,.35),.1,np.full(5,.03)]; rng=np.random.default_rng(1); t=time.time()
    with Pool(4) as p:
        best=f(x); print(np.round(best,5),flush=True); g=1.
        while time.time()-t<150:
            cand=[x+g*sc*rng.normal(size=14)*(rng.random(14)<.35) for _ in range(8)]
            r=p.map(f,cand); k=min(range(8),key=lambda i:r[i][0])
            if r[k][0]<best[0]-1e-6:
                step=cand[k]-x; x,best=cand[k],r[k]; g=min(1.2,g*1.1)
            else: g=max(.25,g*.85)
    q=unpack(x); json.dump(q,open(sys.argv[3],'w')); print(np.round(best,5),{k:np.round(z,3).tolist() for k,z in q.items()})
