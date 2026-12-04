"""One-off probe: which institutional / retail-holding data sources are reachable and what they return."""
import json, os, time, urllib.request, urllib.parse

TOKEN = os.environ.get("FINMIND_TOKEN", "")
UA = {"User-Agent": "Mozilla/5.0 (tw-stock-monitor probe)"}


def get(url, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, r.read()


def finmind(dataset, data_id=None, start="2026-11-25", end="2026-12-03"):
    q = {"dataset": dataset, "start_date": start, "end_date": end}
    if data_id:
        q["data_id"] = data_id
    url = "https://api.finmindtrade.com/api/v4/data?" + urllib.parse.urlencode(q)
    try:
        st, body = get(url, {"Authorization": f"Bearer {TOKEN}"} if TOKEN else None)
        j = json.loads(body)
        data = j.get("data") or []
        ids = {d.get("stock_id") for d in data}
        print(f"FinMind {dataset} id={data_id}: status={j.get('status')} msg={j.get('msg')} rows={len(data)} stocks={len(ids)}")
        if data:
            print("   sample:", json.dumps(data[:3], ensure_ascii=False)[:600])
    except Exception as e:
        print(f"FinMind {dataset} id={data_id}: ERROR {e}")


for ds in ["TaiwanStockInstitutionalInvestorsBuySell", "TaiwanStockMarginPurchaseShortSale",
           "TaiwanStockShareholding", "TaiwanStockHoldingSharesPer"]:
    finmind(ds, "2330")
    finmind(ds, None, "2026-12-02", "2026-12-02")
    time.sleep(1)

for name, url in [
    ("TWSE T86 三大法人", "https://www.twse.com.tw/rwd/zh/fund/T86?date=20261202&selectType=ALLBUT0999&response=json"),
    ("TWSE MI_MARGN 融資融券", "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date=20261202&selectType=STOCK&response=json"),
    ("TDCC 集保股權分散表", "https://opendata.tdcc.com.tw/getOD.ashx?id=1-5"),
    ("TWSE openapi 外資持股", "https://openapi.twse.com.tw/v1/fund/MI_QFIIS_sort_20"),
]:
    try:
        st, body = get(url)
        txt = body[:100000].decode("utf-8", "replace")
        print(f"{name}: status={st} bytes={len(body)}")
        print("   head:", txt[:700].replace("\n", " | "))
        if "tdcc" in url:
            lines = body.decode("utf-8", "replace").splitlines()
            print("   lines:", len(lines), "2330 rows:", [l for l in lines if ",2330," in l][:17])
    except Exception as e:
        print(f"{name}: ERROR {e}")
    time.sleep(2)
