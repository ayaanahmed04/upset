import sys,json,argparse,gzip,math,numpy as np,sqlite3
from collections import defaultdict
from pathlib import Path
sys.path.insert(0,'src'); sys.dont_write_bytecode=True
from upset.ratings import build_forecast_v6 as B, forecast_v6 as V
from upset.ratings.v5_research import load_v4
cur=json.load(open('data/published/current.json'))
a=argparse.Namespace(**{**B.DEFAULTS,'rating_snapshot':Path(cur['rating_snapshot'])},results=Path(cur['historical_results']))
F,_=B.load_fights(a); prof=B.load_profiles(a.database)
db=sqlite3.connect(f'file:{a.database}?mode=ro',uri=True); name=dict(db.execute('select id,name from fighters'))
sk={u:(d,[[r[2].get(k) or 0. for k in("striking","wrestling","grappling")] for r in rows]) for u,(d,rows) in load_v4(a.skills/'ratings.jsonl').items()}
out={u:sorted(d for d,_ in r) for u,r in json.load(gzip.open(a.careers))['outside'].items()}
R=defaultdict(list)
for r in map(json.loads,open(a.rating_snapshot/'ratings.jsonl')): R[r['fighter_id']].append((r['event_date'],r['score'],r['strength']))
for u in R: R[u].sort()
e,x,ctx,el=B.replay(F,prof,out,sk)
J=x[:,0]
def before(u,day):
    v=[s for s in R[u] if s[0]<day]; return v[-1] if v else None
rows=[]
for i,f in enumerate(F):
    if f['day']<'2019' or f['day']>'2026-11-08' or not el[i] or f['y'] is None: continue
    p,q=(before(u,f['day']) for u in f['ids'])
    if p and q: rows.append((p[2]-q[2],J[i],f['y'],f['market'] if f['market'] is not None else np.nan,f['day'],min(ctx[i][:1])))
A=np.array([r[:4]+(r[5],) for r in rows],float); y=A[:,2]
def acc(z,k): z=z[k]; return round(float(np.where(z==0,.5,(z>0)==(y[k]==1)).mean()),4)
al=np.ones(len(y),bool); pr=~np.isnan(A[:,3])
print('fights',len(y),'rating higher wins',acc(A[:,0],al),'6.0 strength (incl age) higher wins',acc(A[:,1],al),'| priced',pr.sum(),acc(A[:,0],pr),acc(A[:,1],pr),'market',acc(A[:,3]-.5,pr))
# current boards
lab=e.joint; H=e.history; day='2026-12-28'; act=[u for u in H if u in lab.index and H[u]['last']>='2025-06-15' and H[u]['w']+H[u]['l']>=1]
boards=defaultdict(list)
for u in act:
    d=H[u]['div']
    if not d: continue
    s=lab.mu[lab.index[u]]; ag=e.age(u,day) or 30; adj=s-(V.JOINT['ah'] if 'Heavy' in d else V.JOINT['al'])*max(0,ag-32)
    r=R.get(u); boards[d].append((adj,s,r[-1][2] if r else -9,r[-1][1] if r else 0,H[u]['w'],H[u]['l'],name[u],H[u]['last'],math.sqrt(lab.cov[lab.index[u],lab.index[u]])))
json.dump(boards,open(sys.argv[1],'w'))
for d,b in boards.items():
    print('==',d,len(b)); print(' RATING:',', '.join(f'{t[6]} {t[3]}({t[4]}-{t[5]})' for t in sorted(b,key=lambda t:-t[2])[:15])); print(' 6.0   :',', '.join(f'{t[6]}({t[4]}-{t[5]})' for t in sorted(b,key=lambda t:-t[0])[:15]))
