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
        rows.append((ticker,game,token,rate))
    return {'pairs': rows}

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

import gzip
import os
from urllib.parse import urlencode

def batch(url,body=None):
    req=urllib.request.Request(url,data=body,headers={'Accept':'application/json',
        'Accept-Encoding':'gzip','Content-Type':'application/json',
        'User-Agent':'NBA-paper-research/1.0 (+https://github.com/max0514/polymarket-bot)'})
    with urllib.request.urlopen(req,timeout=2) as response:
        if int(response.headers.get('Age','0'))>0:
            raise ValueError('cached batch')
        raw=response.read()
        if response.headers.get('Content-Encoding')=='gzip':
            raw=gzip.decompress(raw)
        return json.loads(raw)

def snapshot(pool,pairs):
    kurl=K+'/orderbooks?'+urlencode([('tickers',x[0]) for x in pairs])
    body=json.dumps([{'token_id':x[2]} for x in pairs]).encode()
    k=pool.submit(batch,kurl)
    p=pool.submit(batch,'https://clob.polymarket.com/books',body)
    kb={b['ticker']:b['orderbook_fp']['no_dollars'] for b in k.result()['orderbooks']}
    pb={b['asset_id']:b for b in p.result() if b}
    return kb,pb

def evaluate(pairs,kb,pb,stamp):
    for ticker,game,token,rate in pairs:
        bids=kb.get(ticker)
        book=pb.get(token)
        if not bids or not book or not book['asks']:
            continue
        age=stamp-int(book['timestamp'])/1000
        if abs(age)>2:
            continue
        bid,size=max(bids,key=lambda x:D(x[0]))
        ask=min(book['asks'],key=lambda x:D(x['price']))
        k,p=1-D(bid),D(ask['price'])
        if min(D(size),D(ask['size']))<10 or min(k,p)<D('.10') or max(k,p)>=1:
            continue
        yield dict(ticker=ticker,slug=game,token=token,kalshi=str(k),poly=str(p),
                   rate=str(rate),edge=str(10-cost(k,p,rate)),age=round(age,3))

def record(study,rows,previous,stamp):
    positive={}
    for r in rows:
        ticker=r['ticker']
        event=ticker.rsplit('-',1)[0]
        if event in study['trades']:
            continue
        study['quotes']+=1
        study['fee_only']+=int(D(r['edge'])+D('.20')>0)
        if D(r['edge'])<=0:
            continue
        study['signals']+=1
        positive[ticker]=stamp
        if ticker in previous and .5<=stamp-previous[ticker]<=1.5:
            study['trades'][event]=dict(r,cost=str(10-D(r['edge'])),time=datetime.fromtimestamp(stamp,timezone.utc).isoformat())
    return positive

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
    study.setdefault('fee_only',sum(D(r['edge'])+D('.20')>0
        for line in (root/'observations.jsonl').read_text().splitlines()
        for r in json.loads(line)['quotes']))
    duration=int(os.environ.get('TEST_SECONDS','1800'))
    pairs=[]
    if now<END:
        events={}
        for m in get(K+'?series_ticker=KXNBAGAME&status=open&limit=200')['markets']:
            event=m['event_ticker']
            if event not in trades and m['status']=='active':
                events.setdefault(event,[]).append(m['ticker'])
        with ThreadPoolExecutor(4) as pool:
            for result in pool.map(safe_game,events.items()):
                if 'skip' in result:
                    counts[result['skip']]+=1
                else:
                    pairs.extend(result['pairs'])
    start=time.time()
    stop=min(start+duration,END.timestamp())
    previous={}
    ticks=valid=0
    before=study['quotes']
    last=None
    gaps=[]
    deadline=time.monotonic()
    with ThreadPoolExecutor(2) as pool, (root/'signals.jsonl').open('a') as log:
        while pairs and time.time()<stop:
            began=time.monotonic()
            ticks+=1
            try:
                kb,pb=snapshot(pool,pairs)
                stamp=time.time()
                if stamp>=stop:
                    break
                if time.monotonic()-began>1:
                    raise TimeoutError('over one second')
                rows=list(evaluate(pairs,kb,pb,stamp))
                if rows:
                    valid+=1
                    if last is not None and stamp-last>1.5:
                        gaps.append(round(stamp-last,2))
                    last=stamp
                games.update(r['ticker'].rsplit('-',1)[0] for r in rows)
                previous=record(study,rows,previous,stamp)
                for r in rows:
                    if D(r['edge'])+D('.20')>0:
                        print(json.dumps(dict(r,time=stamp)),file=log)
                if ticks<=3 or ticks%120==0:
                    print('Tick',ticks,'books',len(kb),len(pb),'eligible',len(rows),'ms',round(1000*(time.monotonic()-began)),flush=True)
            except Exception as exc:
                previous={}
                counts[type(exc).__name__]+=1
                if ticks<=3:
                    print(type(exc).__name__,str(exc)[:100],flush=True)
                    if isinstance(exc,urllib.error.HTTPError):
                        print(exc.read(150))
                if getattr(exc,'code',None)==429:
                    time.sleep(30)
                elif ticks>=5 and valid==0:
                    break
                else:
                    time.sleep(1)
            deadline+=1
            if deadline<time.monotonic():
                deadline=time.monotonic()+1
            time.sleep(max(0,min(deadline-time.monotonic(),stop-time.time())))
    now=datetime.now(timezone.utc)
    summary=dict(start=start,end=time.time(),attempts=ticks,valid=valid,quotes=study['quotes']-before,
                 pairs=len(pairs),gaps=len(gaps),max_gap=max(gaps,default=0))
    print(summary)
    with (root/'windows.jsonl').open('a') as log:
        print(json.dumps(summary),file=log)
    study['samples']+=valid
    study['ticks']=study.get('ticks',0)+ticks
    study['valid']=study.get('valid',0)+valid
    study['games']=sorted(games)
    study['skips']=dict(counts)
    study['updated']=now.isoformat()
    path.write_text(json.dumps(study,indent=2,sort_keys=True)+'\n')
    fee_only=study['fee_only']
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
| One-second attempts | {study['ticks']} |
| Ticks with eligible quotes | {study['valid']} |
| Unique games priced | {len(games)} |
| Eligible two-leg quotes | {study['quotes']} |
| Positive after fees alone | {fee_only} |
| Positive after fees and slippage | {study['signals']} |
| Confirmed paper trades | {len(trades)} |
| Settled | {len(settled)} |
| Settled net P&L | ${pnl:.4f} |
| Return on settled cost | {roi} |

Each sample checks NBA moneylines by teams and date. Ten contracts per side, one trade per game.
Both best asks must have size 10 and price at least $0.10. Reads must complete within one second.
Polymarket book timestamps must be within two seconds. Kalshi book age is unknown.
We model Kalshi's 7% quadratic fee rounded up to cents, Polymarket's quoted quadratic fee and $0.01 slippage per contract per side.
Positive trades require a second profitable quote on the next tick (0.5–1.5 seconds later). The second price sets cost.
Settlement uses each exchange's own payout. Cancellation rules can differ.
Sampling misses short opportunities. Fills and simultaneous execution are assumptions.
No funds, order submissions or live returns. See study.json for skips and trades and windows.jsonl for timing and gaps.
Quotes include the initial pilot observations in observations.jsonl. Subsequent positive quotes are in signals.jsonl.
Scheduled test windows target one tick per second. Runner delays and stale books reduce coverage.
"""
    (root/'README.md').write_text(report)
    print(report,'Cumulative skips',counts)

if __name__=='__main__':
    run()
