import math,numpy as np,json,pickle
from strength import run,LG
import joint
lg=lambda p:math.log(min(max(p,1e-4),1-1e-4)/(1-min(max(p,1e-4),1-1e-4)))
def build(R,par,q):
    d_j,v_j=joint.run(R,q,True)
    q0=dict(q); q0['sm2']=1e9; d_j0,_=joint.run([dict(r,market=None) for r in R],q0,True)   # results and performance only, no prices
    d_lr,v_lr=run(R,par['line+result']); d_r,_=run(R,par['result only'],use_line=False); d_l,_=run(R,par['line only'],True,False)
    X=[];cols=None
    for i,r in enumerate(R):
        a,b=r['s']; f={}
        heavy='Heavy' in (r['div'] or ''); wom='Women' in (r['div'] or '')
        f['joint']=d_j[i]; f['joint_g']=d_j[i]/math.sqrt(1+3*v_j[i]/math.pi**2); f['jres']=d_j0[i]; f['lr']=d_lr[i]; f['lr_g']=d_lr[i]/math.sqrt(1+3*v_lr[i]/math.pi**2); f['ln']=d_l[i]; f['rs']=d_r[i]
        f['v51']=lg(r['v51']); f['v53']=lg(r['v53'])
        def D(k,fn=lambda x:x,miss=0.):
            x,y=a[k],b[k]
            f['d_'+k+('' if fn.__name__=='<lambda>' and fn(2)==2 else '_l')]=0. if x is None or y is None else fn(x)-fn(y)
        ag=lambda s:max(0,(s['age'] or 30)-32); yg=lambda s:max(0,27-(s['age'] or 30))
        f['age32']=(ag(a)-ag(b))*(not heavy); f['age32h']=(ag(a)-ag(b))*heavy; f['agey']=yg(a)-yg(b); f['age']=(a['age']-b['age']) if a['age'] and b['age'] else 0.
        f['age36']=max(0,(a['age'] or 30)-36)-max(0,(b['age'] or 30)-36)
        for k in('reach','height'): f[k]=(a[k]-b[k]) if a[k] and b[k] else 0.
        lo=lambda s:math.log1p(s)
        f['n']=lo(a['n'])-lo(b['n']); f['mins']=lo(a['mins'])-lo(b['mins'])
        wr=lambda s:(s['w']+1.5)/(s['w']+s['l']+3)
        f['wr']=wr(a)-wr(b); f['form3']=a['form3']-b['form3']; f['streak']=np.clip(a['streak'],-4,6)-np.clip(b['streak'],-4,6)
        off=lambda s:max(0,min(3,s['off'] if s['off'] is not None else .4)-.75)
        f['off']=off(a)-off(b); f['koL']=a['ko_l']/(a['n']+2)-b['ko_l']/(b['n']+2); f['subL']=a['sub_l']/(a['n']+2)-b['sub_l']/(b['n']+2)
        rk=lambda s:1. if s['since_ko'] is not None and s['since_ko']<.6 else 0.
        f['rko']=rk(a)-rk(b); f['fin']=a['fin_w']/(a['n']+2)-b['fin_w']/(b['n']+2)
        f['pre']=lo(a['pre_pro'])-lo(b['pre_pro']); f['proy']=lo(max(0,a['pro_years']))-lo(max(0,b['pro_years']))
        f['up']=(a['divchg']>0)*1.-(b['divchg']>0)*1.; f['down']=(a['divchg']<0)*1.-(b['divchg']<0)*1.
        sp=lambda s:1. if s['stance']=='Southpaw' else 0.; f['south']=sp(a)-sp(b)
        for k in('sl','sa','td','ta','kd','sub','gr','di','ct'):
            f['net_'+k]=math.log(a['o_'+k]+.1)-math.log(b['o_'+k]+.1); f['def_'+k]=math.log(a['d_'+k]+.1)-math.log(b['d_'+k]+.1)
        f['mtd']=math.log(a['o_td']+.1)+math.log(b['d_td']+.1)-math.log(b['o_td']+.1)-math.log(a['d_td']+.1)
        va,vb=a['v4'] or [0,0,0],b['v4'] or [0,0,0]
        for q,k in enumerate(('v4s','v4w','v4g')): f[k]=va[q]-vb[q]
        f['nov']=((a['n']<=2)*1.-(b['n']<=2)*1.)
        if cols is None: cols=list(f)
        X.append([f[c] for c in cols])
    # symmetric context (identical for both corners)
    C=np.array([[min(s['n'] for s in r['s']),max(s['n'] for s in r['s']),'Heavy' in (r['div'] or ''),'Women' in (r['div'] or ''),max((s['off'] or .4) for s in r['s']),v_j[i]] for i,r in enumerate(R)],float)
    return np.array(X,float),cols,C
