import json, urllib.request, urllib.parse, time
UA = {"User-Agent": "Mozilla/5.0 (tw-stock-monitor probe)"}
def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, r.read()
tests = [
 ("BFI82U", "https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate=20261204&response=json", None),
 ("MI_MARGN MS", "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date=20261204&selectType=MS&response=json", None),
 ("TAIFEX openapi", "https://openapi.taifex.com.tw/v1/MarketDataOfMajorInstitutionalTradersDetailsOfFuturesContractsBytheDate", None),
 ("TAIFEX csv", "https://www.taifex.com.tw/cht/3/futContractsDateDown", urllib.parse.urlencode({"queryStartDate":"2026/11/20","queryEndDate":"2026/12/04","commodityId":"TXF"}).encode()),
]
for name, url, data in tests:
    try:
        st, body = get(url, data)
        for enc in ("utf-8", "big5", "cp950"):
            try: txt = body.decode(enc); break
            except UnicodeDecodeError: continue
        print(f"== {name}: {st} bytes={len(body)} enc={enc}")
        print(txt[:1500].replace("\n", " | "))
    except Exception as e:
        print(f"== {name}: ERROR {e}")
    time.sleep(3)
