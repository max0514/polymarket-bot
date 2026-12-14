import json, urllib.request
for url in ['https://gamma-api.polymarket.com/events/slug/nba-tor-cha-2026-12-14','https://gamma-api.polymarket.com/markets?slug=nba-tor-cha-2026-12-14','https://clob.polymarket.com/markets','https://gamma-api.polymarket.com/events?closed=false&tag_id=745&limit=100']:
    try:
        data=json.load(urllib.request.urlopen(urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":"NBA-paper-research/1.0 (+https://github.com/max0514/polymarket-bot)"}),timeout=10))
        print(url,str(data)[:500])
        if isinstance(data,list): print([e.get("slug") for e in data[:10]])
    except urllib.error.HTTPError as e: print(url,e,e.read(240))
