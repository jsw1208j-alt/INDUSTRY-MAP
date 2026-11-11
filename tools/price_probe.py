import urllib.request, sys
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
urls = [
 "https://fchart.stock.naver.com/sise.nhn?symbol=KOSPI&timeframe=day&count=5&requestType=0",
 "https://fchart.stock.naver.com/sise.nhn?symbol=KOSDAQ&timeframe=day&count=5&requestType=0",
 "https://stooq.com/q/d/l/?s=nvda.us&i=d",
 "https://stooq.com/q/d/l/?s=^spx&i=d",
 "https://stooq.com/q/d/l/?s=7203.jp&i=d",
 "https://api.stock.naver.com/chart/foreign/item/NVDA.O?periodType=dayCandle",
 "https://api.stock.naver.com/chart/foreign/index/.INX?periodType=dayCandle",
 "https://api.stock.naver.com/stock/NVDA.O/basic",
 "https://query2.finance.yahoo.com/v8/finance/chart/NVDA?range=5d&interval=1d",
 "https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol=IBM&apikey=demo",
 "https://financialmodelingprep.com/api/v3/historical-price-full/AAPL?apikey=demo",
]
for u in urls:
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=15)
        b = r.read()
        print("OK", r.status, u, len(b), b[:260].decode("utf-8", "ignore").replace("\n", " | "))
    except Exception as e:
        print("NO", u, str(e)[:120])
