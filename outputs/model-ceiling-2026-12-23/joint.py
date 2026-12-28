"""Full-covariance version of strength.py. Adds how dominant each past fight was, and lets news about one
fighter move everyone they are linked to through past opponents. Same rule: predict the whole date first."""
import math,pickle,sys,json,time,numpy as np
from datetime import date
from scipy.optimize import minimize
from strength import S,LG
BASE=dict(V0=.6,tau2=.076,sm2=.29,qf=.01,kf=.6,kd=.5,al=.109,ah=.112,m0=0.,wp=[.0,.0,.0,.0,.0],so2=6.)
def run(R,q,full=True,start='2001'):
    ids={}; 
    for r in R:
        if r['day']>=start:
            for u in r['ids']: ids.setdefault(u,len(ids))
    n=len(ids); mu=np.full(n,q['m0']); P=np.eye(n)*q['V0'] if full else None; v=np.full(n,q['V0']); last={}
    out=np.zeros(len(R)); var=np.full(len(R),2*q['V0']); i=0; wp=np.array(q['wp'])
    while i<len(R):
        day=R[i]['day']; j=i
        while j<len(R) and R[j]['day']==day: j+=1
        if day<start: i=j; continue
        D=date.fromisoformat(day).toordinal(); ag=[]
        for k in range(i,j):
            r=R[k]; heavy='Heavy' in (r['div'] or ''); a,b=(ids[u] for u in r['ids'])
            for u in (a,b):
                if u in last and last[u]<D:
                    add=q['tau2']*(D-last[u])/365.25
                    if full: P[u,u]+=add
                    else: v[u]+=add
                last[u]=D
            g=[-(q['ah'] if heavy else q['al'])*max(0,(r['s'][z]['age'] or 30)-32) for z in(0,1)]
            ag.append(g[0]-g[1]); out[k]=mu[a]-mu[b]+ag[-1]
            var[k]=(P[a,a]+P[b,b]-2*P[a,b]) if full else v[a]+v[b]
        for k in range(i,j):
            r=R[k]; a,b=(ids[u] for u in r['ids']); g=ag[k-i]
            def obs(target,noise):
                e=target-(mu[a]-mu[b]+g)
                if full:
                    c=P[:,a]-P[:,b]; s=c[a]-c[b]+noise; nz=np.nonzero(np.abs(c)>1e-4)[0]; cz=c[nz]
                    mu[nz]+=cz*(e/s); P[np.ix_(nz,nz)]-=np.outer(cz,cz/s)
                else:
                    s=v[a]+v[b]+noise; mu[a]+=v[a]/s*e; mu[b]-=v[b]/s*e; v[a]-=v[a]**2/s; v[b]-=v[b]**2/s
            if r['market'] is not None: obs(LG(r['market']),q['sm2'])
            if r['y'] is not None:
                d=mu[a]-mu[b]+g; p=S(d); w=q['kf'] if r['kind']=='finish' else q['kd']*(.5 if r['kind'] in('close','other') else 1)
                sh=w*(r['y']-p)+float(wp@np.clip(r['perf'],-3,3))
                # move the pair apart by about 2*sh in total, spread by covariance
                if full:
                    c=P[:,a]-P[:,b]; s=c[a]-c[b]; mu+=c*(2*sh/s)
                else: s=v[a]+v[b]; mu[a]+=v[a]/s*2*sh; mu[b]-=v[b]/s*2*sh
            for u in(a,b):
                if full: P[u,u]+=q['qf']
                else: v[u]+=q['qf']
        i=j
    return out,var
KEYS=['V0','tau2','sm2','qf','kf','kd','al','ah']
def unpack(x): 
    q={k:math.exp(z) for k,z in zip(KEYS,x[:8])}; q['m0']=x[8]; q['wp']=list(x[9:14]); return q
if __name__=='__main__':
    R=[r for r in pickle.load(open(sys.argv[1],'rb')) if r['day']<'2019']
    ix=[i for i,r in enumerate(R) if r['day']>='2012' and r['elig'] and r['y'] is not None and r['market'] is not None]
    m=np.array([R[i]['market'] for i in ix]); L=np.log(m/(1-m)); y=np.array([R[i]['y'] for i in ix])
    def sc(d): d=d[ix]; return (np.logaddexp(0,d)-m*d).mean(),(np.logaddexp(0,d)-y*d).mean(),np.corrcoef(d,L)[0,1]
    x0=np.r_[np.log([.6,.076,.29,.005,.45,.35,.109,.112]),0,.04,.05,.03,.1,.05]
    o=minimize(lambda x:sc(run(R,unpack(x),False)[0])[0],x0,method='Nelder-Mead',options=dict(maxiter=900,maxfev=900,fatol=2e-6,xatol=.01,adaptive=True))
    q=unpack(o.x); json.dump(q,open(sys.argv[2],'w')); print('diag+performance',np.round(sc(run(R,q,False)[0]),5),{k:np.round(z,3).tolist() for k,z in q.items()},flush=True)
    t=time.time(); print('full covariance, same settings',np.round(sc(run(R,q,True)[0]),5),round(time.time()-t,1),'s',flush=True)
