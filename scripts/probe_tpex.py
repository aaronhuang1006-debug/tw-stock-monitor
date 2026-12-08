import urllib.request, urllib.parse, time
UA = {"User-Agent": "Mozilla/5.0 (tw-stock-monitor probe)"}
def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, r.read()
tests = [
 ("insti old", "https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php?l=zh-tw&o=json&se=EW&t=D&d=115/12/04", None),
 ("insti new", "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade", urllib.parse.urlencode({"type":"Daily","sect":"EW","date":"2026/12/04","id":"","response":"json"}).encode()),
 ("margin old", "https://www.tpex.org.tw/web/stock/margin_trading/margin_balance/margin_bal_result.php?l=zh-tw&o=json&d=115/12/04", None),
 ("margin new", "https://www.tpex.org.tw/www/zh-tw/margin/balance", urllib.parse.urlencode({"date":"2026/12/04","id":"","response":"json"}).encode()),
 ("openapi insti", "https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading", None),
 ("openapi margin", "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_margin_balance", None),
]
for name, url, data in tests:
    try:
        st, body = get(url, data)
        txt = body.decode("utf-8", "replace")
        i = txt.find("3105")
        print(f"== {name}: {st} bytes={len(body)}")
        print("   head:", txt[:500].replace("\n", " "))
        print("   3105:", txt[max(0, i-200):i+400].replace("\n", " ") if i >= 0 else "not found")
    except Exception as e:
        print(f"== {name}: ERROR {e}")
    time.sleep(3)
