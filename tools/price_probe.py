import urllib.request, urllib.parse
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
urls = [
 "https://api.stock.naver.com/chart/foreign/item/NVDA.O/day?startDateTime=202511010000&endDateTime=202611112359",
 "https://api.stock.naver.com/chart/foreign/item/NVDA.O?periodType=dayCandle&range=1y",
 "https://api.stock.naver.com/chart/foreign/index/.N225/day?startDateTime=202511010000&endDateTime=202611112359",
 "https://ac.stock.naver.com/ac?q=JPM&target=stock",
 "https://ac.stock.naver.com/ac?q=2330&target=stock",
 "https://ac.stock.naver.com/ac?q=ASML&target=stock",
 "https://ac.stock.naver.com/ac?q=7203&target=stock",
 "https://ac.stock.naver.com/ac?q=0700&target=stock",
 "https://ac.stock.naver.com/ac?q=300750&target=stock",
 "https://ac.stock.naver.com/ac?q=SIE&target=stock",
 "https://api.stock.naver.com/chart/foreign/index/.TWII?periodType=dayCandle",
 "https://api.stock.naver.com/chart/foreign/index/.HSI?periodType=dayCandle",
 "https://api.stock.naver.com/chart/foreign/index/.GDAXI?periodType=dayCandle",
 "https://api.stock.naver.com/chart/foreign/index/.CSI300?periodType=dayCandle",
 "https://api.stock.naver.com/chart/foreign/index/.FTSE?periodType=dayCandle",
]
for u in urls:
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=15)
        b = r.read().decode("utf-8", "ignore")
        i = b.find('"localDate"')
        print("OK", u, len(b), b[:330].replace("\n", " "), "| first", b[i:i+30] if i >= 0 else "", "| count", b.count('"localDate"'))
    except Exception as e:
        print("NO", u, str(e)[:120])
