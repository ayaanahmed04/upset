"""Line-and-result strength: one latent strength per fighter, updated by each PAST fight's market line
and by its result. The line of the fight being predicted is never read before the prediction is stored."""
import math,pickle,sys,json,numpy as np
from itertools import groupby
from datetime import date
from scipy.optimize import minimize
S=lambda x:1/(1+math.exp(-max(-30,min(30,x))))
LG=lambda p:math.log(min(max(p,.02),.98)/(1-min(max(p,.02),.98)))
NAMES=['V0','tau2','sm2','qf','kapF','kapD','agel','ageh','m0','use_line']
def run(R,par,use_line=True,use_result=True):
    V0,tau2,sm2,qf,kf,kd,al,ah=[math.exp(x) for x in par[:8]]; m0=par[8]
    mu,V,last={}, {}, {}; out=np.zeros(len(R)); var=np.zeros(len(R)); i=0
    idx=0
    while idx<len(R):
        day=R[idx]['day']; j=idx
        while j<len(R) and R[j]['day']==day: j+=1
        pend=[]
        for k in range(idx,j):
            r=R[k]; a,b=r['ids']; st=[]
            heavy='Heavy' in (r['div'] or '')
            for q,u in enumerate((a,b)):
                if u not in mu: mu[u],V[u]=(m0,V0)
                gap=0 if u not in last else max(0,(date.fromisoformat(day)-date.fromisoformat(last[u])).days/365.25)
                v=min(V0*1.5,V[u]+tau2*gap)
                age=r['s'][q]['age']; ag=-(ah if heavy else al)*max(0,(age or 30)-32)
                st.append((mu[u],v,ag))
            (ma,va,ga),(mb,vb,gb)=st
            d=ma+ga-mb-gb; out[k]=d; var[k]=va+vb
            L=None if (r['market'] is None or not use_line) else LG(r['market'])
            pend.append((r,a,b,ma,va,ga,mb,vb,gb,d,L))
        for r,a,b,ma,va,ga,mb,vb,gb,d,L in pend:
            if L is not None:
                den=va+vb+sm2; e=L-d
                ma+=va/den*e; mb-=vb/den*e; va-=va*va/den; vb-=vb*vb/den
            if use_result and r['y'] is not None:
                d2=ma+ga-mb-gb; p=S(d2); w=kf if r['kind']=='finish' else kd*(.5 if r['kind'] in('close','other') else 1)
                e=(r['y']-p); ma+=w*e*(va/(va+vb))*2; mb-=w*e*(vb/(va+vb))*2
            mu[a],mu[b]=ma,mb; V[a],V[b]=va+qf,vb+qf; last[a]=last[b]=day
        idx=j
    return out,var
if __name__=='__main__':
    R=pickle.load(open(sys.argv[1],'rb')); n0=next(i for i,r in enumerate(R) if r['day']>='2019'); Rt=R[:n0]
    ix=[i for i,r in enumerate(Rt) if r['day']>='2012' and r['elig'] and r['y'] is not None and r['market'] is not None]
    L=np.array([LG(Rt[i]['market']) for i in ix]); y=np.array([Rt[i]['y'] for i in ix])
    res={}
    for mode,(ul,ur) in {'line+result':(1,1),'result only':(0,1),'line only':(1,0)}.items():
        def obj(par):
            d,v=run(Rt,par,ul,ur); d=d[ix]
            pm=1/(1+np.exp(-L)); return (np.logaddexp(0,d)-pm*d).mean()   # soft target: past lines
        x0=np.log([.6,.05,.15,.05,.35,.25,.08,.03]).tolist()+[0.]
        o=minimize(obj,x0,method='Nelder-Mead',options=dict(maxiter=450,xatol=.02,fatol=2e-6))
        d,v=run(Rt,o.x,ul,ur); d=d[ix]
        res[mode]=o.x.tolist(); print(mode,'soft',round(o.fun,5),'hard ll',round((np.logaddexp(0,d)-y*d).mean(),5),'corr',round(np.corrcoef(d,L)[0,1],3),np.exp(o.x[:8]).round(3),o.x[8].round(3),flush=True)
    b=np.array([math.log(Rt[i]['v53']/(1-Rt[i]['v53'])) for i in ix]); print('5.3 same rows hard',(np.logaddexp(0,b)-y*b).mean().round(5),'corr',np.corrcoef(b,L)[0,1].round(3),'market',(np.logaddexp(0,L)-y*L).mean().round(5),len(ix))
    json.dump(res,open(sys.argv[2],'w'))
