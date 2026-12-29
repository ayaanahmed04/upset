"""Rebuild the round panel from Cito's RAW files with separate code, then compare with what the site shows.
Run from the project root: python outputs/round-check-2026-12-28/verify.py"""
import collections, glob, json, os, sqlite3, tempfile, unicodedata
R = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
SCRATCH = os.environ.get('ROUND_CHECK_SCRATCH', tempfile.gettempdir())
pub = json.load(open(R + '/data/published/rounds/rounds_2026_12_13_v1/rounds.json'))['fighters']
raw = {}
for p in glob.glob(R + '/data/raw/cito*/**/bouts.json', recursive=True):
    d = json.load(open(p)); d = d.get('response', d); d = d.get('data', []) if isinstance(d, dict) else d
    for b in d or []:
        if isinstance(b, dict) and b.get('roundStats'): raw.setdefault(b['id'], []).append(b)
def pair(x):
    a, b = str(x or '0 of 0').split(' of '); return int(a), int(b)
def sec(x):
    if x in (None, '', '--', '---'): return 0
    m, s = str(x).split(':'); return int(m) * 60 + int(s)
norm = lambda n: ''.join(c for c in unicodedata.normalize('NFKD', n or '').lower() if c.isalnum())
db = sqlite3.connect('file:' + R + '/data/processed/research_2026_11_10_reviewed_v3/upset.sqlite?mode=ro&immutable=1', uri=True)
F = {i: (d, json.loads(p)) for i, d, p in db.execute('select id,event_date,payload from fights')}
names = dict(db.execute('select id,name from fighters'))
link = {}
for l in open(R + '/data/processed/cito_archive_bridge_v2/round_stats_staged.jsonl'):
    r = json.loads(l); fid = 'kaggle_ufc_1994_2026:' + (r.get('candidate_historical_bout_id') or '')
    if fid not in F: continue
    q = F[fid][1]; ids = [q.get('upset_fighter_1_id'), q.get('upset_fighter_2_id')]
    uid = r.get('reviewed_upset_fighter_id') or r.get('proposed_upset_fighter_id')
    if uid not in ids:
        h = [i for i, n in zip(ids, [q['fighter_1_name'], q['fighter_2_name']]) if norm(n) == norm(r['fighter_name'])]
        uid = h[0] if len(h) == 1 else None
    if uid: link[(r['source_bout_id'], norm(r['fighter_name']))] = (fid, uid)
for l in open(R + '/data/processed/cito_current_2026_11_10_reviewed_v3/rounds_staged.jsonl'):
    r = json.loads(l); fid = 'cito:' + r['source_bout_id']
    if fid in F and r.get('upset_fighter_id'): link[(r['source_bout_id'], norm(r['fighter_name']))] = (fid, r['upset_fighter_id'])
def record(rows, u, o, by, last, clk, fid, day):
    for n in range(1, last + 1):
        x, y = by[u][n], by[o][n]
        rows[u].append(dict(fid=fid, day=day, n=n, min=5 if n < last else clk / 60, att=x['sa'], land=x['sl'], td=x['td'],
                            mine=x['td'] >= 1 or x['ctl'] >= 60, opp=y['td'] >= 1 or y['ctl'] >= 60, miss=x['ta'] - x['td'], ctl=x['ctl'], octl=y['ctl']))
rows = collections.defaultdict(list); skipped = collections.Counter()
for bid, vs in raw.items():
    by = collections.defaultdict(dict); fid = None
    for r in vs[-1]['roundStats']:
        k = link.get((bid, norm(r['fighterName'])))
        if k:
            fid = k[0]; sl, sa = pair(r['significantStrikes']); td, ta = pair(r['takedowns'])
            by[k[1]][r['round']] = dict(sl=sl, sa=sa, td=td, ta=ta, ctl=sec(r['controlTime']))
    if not fid or len(by) != 2: skipped['not linked'] += 1; continue
    day, q = F[fid]; res = q.get('reviewed_result') or {}
    last = int(res.get('result_round') or q.get('result_round') or 0); clk = sec(res.get('result_time') or q.get('result_time'))
    if not last or day < '2001': skipped['before 2001 / no result'] += 1; continue
    if any(set(by[u]) != set(range(1, last + 1)) for u in by): skipped['rounds missing'] += 1; continue
    A, B = by
    record(rows, A, B, by, last, clk, fid, day); record(rows, B, A, by, last, clk, fid, day)
for ev in json.load(open(R + '/data/processed/official_results_2026_12_13_v1/results.json'))['events']:
    for b in ev['bouts']:
        rr = (b.get('stat_lines') or {}).get('round_rows', [])
        if not rr or any('distance_attempted' not in x for x in rr): continue
        by = collections.defaultdict(dict)
        for x in rr: by[x['source_fighter_id']][x['round_number']] = dict(sl=x['sig_strikes_landed'], sa=x['sig_strikes_attempted'], td=x['takedowns_landed'], ta=x['takedowns_attempted'], ctl=x['control_seconds'] or 0)
        A, B = [f['id'] for f in b['fighters']]
        record(rows, A, B, by, b['round'], sec(b['time']), b['id'], ev['date']); record(rows, B, A, by, b['round'], sec(b['time']), b['id'], ev['date'])
json.dump({'rows': rows, 'names': names}, open(SCRATCH + '/round_rows.json', 'w'))
def rate(rs):
    m = sum(r['min'] for r in rs); return sum(r['att'] for r in rs) / m if m else None
tot = collections.Counter(); bad = collections.defaultdict(list)
for u, p in pub.items():
    rs = rows.get(u, [])
    if len(rs) != p['rounds']: tot['different round count'] += 1; bad['count'].append((names.get(u), p['rounds'], len(rs), p['last_fight'])); continue
    tot['same round count'] += 1; chk = {}
    if p['r1'] is not None:
        chk['round 1 pace'] = (p['r1'], rate([r for r in rs if r['n'] == 1])); chk['later pace'] = (p['later'], rate([r for r in rs if r['n'] > 1]))
    if p['wrestled']:
        chk['pace not wrestled'] = (p['wrestled']['clean'], rate([r for r in rs if not r['opp']])); chk['pace wrestled'] = (p['wrestled']['thrown'], rate([r for r in rs if r['opp']]))
    if p['wrestles_pct'] is not None: chk['rounds with wrestling'] = (p['wrestles_pct'], 100 * sum(r['mine'] for r in rs) / len(rs))
    for c in p['pace']: chk['pace R%d' % c['round']] = (c['thrown'], rate([r for r in rs if r['n'] == c['round']]))
    for k, (a, b) in chk.items():
        ok = b is not None and abs(a - b) <= (.51 if k == 'rounds with wrestling' else .051)
        tot[k + (': match' if ok else ': MISMATCH')] += 1
        if not ok: bad[k].append((names.get(u), a, b))
print(len(raw), 'raw bouts;', dict(skipped)); print(len(pub), 'fighters on the site')
for k, v in sorted(tot.items()): print(' ', k, v)
for k, v in bad.items(): print('!!', k, len(v), v[:8])
