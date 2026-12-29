"""Do the round panel's stats describe the fighter, or just noise? Uses round_rows.json from verify.py."""
import collections, json, math, os, random, statistics as S, tempfile
D = json.load(open(os.environ.get('ROUND_CHECK_SCRATCH', tempfile.gettempdir()) + '/round_rows.json')); rows, names = D['rows'], D['names']
random.seed(1)
def rate(rs, k='att'):
    m = sum(r['min'] for r in rs); return sum(r[k] for r in rs) / m if m >= 5 else None
def later(rs):          # as shown on the site: every round 1 against every later round
    a, b = rate([r for r in rs if r['n'] == 1]), rate([r for r in rs if r['n'] > 1]); return None if not a or b is None else b / a - 1
def later_same(rs):     # only fights that got past round 1
    f = {r['fid'] for r in rs if r['n'] > 1}; return later([r for r in rs if r['fid'] in f])
def standing(rs):       # same fights, and only rounds with under a minute of control either way
    f = {r['fid'] for r in rs if r['n'] > 1}; return later([r for r in rs if r['fid'] in f and r['ctl'] + r['octl'] < 60])
def keep(rs):
    a, b = rate([r for r in rs if not r['opp']]), rate([r for r in rs if r['opp']]); return None if not a or b is None else b / a - 1
def wrest(rs): return sum(r['mine'] for r in rs) / len(rs) if rs else None
def pace(rs): return rate(rs)
def after(rs):
    by = {(r['fid'], r['n']): r for r in rs}; p = [(r, by.get((r['fid'], r['n'] + 1))) for r in rs if r['miss'] >= 2 or r['ctl'] >= 90]
    p = [(a, b) for a, b in p if b and a['min'] == 5 and b['min'] == 5]
    x = sum(a['att'] for a, b in p); return sum(b['att'] for a, b in p) / x - 1 if len(p) >= 3 and x else None
def corr(p):
    x, y = zip(*p); mx, my = S.mean(x), S.mean(y); return sum((a - mx) * (b - my) for a, b in p) / math.sqrt(sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))
group = [u for u, rs in rows.items() if len(rs) >= 15]
print(len(group), 'fighters with 15+ rounds. Repeatability: the stat in half their fights against the other half (0 = noise, 1 = perfect)')
for n, f in [('Strikes thrown per minute, overall', pace), ('Rounds with wrestling', wrest), ('Round 1 to later change, as shown', later), ('  same fights only', later_same), ('  same fights, standing rounds only', standing), ('Change when opponent wrestles', keep), ('Round after wrestling change', after)]:
    rs_ = []
    for t in range(20):
        p = []
        for u in group:
            fs = sorted({r['fid'] for r in rows[u]}); random.shuffle(fs); h = set(fs[::2])
            a, b = f([r for r in rows[u] if r['fid'] in h]), f([r for r in rows[u] if r['fid'] not in h])
            if a is not None and b is not None: p.append((max(-1.5, min(a, 3)) if f is not pace else a, max(-1.5, min(b, 3)) if f is not pace else b))
        rs_.append(corr(p))
    r = S.mean(rs_); print(f'  {n:42s} r={r:5.2f}  full-career reliability={2*r/(1+r):5.2f}  n={len(p)}')
flip = big = tot = 0; ex = []
for u in group:
    a, b = later(rows[u]), later_same(rows[u])
    if a is None or b is None: continue
    tot += 1
    if a * b < 0 and max(abs(a), abs(b)) >= .03: flip += 1
    if abs(a - b) >= .10: big += 1; ex.append((abs(a - b), names[u], round(100 * a), round(100 * b), len(rows[u])))
print('Round 1 to later: same-fight comparison flips direction for', flip, 'and moves 10+ points for', big, 'of', tot); print(sorted(ex, reverse=True)[:8])
# can the shown change be told apart from zero? resample whole fights
sig = c = 0
for u in group:
    fs = collections.defaultdict(list); [fs[r['fid']].append(r) for r in rows[u]]; k = list(fs); v = []
    for t in range(200):
        x = later([r for f in random.choices(k, k=len(k)) for r in fs[f]])
        if x is not None: v.append(x)
    if len(v) < 150: continue
    v.sort(); c += 1; sig += v[int(.025 * len(v))] > 0 or v[int(.975 * len(v))] < 0
print('Change clearly different from zero for', sig, 'of', c, 'fighters')
A = [r for rs in rows.values() for r in rs]
print('League as shown %.0f%%, same fights %.0f%%, standing only %.0f%%' % (100 * later(A), 100 * later_same(A), 100 * standing(A)))
m = [r for r in A if r['mine']]; print('"Rounds with wrestling": %.0f%% had no takedown at all, only a minute of control' % (100 * sum(r['td'] == 0 for r in m) / len(m)))
for nm in ['Charles Oliveira', 'Max Holloway', 'Khabib Nurmagomedov', 'Islam Makhachev', 'Merab Dvalishvili', 'Sean Strickland', 'Ciryl Gane', 'Alex Pereira', 'Justin Gaethje', 'Derrick Lewis', 'Steve Garcia', 'Yair Rodriguez', 'Israel Adesanya', 'Colby Covington', 'Valentina Shevchenko', 'Zhang Weili']:
    for u, n in names.items():
        if n == nm and u in rows:
            g = lambda x: '  —' if x is None else f'{100*x:+4.0f}%'
            rs = rows[u]; print(f'  {nm:22s} rounds {len(rs):3d} pace {pace(rs):4.1f}  later {g(later(rs))} same-fight {g(later_same(rs))} standing {g(standing(rs))} | wrestling rounds {100*wrest(rs):3.0f}% (takedown {100*sum(r["td"]>0 for r in rs)/len(rs):3.0f}%) | when wrestled {g(keep(rs))} | after {g(after(rs))}')
