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

m=get(P+'nba-tor-cha-2026-12-14')[0]
print({k:m.get(k) for k in ['sportsMarketType','outcomes','feeSchedule','feesEnabled','gameStartTime','orderMinSize']})
print(str(get(C+json.loads(m['clobTokenIds'])[0]))[:350])
print(str(get(K+'/KXNBAGAME-26DEC14TORCHA-TOR/orderbook?depth=1'))[:350])
