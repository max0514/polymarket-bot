"""Read-only NBA cross-venue paper study."""
import json
import urllib.request
from datetime import datetime, timezone

K = 'https://api.elections.kalshi.com/trade-api/v2/markets'
P = 'https://gamma-api.polymarket.com/markets?slug='
C = 'https://clob.polymarket.com/book?token_id='

def get(url):
    req = urllib.request.Request(url, headers={'Accept':'application/json',
        'User-Agent':'NBA-paper-research/1.0 (+https://github.com/max0514/polymarket-bot)'})
    with urllib.request.urlopen(req, timeout=8) as response:
        return json.load(response)

import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path
from collections import Counter

END = datetime(2027,1,14,9,10,tzinfo=timezone.utc)
TEAMS = dict(zip(
    'ATL BOS BKN CHA CHI CLE DAL DEN DET GSW HOU IND LAC LAL MEM MIA MIL MIN NOP NYK OKC ORL PHI PHX POR SAC SAS TOR UTA WAS'.split(),
    'Hawks Celtics Nets Hornets Bulls Cavaliers Mavericks Nuggets Pistons Warriors Rockets Pacers Clippers Lakers Grizzlies Heat Bucks Timberwolves Pelicans Knicks Thunder Magic 76ers Suns TrailBlazers Kings Spurs Raptors Jazz Wizards'.split(), strict=True))

def slug(event):
    code = event.split('-')[1]
    day = datetime.strptime(code[:7], '%y%b%d').date()
    return f'nba-{code[7:10].lower()}-{code[10:].lower()}-{day}'

def cost(k,p,rate):
    # Ten contracts per leg, one cent adverse movement per contract on each leg.
    kfee = (D('0.07')*10*k*(1-k)).quantize(D('.01'),rounding=ROUND_CEILING)
    pfee = (rate*10*p*(1-p)).quantize(D('.00001'),rounding=ROUND_CEILING)
    return 10*(k+p)+kfee+pfee+D('.20')

def quote(ticker, token):
    start = time.monotonic()
    with ThreadPoolExecutor(2) as pool:
        kf = pool.submit(get, K+'/'+ticker+'/orderbook?depth=1')
        book = get(C+token)
        bids = kf.result()['orderbook_fp']['no_dollars']
    if time.monotonic()-start > 3 or not bids or not book['asks']:
        return None
    if abs(time.time()-int(book['timestamp'])/1000)>90:
        return None
    bid, ks = bids[-1]
    ask = min(book['asks'], key=lambda x:D(x['price']))
    k,p = 1-D(bid),D(ask['price'])
    if min(D(ks),D(ask['size']))<10 or min(k,p)<D('.10') or max(k,p)>=1:
        return None
    return k,p

def inspect_game(item):
    event, tickers = item
    game = slug(event)
    m = next((x for x in get(P+game) if x['slug']==game and x.get('sportsMarketType')=='moneyline'),None)
    if not m or not m.get('acceptingOrders') or m.get('closed') or m['orderMinSize']>10:
        return {'skip':'no active match'}
    names = [n.replace(' ','') for n in json.loads(m['outcomes'])]
    tokens = json.loads(m['clobTokenIds'])
    if len(tokens)!=2 or len(names)!=2 or len(tickers)!=2 or set(names)!={TEAMS[t.split('-')[-1]] for t in tickers}:
        return {'skip':'teams'}
    fees = m['feeSchedule']
    if fees['exponent']!=1 or not m['feesEnabled']:
        return {'skip':'fee model'}
    rate = D(str(fees['rate']))
    rows = []
    for ticker in sorted(tickers):
        other = 1-names.index(TEAMS[ticker.split('-')[-1]])
        token = tokens[other]
        pair = quote(ticker,token)
        if not pair:
            continue
        total = cost(*pair,rate)
        row = dict(ticker=ticker,slug=game,token=token,kalshi=str(pair[0]),poly=str(pair[1]),
                   rate=str(rate),edge=str(10-total))
        rows.append(row)
        if total < 10:
            time.sleep(2)
            again = quote(ticker,token)
            if again and cost(*again,rate)<10:
                row.update(entry=list(map(str,again)),cost=str(cost(*again,rate)))
                break
    return {'quotes':rows} if rows else {'skip':'depth, price or freshness'}

def settle(trade):
    k = get(K+'/'+trade['ticker'])['market']
    p = next(m for m in get(P+trade['slug']) if m['slug']==trade['slug'])
    if k['status']!='finalized' or not p['closed'] or p.get('umaResolutionStatus')!='resolved':
        return
    token = json.loads(p['clobTokenIds']).index(trade['token'])
    a = D(k['settlement_value_dollars'])
    b = D(json.loads(p['outcomePrices'])[token])
    if 0<=a<=1 and 0<=b<=1:
        trade.update(payouts=[str(a),str(b)],pnl=str(10*(a+b)-D(trade['cost'])))

def safe_game(item):
    try:
        return inspect_game(item)
    except Exception as exc:
        print(item[0],type(exc).__name__,str(exc)[:100])
        return {'skip':type(exc).__name__}

def run():
    now = datetime.now(timezone.utc)
    root = Path('results')
    path = root/'study.json'
    study = json.loads(path.read_text()) if path.exists() else dict(trades={},samples=0,quotes=0,signals=0,games=[],skips={})
    trades = study['trades']
    for trade in trades.values():
        if 'pnl' not in trade:
            try:
                settle(trade)
            except Exception as exc:
                print('Pending',trade['ticker'],type(exc).__name__)
    counts = Counter(study['skips'])
    games = set(study['games'])
    rows = []
    if now < END:
        events = {}
        markets = get(K+'?series_ticker=KXNBAGAME&status=open&limit=200')['markets']
        for m in markets:
            event=m['event_ticker']
            if event not in trades and m['status']=='active':
                events.setdefault(event,[]).append(m['ticker'])
        with ThreadPoolExecutor(4) as pool:
            for event,result in zip(events,pool.map(safe_game,events.items())):
                if 'skip' in result:
                    counts[result['skip']]+=1
                    continue
                games.add(event)
                for r in result['quotes']:
                    rows.append(r)
                    study['signals']+=int(D(r['edge'])>0)
                    if 'cost' in r:
                        trades[event]=dict(r,time=now.isoformat())
        study['samples']+=1
        study['quotes']+=len(rows)
        study['games']=sorted(games)
        study['skips']=dict(counts)
        with (root/'observations.jsonl').open('a') as log:
            print(json.dumps(dict(time=now.isoformat(),listed=len(events),quotes=rows)),file=log)
    study['updated']=now.isoformat()
    path.write_text(json.dumps(study,indent=2,sort_keys=True)+'\n')
    fee_only = sum(D(r['edge'])+D('.20')>0
                   for line in (root/'observations.jsonl').read_text().splitlines()
                   for r in json.loads(line)['quotes'])
    settled = [t for t in trades.values() if 'pnl' in t]
    pnl = sum(D(t['pnl']) for t in settled)
    spent = sum(D(t['cost']) for t in settled)
    roi = f'{pnl/spent:.2%}' if spent else 'N/A'
    verdict = ('Inconclusive. No settled paper trades.' if not settled else
               'Inconclusive. Some trades are unresolved.' if len(settled)<len(trades) else
               'Positive simulated profit.' if pnl>0 else 'No positive simulated profit.')
    report=f"""# NBA paper study

{now.isoformat()} · {'Final' if now>=END else 'In progress'} · Ends {END.isoformat()}

{verdict}

| Metric | Value |
|---|---:|
| Samples | {study['samples']} |
| Unique games priced | {len(games)} |
| Eligible two-leg quotes | {study['quotes']} |
| Positive after fees alone | {fee_only} |
| Positive after fees and slippage | {study['signals']} |
| Confirmed paper trades | {len(trades)} |
| Settled | {len(settled)} |
| Settled net P&L | ${pnl:.4f} |
| Return on settled cost | {roi} |

Each sample checks NBA moneylines by teams and date. Ten contracts per side, one trade per game.
Both best asks must have size 10 and price at least $0.10. Reads must complete within three seconds.
Polymarket book timestamps must be within 90 seconds. Kalshi book age is unknown.
We model Kalshi's 7% quadratic fee rounded up to cents, Polymarket's quoted quadratic fee and $0.01 slippage per contract per side.
Positive trades require a second profitable quote after two seconds. The second price sets cost.
Settlement uses each exchange's own payout. Cancellation rules can differ.
Sampling misses short opportunities. Fills and simultaneous execution are assumptions.
No funds, order submissions or live returns. See study.json for skips and trades and observations.jsonl for snapshots.
"""
    (root/'README.md').write_text(report)
    print(report, 'Latest quotes',len(rows),'Cumulative skips',counts)

if __name__=='__main__':
    run()
