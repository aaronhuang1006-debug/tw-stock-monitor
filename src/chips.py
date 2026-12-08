"""籌碼: who is adding to or cutting each stock (Taiwan only).

Sources (official, one request each covers the whole market):
- TWSE T86       三大法人買賣超日報 (foreign, investment trust, dealer net buy, in shares) — daily
- TWSE MI_MARGN  融資融券餘額 (margin purchase balance, in 張: retail leverage) — daily
- TDCC opendata  集保戶股權分散表 (holders by size bracket) — weekly, only the latest week is published,
                 so each week's aggregate is kept in docs/chips_weekly.json (it can't be re-downloaded later)

Daily data lives in the cached database (chip_daily) and missing days are re-fetched, a few per run.
Nothing here is a backtested signal; the board shows it as information.
"""
import datetime
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

UA = {"User-Agent": "Mozilla/5.0 (tw-stock-monitor; daily personal scan)"}
TWSE_PAUSE = 4.0  # TWSE asks for gentle request rates; ~3 requests per 5 s gets an IP blocked

SCHEMA = """
CREATE TABLE IF NOT EXISTS chip_daily (
    stock_id TEXT NOT NULL, date TEXT NOT NULL,
    foreign_net INTEGER, trust_net INTEGER, dealer_net INTEGER,   -- shares
    margin_balance INTEGER,                                        -- 張 (lots of 1000 shares)
    PRIMARY KEY (stock_id, date)
);
CREATE TABLE IF NOT EXISTS chip_days (date TEXT PRIMARY KEY, t86 INTEGER, margin INTEGER);
CREATE TABLE IF NOT EXISTS chip_days_tpex (date TEXT PRIMARY KEY, t86 INTEGER, margin INTEGER);
"""


def _get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _num(x) -> int:
    try:
        return int(str(x).replace(",", "").strip() or 0)
    except ValueError:
        return 0


def _t86(date: str) -> dict[str, tuple[int, int, int]] | None:
    d = date.replace("-", "")
    j = json.loads(_get(f"https://www.twse.com.tw/rwd/zh/fund/T86?date={d}&selectType=ALLBUT0999&response=json"))
    if j.get("stat") != "OK":
        return None
    f = j["fields"]
    i_code, i_for, i_trust, i_dealer = (f.index("證券代號"), f.index("外陸資買賣超股數(不含外資自營商)"),
                                        f.index("投信買賣超股數"), f.index("自營商買賣超股數"))
    return {r[i_code].strip(): (_num(r[i_for]), _num(r[i_trust]), _num(r[i_dealer])) for r in j["data"]}


def _margin(date: str) -> dict[str, int] | None:
    d = date.replace("-", "")
    j = json.loads(_get(f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={d}&selectType=STOCK&response=json"))
    if j.get("stat") != "OK":
        return None
    for t in j.get("tables", []):
        if "融資融券彙總" in t.get("title", "") and t.get("data"):
            # columns: 代號, 名稱, 融資 買進, 賣出, 現金償還, 前日餘額, 今日餘額, ...
            return {r[0].strip(): _num(r[6]) for r in t["data"] if r[0].strip() and r[0].strip() != "合計"}
    return None


def _roc(date: str) -> str:
    y, m, d = date.split("-")
    return f"{int(y) - 1911}/{m}/{d}"


def _tpex_insti(date: str) -> dict[str, tuple[int, int, int]] | None:
    """TPEx (上櫃) 三大法人買賣明細: columns 4 = 外資(不含外資自營商)買賣超, 13 = 投信, 22 = 自營商合計."""
    j = json.loads(_get("https://www.tpex.org.tw/web/stock/3insti/daily_trade/3itrade_hedge_result.php"
                        f"?l=zh-tw&o=json&se=EW&t=D&d={_roc(date)}"))
    tables = j.get("tables") or []
    rows = tables[0].get("data") if tables else j.get("aaData")
    if not rows:
        return None
    return {r[0].strip(): (_num(r[4]), _num(r[13]), _num(r[22])) for r in rows if len(r) > 22}


def _tpex_margin(date: str) -> dict[str, int] | None:
    """TPEx 融資融券餘額: column 6 = 資餘額(張)."""
    j = json.loads(_get("https://www.tpex.org.tw/web/stock/margin_trading/margin_balance/margin_bal_result.php"
                        f"?l=zh-tw&o=json&d={_roc(date)}"))
    tables = j.get("tables") or []
    rows = tables[0].get("data") if tables else j.get("aaData")
    if not rows:
        return None
    return {r[0].strip(): _num(r[6]) for r in rows if len(r) > 6}


def _store(conn, d: str, t: dict | None, m: dict | None) -> None:
    if t:
        conn.executemany(
            """INSERT INTO chip_daily (stock_id, date, foreign_net, trust_net, dealer_net) VALUES (?,?,?,?,?)
               ON CONFLICT(stock_id, date) DO UPDATE SET foreign_net=excluded.foreign_net,
               trust_net=excluded.trust_net, dealer_net=excluded.dealer_net""",
            [(sid, d, *v) for sid, v in t.items()])
    if m:
        conn.executemany(
            """INSERT INTO chip_daily (stock_id, date, margin_balance) VALUES (?,?,?)
               ON CONFLICT(stock_id, date) DO UPDATE SET margin_balance=excluded.margin_balance""",
            [(sid, d, v) for sid, v in m.items()])


def update_tpex(conn, trading_days: list[str], max_fetch: int = 60) -> dict:
    """Same as update_daily for OTC (上櫃) stocks."""
    conn.executescript(SCHEMA)
    have = {d: (t, m) for d, t, m in conn.execute("SELECT date, t86, margin FROM chip_days_tpex")}
    fetched, failed = 0, []
    for d in sorted(trading_days, reverse=True):
        t_ok, m_ok = have.get(d, (0, 0))
        if t_ok and m_ok:
            continue
        if fetched >= max_fetch:
            break
        try:
            t = None if t_ok else _tpex_insti(d)
            if not t_ok:
                fetched += 1; time.sleep(TWSE_PAUSE)
            m = None if m_ok else _tpex_margin(d)
            if not m_ok:
                fetched += 1; time.sleep(TWSE_PAUSE)
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{d}: {exc}")
            time.sleep(TWSE_PAUSE)
            continue
        _store(conn, d, t, m)
        conn.execute("INSERT INTO chip_days_tpex (date, t86, margin) VALUES (?,?,?) ON CONFLICT(date) DO UPDATE SET "
                     "t86=max(t86, excluded.t86), margin=max(margin, excluded.margin)", (d, int(bool(t or t_ok)), int(bool(m or m_ok))))
        conn.commit()
    return {"requests": fetched, "failed": failed}


def update_daily(conn, trading_days: list[str], max_fetch: int = 60) -> dict:
    """Fill chip_daily for the given trading days (newest first), at most max_fetch requests per run."""
    conn.executescript(SCHEMA)
    have = {d: (t, m) for d, t, m in conn.execute("SELECT date, t86, margin FROM chip_days")}
    fetched, failed = 0, []
    for d in sorted(trading_days, reverse=True):
        t_ok, m_ok = have.get(d, (0, 0))
        if t_ok and m_ok:
            continue
        if fetched >= max_fetch:
            break
        try:
            t = None if t_ok else _t86(d)
            fetched += 0 if t_ok else 1
            if not t_ok:
                time.sleep(TWSE_PAUSE)
            m = None if m_ok else _margin(d)
            fetched += 0 if m_ok else 1
            if not m_ok:
                time.sleep(TWSE_PAUSE)
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{d}: {exc}")
            time.sleep(TWSE_PAUSE)
            continue
        if t:
            conn.executemany(
                """INSERT INTO chip_daily (stock_id, date, foreign_net, trust_net, dealer_net) VALUES (?,?,?,?,?)
                   ON CONFLICT(stock_id, date) DO UPDATE SET foreign_net=excluded.foreign_net,
                   trust_net=excluded.trust_net, dealer_net=excluded.dealer_net""",
                [(sid, d, *v) for sid, v in t.items()])
        if m:
            conn.executemany(
                """INSERT INTO chip_daily (stock_id, date, margin_balance) VALUES (?,?,?)
                   ON CONFLICT(stock_id, date) DO UPDATE SET margin_balance=excluded.margin_balance""",
                [(sid, d, v) for sid, v in m.items()])
        conn.execute("INSERT INTO chip_days (date, t86, margin) VALUES (?,?,?) ON CONFLICT(date) DO UPDATE SET "
                     "t86=max(t86, excluded.t86), margin=max(margin, excluded.margin)", (d, int(bool(t or t_ok)), int(bool(m or m_ok))))
        conn.commit()
    return {"requests": fetched, "failed": failed}


# --- weekly holder brackets (TDCC) ---------------------------------------------------------------
# levels: 1 = 1-999 shares, 2 = 1-5張, 3 = 5-10, 4 = 10-15, 5 = 15-20, 6 = 20-30, 7 = 30-40, 8 = 40-50,
# 9 = 50-100, 10 = 100-200, 11 = 200-400, 12 = 400-600, 13 = 600-800, 14 = 800-1000, 15 = >1000張,
# 16 = adjustment, 17 = total
SMALL = range(1, 9)      # 散戶: under 50張
BIG400 = range(12, 16)   # 大戶: 400張 and up
BIG1000 = (15,)          # 千張大戶


def update_weekly(path: Path, stock_ids: list[str]) -> dict:
    """Download the latest 股權分散表 and add that week's aggregates for our stocks to path."""
    store = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"weeks": {}}
    raw = _get("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5", timeout=120).decode("utf-8-sig", "replace")
    df = pd.read_csv(io.StringIO(raw), dtype=str)
    df.columns = ["date", "sid", "lvl", "people", "shares", "pct"]
    df["sid"] = df["sid"].str.strip()
    df = df[df["sid"].isin(set(stock_ids))]
    if df.empty:
        return {"week": None, "stocks": 0}
    for c in ("lvl", "people", "shares"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype("int64")
    df["pct"] = pd.to_numeric(df["pct"], errors="coerce").fillna(0.0)
    raw_date = df["date"].iloc[0].strip()
    week = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
    out = {}
    for sid, g in df.groupby("sid"):
        by = g.set_index("lvl")
        tot = by.loc[17] if 17 in by.index else None
        if tot is None or not tot["shares"]:
            continue
        out[sid] = {
            "small": round(float(by.loc[by.index.isin(SMALL), "pct"].sum()), 2),
            "big400": round(float(by.loc[by.index.isin(BIG400), "pct"].sum()), 2),
            "big1000": round(float(by.loc[by.index.isin(BIG1000), "pct"].sum()), 2),
            "holders": int(tot["people"]),
            "shares": int(tot["shares"]),
        }
    store["weeks"][week] = out
    store["weeks"] = dict(sorted(store["weeks"].items())[-60:])  # about a year
    path.write_text(json.dumps(store, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {"week": week, "stocks": len(out)}


# --- summary for the board -----------------------------------------------------------------------
def summarize(conn, stock_ids: list[str], end_date: str, weekly_path: Path) -> dict:
    """Per stock: 5/20-day net buying by foreign investors and investment trusts (張 and % of shares),
    20-day change in margin balance, and the latest weekly change in big/small holder shares."""
    conn.executescript(SCHEMA)
    q = (f"SELECT stock_id, date, foreign_net, trust_net, dealer_net, margin_balance FROM chip_daily "
         f"WHERE date <= ? AND stock_id IN ({','.join('?' * len(stock_ids))})")
    df = pd.read_sql_query(q, conn, params=[end_date, *stock_ids])
    weekly = json.loads(weekly_path.read_text(encoding="utf-8")) if weekly_path.exists() else {"weeks": {}}
    weeks = sorted(weekly["weeks"])
    w_now = weekly["weeks"][weeks[-1]] if weeks else {}
    w_prev = weekly["weeks"][weeks[-2]] if len(weeks) > 1 else {}
    days = sorted(df["date"].unique())
    out = {"date": end_date, "days": len(days), "hd": days[-20:], "week": weeks[-1] if weeks else None,
           "week_prev": weeks[-2] if len(weeks) > 1 else None, "s": {}}
    if not days:
        return out
    last5, last20 = set(days[-5:]), set(days[-20:])
    for sid, g in df.groupby("stock_id"):
        if sid.startswith("00"):  # ETFs: flows mostly reflect creations/redemptions, not views on a company
            continue
        g = g.sort_values("date")
        shares = (w_now.get(sid) or {}).get("shares")
        rec = {}
        for n, keep in ((5, last5), (20, last20)):
            sub = g[g["date"].isin(keep)]
            sub = sub.assign(all_net=sub[["foreign_net", "trust_net", "dealer_net"]].fillna(0).sum(axis=1))
            for key, col in (("f", "foreign_net"), ("t", "trust_net"), ("d", "dealer_net"), ("a", "all_net")):
                tot = int(sub[col].fillna(0).sum())
                rec[f"{key}{n}"] = round(tot / 1000)  # 張
                if shares:
                    rec[f"{key}{n}p"] = round(tot / shares * 100, 3)  # % of shares in custody
        # daily net buying (張) for the chart: foreign, trust, dealer on each of the last 20 days
        hist = g[g["date"].isin(last20)].set_index("date")
        rec["h"] = [[round(float(hist.at[d, c]) / 1000) if d in hist.index and pd.notna(hist.at[d, c]) else None
                     for c in ("foreign_net", "trust_net", "dealer_net")] for d in days[-20:]]
        mb = g.dropna(subset=["margin_balance"])
        if len(mb) >= 2:
            cur = int(mb["margin_balance"].iloc[-1])
            base = mb[mb["date"] <= days[-21]] if len(days) > 20 else mb.iloc[:1]
            ref = int(base["margin_balance"].iloc[-1]) if len(base) else int(mb["margin_balance"].iloc[0])
            rec["mb"] = cur
            rec["mb20"] = cur - ref
            rec["mb20p"] = round((cur - ref) / ref * 100, 1) if ref else None
            if shares:
                rec["mb20s"] = round((cur - ref) * 1000 / shares * 100, 3)  # change as % of shares
        now, prev = w_now.get(sid), w_prev.get(sid)
        if now:
            rec["small"], rec["big400"], rec["big1000"], rec["holders"] = now["small"], now["big400"], now["big1000"], now["holders"]
            if prev:
                rec["d_small"] = round(now["small"] - prev["small"], 2)
                rec["d_big400"] = round(now["big400"] - prev["big400"], 2)
                rec["d_holders"] = now["holders"] - prev["holders"]
        out["s"][sid] = rec
    return out


def trading_days(conn, end_date: str, n: int = 25) -> list[str]:
    rows = conn.execute("SELECT DISTINCT date FROM daily_price WHERE date <= ? ORDER BY date DESC LIMIT ?",
                        (end_date, n)).fetchall()
    return [r[0] for r in rows]


def run(conn, stock_ids: list[str], end_date: str, weekly_path: Path) -> dict | None:
    """Everything the daily scan needs; failures are reported, never raised."""
    try:
        st = update_daily(conn, trading_days(conn, end_date))
        print(f"[chips] daily: {st['requests']} requests, failed {st['failed'][:3]}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"[chips] daily update failed: {exc}", file=sys.stderr)
    try:
        wk = update_weekly(weekly_path, stock_ids)
        print(f"[chips] weekly TDCC: {wk}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"[chips] weekly update failed: {exc}", file=sys.stderr)
    try:
        # only fetch OTC data when the universe has stocks the TWSE files don't cover
        known = {r[0] for r in conn.execute("SELECT DISTINCT stock_id FROM chip_daily WHERE date = (SELECT MAX(date) FROM chip_days WHERE t86 = 1)")}
        if any(sid not in known and not sid.startswith("00") for sid in stock_ids):
            tp = update_tpex(conn, trading_days(conn, end_date))
            print(f"[chips] tpex: {tp['requests']} requests, failed {tp['failed'][:3]}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"[chips] tpex update failed: {exc}", file=sys.stderr)
    try:
        mk = update_market(conn, trading_days(conn, end_date))
        print(f"[chips] market: {mk['requests']} requests, failed {mk['failed'][:3]}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"[chips] market update failed: {exc}", file=sys.stderr)
    try:
        out = summarize(conn, stock_ids, end_date, weekly_path)
        try:
            out["market"] = summarize_market(conn, end_date)
        except Exception as exc:  # noqa: BLE001
            print(f"[chips] market summary failed: {exc}", file=sys.stderr)
        return out
    except Exception as exc:  # noqa: BLE001
        print(f"[chips] summary failed: {exc}", file=sys.stderr)
        return None


# --- whole market ---------------------------------------------------------------------------------
# TWSE BFI82U   三大法人買賣金額統計表 (NT$, whole listed market) — daily
# TWSE MI_MARGN selectType=MS 信用交易統計 (融資金額 balance in 仟元) — daily
# TAIFEX futContractsDateDown 三大法人台指期(TXF)未平倉 — one request covers a date range
MARKET_SCHEMA = """
CREATE TABLE IF NOT EXISTS market_chip (
    date TEXT PRIMARY KEY,
    foreign_net REAL, trust_net REAL, dealer_net REAL,   -- NT$
    margin_amt REAL,                                      -- 融資餘額, NT$ thousands
    fut_foreign REAL, fut_trust REAL, fut_dealer REAL     -- TXF net open interest, contracts
);
"""


def _bfi82u(date: str) -> tuple[float, float, float] | None:
    d = date.replace("-", "")
    j = json.loads(_get(f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate={d}&response=json"))
    if j.get("stat") != "OK":
        return None
    rows = {r[0].strip(): _num(r[3]) for r in j["data"]}
    foreign = rows.get("外資及陸資(不含外資自營商)", 0)
    trust = rows.get("投信", 0)
    dealer = rows.get("自營商(自行買賣)", 0) + rows.get("自營商(避險)", 0)
    return float(foreign), float(trust), float(dealer)


def _margin_total(date: str) -> float | None:
    d = date.replace("-", "")
    j = json.loads(_get(f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={d}&selectType=MS&response=json"))
    if j.get("stat") != "OK":
        return None
    for t in j.get("tables", []):
        for r in t.get("data", []):
            if r[0].startswith("融資金額"):
                return float(_num(r[5]))
    return None


def _taifex_txf(start: str, end: str) -> dict[str, dict[str, float]]:
    data = urllib.parse.urlencode({"queryStartDate": start.replace("-", "/"), "queryEndDate": end.replace("-", "/"),
                                   "commodityId": "TXF"}).encode()
    req = urllib.request.Request("https://www.taifex.com.tw/cht/3/futContractsDateDown", data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
    txt = None
    for enc in ("utf-8", "cp950", "big5"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    out: dict[str, dict[str, float]] = {}
    for line in (txt or "").splitlines()[1:]:
        c = [x.strip() for x in line.split(",")]
        if len(c) < 14 or "臺股期貨" not in c[1]:
            continue
        d = c[0].replace("/", "-")
        who = {"外資及陸資": "f", "外資": "f", "投信": "t", "自營商": "d"}.get(c[2])
        if who:
            out.setdefault(d, {})[who] = float(_num(c[13]))
    return out


def update_market(conn, trading_days: list[str], max_fetch: int = 60) -> dict:
    conn.executescript(MARKET_SCHEMA)
    have = {r[0]: r[1:] for r in conn.execute("SELECT date, foreign_net, margin_amt, fut_foreign FROM market_chip")}
    fetched, failed = 0, []
    for d in sorted(trading_days, reverse=True):
        f_ok, m_ok = have.get(d, (None, None, None))[:2]
        if f_ok is not None and m_ok is not None:
            continue
        if fetched >= max_fetch:
            break
        try:
            if f_ok is None:
                v = _bfi82u(d); fetched += 1; time.sleep(TWSE_PAUSE)
                if v:
                    conn.execute("INSERT INTO market_chip (date, foreign_net, trust_net, dealer_net) VALUES (?,?,?,?) "
                                 "ON CONFLICT(date) DO UPDATE SET foreign_net=excluded.foreign_net, trust_net=excluded.trust_net, "
                                 "dealer_net=excluded.dealer_net", (d, *v))
            if m_ok is None:
                m = _margin_total(d); fetched += 1; time.sleep(TWSE_PAUSE)
                if m is not None:
                    conn.execute("INSERT INTO market_chip (date, margin_amt) VALUES (?,?) "
                                 "ON CONFLICT(date) DO UPDATE SET margin_amt=excluded.margin_amt", (d, m))
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{d}: {exc}")
            time.sleep(TWSE_PAUSE)
    # futures: one request for the whole window, refreshed every run (cheap)
    try:
        if trading_days:
            fut = _taifex_txf(min(trading_days), max(trading_days))
            for d, v in fut.items():
                conn.execute("INSERT INTO market_chip (date, fut_foreign, fut_trust, fut_dealer) VALUES (?,?,?,?) "
                             "ON CONFLICT(date) DO UPDATE SET fut_foreign=excluded.fut_foreign, fut_trust=excluded.fut_trust, "
                             "fut_dealer=excluded.fut_dealer", (d, v.get("f"), v.get("t"), v.get("d")))
            conn.commit()
    except Exception as exc:  # noqa: BLE001
        failed.append(f"taifex: {exc}")
    return {"requests": fetched, "failed": failed}


def summarize_market(conn, end_date: str, n: int = 25) -> dict:
    conn.executescript(MARKET_SCHEMA)
    rows = conn.execute("SELECT date, foreign_net, trust_net, dealer_net, margin_amt, fut_foreign, fut_trust, fut_dealer "
                        "FROM market_chip WHERE date <= ? ORDER BY date DESC LIMIT ?", (end_date, n)).fetchall()
    rows = rows[::-1]
    e8 = lambda x: None if x is None else round(x / 1e8, 2)  # NT$ -> 億
    return {"days": [{"d": r[0], "f": e8(r[1]), "t": e8(r[2]), "dl": e8(r[3]),
                      "mg": None if r[4] is None else round(r[4] / 1e5, 1),  # 仟元 -> 億
                      "ff": r[5], "ft": r[6], "fd": r[7]} for r in rows]}
