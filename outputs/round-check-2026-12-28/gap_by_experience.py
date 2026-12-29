"""Where does UPSET 6.0 lose to the market? Priced fights since 2019, split by the less experienced fighter's UFC fights."""
import collections, json, math, sqlite3
o = json.load(open('data/processed/market_odds_2026_11_10_v3/odds.json'))
db = sqlite3.connect('file:data/processed/research_2026_11_10_reviewed_v3/upset.sqlite?mode=ro&immutable=1', uri=True)
prior, unpriced, won, cnt, noprice = {}, {}, {}, collections.Counter(), collections.Counter()
batch, last = [], None
for i, d, p in db.execute('select id,event_date,payload from fights order by event_date,id'):
    p = json.loads(p); ids = [p.get('upset_fighter_1_id'), p.get('upset_fighter_2_id')]
    if d != last:
        for u, x in batch: cnt[u] += 1; noprice[u] += x
        batch, last = [], d
    prior[i] = min(cnt[u] for u in ids); unpriced[i] = sum(noprice[u] / max(1, cnt[u]) for u in ids) / 2
    batch += [(u, i not in o) for u in ids]
    r = p.get('reviewed_result') or p; n = [p['fighter_1_name'], p['fighter_2_name']]
    if r.get('winner_name') in n: won[i] = ids[n.index(r['winner_name'])]
ll = lambda q, w: -math.log(max(1e-9, q if w else 1 - q))
G = collections.defaultdict(list); skip = collections.Counter()
for l in open('data/processed/forecast_v6_2026_12_28_v1/forecasts.jsonl'):
    r = json.loads(l); f = r['fight_id']
    if r['date'] < '2019-01-01': continue
    if f not in o: skip['no price'] += 1; continue
    if f not in won: skip['no winner'] += 1; continue
    w = won[f] == r['fighter_ids'][0]; m = o[f]
    q = m['probability_a'] if m['fighter_ids'][0] == r['fighter_ids'][0] else 1 - m['probability_a']
    k = prior[f]; g = '1-2 earlier fights' if k < 3 else '3-5' if k < 6 else '6-9' if k < 10 else '10+'
    if k == 0: g = '0'
    h = 'past prices: all saved' if unpriced[f] == 0 else 'past prices: some missing' if unpriced[f] < .34 else 'past prices: a third or more missing'
    for z in (g, h, 'all'): G[z].append((ll(r['forecast'], w), ll(q, w)))
print(dict(skip)); T = sum(a - b for a, b in G['all'])
for g, v in sorted(G.items()):
    a, b = (sum(x[i] for x in v) / len(v) for i in (0, 1)); sd = math.sqrt(sum((x - y - a + b) ** 2 for x, y in v) / len(v) / len(v))
    print(f'{g:38s} n={len(v):5d} UPSET {a:.4f} market {b:.4f} gap {a-b:+.4f} (+/-{1.96*sd:.4f}) share of gap {sum(x-y for x, y in v)/T:.0%}')
