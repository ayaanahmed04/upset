import sys,json,pickle,numpy as np
sys.path.insert(0,'outputs/model-ceiling-2026-12-23')
from feats import build
from scipy.optimize import minimize
from sklearn.ensemble import HistGradientBoostingRegressor as G
R=pickle.load(open(sys.argv[1],'rb')); R=[r for r in R if r['day']<'2019']      # 2019+ is not loaded
par=json.load(open(sys.argv[2])); q=json.load(open(sys.argv[3])); X,c,C=build(R,par,q); ci={k:i for i,k in enumerate(c)}
L=lambda p:np.log(np.clip(p,.02,.98)/(1-np.clip(p,.02,.98))); S=lambda x:1/(1+np.exp(-x))
day=np.array([r['day'] for r in R]); y=np.array([np.nan if r['y'] is None else r['y'] for r in R],float); m=np.array([np.nan if r['market'] is None else r['market'] for r in R],float); el=np.array([r['elig'] for r in R])
ok=~np.isnan(y)
def target(a): return np.where(np.isnan(m),y,a*np.nan_to_num(m)+(1-a)*y)
def lin(cols,tr,te,a,ridge,unp=.35):
    k=[ci[x] for x in cols]; sd=X[tr][:,k].std(0)+1e-9; A=X[tr][:,k]/sd; t=target(a)[tr]; w=np.where(np.isnan(m[tr]),unp if a>0 else 1.,1.)
    f=lambda b:((w*(np.logaddexp(0,A@b)-t*(A@b))).sum()+ridge*b@b/2, A.T@(w*(S(A@b)-t))+ridge*b)
    b=minimize(f,np.zeros(len(k)),jac=True,method='L-BFGS-B').x; return X[te][:,k]/sd@b
def gbm(cols,tr,te,a,base=None,**kw):
    k=[ci[x] for x in cols]; F=lambda i:np.c_[X[i][:,k],C[i]]; Fm=lambda i:np.c_[-X[i][:,k],C[i]]
    t=target(a)[tr]; z=L(np.clip(t,.03,.97)) if a==1 else (t-.5)*4; w=np.where(np.isnan(m[tr]),.15 if a==1 else 1.,1.)
    if a==1: z=np.where(np.isnan(m[tr]),(y[tr]-.5)*1.6,z)
    g=G(max_iter=kw.get('it',250),learning_rate=.03,max_leaf_nodes=kw.get('lv',8),min_samples_leaf=60,l2_regularization=20,random_state=0)
    g.fit(np.r_[F(tr),Fm(tr)],np.r_[z,-z],np.r_[w,w]); return (g.predict(F(te))-g.predict(Fm(te)))/2
def wf(fn,start='2010'):
    out=np.full(len(R),np.nan)
    for yy in range(2014,2019):
        tr=np.where((day>=start)&(day<str(yy))&ok&el)[0]; te=np.where((day>=str(yy))&(day<str(yy+1))&el)[0]; out[te]=fn(tr,te)
    return out
ev=ok&el&(day>='2014')&~np.isnan(m); lm=L(m)
def rep(n,z):
    z=z[ev]; print(f"{n:46s} hard {(np.logaddexp(0,z)-y[ev]*z).mean():.5f} soft {(np.logaddexp(0,z)-m[ev]*z).mean():.5f} corr {np.corrcoef(z,lm[ev])[0,1]:.3f} acc {((z>0)==y[ev]).mean():.4f}",flush=True)
print(ev.sum()); rep('market',lm); rep('5.3 (weights saw 2010-18)',X[:,ci['v53']]); rep('line+result raw (params saw 2012-18)',X[:,ci['lr']])
rep('joint raw (params saw 2012-18)',X[:,ci['joint']])
drop=('v53','lr','ln','lr_g','joint')
full=[k for k in c if k not in drop]; nomk=[k for k in full if k!='joint_g']
small=['joint_g','jres','rs','v51','age32','age32h','age36','agey','reach','off','koL','wr','n','proy','v4s','v4w','v4g','net_kd','def_kd','net_sl','def_sl','mtd','nov','down','up']
P={}
for nm,cols in(('full',full),('small',small),('no-price',nomk)):
    for a in(.5,.7,1):
        for rd in((20,60) if nm!='no-price' else (60,)): P[nm,a,rd]=wf(lambda tr,te:lin(cols,tr,te,a,rd)); rep(f'linear {nm} a={a} ridge={rd}',P[nm,a,rd])
    for lv,it in((8,250),(4,400)): P[nm,'g',lv]=wf(lambda tr,te:gbm(cols,tr,te,1,lv=lv,it=it)); rep(f'gbm {nm} leaves={lv}',P[nm,'g',lv])
for nm in('full','small','no-price'):
    for a in(.5,.7,1): rep(f'AVG {nm} linear a={a} r60 + gbm4',(P[nm,a,60]+P[nm,'g',4])/2)
rep('AVG small lin.7 + full gbm4 + joint',(P['small',.7,60]+P['full','g',4]+X[:,ci['joint_g']])/3)
