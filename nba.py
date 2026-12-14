import json, urllib.request
for url in ['https://gamma-api.polymarket.com/events?series_id=10345&closed=false&limit=100','https://clob.polymarket.com/time','https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXNBAGAME&status=open&limit=100']:
    try:
        data=json.load(urllib.request.urlopen(urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":"NBA-paper-research/1.0 (+https://github.com/max0514/polymarket-bot)"}),timeout=10))
        if isinstance(data,list):
            print(len(data), [x['slug'] for x in data[:5]])
            m=next(m for e in data for m in e['markets'] if m.get('sportsMarketType')=='moneyline')
            print({k:m.get(k) for k in ['slug','outcomes','feeSchedule','gameStartTime','description']})
        else: print(len(data['markets']) if isinstance(data,dict) else data)
    except Exception as e: print(url,repr(e))
