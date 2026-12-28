import sys
src=open('final.py').read(); src=src[:src.index("lm=np.log")].replace("'2027']","'2028']").replace("range(2014,2027)","(2026,2027)")
exec(src)
# 2026 cards after Nov 7: the model as refit on Jan 1 2026, i.e. exactly the protocol's schedule. Jan 16: refit through Dec 12 2026.
b53=X[:,ci['v53']]; sg=S; rows=[]
for i,r in enumerate(R):
    if r['day']<='2026-11-07': continue
    rows.append((r['day'],r['names'],r['y'],r['market'],S(b53[i]),S(A[i]) if el[i] else None))
lk=[x for x in rows if x[1]!=['Dom Mar Fan','Nikolas Motta'] and x[1]!=['Nikolas Motta','Dom Mar Fan'] and x[0]<'2027' and x[0]!='2026-12-05' and x[2] is not None and x[5] is not None]
f=lambda p,y:-np.log(p if y else 1-p)
for x in lk:
    fav=lambda p:x[1][0 if p>.5 else 1]
    w=x[2]; h=lambda p:p if w else 1-p
    print(x[0],'winner',x[1][0 if w else 1],'over',x[1][1 if w else 0],'| chance given to winner: 5.3/lock %.2f  new %.2f  market %s'%(h(x[4]),h(x[5]),'%.2f'%h(x[3]) if x[3] else '-'))
for nm,sub in(('all locked graded',lk),('priced',[x for x in lk if x[3]])):
    y_=[x[2] for x in sub]; print(nm,len(sub),'lock ll',np.mean([f(x[4],x[2]) for x in sub]).round(4),'acc',sum((x[4]>.5)==x[2] for x in sub),'new ll',np.mean([f(x[5],x[2]) for x in sub]).round(4),'acc',sum((x[5]>.5)==x[2] for x in sub),'mkt',np.mean([f(x[3],x[2]) for x in sub]).round(4) if nm=='priced' else '',sum((x[3]>.5)==x[2] for x in sub) if nm=='priced' else '')
d5=[x for x in rows if x[0]=='2026-12-05' and x[2] is not None and x[5] is not None]; print('Dec 5 (never locked), new model',len(d5),np.mean([f(x[5],x[2]) for x in d5]).round(4),sum((x[5]>.5)==x[2] for x in d5))
print('--- Jan 16 preview'); 
for x in rows:
    if x[0]>'2027': print(x[1],'5.1-base %.2f'%x[4],'new',None if x[5] is None else round(x[5],3))
