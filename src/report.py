import csv
import html
import re
import json
from collections import Counter
from pathlib import Path

from . import trend_ui

WEEKLY_BULLISH = ["wma_golden_cross", "w_macd_golden_cross", "w_bb_breakout_upper", "w_new_high"]
WEEKLY_BEARISH = ["wma_death_cross", "w_macd_death_cross", "w_bb_breakout_lower", "w_new_low"]
DAILY_BULLISH = ["ma_golden_cross", "macd_golden_cross", "bb_breakout_upper", "new_high"]
DAILY_BEARISH = ["ma_death_cross", "macd_death_cross", "bb_breakout_lower", "new_low"]
WEEKLY_CODES = WEEKLY_BULLISH + WEEKLY_BEARISH + ["w_rsi_overbought", "w_rsi_oversold", "w_volume_spike"]
# Close crossing its own 5-day / 20-day line. Kept out of 偏多/偏空 so those counts stay comparable with
# earlier days; the 5-day ones fire on ~25% of the universe a day, so they stay off the Telegram lists.
MA5_POS = ["close_above_ma5", "close_below_ma5"]
MA20_POS = ["close_above_ma20", "close_below_ma20"]
MA_POS_CODES = MA20_POS + MA5_POS
BIAS_POS = ["bias_pos_35", "bias_pos_25", "bias_pos_15"]
BIAS_NEG = ["bias_neg_35", "bias_neg_25", "bias_neg_15"]
BIAS_CODES = BIAS_POS + BIAS_NEG
# Groups from the 2016-2026 backtest (backtest/results): 60-day excess return vs the universe average.
# New highs / RSI overbought / upper-band breaks kept outperforming; new lows / RSI oversold / lower-band
# breaks kept underperforming; every crossover (MA, MACD, weekly MA, close vs 5/20-day line) was ~noise.
STRONG = ["w_new_high", "new_high", "w_rsi_overbought", "rsi_overbought", "w_bb_breakout_upper", "bb_breakout_upper"]
WEAK = ["w_new_low", "new_low", "w_rsi_oversold", "rsi_oversold", "w_bb_breakout_lower", "bb_breakout_lower"]
CROSS = ["wma_golden_cross", "wma_death_cross", "w_macd_golden_cross", "w_macd_death_cross",
         "ma_golden_cross", "ma_death_cross", "macd_golden_cross", "macd_death_cross"]
STRONG_SET, WEAK_SET = set(STRONG), set(WEAK)
BACKTEST = {  # numbers quoted on the board; from backtest/results/results.json (2016-01 to 2026-11, 169 stocks)
    "period": "2016–2026",
    "strong": "創新高、RSI超買、突破布林上軌之後60個交易日,平均贏同期170檔平均1.6%~4.5%",
    "weak": "創新低、RSI超賣、跌破布林下軌之後60個交易日,平均輸1.0%~3.2%",
    "cross": "均線、MACD、週線的黃金/死亡交叉,以及站上/跌破5日線、月線,之後的表現跟平均差不多(多在±0.9%內,低於來回交易成本0.585%)",
    "volume": "成交量放大2倍之後60個交易日平均贏1.0%",
    "thermo": "歷史上全市場超賣比例≥30%的37個交易日,之後60個交易日170檔平均漲14.6%(平時6.0%);但只來自約5~6次大跌,樣本很少",
}
RSI_NOTE = {
    "rsi_overbought": "近14日漲勢一面倒;回測多半續強,不是賣訊",
    "w_rsi_overbought": "近14週漲勢一面倒;回測多半續強,不是賣訊",
    "rsi_oversold": "近14日跌勢一面倒;回測多半續弱,不是買訊",
    "w_rsi_oversold": "近14週跌勢一面倒;回測多半續弱,不是買訊",
}
# Mon-Thu preview of the weekly rules on the week so far (screener.screen_weekly_provisional).
WP_BULL = ["wp_wma_golden_cross", "wp_macd_golden_cross", "wp_bb_breakout_upper", "wp_new_high", "wp_rsi_overbought"]
WP_BEAR = ["wp_wma_death_cross", "wp_macd_death_cross", "wp_bb_breakout_lower", "wp_new_low", "wp_rsi_oversold"]
WP_CODES = WP_BULL + WP_BEAR
NOISY_CODES = set(MA5_POS) | set(WP_CODES)  # board only: own filter, not in 全部/觸發 count or Telegram lists  # shown on the board under their own filter; not counted as "觸發", not listed in Telegram

SIGNAL_ORDER = STRONG + WEAK + ["w_volume_spike", "volume_spike"] + BIAS_CODES + CROSS + MA_POS_CODES + WP_CODES

SIGNAL_SECTION_TITLE = {
    "wma_golden_cross": "週線黃金交叉(參考)",
    "wma_death_cross": "週線死亡交叉(參考)",
    "w_macd_golden_cross": "週MACD金叉(參考)",
    "w_macd_death_cross": "週MACD死叉(參考)",
    "w_bb_breakout_upper": "週線突破布林上軌",
    "w_bb_breakout_lower": "週線跌破布林下軌",
    "w_new_high": "創60週新高",
    "w_new_low": "創60週新低",
    "w_rsi_overbought": "週RSI超買(近14週漲勢一面倒,回測多續強)",
    "w_rsi_oversold": "週RSI超賣(近14週跌勢一面倒,回測多續弱)",
    "w_volume_spike": "週成交量異常放大",
    "ma_golden_cross": "均線黃金交叉(參考)",
    "macd_golden_cross": "MACD金叉(參考)",
    "bb_breakout_upper": "突破布林上軌",
    "new_high": "創60日新高",
    "ma_death_cross": "均線死亡交叉(參考)",
    "macd_death_cross": "MACD死叉(參考)",
    "bb_breakout_lower": "跌破布林下軌",
    "new_low": "創60日新低",
    "rsi_overbought": "RSI超買(近14日漲勢一面倒,回測多續強)",
    "rsi_oversold": "RSI超賣(近14日跌勢一面倒,回測多續弱)",
    "volume_spike": "成交量異常放大",
    "close_above_ma20": "站上月線(20日)",
    "close_below_ma20": "跌破月線(20日)",
    "close_above_ma5": "站上5日線",
    "close_below_ma5": "跌破5日線",
    "bias_pos_35": "月線正乖離≥35%",
    "bias_pos_25": "月線正乖離25~35%",
    "bias_pos_15": "月線正乖離15~25%",
    "bias_neg_35": "月線負乖離≥35%",
    "bias_neg_25": "月線負乖離25~35%",
    "bias_neg_15": "月線負乖離15~25%",
    "wp_wma_golden_cross": "週線黃金交叉(本週暫定)",
    "wp_wma_death_cross": "週線死亡交叉(本週暫定)",
    "wp_macd_golden_cross": "週MACD金叉(本週暫定)",
    "wp_macd_death_cross": "週MACD死叉(本週暫定)",
    "wp_bb_breakout_upper": "週線突破布林上軌(本週暫定)",
    "wp_bb_breakout_lower": "週線跌破布林下軌(本週暫定)",
    "wp_new_high": "創60週新高(本週暫定)",
    "wp_new_low": "創60週新低(本週暫定)",
    "wp_rsi_overbought": "週RSI超買(本週暫定)",
    "wp_rsi_oversold": "週RSI超賣(本週暫定)",
}

BULLISH_SIGNALS = set(WEEKLY_BULLISH + DAILY_BULLISH)
BEARISH_SIGNALS = set(WEEKLY_BEARISH + DAILY_BEARISH)

FILTER_CATEGORIES = {
    "bull": {"label": "偏多", "codes": WEEKLY_BULLISH + DAILY_BULLISH, "bg": "#E1F5EE", "text": "#04342C"},
    "bear": {"label": "偏空", "codes": WEEKLY_BEARISH + DAILY_BEARISH, "bg": "#FAECE7", "text": "#4A1B0C"},
    "wbull": {"label": "週線偏多", "codes": WEEKLY_BULLISH, "bg": "#E1F5EE", "text": "#04342C"},
    "wbear": {"label": "週線偏空", "codes": WEEKLY_BEARISH, "bg": "#FAECE7", "text": "#4A1B0C"},
    "overbought": {"label": "RSI超買", "codes": ["rsi_overbought", "w_rsi_overbought"], "bg": "#FAEEDA", "text": "#412402"},
    "oversold": {"label": "RSI超賣", "codes": ["rsi_oversold", "w_rsi_oversold"], "bg": "#E6F1FB", "text": "#042C53"},
    "volume": {"label": "成交量異常", "codes": ["volume_spike", "w_volume_spike"], "bg": "#EEEDFE", "text": "#26215C"},
    "ma20": {"label": "月線(20日)", "codes": MA20_POS, "bg": "#E3EBEC", "text": "#1F3A44"},
    "bias": {"label": "月線乖離≥15%", "codes": BIAS_CODES, "bg": "#F4E9D6", "text": "#6B4A14"},
    "wprov": {"label": "週線(本週暫定)", "codes": WP_CODES, "bg": "#F3F2EE", "text": "#55585F"},
    "ma5": {"label": "5日線", "codes": MA5_POS, "bg": "#E3EBEC", "text": "#1F3A44"},
}

ARTIFACT_CATEGORIES = {
    "strong": {"label": "強勢趨勢", "codes": STRONG, "varBg": "--rise-soft", "varText": "--rise"},
    "weak": {"label": "弱勢趨勢", "codes": WEAK, "varBg": "--fall-soft", "varText": "--fall"},
    "overbought": {"label": "RSI超買(漲勢一面倒)", "codes": ["rsi_overbought", "w_rsi_overbought"], "varBg": "--rise-soft", "varText": "--rise"},
    "oversold": {"label": "RSI超賣(跌勢一面倒)", "codes": ["rsi_oversold", "w_rsi_oversold"], "varBg": "--fall-soft", "varText": "--fall"},
    "volume": {"label": "成交量異常", "codes": ["volume_spike", "w_volume_spike"], "varBg": "--vol-soft", "varText": "--vol"},
    "bias": {"label": "月線負乖離≥15%", "codes": BIAS_NEG, "varBg": "--warn-soft", "varText": "--warn"},
    "biaspos": {"label": "月線正乖離(參考)", "codes": BIAS_POS, "varBg": "--bg", "varText": "--ink-soft"},
    "wprov": {"label": "週線暫定(參考)", "codes": WP_CODES, "varBg": "--bg", "varText": "--ink-soft"},
    "cross": {"label": "交叉(參考)", "codes": CROSS, "varBg": "--bg", "varText": "--ink-soft"},
    "ma20": {"label": "月線(參考)", "codes": MA20_POS, "varBg": "--bg", "varText": "--ink-soft"},
    "ma5": {"label": "5日線(參考)", "codes": MA5_POS, "varBg": "--bg", "varText": "--ink-soft"},
}


TREND_METRICS = [
    {"key": "all", "label": "觸發檔數", "series": [{"name": "觸發", "codes": [c for c in SIGNAL_ORDER if c not in MA_POS_CODES and c not in WP_CODES], "color": "--accent"}]},
    {"key": "bs", "label": "強勢 vs 弱勢", "series": [
        {"name": "強勢趨勢", "codes": STRONG, "color": "--rise"},
        {"name": "弱勢趨勢", "codes": WEAK, "color": "--fall", "dash": "6 4"}]},
    {"key": "rsi", "label": "RSI 超買 vs 超賣", "note": "超買=近14日漲勢一面倒,超賣=跌勢一面倒。全市場超賣檔數暴增通常出現在急跌時。", "series": [
        {"name": "超買(漲勢一面倒)", "codes": ["rsi_overbought", "w_rsi_overbought"], "color": "--rise"},
        {"name": "超賣(跌勢一面倒)", "codes": ["rsi_oversold", "w_rsi_oversold"], "color": "--fall", "dash": "6 4"}]},
    {"key": "wk", "label": "週線強勢 vs 弱勢", "weekly": True,
     "note": "週線訊號只在週收盤判斷(遇週五休市則在下週第一個交易日),所以這張圖以週為單位。強勢=60週新高/週RSI超買/週線突破上軌,弱勢反之。",
     "series": [
        {"name": "週強勢", "codes": [c for c in STRONG if c.startswith("w_")], "color": "--rise"},
        {"name": "週弱勢", "codes": [c for c in WEAK if c.startswith("w_")], "color": "--fall", "dash": "6 4"}]},
]


def _group_by_signal(alerts: list[dict]) -> dict:
    groups: dict[str, list[dict]] = {code: [] for code in SIGNAL_ORDER}
    for a in alerts:
        groups.setdefault(a["signal"], []).append(a)
    return groups


def _group_by_stock(alerts: list[dict]) -> dict:
    by_stock: dict[str, dict] = {}
    for a in alerts:
        entry = by_stock.setdefault(a["stock_id"], {"name": a["stock_name"], "signals": []})
        entry["signals"].append(a["detail"])
    return by_stock


def _top_industries(stock_ids: set, industry_map: dict, top_n: int = 2) -> list[str]:
    counter = Counter(industry_map.get(sid, "其他") for sid in sorted(stock_ids))
    ranked = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))  # ties by name, so reruns agree
    return [f"{name}({cnt}檔)" for name, cnt in ranked[:top_n]]


def build_summary_rows(alerts: list[dict], universe: list[dict], total_universe: int) -> dict:
    """The day at a glance: a headline, an overall tone, and one short row per topic.
    Shared by Telegram (plain lines) and the board (a small labelled grid)."""
    industry_map = {s["stock_id"]: s.get("industry", "其他") for s in universe}
    by_stock = _group_by_stock([a for a in alerts if a["signal"] not in NOISY_CODES])
    if not by_stock:
        return {"headline": f"{total_universe}檔中沒有個股觸發訊號", "tone": "", "rows": []}

    ids = lambda codes: {a["stock_id"] for a in alerts if a["signal"] in codes}  # noqa: E731
    strong, weak = ids(STRONG_SET), ids(WEAK_SET)

    def top_ind(group: set) -> str:
        top = _top_industries(group, industry_map)
        return f"({top[0].split('(')[0]}居多)" if top else ""

    def names(group: set, n: int = 3) -> str:
        order = []
        for a in alerts:  # alerts follow the universe order (largest first)
            if a["stock_id"] in group and a["stock_name"] not in order:
                order.append(a["stock_name"])
        return "、".join(order[:n]) + ("等" if len(order) > n else "")

    if max(len(strong), len(weak)) < 0.05 * total_universe:
        tone = "盤勢平靜"  # a handful either way is not a direction
    elif len(strong) > len(weak) * 1.2:
        tone = "整體偏強"
    elif len(weak) > len(strong) * 1.2:
        tone = "整體偏弱"
    else:
        tone = "強弱互見"
    rows = [("強弱", f"強勢趨勢 {len(strong)} 檔{top_ind(strong) if strong else ''}・弱勢趨勢 {len(weak)} 檔{top_ind(weak) if weak else ''}")]

    ob, os_ = ids({"rsi_overbought"}), ids({"rsi_oversold"})
    share = len(os_) / total_universe if total_universe else 0
    level = "極端" if share >= 0.3 else "偏高" if share >= 0.1 else "正常"
    rows.append(("超買超賣", f"超賣 {len(os_)} 檔(全市場 {share:.0%},{level})・超買 {len(ob)} 檔"))

    bp, bn = ids(set(BIAS_POS)), ids(set(BIAS_NEG))
    if bp or bn:
        far_n = ids({"bias_neg_25", "bias_neg_35"})
        far_p = ids({"bias_pos_25", "bias_pos_35"})
        rows.append(("月線乖離", f"負乖離≥15% {len(bn)} 檔" + (f"(≥25% {len(far_n)} 檔)" if far_n else "")
                     + f"・正乖離≥15% {len(bp)} 檔" + (f"(≥25% {len(far_p)} 檔)" if far_p else "")))

    w_strong = ids({c for c in STRONG if c.startswith("w_")})
    w_weak = ids({c for c in WEAK if c.startswith("w_")})
    w_cross = ids({"wma_golden_cross", "wma_death_cross"})
    wp_up = ids({"wp_bb_breakout_upper", "wp_new_high", "wp_wma_golden_cross"})
    wp_dn = ids({"wp_bb_breakout_lower", "wp_new_low", "wp_wma_death_cross"})
    if w_strong or w_weak or w_cross:
        txt = (f"週收盤:強勢 {len(w_strong)} 檔" + (f"({names(w_strong)})" if w_strong else "")
               + f"・弱勢 {len(w_weak)} 檔" + (f"({names(w_weak)})" if w_weak else ""))
        rows.append(("週線", txt + ("・交叉見週線區塊" if w_cross else "")))
    elif wp_up or wp_dn:
        rows.append(("週線", f"本週暫定:突破/新高/金叉 {len(wp_up)} 檔・跌破/新低/死叉 {len(wp_dn)} 檔(週五收盤才確定)"))

    vol, above, below = ids({"volume_spike"}), ids({"close_above_ma20"}), ids({"close_below_ma20"})
    rows.append(("其他", f"量增 {len(vol)} 檔・站上月線 {len(above)} 檔・跌破月線 {len(below)} 檔"))
    return {"headline": f"{total_universe}檔中{len(by_stock)}檔觸發訊號", "tone": tone, "rows": rows}


def build_market_narrative(alerts: list[dict], universe: list[dict], total_universe: int) -> str:
    """Plain-text version (Telegram, local report): headline line, then one line per topic."""
    sm = build_summary_rows(alerts, universe, total_universe)
    head = sm["headline"] + (f" · {sm['tone']}" if sm["tone"] else "")
    return "\n".join([head] + [f"{label}:{text}" for label, text in sm["rows"]])


SUMMARY_CSS = """
.summary { display: flex; flex-direction: column; gap: 10px; }
.sum-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.tone { font-size: 14px; font-weight: 600; padding: 3px 12px; border-radius: 999px; background: var(--bg); color: var(--ink-soft); }
.tone.weak { background: var(--fall-soft); color: var(--fall); }
.tone.strong { background: var(--rise-soft); color: var(--rise); }
.sum-sub { font-size: 13px; color: var(--ink-soft); }
.sum-rows { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 0; font-size: 14px; line-height: 1.55; }
.sum-rows dt { color: var(--ink-faint); font-size: 12.5px; padding-top: 2px; }
.sum-rows dd { margin: 0; min-width: 0; }
.sum-rows b { font-family: "IBM Plex Mono", monospace; font-weight: 600; font-size: 15px; }
.sum-rows .lvl-極端 { color: var(--paper); background: var(--fall); border-radius: 4px; padding: 0 5px; }
.sum-rows .lvl-偏高 { color: var(--fall); }
"""


def _summary_html(alerts: list[dict], universe: list[dict], total_universe: int) -> str:
    sm = build_summary_rows(alerts, universe, total_universe)
    cls = {"整體偏弱": "weak", "整體偏強": "strong"}.get(sm["tone"], "")
    rows = []
    for label, text in sm["rows"]:
        t = re.sub(r"(\d+%?)(?= 檔|,|\))", r"<b>\1</b>", text)
        t = re.sub(r",(極端|偏高)\)", r',<span class="lvl-\1">\1</span>)', t)
        rows.append(f"<dt>{label}</dt><dd>{t}</dd>")
    tone = f'<span class="tone {cls}">{sm["tone"]}</span>' if sm["tone"] else ""
    return (f'<div class="narrative summary"><div class="sum-head">{tone}<span class="sum-sub">{sm["headline"]}</span></div>'
            f'<dl class="sum-rows">{"".join(rows)}</dl></div>')

def write_csv_report(report_dir: str, run_date: str, alerts: list[dict]) -> str:
    Path(report_dir).mkdir(parents=True, exist_ok=True)
    path = Path(report_dir) / f"{run_date}.csv"
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["股票代號", "股票名稱", "訊號", "說明"])
        for a in alerts:
            writer.writerow([a["stock_id"], a["stock_name"], a["signal"], a["detail"]])
    return str(path)


def _build_unified_payload(alerts: list[dict], universe: list[dict], news_map: dict | None = None,
                            snapshots: list[dict] | None = None) -> list[dict]:
    """One record per stock that has a snapshot for the day (all monitored stocks, not just
    triggered ones) — powers both the triggered-signal browsing view and the by-name/code search."""
    industry_map = {s["stock_id"]: s.get("industry", "其他") for s in universe}
    news_map = news_map or {}

    signals_by_stock: dict[str, list[dict]] = {}
    for a in alerts:
        signals_by_stock.setdefault(a["stock_id"], []).append({"code": a["signal"], "detail": a["detail"]})

    if snapshots:
        payload = []
        for snap in snapshots:
            sid = snap["stock_id"]
            payload.append(
                {
                    **snap,
                    "industry": industry_map.get(sid, "其他"),
                    "signals": signals_by_stock.get(sid, []),
                    "news": news_map.get(sid, []),
                }
            )
        return payload

    # Fallback (no snapshots supplied): triggered stocks only, no indicator values.
    by_stock: dict[str, dict] = {}
    for a in alerts:
        entry = by_stock.setdefault(
            a["stock_id"],
            {"stock_id": a["stock_id"], "name": a["stock_name"], "industry": industry_map.get(a["stock_id"], "其他"),
             "signals": [], "news": news_map.get(a["stock_id"], [])},
        )
        entry["signals"].append({"code": a["signal"], "detail": a["detail"]})
    return list(by_stock.values())


_SEARCH_SCRIPT = """
function normalize(s) { return (s || '').toString().toLowerCase(); }
function matchesSearch(stock, q) {
  q = normalize(q).trim();
  return stock.stock_id.includes(q) || normalize(stock.name).includes(q);
}
function fmt(v, suffix) {
  return (v === null || v === undefined) ? '—' : (v + (suffix || ''));
}
"""


_ROW_HTML_LOCAL = (
    '<td style="font-weight:500;white-space:nowrap">${stock.stock_id}</td>'
    '<td style="white-space:nowrap">${stock.name}</td>'
    '<td style="color:var(--text-secondary);white-space:nowrap">${stock.industry}</td>'
    '<td>${badges}${newsHtml}</td>'
)

_MINI_STATS = [
    ("收盤", "close", ""), ("MA5", "ma5", ""), ("MA20", "ma20", ""), ("MA60", "ma60", ""),
    ("RSI", "rsi", ""), ("MACD", "macd", ""), ("MACD訊號", "macd_signal", ""),
    ("布林上軌", "bb_upper", ""), ("布林下軌", "bb_lower", ""), ("量比", "vol_ratio", "x"),
    ("週MA5", "wma5", ""), ("週MA20", "wma20", ""), ("週RSI", "wrsi", ""), ("週MACD", "wmacd", ""),
    ("週MACD訊號", "wmacd_signal", ""), ("週布林上軌", "wbb_upper", ""), ("週布林下軌", "wbb_lower", ""),
    ("週量比", "wvol_ratio", "x"),
]

_CARD_STATS_JS = "[" + ",".join(f'["{label}","{key}","{suffix}"]' for label, key, suffix in _MINI_STATS) + "]"

_CARD_HTML_FN = f"""
function cardHtml(stock) {{
  const badges = stock.signals.map(sig => {{
    const cat = codeCategory(sig.code);
    const style = badgeStyle(cat);
    return `<span class="badge" style="${{style}}">${{sig.detail}}</span>`;
  }}).join('');
  const badgesHtml = badges ? `<div class="stock-card-badges">${{badges}}</div>` : '';
  const news = (stock.news || []).map(n => `<a href="${{n.link}}" target="_blank" rel="noopener">↗ ${{n.title}}</a>`).join('');
  const newsHtml = news ? `<div class="news">${{news}}</div>` : '';
  const grid = {_CARD_STATS_JS}.map(([label, key, suffix]) =>
    `<div class="mini-stat"><p class="label">${{label}}</p><p class="value">${{fmt(stock[key], suffix)}}</p></div>`
  ).join('');
  return `<div class="stock-card">
    <div class="stock-card-head"><span class="code">${{stock.stock_id}}</span><span class="name">${{stock.name}}</span><span class="industry">${{stock.industry}}</span></div>
    ${{badgesHtml}}
    <div class="mini-grid">${{grid}}</div>
    ${{newsHtml}}
  </div>`;
}}
"""


def write_html_report(report_dir: str, run_date: str, alerts: list[dict], universe: list[dict],
                       news_map: dict | None = None, snapshots: list[dict] | None = None) -> str:
    Path(report_dir).mkdir(parents=True, exist_ok=True)
    path = Path(report_dir) / f"{run_date}.html"

    narrative = build_market_narrative(alerts, universe, len(universe))
    bullish_ids = {a["stock_id"] for a in alerts if a["signal"] in BULLISH_SIGNALS}
    bearish_ids = {a["stock_id"] for a in alerts if a["signal"] in BEARISH_SIGNALS}
    triggered_count = len({a["stock_id"] for a in alerts})
    payload = _build_unified_payload(alerts, universe, news_map, snapshots)

    html = f"""<!DOCTYPE html>
<html lang="zh-Hant" data-theme="light"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>台股監測報表 {run_date}</title>
<style>
:root {{
  --bg: #ffffff; --card: #f5f5f4; --text: #1a1a1a; --text-secondary: #6b6b68;
  --border: #e2e2df; --border-strong: #c7c7c3; --accent-bg: #e6f1fb; --accent-text: #185fa5;
  --success: #0f6e56; --danger: #993c1d;
}}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg: #1c1c1a; --card: #292926; --text: #f0f0ee; --text-secondary: #a8a8a4;
    --border: #3a3a37; --border-strong: #4d4d49; --accent-bg: #0c447c; --accent-text: #b5d4f4;
    --success: #5dcaa5; --danger: #f0997b; }}
}}
* {{ box-sizing: border-box; }}
body {{ font-family: -apple-system, "PingFang TC", sans-serif; margin: 0; padding: 24px; background: var(--bg); color: var(--text); max-width: 960px; }}
h1 {{ font-size: 20px; font-weight: 500; margin: 0 0 16px; }}
.narrative {{ background: var(--card); padding: 16px; border-radius: 12px; line-height: 1.7; margin-bottom: 20px; font-size: 14px; }}
.stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }}
.stat {{ background: var(--card); border-radius: 12px; padding: 14px; }}
.stat .label {{ font-size: 12px; color: var(--text-secondary); margin: 0 0 4px; }}
.stat .value {{ font-size: 22px; font-weight: 500; margin: 0; }}
.search {{ display: flex; gap: 8px; margin-bottom: 14px; }}
.search input {{ flex: 1; padding: 8px 12px; border-radius: 8px; border: 1px solid var(--border-strong); background: var(--bg); color: var(--text); font-size: 14px; font-family: inherit; }}
.search button {{ border-radius: 8px; border: 1px solid var(--border-strong); background: transparent; color: var(--text-secondary); padding: 6px 14px; font-size: 13px; cursor: pointer; font-family: inherit; }}
.filters {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }}
.filters button {{ border-radius: 8px; border: 1px solid var(--border-strong); background: transparent; color: var(--text); padding: 6px 14px; font-size: 13px; cursor: pointer; font-family: inherit; }}
.filters button.active {{ border-color: var(--accent-text); background: var(--accent-bg); color: var(--accent-text); }}
table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
th {{ text-align: left; padding: 8px 10px; color: var(--text-secondary); font-weight: 500; border-bottom: 1px solid var(--border-strong); }}
td {{ padding: 8px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }}
.badge {{ display: inline-block; border-radius: 8px; padding: 2px 8px; font-size: 12px; margin: 2px 4px 2px 0; white-space: nowrap; }}
.news {{ margin-top: 4px; font-size: 12px; }}
.news a {{ color: var(--accent-text); text-decoration: none; display: block; margin: 2px 0; }}
.news a:hover {{ text-decoration: underline; }}
.cards {{ display: flex; flex-direction: column; gap: 12px; }}
.stock-card {{ background: var(--card); border-radius: 12px; padding: 16px; }}
.stock-card-head {{ display: flex; align-items: baseline; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }}
.stock-card-head .code {{ font-weight: 500; font-size: 16px; }}
.stock-card-head .name {{ font-size: 16px; }}
.stock-card-head .industry {{ font-size: 12px; color: var(--text-secondary); }}
.stock-card-badges {{ margin-bottom: 10px; }}
.mini-grid {{ display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; margin-bottom: 8px; }}
.mini-stat {{ background: var(--bg); border-radius: 8px; padding: 8px 10px; }}
.mini-stat .label {{ font-size: 11px; color: var(--text-secondary); margin: 0 0 2px; }}
.mini-stat .value {{ font-size: 15px; font-weight: 500; margin: 0; }}
#empty-msg {{ display: none; color: var(--text-secondary); font-size: 13px; padding: 16px 0; }}
@media (max-width: 560px) {{ .mini-grid {{ grid-template-columns: repeat(2, 1fr); }} }}
</style></head>
<body>
<h1>台股技術指標監測報表 — {run_date}</h1>
<div class="narrative">{narrative}</div>

<div class="stats">
  <div class="stat"><p class="label">監測檔數</p><p class="value">{len(universe)}</p></div>
  <div class="stat"><p class="label">觸發訊號</p><p class="value">{triggered_count}</p></div>
  <div class="stat"><p class="label">偏多訊號</p><p class="value" style="color:var(--success)">{len(bullish_ids)}</p></div>
  <div class="stat"><p class="label">偏空訊號</p><p class="value" style="color:var(--danger)">{len(bearish_ids)}</p></div>
</div>

<div class="search">
  <input type="text" id="search-input" placeholder="搜尋代號或名稱(例如 2330 或 台積電),查任一檔目前指標數值">
  <button type="button" id="search-clear">清除</button>
</div>

<div id="filters" class="filters"></div>
<div id="table-wrap">
<table>
  <thead><tr><th>代號</th><th>名稱</th><th>產業</th><th>觸發訊號</th></tr></thead>
  <tbody id="rows"></tbody>
</table>
</div>
<div id="cards" class="cards" style="display:none"></div>
<p id="empty-msg"></p>

<script>
const STOCKS = {json.dumps(payload, ensure_ascii=False)};
const CATS = {json.dumps(FILTER_CATEGORIES, ensure_ascii=False)};
{_SEARCH_SCRIPT}
function codeCategory(code) {{
  for (const key in CATS) {{ if (CATS[key].codes.includes(code)) return key; }}
  return null;
}}
function stockCats(stock) {{
  const s = new Set();
  stock.signals.forEach(sig => {{ for (const k in CATS) {{ if (CATS[k].codes.includes(sig.code)) s.add(k); }} }});
  return s;
}}
function badgeStyle(cat) {{
  return cat ? `background:${{CATS[cat].bg}};color:${{CATS[cat].text}}` : 'background:var(--card);color:var(--text-secondary)';
}}
{_CARD_HTML_FN}

let activeFilter = 'all';
let searchQuery = '';

function renderFilters() {{
  const el = document.getElementById('filters');
  if (searchQuery.trim()) {{ el.style.display = 'none'; return; }}
  el.style.display = 'flex';
  const triggered = STOCKS.filter(s => s.signals.length > 0);
  const counts = {{ all: triggered.length }};
  Object.keys(CATS).forEach(k => {{ counts[k] = triggered.filter(a => stockCats(a).has(k)).length; }});
  el.innerHTML = '';
  const items = [['all', '全部']].concat(Object.keys(CATS).map(k => [k, CATS[k].label]));
  items.forEach(([key, label]) => {{
    const btn = document.createElement('button');
    btn.textContent = `${{label}} (${{counts[key]}})`;
    btn.className = key === activeFilter ? 'active' : '';
    btn.onclick = () => {{ activeFilter = key; render(); }};
    el.appendChild(btn);
  }});
}}

function getVisible() {{
  if (searchQuery.trim()) {{
    return STOCKS.filter(s => matchesSearch(s, searchQuery));
  }}
  const triggered = STOCKS.filter(s => s.signals.length > 0);
  return activeFilter === 'all' ? triggered : triggered.filter(s => stockCats(s).has(activeFilter));
}}

function render() {{
  renderFilters();
  const visible = getVisible();
  const searching = searchQuery.trim().length > 0;
  const emptyMsg = document.getElementById('empty-msg');
  const tableWrap = document.getElementById('table-wrap');
  const cardsWrap = document.getElementById('cards');

  if (!visible.length) {{
    emptyMsg.style.display = 'block';
    emptyMsg.textContent = searching
      ? `查無「${{searchQuery}}」相關股票(僅收錄台灣50+中型100共{len(universe)}檔)`
      : '沒有符合這個篩選條件的股票。';
  }} else {{
    emptyMsg.style.display = 'none';
  }}

  tableWrap.style.display = searching ? 'none' : 'block';
  cardsWrap.style.display = searching ? 'flex' : 'none';

  if (searching) {{
    cardsWrap.innerHTML = visible.map(cardHtml).join('');
    return;
  }}

  const rows = document.getElementById('rows');
  rows.innerHTML = '';
  visible.forEach(stock => {{
    const tr = document.createElement('tr');
    const badges = stock.signals.map(sig => `<span class="badge" style="${{badgeStyle(codeCategory(sig.code))}}">${{sig.detail}}</span>`).join('');
    const news = (stock.news || []).map(n => `<a href="${{n.link}}" target="_blank" rel="noopener">↗ ${{n.title}}</a>`).join('');
    const newsHtml = news ? `<div class="news">${{news}}</div>` : '';
    tr.innerHTML = `{_ROW_HTML_LOCAL}`;
    rows.appendChild(tr);
  }});
}}

document.getElementById('search-input').addEventListener('input', (e) => {{ searchQuery = e.target.value; render(); }});
document.getElementById('search-clear').addEventListener('click', () => {{ searchQuery = ''; document.getElementById('search-input').value = ''; render(); }});
render();
</script>
</body></html>"""
    path.write_text(html, encoding="utf-8")
    return str(path)


_ROW_HTML_ARTIFACT = (
    '<td class="code">${stock.stock_id}</td>'
    '<td class="name">${stock.name}${mineTags(stock.stock_id)}</td>'
    '<td class="industry">${stock.industry}</td>'
    '<td>${badges}${newsHtml}</td>'
)

_CARD_HTML_FN_ARTIFACT = f"""
function cardHtml(stock) {{
  const badges = stock.signals.map(sigBadge).join('');
  const badgesHtml = badges ? `<div class="stock-card-badges">${{badges}}</div>` : '';
  const news = (stock.news || []).map(n => `<a href="${{n.link}}" target="_blank" rel="noopener">↗ ${{n.title}}</a>`).join('');
  const newsHtml = news ? `<div class="news">${{news}}</div>` : '';
  const grid = {_CARD_STATS_JS}.map(([label, key, suffix]) =>
    `<div class="mini-stat"><p class="label">${{label}}</p><p class="value">${{fmt(stock[key], suffix)}}</p></div>`
  ).join('');
  return `<div class="stock-card">
    <div class="stock-card-head"><span class="code">${{stock.stock_id}}</span><span class="name">${{stock.name}}</span><span class="industry">${{stock.industry}}</span>${{listToggles(stock.stock_id)}}</div>
    ${{badgesHtml}}
    ${{stockChartHtml(stock)}}
    ${{chipHtml(stock)}}
    ${{noteBox(stock.stock_id)}}
    <details class="more-stats"><summary>全部指標數值<span class="ms-peek">RSI ${{fmt(stock.rsi)}} · 量比 ${{fmt(stock.vol_ratio, 'x')}} · 週RSI ${{fmt(stock.wrsi)}}</span></summary><div class="mini-grid">${{grid}}</div></details>
    ${{newsHtml}}
    ${{stockHistoryHtml(stock)}}
  </div>`;
}}
"""


# ---- Weekly MA cross panel (artifact / Pages only). Plain strings, spliced into the f-string page. ----
# Weekly crosses are only judged on the weekly close, so on every other day they vanish from the
# signal table. This panel reads HIST and keeps showing the latest weekly close until the next one.
WEEKLY_CROSS_CSS = """
.wx { background: var(--paper); border: 1px solid var(--line); border-radius: 10px; padding: 16px 18px 14px; margin-bottom: 18px; box-shadow: var(--shadow); }
.wx[hidden] { display: none; }
.wx-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.wx-head h2 { font-family: "Source Serif 4", Georgia, serif; font-size: 18px; font-weight: 600; margin: 0; }
.wx-when { font-family: "IBM Plex Mono", monospace; font-size: 12.5px; color: var(--ink-soft); }
.wx-when.today { color: var(--accent); font-weight: 500; }
.wx-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; align-items: start; }
.wx-col { min-width: 0; border-radius: 8px; padding: 12px 12px 10px; border-left: 4px solid; }
.wx-col.gold { background: var(--rise-soft); border-color: var(--rise); }
.wx-col.death { background: var(--fall-soft); border-color: var(--fall); }
.wx-col h3 { margin: 0 0 8px; font-size: 14px; font-weight: 600; display: flex; align-items: baseline; gap: 8px; }
.wx-col.gold h3 { color: var(--rise); }
.wx-col.death h3 { color: var(--fall); }
.wx-col h3 b { font-family: "IBM Plex Mono", monospace; font-size: 22px; font-weight: 500; line-height: 1; }
.wx-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.wx-chip { font-family: inherit; font-size: 12.5px; padding: 4px 9px; border-radius: 6px; border: 0; cursor: pointer; color: var(--paper); font-weight: 500; }
.wx-chip .c { font-family: "IBM Plex Mono", monospace; opacity: .85; margin-right: 5px; }
.wx-col.gold .wx-chip { background: var(--paper); color: var(--rise); box-shadow: inset 0 0 0 1px var(--rise); }
.wx-col.death .wx-chip { background: var(--paper); color: var(--fall); box-shadow: inset 0 0 0 1px var(--fall); }
.wx-chip:hover { filter: brightness(1.08); }
.wx-chip:focus-visible, .wx-prev summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.wx-none { font-size: 12.5px; color: var(--ink-faint); margin: 0; }
.wx-prev { margin-top: 10px; font-size: 12.5px; color: var(--ink-soft); }
.wx-prev summary { cursor: pointer; width: fit-content; }
.wx-prev-row { display: grid; grid-template-columns: 52px 1fr; gap: 4px 10px; padding: 6px 0; border-bottom: 1px solid var(--line); }
.wx-prev-row:last-child { border-bottom: none; }
.wx-prev-row .d { font-family: "IBM Plex Mono", monospace; color: var(--ink-faint); }
.wx-prev-row .g { color: var(--rise); }
.wx-prev-row .x { color: var(--fall); }
.wx-prev-row div { min-width: 0; }
.wx-note { font-size: 12px; color: var(--ink-faint); margin: 8px 0 0; }
.wx-prov { margin-top: 10px; padding: 10px 12px; border: 1px dashed var(--line-strong); border-radius: 8px; font-size: 12.5px; color: var(--ink-soft); line-height: 1.7; }
.wx-prov[hidden] { display: none; }
.wx-prov b { color: var(--ink); font-weight: 600; }
.wx-prov .g { color: var(--rise); margin-right: 4px; }
.wx-prov .x { color: var(--fall); margin-right: 4px; }
@media (max-width: 560px) { .wx-cols { grid-template-columns: 1fr; } }
"""

WEEKLY_CROSS_HTML = """
  <section id="wx" class="wx" aria-label="週線交叉">
    <div class="wx-head"><h2>週線交叉</h2><span id="wx-when" class="wx-when"></span></div>
    <div class="wx-cols">
      <div class="wx-col gold"><h3>黃金交叉 <b id="wx-g-n">0</b></h3><div id="wx-g" class="wx-chips"></div></div>
      <div class="wx-col death"><h3>死亡交叉 <b id="wx-d-n">0</b></h3><div id="wx-d" class="wx-chips"></div></div>
    </div>
    <div id="wx-prov" class="wx-prov" hidden></div>
    <details class="wx-prev"><summary>前幾週的週線交叉</summary><div id="wx-prev"></div></details>
    <p class="wx-note">5週線與20週線交叉,只在週收盤判斷。下一次週收盤之前,這裡都保留最近一週的結果;點股票可查看指標與走勢。<br>回測(2016–2026):週線死叉之後60個交易日平均只輸同期平均0.9%、且只在2021年後成立,金叉約0%。當作中期趨勢的參考,不是買賣訊號。</p>
  </section>
"""

WEEKLY_CROSS_JS = """
// Badge look follows the backtest: strong/weak continuation in red/green, crossovers as neutral outlines.
const WP_BULL_SET = new Set(["wp_wma_golden_cross", "wp_macd_golden_cross", "wp_bb_breakout_upper", "wp_new_high", "wp_rsi_overbought"]);
function sigStyle(code) {
  if (code.startsWith("wp_")) {
    const tone = WP_BULL_SET.has(code) ? "rise" : "fall";
    return `background:transparent;color:var(--${tone});border:1px dashed var(--${tone});padding:2px 8px`;
  }
  if (code.startsWith("bias_")) {
    const tone = code.startsWith("bias_pos") ? "rise" : "fall";
    return code.endsWith("_35") ? `background:var(--${tone});color:var(--paper);font-weight:600`
         : code.endsWith("_25") ? `background:var(--${tone}-soft);color:var(--${tone});font-weight:600;box-shadow:inset 0 0 0 1px var(--${tone})`
         : `background:var(--${tone}-soft);color:var(--${tone})`;
  }
  const cat = codeCategory(code);
  if (cat === "cross" || cat === "ma20" || cat === "ma5")
    return "background:transparent;color:var(--ink-soft);box-shadow:inset 0 0 0 1px var(--line-strong)";
  return badgeStyle(cat);
}
function sigBadge(sig) {
  const note = RSI_NOTE[sig.code];
  if (!note) return `<span class="badge" style="${sigStyle(sig.code)}">${sig.detail}</span>`;
  return `<span class="badge rsi" style="${sigStyle(sig.code)}" title="${note}">${sig.detail}<span class="bnote">${note}</span></span>`;
}
function renderWeeklyCross() {
  const sec = document.getElementById("wx");
  const codes = HIST.codes || [], days = HIST.days || [];
  const gi = codes.indexOf("wma_golden_cross"), di = codes.indexOf("wma_death_cross");
  const wIdx = new Set(codes.map((c, i) => (c.startsWith("w_") || c.startsWith("wma_")) ? i : -1).filter(i => i >= 0));
  const order = {}, names = {};
  STOCKS.forEach((s, i) => { order[s.stock_id] = i; names[s.stock_id] = s.name; });
  const weekDays = days.filter(d => Object.values(d.s || {}).some(v => v.some(i => wIdx.has(i))));
  if (gi < 0 || di < 0 || !weekDays.length) { sec.dataset.empty = "1"; sec.hidden = true; return; }
  const pick = (d, idx) => Object.keys(d.s).filter(id => d.s[id].includes(idx)).sort((a, b) => (order[a] ?? 1e9) - (order[b] ?? 1e9));
  const wd = ds => "日一二三四五六"[new Date(ds + "T00:00:00").getDay()];
  const md = ds => ds.slice(5).replace("-", "/");
  const last = weekDays[weekDays.length - 1];
  const today = days.length && days[days.length - 1].d === last.d;
  const when = document.getElementById("wx-when");
  when.textContent = today ? `今天週收盤判斷 · ${last.d}` : `最近一次週收盤:${last.d}(週${wd(last.d)})`;
  when.className = "wx-when" + (today ? " today" : "");
  const fill = (id, list) => {
    document.getElementById(id + "-n").textContent = list.length;
    const el = document.getElementById(id);
    el.innerHTML = list.length ? "" : '<p class="wx-none">這週沒有</p>';
    list.forEach(sid => {
      const b = document.createElement("button"); b.type = "button"; b.className = "wx-chip";
      b.innerHTML = `<span class="c">${sid}</span>${names[sid] || ""}`;
      b.addEventListener("click", () => {
        openStock(sid);
      });
      el.appendChild(b);
    });
  };
  fill("wx-g", pick(last, gi));
  fill("wx-d", pick(last, di));
  const prov = document.getElementById("wx-prov");
  const pg = STOCKS.filter(s => s.signals.some(g => g.code === "wp_wma_golden_cross"));
  const pd = STOCKS.filter(s => s.signals.some(g => g.code === "wp_wma_death_cross"));
  if (!today && (pg.length || pd.length)) {
    const chip = s => `<button type="button" class="wx-link" data-sid="${s.stock_id}">${s.name}</button>`;
    prov.innerHTML = `<b>本週到目前為止(暫定,週五收盤才確定)</b>`
      + `<div><span class="g">金叉 ${pg.length}:</span>${pg.map(chip).join("、") || "—"}</div>`
      + `<div><span class="x">死叉 ${pd.length}:</span>${pd.map(chip).join("、") || "—"}</div>`;
    prov.hidden = false;
    prov.onclick = (e) => { const b = e.target.closest(".wx-link"); if (b) openStock(b.dataset.sid); };
  } else { prov.hidden = true; }
  const nm = list => list.length ? list.map(id => `<button type="button" class="wx-link" data-sid="${id}">${names[id] || id}</button>`).join("、") : "—";
  const prev = weekDays.slice(0, -1).slice(-6).reverse();
  document.getElementById("wx-prev").innerHTML = prev.length ? prev.map(d =>
    `<div class="wx-prev-row"><span class="d">${md(d.d)}</span><div><span class="g">金叉 ${pick(d, gi).length}:</span>${nm(pick(d, gi))}<br><span class="x">死叉 ${pick(d, di).length}:</span>${nm(pick(d, di))}</div></div>`
  ).join("") : '<p class="wx-none">還沒有更早的紀錄</p>';
  document.getElementById("wx-prev").onclick = (e) => {
    const b = e.target.closest(".wx-link"); if (b) openStock(b.dataset.sid);
  };
}
"""


# ---- In-page navigation: 上一頁 / 回主畫面 (artifact / Pages only) ----
# The page is one view whose state is (search text, active filter, scroll). A small stack of those
# states backs the two buttons; browser history is left alone because the page runs inside a frame.
NAV_CSS = """
.navbar { position: sticky; top: env(safe-area-inset-top, 0px); z-index: 20; display: flex; align-items: center; gap: 8px;
  margin: -8px 0 12px; padding: 8px 0; background: var(--bg); border-bottom: 1px solid var(--line); }
.navbar[hidden] { display: none; }
.navbar button { font-family: inherit; font-size: 13px; padding: 6px 12px; border-radius: 8px; border: 1px solid var(--line-strong);
  background: var(--paper); color: var(--ink); cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
.navbar button:hover:not(:disabled) { border-color: var(--accent); }
.navbar button:disabled { opacity: .45; cursor: default; }
.navbar button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.row-link { cursor: pointer; }
.row-link:hover td.name, .row-link:focus-visible td.name { color: var(--accent); text-decoration: underline; text-underline-offset: 3px; }
.row-link:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.th-hint { font-weight: 400; color: var(--ink-faint); margin-left: 8px; letter-spacing: 0; }
.wx-link { font: inherit; color: inherit; background: none; border: 0; padding: 0; cursor: pointer; text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 3px; }
.wx-link:hover { color: var(--accent); }
.wx-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.navbar .where { margin-left: auto; font-size: 12.5px; color: var(--ink-soft); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
"""

NAV_HTML = """
  <nav id="navbar" class="navbar" aria-label="頁面導覽" hidden>
    <button type="button" id="nav-back"><span aria-hidden="true">‹</span>上一頁</button>
    <button type="button" id="nav-home"><span aria-hidden="true">⌂</span>回主畫面</button>
    <span id="nav-where" class="where"></span>
  </nav>
"""

NAV_JS = """
const NAV_STACK = [];
function navState() { return { q: searchQuery, s: activeScope, f: activeFilter, y: window.scrollY }; }
// Searching hides the trend chart and weekly panel above the search box and shows the navbar, so
// the page would jump. keepSearch() re-renders while holding the search box at the same spot on screen
// (and keeps the page tall enough that the browser doesn't clamp the scroll position).
function keepSearch(fn) {
  const box = document.querySelector(".search");
  if (!box) { fn(); return; }
  const before = box.getBoundingClientRect().top;
  document.body.style.minHeight = (document.documentElement.scrollHeight) + "px";
  fn();
  const shift = box.getBoundingClientRect().top - before;
  if (Math.abs(shift) > 1) window.scrollBy(0, shift);
  requestAnimationFrame(() => { document.body.style.minHeight = (window.scrollY + window.innerHeight) + "px"; });
}
function searchToView() {
  const box = document.querySelector(".search"), bar = document.getElementById("navbar");
  if (!box) { window.scrollTo(0, 0); return; }
  const offset = bar && !bar.hidden ? bar.getBoundingClientRect().height + 8 : 8;
  window.scrollTo(0, Math.max(0, box.getBoundingClientRect().top + window.scrollY - offset));
}
function navApply(st, scroll) {
  searchQuery = st.q; activeScope = st.s || "all"; activeFilter = st.f;
  document.getElementById("search-input").value = st.q;
  if (scroll === "search") { render(); searchToView(); return; }
  if (typeof scroll === "number" || scroll === "top") document.body.style.minHeight = "";
  render();
  if (scroll === "top") window.scrollTo(0, 0);
  else if (typeof scroll === "number") window.scrollTo(0, scroll);
}
function navTo(next, toTop) {
  const cur = navState();
  if (cur.q === next.q && cur.f === next.f && cur.s === (next.s || activeScope)) return;
  NAV_STACK.push(cur);
  navApply({ q: next.q, s: next.s || activeScope, f: next.f }, toTop ? "top" : undefined);
}
function openStock(sid) {
  // land on the search box with the stock's card right below it, not the top of the page
  const cur = navState();
  if (cur.q === sid) { searchToView(); return; }
  NAV_STACK.push(cur);
  navApply({ q: sid, s: activeScope, f: activeFilter }, "search");
}
function navBack() {
  if (!NAV_STACK.length) return;
  const st = NAV_STACK.pop();
  navApply(st, st.y);
}
function navHome() {
  NAV_STACK.length = 0;
  navApply({ q: "", s: "all", f: "all" }, "top");
}
function renderNav() {
  const home = !searchQuery.trim() && activeFilter === "all" && activeScope === "all";
  const bar = document.getElementById("navbar");
  bar.hidden = home && !NAV_STACK.length;
  document.getElementById("nav-back").disabled = !NAV_STACK.length;
  document.getElementById("nav-home").disabled = home;
  const where = document.getElementById("nav-where");
  if (searchQuery.trim()) where.textContent = `搜尋:${searchQuery.trim()}`;
  else if (activeScope !== "all" || activeFilter !== "all")
    where.textContent = [activeScope !== "all" ? LIST_LABEL[activeScope] : "", activeFilter !== "all" && CATS[activeFilter] ? CATS[activeFilter].label : ""].filter(Boolean).join(" · ");
  else where.textContent = "主畫面";
}
document.getElementById("nav-back").addEventListener("click", navBack);
document.getElementById("nav-home").addEventListener("click", navHome);
"""


GUIDE_CSS = """
.badge.rsi { white-space: normal; }
.badge .bnote { font-family: "IBM Plex Sans", "PingFang TC", sans-serif; font-size: 11px; opacity: .8; margin-left: 6px; }
.thermo { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 12px; background: var(--paper); border: 1px solid var(--line);
  border-radius: 10px; padding: 12px 16px; margin-bottom: 18px; font-size: 13px; color: var(--ink-soft); line-height: 1.6; }
.thermo b { font-family: "IBM Plex Mono", monospace; font-size: 20px; font-weight: 500; color: var(--ink); }
.thermo .lvl { font-size: 12px; padding: 2px 8px; border-radius: 999px; background: var(--bg); color: var(--ink-soft); }
.thermo .lvl.hot { background: var(--fall-soft); color: var(--fall); }
.thermo .lvl.extreme { background: var(--fall); color: var(--paper); }
.thermo .t-note { flex-basis: 100%; font-size: 12px; color: var(--ink-faint); }
.guide { margin: -4px 0 16px; font-size: 13px; color: var(--ink-soft); }
.guide summary { cursor: pointer; width: fit-content; font-weight: 500; color: var(--accent); }
.guide summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.guide-body { background: var(--paper); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; margin-top: 8px; line-height: 1.7; }
.guide-body dl { margin: 0; display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; }
.guide-body dt { font-weight: 600; color: var(--ink); }
.guide-body dd { margin: 0; min-width: 0; }
.guide-body p { margin: 10px 0 0; font-size: 12px; color: var(--ink-faint); }
.guide-body p.tier-note { margin: 0 0 10px; font-size: 13px; color: var(--ink-soft); line-height: 1.7; }
@media (max-width: 560px) { .guide-body dl { grid-template-columns: 1fr; } .guide-body dd { margin-bottom: 6px; } }
"""

GUIDE_HTML = f"""
  <details class="guide">
    <summary>訊號怎麼看(回測 {BACKTEST['period']})</summary>
    <div class="guide-body">
      <p class="tier-note">訊號依回測證據分兩層。<b>核心</b>:強勢/弱勢趨勢、RSI超買/超賣、月線負乖離、成交量異常,十年回測有可測的差異。<b>參考</b>(篩選鈕上標「參考」):月線正乖離、各種交叉、週線暫定、5日線/月線,回測沒有優勢或樣本不可靠,只用來掌握盤面。訊號名稱只描述<em>現在</em>的狀態,不是預測;它之後怎麼走,看下面的回測和「實戰追蹤」。</p>
      <dl>
        <dt style="color:var(--rise)">強勢趨勢</dt><dd>{BACKTEST['strong']}。十年回測裡,強的股票傾向繼續強;但近半年實戰追蹤的結果相反,見「實戰追蹤」。</dd>
        <dt style="color:var(--fall)">弱勢趨勢</dt><dd>{BACKTEST['weak']}。弱的股票傾向繼續弱;跟著大盤一起跌時創新低的訊號較弱,大盤在漲卻創新低的才是真警訊。</dd>
        <dt>RSI超買</dt><dd>近14日的漲跌幅裡,上漲占了七成以上,也就是漲勢一面倒。名稱聽起來像「漲過頭該賣」,但回測顯示之後多半續強,不是賣訊。</dd>
        <dt>RSI超賣</dt><dd>近14日的漲跌幅裡,下跌占了七成以上,也就是跌勢一面倒。名稱聽起來像「跌過頭該買」,但回測顯示之後多半續弱,不是買訊;同時創新低的更弱。</dd>
        <dt style="color:var(--warn)">月線乖離</dt><dd>收盤價離20日均線(月線)多遠:(收盤÷月線−1)。分≥15%、≥25%、≥35%三級,正值代表漲離月線、負值代表跌離月線;每天只要還在範圍內就會列出,不是只在穿越那天。回測:正乖離之後平均報酬很高,但中位數接近0、勝率約五成,是少數大漲股拉高平均,一般情況沒有優勢;負乖離≥25%之後60個交易日中位數贏同期平均約8~12%、勝率67~80%,但只來自約120個交易日(集中在幾次大跌),而且股票池是事後的成分股,跌了沒回來的股票已被剔除,反彈幅度一定被高估。</dd>
        <dt>週線(本週暫定)</dt><dd>週一到週四,用當天收盤價當作本週收盤,先算一次週線訊號(虛線標籤)。週五收盤才是正式結果,中間可能出現又消失;週成交量因為一週還沒結束不列入。暫定訊號沒有回測,也不計入觸發檔數。</dd>
        <dt style="color:var(--vol)">成交量異常</dt><dd>{BACKTEST['volume']}。</dd>
        <dt>參考類</dt><dd>{BACKTEST['cross']}。保留給你掌握盤面,不建議當買賣依據。</dd>
      </dl>
      <p>回測方法:每個訊號觸發後的報酬,減掉同一天170檔的平均報酬,所以大盤漲跌不算訊號的功勞。限制:股票池是現在的成分股(挑了事後贏家,強勢訊號可能被高估)、用未還原股價。完整數字在 GitHub 的 backtest/results。</p>
    </div>
  </details>
"""


BREADTH_CSS = """
.breadth { background: var(--paper); border: 1px solid var(--line); border-radius: 12px; padding: 14px 16px; margin: 0 0 16px; box-shadow: var(--shadow); }
.br-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.br-title { font-weight: 600; font-size: 14px; color: var(--ink); }
.br-read { font-size: 13px; color: var(--ink-soft); }
.br-read b { color: var(--ink); }
.br-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
.br-tile { background: var(--bg); border-radius: 8px; padding: 8px 10px; min-width: 0; }
.br-tile .l { font-size: 12px; color: var(--ink-soft); }
.br-tile .v { font-family: "IBM Plex Mono", monospace; font-size: 18px; white-space: nowrap; font-weight: 500; color: var(--ink); line-height: 1.3; }
.br-tile .v small { font-size: 12px; color: var(--ink-faint); font-weight: 400; margin-left: 4px; }
.br-tile .d { font-size: 11.5px; color: var(--ink-faint); }
.br-tile .up { color: var(--rise); } .br-tile .dn { color: var(--fall); }
.br-chart { margin-top: 10px; }
.br-chart svg { display: block; width: 100%; height: 70px; }
.br-legend { display: flex; gap: 12px; font-size: 11.5px; color: var(--ink-faint); margin-top: 2px; flex-wrap: wrap; }
.br-legend i { display: inline-block; width: 14px; height: 2px; vertical-align: 3px; margin-right: 4px; }
.br-note { font-size: 11.5px; color: var(--ink-faint); margin: 8px 0 0; line-height: 1.6; }
"""


def _breadth_html(b: dict | None, alerts: list[dict], m: dict) -> str:
    """市場廣度: read this before individual signals. Thresholds are descriptive, not backtested yet."""
    if not b or b.get("above60") is None:
        return ""
    n = b["n"] or 1
    hi = len({a["stock_id"] for a in alerts if a["signal"] == "new_high"}) / n
    lo = len({a["stock_id"] for a in alerts if a["signal"] == "new_low"}) / n
    a20, a60 = b["above20"], b["above60"]

    def chg(cur, prev):
        if prev is None:
            return ""
        d = (cur - prev) * 100
        cls = "up" if d > 0 else "dn" if d < 0 else ""
        return f'<div class="d">20天前 {prev:.0%},<span class="{cls}">{d:+.0f} 個百分點</span></div>'

    if a60 >= 0.6:
        struct = "<b>多數股票在季線之上</b>(多頭結構)"
    elif a60 <= 0.4:
        struct = "<b>多數股票跌破季線</b>(空頭結構)"
    else:
        struct = "<b>站上與跌破季線的股票各半</b>(結構分歧)"
    prev60 = b.get("above60_prev")
    trend = ""
    if prev60 is not None:
        d = a60 - prev60
        trend = ",比20天前明顯改善" if d >= 0.15 else ",比20天前明顯轉弱" if d <= -0.15 else ""
    lead = ""
    tiles = [
        f'<div class="br-tile"><div class="l">站上月線(20日)</div><div class="v">{a20:.0%}</div>{chg(a20, b.get("above20_prev"))}</div>',
        f'<div class="br-tile"><div class="l">站上季線(60日)</div><div class="v">{a60:.0%}</div>{chg(a60, prev60)}</div>',
        f'<div class="br-tile"><div class="l">創60日新高 / 新低</div><div class="v"><span class="up">{hi:.0%}</span>'
        f'<small>/</small> <span class="dn">{lo:.0%}</span></div><div class="d">占全部{n}檔</div></div>',
    ]
    if b.get("bench20") is not None:
        bn, md = b["bench20"], b["med20"]
        gap = bn - md
        if gap >= 0.03:
            lead = (f";近一個月<b>權值股比一般股票強</b>({b['bench_name']} {bn:+.1%} vs 一般股票 {md:+.1%}"
                    + (",漲勢集中在少數大型股)" if bn > 0 and md <= 0.01 else ")"))
        elif gap <= -0.03:
            lead = f";近一個月<b>一般股票比權值股強</b>(一般股票 {md:+.1%} vs {b['bench_name']} {bn:+.1%})"
        tiles.append(f'<div class="br-tile"><div class="l">近20日:{b["bench_name"]} vs 一般股票</div>'
                     f'<div class="v"><span class="{"up" if bn >= 0 else "dn"}">{bn:+.1%}</span><small>vs</small> '
                     f'<span class="{"up" if md >= 0 else "dn"}">{md:+.1%}</span></div>'
                     f'<div class="d">一般股票={n}檔報酬的中位數</div></div>')

    ser = b.get("series") or {}
    chart = ""
    if len(ser.get("dates", [])) > 5:
        w, h, k = 600, 70, len(ser["dates"]) - 1

        def path(vals):
            return " ".join(f"{'M' if i == 0 else 'L'}{i / k * w:.1f},{h - v * h:.1f}" for i, v in enumerate(vals))
        chart = (f'<div class="br-chart"><svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" '
                 f'aria-label="站上月線與季線比例,近{k + 1}個交易日">'
                 f'<line x1="0" x2="{w}" y1="{h / 2}" y2="{h / 2}" stroke="var(--line-strong)" stroke-dasharray="3 4" vector-effect="non-scaling-stroke"/>'
                 f'<path d="{path(ser["above20"])}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"/>'
                 f'<path d="{path(ser["above60"])}" fill="none" stroke="var(--warn)" stroke-width="2" stroke-dasharray="6 4" vector-effect="non-scaling-stroke"/>'
                 f'</svg><div class="br-legend"><span><i style="background:var(--accent)"></i>站上月線</span>'
                 f'<span><i style="background:var(--warn)"></i>站上季線</span><span>虛線=50%</span>'
                 f'<span>{ser["dates"][0]} ~ {ser["dates"][-1]}</span></div></div>')
    return (f'  <section class="breadth"><div class="br-head"><span class="br-title">市場廣度 · 先看大環境</span>'
            f'<span class="br-read">{struct}{trend}{lead}。</span></div>'
            f'<div class="br-grid">{"".join(tiles)}</div>{chart}'
            f'<p class="br-note">同一個訊號在不同環境下意義不同,所以先看這裡再看個股。「多頭/空頭結構」只是描述目前狀態'
            f'(站上季線比例≥60%/≤40%),這些門檻還沒用回測驗證過,下一階段會用十年資料檢驗。</p></section>')


CHIPS_CSS = """
.chips-panel { background: var(--paper); border: 1px solid var(--line); border-radius: 12px; padding: 16px; margin: 0 0 20px; box-shadow: var(--shadow); }
.cp-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.cp-head h2 { font-size: 17px; margin: 0; }
.cp-when { font-size: 12px; color: var(--ink-faint); }
.cp-bar { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.cp-bar button { font-family: inherit; font-size: 13px; padding: 6px 12px; border-radius: 999px; border: 1px solid var(--line-strong);
  background: var(--paper); color: var(--ink-soft); cursor: pointer; }
.cp-bar button.active { background: var(--accent); border-color: var(--accent); color: var(--paper); }
.cp-bar .sep { width: 1px; background: var(--line-strong); margin: 2px 4px; }
.cp-desc { font-size: 12.5px; color: var(--ink-soft); margin: 0 0 8px; line-height: 1.6; }
.cp-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 6px; }
.cp-item { display: flex; align-items: baseline; gap: 8px; padding: 7px 10px; border-radius: 8px; background: var(--bg);
  border: 1px solid transparent; cursor: pointer; font-family: inherit; font-size: 13px; color: var(--ink); text-align: left; min-width: 0; }
.cp-item:hover { border-color: var(--line-strong); }
.cp-item .rk { font-family: "IBM Plex Mono", monospace; font-size: 11px; color: var(--ink-faint); width: 1.4em; }
.cp-item .nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cp-item .nm small { color: var(--ink-faint); font-family: "IBM Plex Mono", monospace; margin-right: 4px; }
.cp-item .val { font-family: "IBM Plex Mono", monospace; font-size: 12.5px; white-space: nowrap; }
.cp-item .val small { color: var(--ink-faint); }
.cp-item .mine { font-size: 10.5px; padding: 0 5px; border-radius: 4px; background: var(--accent-soft); color: var(--accent); }
.cp-market { margin: 0 0 18px; }
.cp-market[hidden] { display: none; }
.cp-sub { font-size: 14px; margin: 0 0 8px; color: var(--ink); }
.mk-title { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.mk-title b { font-size: 14px; color: var(--ink); }
.mk-title span { font-size: 12px; color: var(--ink-faint); }
.mk-read { font-size: 13px; color: var(--ink-soft); margin: 0 0 10px; line-height: 1.6; }
.mk-read b { color: var(--ink); }
.mk-tbl { width: 100%; min-width: 0 !important; table-layout: auto; border-collapse: collapse; font-size: 13px; margin-bottom: 10px; }
.mk-tbl th { font-weight: 500; color: var(--ink-faint); font-size: 12px; text-align: right; padding: 4px 6px; border-bottom: 1px solid var(--line); }
.mk-tbl th:first-child, .mk-tbl td:first-child { text-align: left; }
.mk-tbl td { text-align: right; padding: 5px 6px; border-bottom: 1px dashed var(--line); font-family: "IBM Plex Mono", monospace; white-space: nowrap; }
.mk-tbl td:first-child { font-family: inherit; color: var(--ink-soft); }
.mk-tbl .up { color: var(--rise); } .mk-tbl .dn { color: var(--fall); }
.mk-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 8px; margin-bottom: 10px; }
.mk-tile { background: var(--bg); border-radius: 8px; padding: 8px 10px; }
.mk-tile .l { font-size: 12px; color: var(--ink-soft); }
.mk-tile .v { font-family: "IBM Plex Mono", monospace; font-size: 18px; color: var(--ink); }
.mk-tile .d { font-size: 11.5px; color: var(--ink-faint); }
.mk-tile .up { color: var(--rise); } .mk-tile .dn { color: var(--fall); }
.mk-chart svg { display: block; width: 100%; height: 110px; }
.mk-chart .cap { font-size: 11.5px; color: var(--ink-faint); display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.ch-wrap { margin-top: 8px; }
.ch-toggle { font-family: inherit; font-size: 12.5px; padding: 5px 12px; border-radius: 999px; cursor: pointer;
  border: 1px solid var(--accent); background: var(--paper); color: var(--accent); }
.ch-toggle:hover { background: var(--accent-soft); }
.ch-tabs { display: inline-flex; gap: 4px; margin-left: 8px; flex-wrap: wrap; vertical-align: middle; }
.ch-series { font-family: inherit; font-size: 12px; padding: 4px 10px; border-radius: 999px; cursor: pointer;
  border: 1px solid var(--line-strong); background: var(--paper); color: var(--ink-soft); }
.ch-series.active { background: var(--accent); border-color: var(--accent); color: var(--paper); }
.ch-wrap .mk-chart { margin-top: 8px; }
.ch-wrap .cap b.up { color: var(--rise); } .ch-wrap .cap b.dn { color: var(--fall); }
.cp-note { font-size: 11.5px; color: var(--ink-faint); margin: 10px 0 0; line-height: 1.6; }
.cp-item .up, .chip-grid .up { color: var(--rise); } .cp-item .dn, .chip-grid .dn { color: var(--fall); }
.chip-rows { margin: 10px 0 0; border-top: 1px solid var(--line); padding-top: 10px; }
.chip-rows h4 { font-size: 13px; margin: 0 0 6px; color: var(--ink); font-weight: 600; }
.chip-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 4px 14px; font-size: 12.5px; }
.chip-grid div { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px dashed var(--line); padding: 3px 0; }
.chip-grid span { color: var(--ink-soft); }
.chip-grid b { font-family: "IBM Plex Mono", monospace; font-weight: 500; white-space: nowrap; }
"""

CHIPS_HTML = """
  <section id="chips-panel" class="chips-panel" aria-label="籌碼動向" hidden>
    <div class="cp-head"><h2>籌碼動向</h2><span id="cp-when" class="cp-when"></span></div>
    <div id="cp-market" class="cp-market" hidden></div>
    <h3 class="cp-sub">個股排行</h3>
    <div id="cp-bar" class="cp-bar"></div>
    <p id="cp-desc" class="cp-desc"></p>
    <div id="cp-list" class="cp-list"></div>
    <p class="cp-note">大盤籌碼只算上市(不含上櫃)。外資台指期淨空單常被當成避險或看空的指標,但也可能是在對沖現貨部位,要搭配現貨買賣超一起看。法人買賣超與融資來自證交所,台指期部位來自期交所,股權分散表來自集保結算所(每週五的資料,週六公布)。「占股本」是買賣超股數除以集保總股數。這些只描述「誰在買、誰在賣」,還沒有經過回測驗證,不列為訊號。</p>
  </section>
"""

CHIPS_JS = r"""
const CP = { win: 5, tab: 'abuy' };
function zhang(n) {
  if (n === null || n === undefined) return '—';
  const a = Math.abs(n), sg = n > 0 ? '+' : n < 0 ? '−' : '';
  return sg + (a >= 10000 ? (a / 10000).toFixed(a >= 100000 ? 0 : 1) + '萬' : a.toLocaleString()) + '張';
}
function pp(x, d = 2) { return x === null || x === undefined ? '' : (x > 0 ? '+' : x < 0 ? '−' : '') + Math.abs(x).toFixed(d); }
const CP_TABS = [
  ['abuy', '三大法人合計買超', 'daily'], ['asell', '合計賣超', 'daily'],
  ['fbuy', '外資買超', 'daily'], ['fsell', '外資賣超', 'daily'], ['tbuy', '投信買超', 'daily'], ['tsell', '投信賣超', 'daily'],
  ['dbuy', '自營商買超', 'daily'], ['dsell', '自營商賣超', 'daily'],
  ['small', '散戶增加', 'weekly'], ['big', '大戶增加', 'weekly'], ['margin', '融資增加', 'margin'],
];
function cpRows() {
  if (!CHIPS || !CHIPS.s) return [];
  const w = CP.win, rows = [];
  for (const [sid, r] of Object.entries(CHIPS.s)) {
    const st = STOCK_BY_ID[sid]; if (!st) continue;
    let key = null, val = '', cls = '';
    if (/^[ftda](buy|sell)$/.test(CP.tab)) {
      const k = CP.tab[0], z = r[k + w], p = r[k + w + 'p'];
      if (z === undefined) continue;
      key = p !== undefined ? p : z / 1e6;
      if (CP.tab.endsWith('sell')) key = -key;
      if (!(key > 0)) continue;
      cls = z >= 0 ? 'up' : 'dn';
      val = `${zhang(z)}${p !== undefined ? ` <small>(${pp(p)}%)</small>` : ''}`;
    } else if (CP.tab === 'small' || CP.tab === 'big') {
      const d = CP.tab === 'small' ? r.d_small : r.d_big400;
      if (d === undefined || !(d > 0)) continue;
      key = d; cls = 'up';
      val = `${pp(d)}個百分點 <small>(${(CP.tab === 'small' ? r.small : r.big400).toFixed(1)}%)</small>`;
    } else {
      if (r.mb20s === undefined || !(r.mb20 > 0)) continue;
      key = r.mb20s; cls = 'up';
      val = `${zhang(r.mb20)} <small>(占股本${pp(r.mb20s)}%)</small>`;
    }
    rows.push({ sid, st, key, val, cls });
  }
  return rows.sort((a, b) => b.key - a.key).slice(0, 12);
}
function yi(x, d = 1) {
  if (x === null || x === undefined) return '—';
  return (x > 0 ? '+' : x < 0 ? '−' : '') + Math.abs(x).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d });
}
// --- 籌碼圖: hidden until the button is pressed; one series at a time ---
const CHART_SERIES = [['a', '合計'], ['f', '外資'], ['t', '投信'], ['d', '自營商']];
const CHART_OPEN = {};      // key -> series code, present = open
function flowBars(dates, vals, unit) {
  const ok = vals.map(v => v === null || v === undefined ? null : v);
  const W = 600, H = 110, n = ok.length || 1, bw = W / n;
  const mx = Math.max(1e-9, ...ok.map(v => Math.abs(v || 0)));
  const bars = ok.map((v, i) => {
    if (v === null) return '';
    const h = Math.abs(v) / mx * (H / 2 - 4), y = v >= 0 ? H / 2 - h : H / 2;
    return `<rect x="${(i * bw + bw * 0.15).toFixed(1)}" y="${y.toFixed(1)}" width="${(bw * 0.7).toFixed(1)}" height="${Math.max(1, h).toFixed(1)}" style="fill:var(${v >= 0 ? '--rise' : '--fall'})"><title>${dates[i]} ${v >= 0 ? '+' : ''}${v.toLocaleString()}${unit}</title></rect>`;
  }).join('');
  const sum = ok.reduce((a, v) => a + (v || 0), 0);
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="每日買賣超">` +
    `<line x1="0" x2="${W}" y1="${H / 2}" y2="${H / 2}" stroke="var(--line-strong)" vector-effect="non-scaling-stroke"/>${bars}</svg>` +
    `<div class="cap"><span>紅=買超、綠=賣超,最大 ${mx.toLocaleString(undefined, { maximumFractionDigits: 0 })}${unit} · 期間合計 <b class="${sum >= 0 ? 'up' : 'dn'}">${sum >= 0 ? '+' : ''}${sum.toLocaleString(undefined, { maximumFractionDigits: 1 })}${unit}</b></span>` +
    `<span>${dates[0] || ''} ~ ${dates[dates.length - 1] || ''}</span></div>`;
}
function chartBlock(key, dates, seriesOf, unit) {
  const open = CHART_OPEN[key];
  const toggle = `<button type="button" class="ch-toggle" data-chart-key="${key}">${open ? '收起圖表' : '顯示圖表'}</button>`;
  if (!open) return `<div class="ch-wrap">${toggle}</div>`;
  const tabs = CHART_SERIES.map(([c, lab]) => `<button type="button" class="ch-series${c === open ? ' active' : ''}" data-chart-key="${key}" data-series="${c}">${lab}</button>`).join('');
  return `<div class="ch-wrap">${toggle}<span class="ch-tabs">${tabs}</span><div class="mk-chart">${flowBars(dates, seriesOf(open), unit)}</div></div>`;
}
function rerenderChart(key) {
  if (key === 'market') renderMarketChips();
  else document.querySelectorAll(`[data-chip-sid="${key}"]`).forEach(el => { el.outerHTML = chipHtml({ stock_id: key }); });
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('.ch-toggle, .ch-series');
  if (!b) return;
  e.stopPropagation();
  const key = b.dataset.chartKey;
  if (b.classList.contains('ch-toggle')) { if (CHART_OPEN[key]) delete CHART_OPEN[key]; else CHART_OPEN[key] = 'a'; }
  else CHART_OPEN[key] = b.dataset.series;
  rerenderChart(key);
}, true);
function renderMarketChips() {
  const el = document.getElementById('cp-market');
  const days = CHIPS && CHIPS.market && CHIPS.market.days || [];
  const flows = days.filter(r => r.f !== null && r.f !== undefined);
  if (!el || !flows.length) { if (el) el.hidden = true; return; }
  el.hidden = false;
  const sum = (key, n) => flows.slice(-n).reduce((a, r) => a + (r[key] || 0), 0);
  const cls = x => x > 0 ? 'up' : x < 0 ? 'dn' : '';
  const row = (lab, key) => `<tr><td>${lab}</td>` + [1, 5, 20].map(n => {
    const v = n <= flows.length ? sum(key, n) : null; return `<td class="${cls(v)}">${v === null ? '—' : yi(v)}</td>`;
  }).join('') + '</tr>';
  const last = flows[flows.length - 1];
  const tot = n => sum('f', n) + sum('t', n) + sum('dl', n);
  // margin balance and futures positions
  const mg = days.filter(r => r.mg !== null && r.mg !== undefined);
  const ff = days.filter(r => r.ff !== null && r.ff !== undefined);
  const back = (arr, k, n) => arr.length > n ? arr[arr.length - 1 - n][k] : null;
  const tiles = [];
  if (mg.length) {
    const cur = mg[mg.length - 1].mg, p5 = back(mg, 'mg', 5), p20 = back(mg, 'mg', 20) ?? mg[0].mg;
    tiles.push(`<div class="mk-tile"><div class="l">融資餘額(上市,散戶槓桿)</div><div class="v">${cur.toLocaleString()} 億</div>` +
      `<div class="d">${p5 !== null ? `比5日前 <span class="${cls(cur - p5)}">${yi(cur - p5)}億</span>` : ''}` +
      `${p20 !== null ? ` · 比${mg.length > 20 ? 20 : mg.length - 1}日前 <span class="${cls(cur - p20)}">${yi(cur - p20)}億</span>` : ''}</div></div>`);
  }
  if (ff.length) {
    const cur = ff[ff.length - 1].ff, p1 = back(ff, 'ff', 1), p20 = back(ff, 'ff', 20) ?? ff[0].ff;
    const side = cur < 0 ? '淨空單' : '淨多單';
    tiles.push(`<div class="mk-tile"><div class="l">外資台指期未平倉(${side})</div><div class="v ${cls(cur)}">${yi(cur, 0)} 口</div>` +
      `<div class="d">${p1 !== null ? `比前一日 <span class="${cls(cur - p1)}">${yi(cur - p1, 0)}</span>` : ''}` +
      `${p20 !== null ? ` · 比${ff.length > 20 ? 20 : ff.length - 1}日前 <span class="${cls(cur - p20)}">${yi(cur - p20, 0)}</span>` : ''}</div></div>`);
    const ft = ff[ff.length - 1].ft;
    if (ft !== null && ft !== undefined) tiles.push(`<div class="mk-tile"><div class="l">投信台指期未平倉</div><div class="v ${cls(ft)}">${yi(ft, 0)} 口</div><div class="d">投信多單常是避險或基金部位,和外資分開看</div></div>`);
  }
  // one-line read, descriptive only
  const f5 = sum('f', 5), f20 = sum('f', Math.min(20, flows.length));
  let read = `近5日外資${f5 >= 0 ? '買超' : '賣超'} <b>${Math.abs(f5).toFixed(0)}億</b>,近${Math.min(20, flows.length)}日${f20 >= 0 ? '買超' : '賣超'} <b>${Math.abs(f20).toFixed(0)}億</b>`;
  if (mg.length > 5) { const d5 = mg[mg.length - 1].mg - mg[mg.length - 6].mg; read += `;融資近5日${d5 >= 0 ? '增加' : '減少'} ${Math.abs(d5).toFixed(0)}億`; }
  if (mg.length > 5 && Math.sign(f5) !== 0) {
    const d5 = mg[mg.length - 1].mg - mg[mg.length - 6].mg;
    if (f5 < 0 && d5 > 0) read += '(外資賣、散戶融資買,籌碼往散戶移動)';
    else if (f5 > 0 && d5 < 0) read += '(外資買、融資減少,籌碼往法人集中)';
  }
  el.innerHTML = `<div class="mk-title"><b>大盤籌碼(上市)</b><span>至 ${esc(last.d)} · 單位:億元</span></div>` +
    `<p class="mk-read">${read}。</p>` +
    `<table class="mk-tbl"><thead><tr><th>買賣超</th><th>今日</th><th>近5日</th><th>近20日</th></tr></thead><tbody>` +
    row('外資', 'f') + row('投信', 't') + row('自營商', 'dl') +
    `<tr><td>三大法人合計</td>` + [1, 5, 20].map(k => { const v = k <= flows.length ? tot(k) : null; return `<td class="${cls(v)}">${v === null ? '—' : yi(v)}</td>`; }).join('') + `</tr></tbody></table>` +
    (tiles.length ? `<div class="mk-tiles">${tiles.join('')}</div>` : '') +
    chartBlock('market', flows.map(r => r.d), c => flows.map(r => c === 'a' ? +((r.f || 0) + (r.t || 0) + (r.dl || 0)).toFixed(2) : r[c === 'd' ? 'dl' : c]), '億');
}
function renderChipsPanel() {
  const box = document.getElementById('chips-panel');
  if (!box || !CHIPS || !CHIPS.s || !Object.keys(CHIPS.s).length) return;
  box.hidden = false;
  renderMarketChips();
  document.getElementById('cp-when').textContent =
    `法人/融資至 ${CHIPS.date}(累積 ${CHIPS.days} 天)` + (CHIPS.week ? ` · 股權分散 ${CHIPS.week} 那週` : '');
  const bar = document.getElementById('cp-bar');
  const btn = (lab, on, fn) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = lab; b.className = on ? 'active' : ''; b.addEventListener('click', fn); return b; };
  bar.innerHTML = '';
  CP_TABS.forEach(([k, lab]) => bar.appendChild(btn(lab, CP.tab === k, () => { CP.tab = k; renderChipsPanel(); })));
  const kind = CP_TABS.find(t => t[0] === CP.tab)[2];
  if (kind === 'daily') {
    const sep = document.createElement('span'); sep.className = 'sep'; bar.appendChild(sep);
    [5, 20].forEach(n => bar.appendChild(btn(`近${n}日`, CP.win === n, () => { CP.win = n; renderChipsPanel(); })));
  }
  document.getElementById('cp-desc').textContent = {
    abuy: `近${CP.win}個交易日三大法人(外資+投信+自營商)合計買超最多的股票,依占股本比例排序。`,
    asell: `近${CP.win}個交易日三大法人合計賣超最多的股票,依占股本比例排序。`,
    dbuy: `近${CP.win}個交易日自營商(自行買賣+避險)買超最多的股票,依占股本比例排序。自營商避險部位多,常是權證、ETF造市帶來的,參考性比外資投信低。`,
    dsell: `近${CP.win}個交易日自營商賣超最多的股票,依占股本比例排序。`,
    fbuy: `近${CP.win}個交易日外資(不含外資自營商)累計買超最多的股票,依占股本比例排序。`,
    fsell: `近${CP.win}個交易日外資累計賣超最多的股票,依占股本比例排序。`,
    tbuy: `近${CP.win}個交易日投信累計買超最多的股票,依占股本比例排序。投信規模比外資小,在中小型股的影響通常比較明顯。`,
    tsell: `近${CP.win}個交易日投信累計賣超最多的股票,依占股本比例排序。`,
    small: '持股不到50張的散戶,合計持股比例比上週增加最多的股票(括號是目前比例)。常被解讀為籌碼從大戶流向散戶。',
    big: '持股400張以上的大戶,合計持股比例比上週增加最多的股票(括號是目前比例)。',
    margin: '融資餘額近20個交易日增加最多的股票,依增加張數占股本的比例排序(避免原本融資很少的股票因為基數小而排在前面)。融資多半是散戶借錢買進。',
  }[CP.tab];
  const list = document.getElementById('cp-list');
  const rows = cpRows();
  if (!rows.length) {
    list.innerHTML = kind === 'weekly' && !CHIPS.week_prev
      ? '<p class="cp-desc">股權分散表每週只公布最新一週,要累積兩週才能比較增減;下次週六更新後就會有數字。</p>'
      : '<p class="cp-desc">目前沒有符合的股票。</p>';
    return;
  }
  list.innerHTML = rows.map((r, i) => {
    const mine = typeof inList === 'function' ? (inList('hold', r.sid) ? '持股' : inList('watch', r.sid) ? '關注' : '') : '';
    return `<button type="button" class="cp-item" data-sid="${r.sid}"><span class="rk">${i + 1}</span>` +
      `<span class="nm"><small>${r.sid}</small>${esc(r.st.name)}</span>${mine ? `<span class="mine">${mine}</span>` : ''}` +
      `<span class="val ${r.cls}">${r.val}</span></button>`;
  }).join('');
  list.querySelectorAll('.cp-item').forEach(b => b.addEventListener('click', () => openStock(b.dataset.sid)));
}
function chipHtml(stock) {
  const r = CHIPS && CHIPS.s && CHIPS.s[stock.stock_id];
  if (!r) return '';
  const cell = (lab, v, cls) => `<div><span>${lab}</span><b class="${cls || ''}">${v}</b></div>`;
  const flow = (k, n) => r[k + n] === undefined ? '—' : `${zhang(r[k + n])}${r[k + n + 'p'] !== undefined ? ` (${pp(r[k + n + 'p'])}%)` : ''}`;
  const sc = x => x > 0 ? 'up' : x < 0 ? 'dn' : '';
  const cells = [
    cell('外資 近5日', flow('f', 5), sc(r.f5)), cell('外資 近20日', flow('f', 20), sc(r.f20)),
    cell('投信 近5日', flow('t', 5), sc(r.t5)), cell('投信 近20日', flow('t', 20), sc(r.t20)),
    cell('自營商 近5日', flow('d', 5), sc(r.d5)), cell('自營商 近20日', flow('d', 20), sc(r.d20)),
    cell('<b>三大法人合計</b> 近5日', flow('a', 5), sc(r.a5)), cell('<b>三大法人合計</b> 近20日', flow('a', 20), sc(r.a20)),
  ];
  if (r.mb !== undefined) cells.push(cell('融資餘額(近20日)', `${r.mb.toLocaleString()}張 (${zhang(r.mb20)})`, sc(r.mb20)));
  if (r.big400 !== undefined) {
    cells.push(cell('大戶≥400張 持股', `${r.big400.toFixed(1)}%${r.d_big400 !== undefined ? ` (${pp(r.d_big400)})` : ''}`, sc(r.d_big400)));
    cells.push(cell('散戶<50張 持股', `${r.small.toFixed(1)}%${r.d_small !== undefined ? ` (${pp(r.d_small)})` : ''}`, sc(r.d_small)));
    cells.push(cell('股東人數', `${r.holders.toLocaleString()}${r.d_holders !== undefined ? ` (${r.d_holders > 0 ? '+' : ''}${r.d_holders.toLocaleString()})` : ''}`, ''));
  }
  const hd = CHIPS.hd || [];
  const chart = r.h && hd.length ? chartBlock(stock.stock_id, hd, c => r.h.map(x => {
    if (!x) return null;
    if (c === 'a') return x.every(v => v === null) ? null : (x[0] || 0) + (x[1] || 0) + (x[2] || 0);
    return x[{ f: 0, t: 1, d: 2 }[c]];
  }), '張') : '';
  return `<div class="chip-rows" data-chip-sid="${stock.stock_id}"><h4>籌碼 <small style="font-weight:400;color:var(--ink-faint)">括號:占股本,或跟上週比的百分點</small></h4><div class="chip-grid">${cells.join('')}</div>${chart}</div>`;
}
"""


def _thermo_html(alerts: list[dict], total: int, note: str | None = None) -> str:
    """Market-wide share of stocks on a daily RSI-oversold reading: a temperature gauge, not a signal."""
    n = len({a["stock_id"] for a in alerts if a["signal"] == "rsi_oversold"})
    share = n / total if total else 0
    if share >= 0.3:
        lvl, cls = "極端超賣", "extreme"
    elif share >= 0.1:
        lvl, cls = "偏高", "hot"
    else:
        lvl, cls = "正常", ""
    return (f'  <div class="thermo"><span>市場溫度計 · 全市場RSI超賣比例</span><b>{share:.0%}</b>'
            f'<span>({n}/{total}檔)</span><span class="lvl {cls}">{lvl}</span>'
            f'<span class="t-note">{BACKTEST["thermo"] if note is None else note}。</span></div>')


# ---- 我的持股 / 我的關注 (artifact / Pages only) ----
# Kept in the artifact's db (doc lists/main, owner-only) so it follows the owner across devices and
# never lands in this public repo. Where db is unavailable (GitHub Pages, signed out) it falls back
# to this browser's localStorage.
LISTS_CSS = """
.list-btns { margin-left: auto; display: flex; gap: 6px; flex-wrap: wrap; }
.list-btn { font-family: inherit; font-size: 12.5px; padding: 5px 10px; border-radius: 999px; border: 1px solid var(--line-strong);
  background: var(--paper); color: var(--ink-soft); cursor: pointer; }
.list-btn:hover { border-color: var(--accent); }
.list-btn.on { background: var(--accent); border-color: var(--accent); color: var(--paper); }
.list-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.filters button.mine { border-style: dashed; }
.filters button.mine.active { border-style: solid; }
.tag-mine { display: inline-block; font-size: 10.5px; padding: 1px 6px; border-radius: 4px; margin-left: 6px; vertical-align: 1px;
  background: var(--accent-soft); color: var(--accent); font-weight: 600; }
.no-sig { color: var(--ink-faint); font-size: 12.5px; }
.list-note { font-size: 12.5px; color: var(--ink-faint); margin: -6px 0 14px; }
.list-note[hidden] { display: none; }
"""

NOTES_CSS = """
.note-box { margin: 10px 0 0; border-top: 1px solid var(--line); padding-top: 10px; }
.note-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 6px; }
.note-head b { font-size: 13px; color: var(--ink); }
.note-head .note-st { font-size: 11.5px; color: var(--ink-faint); }
.note-add { margin-left: auto; font-family: inherit; font-size: 12.5px; padding: 5px 10px; border-radius: 999px; cursor: pointer;
  border: 1px dashed var(--accent); background: var(--paper); color: var(--accent); }
.note-add:hover { background: var(--accent-soft); }
.note-list { display: grid; gap: 8px; }
.note-entry { border: 1px solid var(--line); border-radius: 10px; padding: 9px 11px; background: var(--paper); }
.note-entry .ne-top { display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; font-size: 12.5px; }
.note-entry .ne-date { font-family: "IBM Plex Mono", monospace; font-weight: 600; color: var(--ink); }
.note-entry .ne-stock { font-family: inherit; font-size: 12.5px; border: 0; background: var(--accent-soft); color: var(--accent);
  border-radius: 4px; padding: 1px 7px; cursor: pointer; }
.note-entry .ne-gen { font-size: 11.5px; padding: 1px 7px; border-radius: 4px; background: var(--bg); color: var(--ink-soft); }
.note-entry .ne-px { font-family: "IBM Plex Mono", monospace; font-size: 11.5px; color: var(--ink-faint); }
.note-entry .ne-px .up { color: var(--rise); } .note-entry .ne-px .dn { color: var(--fall); }
.note-entry .ne-acts { margin-left: auto; display: flex; gap: 4px; }
.note-entry .ne-acts button { font-family: inherit; font-size: 12px; border: 0; background: none; color: var(--ink-faint); cursor: pointer; padding: 2px 6px; border-radius: 4px; }
.note-entry .ne-acts button:hover { background: var(--bg); color: var(--ink); }
.note-entry .ne-acts button.danger { color: var(--rise); font-weight: 600; }
.note-entry .ne-text { margin-top: 5px; font-size: 13.5px; color: var(--ink); white-space: pre-wrap; line-height: 1.6; overflow-wrap: anywhere; }
.note-edit { border: 1px solid var(--accent); border-radius: 10px; padding: 10px; background: var(--paper); display: grid; gap: 8px; }
.note-edit .ed-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 12.5px; color: var(--ink-soft); }
.note-edit input[type=date] { font-family: "IBM Plex Mono", monospace; font-size: 13px; padding: 5px 8px; border-radius: 6px;
  border: 1px solid var(--line-strong); background: var(--paper); color: var(--ink); }
.note-edit textarea { width: 100%; box-sizing: border-box; min-height: 90px; resize: vertical; padding: 9px 11px; border-radius: 8px;
  border: 1px solid var(--line-strong); background: var(--paper); color: var(--ink); font-family: inherit; font-size: 14px; line-height: 1.6; }
.note-edit textarea:focus, .note-edit input:focus { outline: 2px solid var(--accent); outline-offset: 0; border-color: var(--accent); }
.note-edit .ed-btns { display: flex; gap: 8px; justify-content: flex-end; }
.note-edit .ed-btns button { font-family: inherit; font-size: 13px; padding: 6px 14px; border-radius: 8px; cursor: pointer;
  border: 1px solid var(--line-strong); background: var(--paper); color: var(--ink-soft); }
.note-edit .ed-btns button.primary { background: var(--accent); border-color: var(--accent); color: var(--paper); }
.note-empty { font-size: 13px; color: var(--ink-faint); margin: 0; }
.notes-view { margin: 0 0 20px; }
.notes-view[hidden] { display: none; }
.nv-bar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
.nv-bar select { font-family: inherit; font-size: 13px; padding: 6px 10px; border-radius: 8px; border: 1px solid var(--line-strong);
  background: var(--paper); color: var(--ink); max-width: 60vw; }
.nv-bar .note-add { margin-left: 0; }
.nv-bar .note-st { margin-left: auto; font-size: 11.5px; color: var(--ink-faint); }
.nv-day { font-size: 12px; font-weight: 600; color: var(--ink-soft); margin: 14px 0 6px; font-family: "IBM Plex Mono", monospace; }
.nv-day:first-child { margin-top: 0; }
.tag-note { display: inline-block; font-size: 10.5px; padding: 1px 6px; border-radius: 4px; margin-left: 6px; vertical-align: 1px;
  background: var(--warn-soft); color: var(--warn); font-weight: 600; }
"""

NOTES_HTML = """
  <section id="notes-view" class="notes-view" hidden aria-label="我的筆記">
    <div class="nv-bar">
      <button type="button" class="note-add" data-act="note-new" data-sid="">+ 新增總筆記</button>
      <select id="nv-filter" aria-label="篩選筆記"></select>
      <span class="note-st" data-note-st></span>
    </div>
    <div id="nv-body" data-note-box="__view"></div>
  </section>
"""

NOTES_JS = r"""
// 我的筆記: a dated journal. Each entry: date, stock (or none = 總筆記), text, and the close when it was
// written, so later you can see where the price went. Kept in the artifact's database (owner-only),
// in this browser when the database isn't available.
const NOTES = { entries: [] };
let noteRef = null, noteMode = "local", NV_FILTER = "";
let EDIT = null;          // { id|null, sid, d, t } while an editor is open
let PENDING_DEL = null;   // entry id waiting for a second click
const NOTE_KEY = "tw-signal-notes";

function todayStr() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function newId() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }
function migrate(v) {
  // older format: { general: "...", stocks: { sid: { t, at } } } -> entries
  if (Array.isArray(v.entries)) return v.entries.filter(e => e && e.id && typeof e.t === "string");
  const out = [];
  const day = iso => (iso || "").slice(0, 10) || todayStr();
  if (typeof v.general === "string" && v.general.trim()) out.push({ id: newId(), d: todayStr(), sid: null, t: v.general, at: new Date().toISOString() });
  Object.entries(v.stocks || {}).forEach(([sid, n]) => {
    if (n && typeof n.t === "string" && n.t.trim()) out.push({ id: newId(), d: day(n.at), sid, t: n.t, at: n.at || new Date().toISOString() });
  });
  return out;
}
function notesFromLocal() {
  try { NOTES.entries = migrate(JSON.parse(localStorage.getItem(NOTE_KEY) || "{}")); } catch (e) {}
}
function sortEntries(list) {
  return list.slice().sort((a, b) => (b.d || "").localeCompare(a.d || "") || (b.at || "").localeCompare(a.at || ""));
}
function noteCount() { return NOTES.entries.length; }
function hasNote(sid) { return NOTES.entries.some(e => e.sid === sid); }
function setNoteStatus(text) { document.querySelectorAll("[data-note-st]").forEach(el => { el.textContent = text; }); }
function modeText() { return noteMode === "db" ? "存在你的帳號,換裝置也看得到" : noteMode === "error" ? "沒有存成功,請稍後再試" : "只存在這個瀏覽器"; }
function saveNotes() {
  const body = { v: 2, entries: NOTES.entries };
  setNoteStatus("儲存中…");
  if (noteRef) {
    noteRef.set(body).then(() => setNoteStatus("已儲存到帳號")).catch(() => { noteMode = "error"; setNoteStatus("沒有存成功,請稍後再試"); });
  } else {
    try { localStorage.setItem(NOTE_KEY, JSON.stringify(body)); setNoteStatus("已儲存在這個瀏覽器"); } catch (e) { setNoteStatus("沒有存成功"); }
  }
}
function fmtPx(x) { return x === null || x === undefined ? "" : Number(x).toLocaleString(undefined, { maximumFractionDigits: 2 }); }
function pxLine(e) {
  if (!e.sid || e.px === undefined || e.px === null) return "";
  const st = STOCK_BY_ID[e.sid];
  const now = st && typeof st.close === "number" ? st.close : null;
  let tail = "";
  if (now !== null && e.pd !== RUN_DATE && e.px) {
    const ch = (now / e.px - 1) * 100;
    tail = ` → 現在 ${fmtPx(now)} <span class="${ch > 0 ? "up" : ch < 0 ? "dn" : ""}">(${ch > 0 ? "+" : ""}${ch.toFixed(1)}%)</span>`;
  }
  const when = e.pd ? `(${e.pd.slice(5).replace("-", "/")})` : "";
  return `<span class="ne-px">記錄時收盤 ${fmtPx(e.px)}${when}${tail}</span>`;
}
function editorHtml() {
  const label = EDIT.sid ? `${esc(EDIT.sid)} ${esc((STOCK_BY_ID[EDIT.sid] || {}).name || "")}` : "總筆記";
  return `<div class="note-edit"><div class="ed-row">日期 <input type="date" data-ed="d" value="${esc(EDIT.d)}"> <span>${label}</span></div>` +
    `<textarea data-ed="t" placeholder="${EDIT.sid ? "為什麼買/關注、停損點、在等什麼訊號……" : "大盤看法、操作計畫、檢討……"}">${esc(EDIT.t)}</textarea>` +
    `<div class="ed-btns"><button type="button" data-act="note-cancel">取消</button><button type="button" class="primary" data-act="note-save">儲存</button></div></div>`;
}
function entryHtml(e, showStock) {
  if (EDIT && EDIT.id === e.id) return editorHtml();
  const st = e.sid ? STOCK_BY_ID[e.sid] : null;
  const who = e.sid
    ? (showStock ? `<button type="button" class="ne-stock" data-act="note-open" data-sid="${esc(e.sid)}">${esc(e.sid)} ${esc(st ? st.name : "")}</button>` : "")
    : '<span class="ne-gen">總筆記</span>';
  const del = PENDING_DEL === e.id
    ? `<button type="button" class="danger" data-act="note-del" data-id="${e.id}">確定刪除</button><button type="button" data-act="note-undel">不刪</button>`
    : `<button type="button" data-act="note-edit" data-id="${e.id}">編輯</button><button type="button" data-act="note-del" data-id="${e.id}">刪除</button>`;
  return `<div class="note-entry"><div class="ne-top">${showStock ? "" : `<span class="ne-date">${esc(e.d)}</span>`}${who}${pxLine(e)}<span class="ne-acts">${del}</span></div>` +
    `<div class="ne-text">${esc(e.t)}</div></div>`;
}
function stockNotesInner(sid) {
  const list = sortEntries(NOTES.entries.filter(e => e.sid === sid));
  const head = `<div class="note-head"><b>我的筆記</b><span class="note-st" data-note-st>${list.length ? list.length + " 則" : ""}</span>` +
    `<button type="button" class="note-add" data-act="note-new" data-sid="${esc(sid)}">+ 新增一則</button></div>`;
  const editingNew = EDIT && !EDIT.id && EDIT.sid === sid;
  const body = (editingNew ? editorHtml() : "") +
    (list.length ? list.map(e => entryHtml(e, false)).join("") : editingNew ? "" : '<p class="note-empty">還沒有筆記。按「+ 新增一則」,會自動記下今天的日期和收盤價。</p>');
  return head + `<div class="note-list">${body}</div>`;
}
function noteBox(sid) { return `<div class="note-box" data-note-box="${esc(sid)}">${stockNotesInner(sid)}</div>`; }
function notesViewInner() {
  let list = NOTES.entries;
  if (NV_FILTER === "general") list = list.filter(e => !e.sid);
  else if (NV_FILTER) list = list.filter(e => e.sid === NV_FILTER);
  list = sortEntries(list);
  const editingNew = EDIT && !EDIT.id && EDIT.sid === null;
  if (!list.length && !editingNew) return '<p class="note-empty">還沒有筆記。按「+ 新增總筆記」寫大盤看法;個股筆記在每檔股票卡片下方新增,也會出現在這裡。</p>';
  let html = editingNew ? `<div class="note-list">${editorHtml()}</div>` : "", day = null;
  list.forEach(e => {
    if (e.d !== day) { if (day !== null) html += "</div>"; day = e.d; html += `<div class="nv-day">${esc(day)}</div><div class="note-list">`; }
    html += entryHtml(e, true);
  });
  return html + (day !== null ? "</div>" : "");
}
function renderNotesFilter() {
  const sel = document.getElementById("nv-filter");
  const sids = [...new Set(NOTES.entries.filter(e => e.sid).map(e => e.sid))].sort();
  if (NV_FILTER && NV_FILTER !== "general" && !sids.includes(NV_FILTER)) NV_FILTER = "";
  const opts = [["", `全部(${NOTES.entries.length})`], ["general", `總筆記(${NOTES.entries.filter(e => !e.sid).length})`]]
    .concat(sids.map(sid => [sid, `${sid} ${(STOCK_BY_ID[sid] || {}).name || ""}(${NOTES.entries.filter(e => e.sid === sid).length})`]));
  sel.innerHTML = opts.map(([v, l]) => `<option value="${esc(v)}"${v === NV_FILTER ? " selected" : ""}>${esc(l)}</option>`).join("");
}
function renderNotesView() {
  const view = document.getElementById("notes-view");
  const show = activeScope === "notes" && !searchQuery.trim();
  view.hidden = !show;
  if (!show) return;
  renderNotesFilter();
  document.getElementById("nv-body").innerHTML = notesViewInner();
  view.querySelector("[data-note-st]").textContent = modeText();
}
function editorFocused(box) {
  const a = document.activeElement;
  return a && box.contains(a) && a.matches && a.matches("[data-ed]");
}
function refreshNotes(force) {
  // rebuild every note area, except one whose editor is being typed in (unless forced)
  document.querySelectorAll("[data-note-box]").forEach(box => {
    if (!force && editorFocused(box)) return;
    const key = box.dataset.noteBox;
    if (key === "__view") renderNotesView(); else box.innerHTML = stockNotesInner(key);
  });
  renderFilters();
  const ta = document.querySelector('.note-edit textarea[data-ed="t"]');
  if (force && ta) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
}
document.addEventListener("input", (e) => {
  const t = e.target;
  if (EDIT && t.matches && t.matches("[data-ed]")) EDIT[t.dataset.ed] = t.value;
});
document.addEventListener("change", (e) => {
  if (e.target.id === "nv-filter") { NV_FILTER = e.target.value; renderNotesView(); }
});
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const act = b.dataset.act;
  if (!act.startsWith("note-")) return;
  e.stopPropagation();
  if (act === "note-new") {
    EDIT = { id: null, sid: b.dataset.sid || null, d: todayStr(), t: "" }; PENDING_DEL = null; refreshNotes(true);
  } else if (act === "note-edit") {
    const en = NOTES.entries.find(x => x.id === b.dataset.id); if (!en) return;
    EDIT = { id: en.id, sid: en.sid, d: en.d, t: en.t }; PENDING_DEL = null; refreshNotes(true);
  } else if (act === "note-cancel") {
    EDIT = null; refreshNotes(true);
  } else if (act === "note-save") {
    if (!EDIT) return;
    const text = (EDIT.t || "").trim(), d = /^\d{4}-\d{2}-\d{2}$/.test(EDIT.d || "") ? EDIT.d : todayStr();
    if (!text) { EDIT = null; refreshNotes(true); return; }
    if (EDIT.id) {
      const en = NOTES.entries.find(x => x.id === EDIT.id);
      if (en) { en.t = EDIT.t; en.d = d; en.at = new Date().toISOString(); }
    } else {
      const st = EDIT.sid ? STOCK_BY_ID[EDIT.sid] : null;
      const en = { id: newId(), d, sid: EDIT.sid, t: EDIT.t, at: new Date().toISOString() };
      if (st && typeof st.close === "number") { en.px = st.close; en.pd = RUN_DATE; }
      NOTES.entries.push(en);
    }
    EDIT = null; saveNotes(); refreshNotes(true);
  } else if (act === "note-del") {
    if (PENDING_DEL === b.dataset.id) {
      NOTES.entries = NOTES.entries.filter(x => x.id !== b.dataset.id); PENDING_DEL = null; saveNotes();
    } else PENDING_DEL = b.dataset.id;
    refreshNotes(true);
  } else if (act === "note-undel") {
    PENDING_DEL = null; refreshNotes(true);
  } else if (act === "note-open") {
    openStock(b.dataset.sid);
  }
}, true);
notesFromLocal();
(async () => {
  const db = window.claude && window.claude.use ? await window.claude.use("db").catch(() => null) : null;
  if (!db) { setNoteStatus(modeText()); return; }
  const ref = db.doc("notes/main");
  let first = true;
  const timer = setTimeout(() => { if (first) { noteMode = "local"; refreshNotes(); } }, 10000);
  ref.onSnapshot(snap => {
    clearTimeout(timer);
    const v = snap.exists ? (snap.data() || {}) : {};
    noteRef = ref; noteMode = "db";
    if (first && !snap.exists && NOTES.entries.length) { first = false; saveNotes(); refreshNotes(); return; }  // carry this browser's notes over once
    const wasOld = snap.exists && !Array.isArray(v.entries);
    first = false;
    NOTES.entries = migrate(v);
    if (wasOld && NOTES.entries.length) saveNotes();  // store the migrated journal once
    refreshNotes();
  }, () => { clearTimeout(timer); noteRef = null; noteMode = "local"; refreshNotes(); });
})();
"""


LISTS_JS = """
const LISTS = { hold: [], watch: [] };
const LIST_LABEL = { hold: "我的持股", watch: "我的關注", notes: "我的筆記" };
let listRef = null, listMode = "local";
function listsFromLocal() {
  try { const v = JSON.parse(localStorage.getItem("tw-signal-lists") || "{}"); LISTS.hold = v.hold || []; LISTS.watch = v.watch || []; } catch (e) {}
}
function saveLists() {
  const body = { hold: LISTS.hold.slice(), watch: LISTS.watch.slice() };
  if (listRef) { listRef.set(body).catch(() => { listMode = "error"; render(); }); return; }
  try { localStorage.setItem("tw-signal-lists", JSON.stringify(body)); } catch (e) {}
}
function inList(key, sid) { return LISTS[key].includes(sid); }
function toggleList(key, sid) {
  LISTS[key] = inList(key, sid) ? LISTS[key].filter(x => x !== sid) : LISTS[key].concat([sid]);
  saveLists(); render();
}
function listToggles(sid) {
  return '<span class="list-btns">' + ["hold", "watch"].map(k =>
    `<button type="button" class="list-btn${inList(k, sid) ? " on" : ""}" data-list="${k}" data-sid="${sid}">${inList(k, sid) ? "✓ " : "+ "}${LIST_LABEL[k]}</button>`
  ).join("") + "</span>";
}
function mineTags(sid) {
  return (inList("hold", sid) ? '<span class="tag-mine">持股</span>' : "") + (inList("watch", sid) ? '<span class="tag-mine">關注</span>' : "")
    + (typeof hasNote === "function" && hasNote(sid) ? '<span class="tag-note">筆記</span>' : "");
}
function listNote() {
  const el = document.getElementById("list-note");
  const showing = !searchQuery.trim() && (activeScope === "hold" || activeScope === "watch");
  el.hidden = !showing;
  if (!showing) return;
  const where = listMode === "db" ? "清單存在你的帳號,換裝置也看得到。"
              : listMode === "error" ? "清單沒有存成功,請重新整理再試一次。"
              : "清單只存在這個瀏覽器。";
  el.textContent = `搜尋股票,在個股頁按「+ 我的持股」或「+ 我的關注」就能加入或移除。${where}`;
}
document.getElementById("cards").addEventListener("click", (e) => {
  const b = e.target.closest(".list-btn"); if (b) toggleList(b.dataset.list, b.dataset.sid);
});
listsFromLocal();
(async () => {
  const db = window.claude && window.claude.use ? await window.claude.use("db").catch(() => null) : null;
  if (!db) return;
  const ref = db.doc("lists/main");
  let first = true;
  const timer = setTimeout(() => { if (first) { listMode = "local"; render(); } }, 10000);
  ref.onSnapshot(snap => {
    clearTimeout(timer);
    const v = snap.exists ? (snap.data() || {}) : {};
    if (first && !snap.exists && (LISTS.hold.length || LISTS.watch.length)) {
      listRef = ref; listMode = "db"; first = false; saveLists(); render(); return;  // carry this browser's list over once
    }
    first = false; listRef = ref; listMode = "db";
    LISTS.hold = Array.isArray(v.hold) ? v.hold : []; LISTS.watch = Array.isArray(v.watch) ? v.watch : [];
    render();
  }, () => { clearTimeout(timer); listRef = null; listMode = "local"; render(); });
})();
"""


TRACK_CSS = """
.tk-intro { margin: 0 0 12px; font-size: 13px; color: var(--ink-soft); line-height: 1.7; }
.tk-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 10px; }
.tk-card { border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; background: var(--paper); min-width: 0; }
.tk-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
.tk-name { font-weight: 600; font-size: 14px; color: var(--ink); }
.tk-pill { font-size: 12px; padding: 2px 9px; border-radius: 999px; background: var(--bg); color: var(--ink-soft); white-space: nowrap; }
.tk-pill.up { background: var(--rise-soft); color: var(--rise); }
.tk-pill.down { background: var(--fall-soft); color: var(--fall); }
.tk-pill.mixed { background: var(--warn-soft); color: var(--warn); }
.tk-say { font-size: 13px; color: var(--ink); line-height: 1.6; margin: 0 0 8px; }
.tk-say b { font-family: "IBM Plex Mono", monospace; }
.tk-bar { position: relative; height: 10px; background: var(--bg); border-radius: 5px; margin: 4px 0 8px; }
.tk-bar::after { content: ""; position: absolute; left: 50%; top: -3px; bottom: -3px; width: 1px; background: var(--line-strong); }
.tk-bar i { position: absolute; top: 0; bottom: 0; border-radius: 5px; }
.tk-meta { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 11.5px; color: var(--ink-faint); }
.tk-meta .ok { color: var(--ink-soft); }
.tk-meta .warn { color: var(--warn); }
.tk-split { margin: 0 0 8px; padding: 6px 8px; background: var(--bg); border-radius: 6px; font-size: 12px; }
.tk-rg { display: flex; gap: 6px; align-items: baseline; flex-wrap: wrap; line-height: 1.7; }
.tk-rg .k { color: var(--ink-soft); min-width: 5.5em; }
.tk-rg .v { color: var(--ink); }
.tk-rg .pos { color: var(--rise); font-weight: 600; }
.tk-rg .neg { color: var(--fall); font-weight: 600; }
.tk-rg .na, .tk-rg .n { color: var(--ink-faint); }
.tk-rg .n { margin-left: 2px; font-size: 11px; }
.tk-rg .ref { margin-left: auto; color: var(--ink-faint); font-size: 11.5px; }
.tk-raw { margin-top: 12px; }
.tk-raw .tbl { overflow-x: auto; }
.tk-raw table { min-width: 560px; font-size: 12.5px; }
.tk-raw th, .tk-raw td { padding: 6px 10px; text-align: right; white-space: nowrap; border-bottom: 1px solid var(--line); }
.tk-raw th:first-child, .tk-raw td:first-child { text-align: left; }
.tk-raw td.v { font-family: "IBM Plex Mono", monospace; }
.tk-raw .n { color: var(--ink-faint); font-size: 11px; margin-left: 4px; }
.tk-raw .pos { color: var(--rise); }
.tk-raw .neg { color: var(--fall); }
.tk-raw .na { color: var(--ink-faint); }
"""


def _verdict(st: dict) -> tuple[str, str]:
    """Plain-language reading of one horizon's numbers: (text, css class)."""
    m, h = st["mean"], st["hit"]
    if m >= 0.005 and h >= 0.52:
        return "之後多半跑贏大盤", "up"
    if m <= -0.005 and h <= 0.48:
        return "之後多半跑輸大盤", "down"
    if m >= 0.005:
        return "多數小輸、少數大贏", "mixed"
    if m <= -0.005:
        return "多數小贏、少數大輸", "mixed"
    return "跟大盤差不多", ""


def _regime_split(g: dict, h: str) -> str:
    """Same signal split by market backdrop (universe down vs up over the past 60 trading days),
    each next to what ten years of backtest saw in the same backdrop."""
    rg, bt = g.get("regime") or {}, g.get("backtest_regime") or {}
    lines = []
    for key, name in (("down", "大盤弱時"), ("up", "大盤不弱時")):
        st = (rg.get(key) or {}).get(h) or {}
        b = (bt.get(key) or {}).get(h)
        if st.get("n", 0) >= 10:
            m = st["mean"] * 100
            live = (f'<span class="{"pos" if m >= 0 else "neg"}">{"強" if m >= 0 else "弱"}{abs(m):.1f}%</span>'
                    f',{st["hit"] * 100:.0f}%跑贏<span class="n">({st["n"]}次)</span>')
        else:
            live = f'<span class="na">樣本太少({st.get("n", 0)}次)</span>'
        ref = (f'<span class="ref">回測:{"強" if b >= 0 else "弱"}{abs(b) * 100:.1f}%</span>' if b is not None else "")
        lines.append(f'<div class="tk-rg"><span class="k">{name}</span><span class="v">{live}</span>{ref}</div>')
    return f'<div class="tk-split">{"".join(lines)}</div>'


def _track_html(tracking: dict | None, n_universe: int = 170) -> str:
    """實戰追蹤 as cards: a plain verdict, a bar for how far above/below the market, and how much to trust it."""
    if not tracking or not tracking.get("groups"):
        return ""
    cards = []
    for g in tracking["groups"]:
        h = "20" if (g.get("20") or {}).get("n", 0) >= 10 else "5"
        st = g.get(h) or {}
        if not st.get("n"):
            cards.append(f'<div class="tk-card"><div class="tk-head"><span class="tk-name">{g["label"]}</span>'
                         f'<span class="tk-pill">還沒有結果</span></div><p class="tk-say">'
                         + (f'出現過 {g["fired"]} 次,但都還沒滿 5 個交易日,過幾天才算得出來。' if g["fired"]
                            else '追蹤以來還沒出現過。') + '</p></div>')
            continue
        text, cls = _verdict(st)
        m, hit = st["mean"] * 100, st["hit"] * 100
        days = "20 個交易日(約一個月)" if h == "20" else "5 個交易日(約一週)"
        say = (f"出現後 {days},有 <b>{hit:.0f}%</b> 的次數跑贏大盤,"
               f"平均比大盤{'強' if m >= 0 else '弱'} <b>{abs(m):.1f}%</b>。")
        width = min(abs(m), 10) / 10 * 50
        color = "var(--rise)" if m >= 0 else "var(--fall)"
        pos = f"left:50%;width:{width:.1f}%" if m >= 0 else f"left:{50 - width:.1f}%;width:{width:.1f}%"
        meta = []
        s60 = g.get("60") or {}
        if s60.get("n", 0) >= 10 and h != "60":
            meta.append(f'<span>三個月後:比大盤{"強" if s60["mean"] >= 0 else "弱"}{abs(s60["mean"]) * 100:.1f}%,{s60["hit"] * 100:.0f}%跑贏</span>')
        bt = g.get("backtest60")
        if bt is not None:
            has60 = s60.get("n", 0) >= 10
            ref = s60["mean"] if has60 else st["mean"]
            span = "三個月後的方向" if has60 else "目前的方向"
            if abs(bt) < 0.005:
                meta.append('<span>10年回測:三個月後沒有方向</span>')
            elif (bt > 0) == (ref > 0):
                meta.append(f'<span class="ok">{span}跟10年回測一致</span>')
            else:
                meta.append(f'<span class="warn">{span}跟10年回測相反</span>')
        ep, nd = st.get("episodes"), st.get("dates")
        if ep is not None:
            # consecutive days of one sell-off are one event: trust follows the number of separate episodes
            level = "低" if ep < 6 or st["n"] < 30 else "中" if ep < 15 else "高"
            cls_r = "warn" if level == "低" else "ok" if level == "高" else ""
            meta.append(f'<span class="{cls_r}">可信度{level}(只算得上{ep}段互不重疊的行情;{st["n"]}次訊號)</span>')
        split = _regime_split(g, h)
        cards.append(f'<div class="tk-card"><div class="tk-head"><span class="tk-name">{g["label"]}</span>'
                     f'<span class="tk-pill {cls}">{text}</span></div><p class="tk-say">{say}</p>'
                     f'<div class="tk-bar" title="跟大盤比 {m:+.1f}%(長條滿格=±10%)"><i style="{pos};background:{color}"></i></div>'
                     f'{split}<div class="tk-meta">{"".join(meta)}</div></div>')

    def cell(st: dict | None) -> str:
        if not st or not st.get("n"):
            return '<td class="v na">—</td>'
        mm = st["mean"] * 100
        return (f'<td class="v"><span class="{"pos" if mm > 0 else "neg"}">{mm:+.1f}%</span> · {st["hit"] * 100:.0f}%'
                f'<span class="n">n={st["n"]}</span></td>')
    rows = []
    for g in tracking["groups"]:
        bt = g.get("backtest60")
        bt_cell = f'<td class="v"><span class="{"pos" if bt > 0 else "neg"}">{bt * 100:+.1f}%</span></td>' if bt is not None else '<td class="v na">—</td>'
        rows.append(f'<tr><td>{g["label"]}</td><td class="v">{g["fired"]}</td>{cell(g.get("5"))}{cell(g.get("20"))}{cell(g.get("60"))}{bt_cell}</tr>')
    seeded = "前段是用當時價格重算出來的訊號,之後才是每天實際顯示的訊號。" if tracking.get("seeded_from_history") else ""
    return f"""
  <details class="guide">
    <summary>實戰追蹤(自 {tracking['since']} 起的真實訊號)</summary>
    <div class="guide-body">
      <p class="tk-intro">每張卡片回答一個問題:這個訊號出現後,那檔股票有沒有比大盤({n_universe}檔平均)強?「跑贏」是指比大盤強,不一定是上漲:大盤跌10%、它只跌5%,也算跑贏。長條往右(紅)是平均跑贏、往左(綠)是跑輸,滿格代表10%。可信度看的不是訊號次數,而是有幾段互不重疊的行情:同一波大跌連續好幾天、幾十檔一起觸發,其實只算一件事。累積到15段以上才算「高」,目前追蹤才半年,大多還是「低」。灰色小框把同一個訊號拆成兩種盤勢:「大盤弱」是指{n_universe}檔平均過去三個月(60個交易日)下跌,右邊是10年回測在同樣盤勢下的平均,用來判斷結果是訊號本身的效果,還是只因為碰上大跌後的反彈。</p>
      <div class="tk-grid">{''.join(cards)}</div>
      <details class="tk-raw"><summary>看完整數字</summary><div class="tbl"><table>
        <thead><tr><th>訊號</th><th>出現次數</th><th>5日後</th><th>20日後</th><th>60日後</th><th>回測60日</th></tr></thead>
        <tbody>{''.join(rows)}</tbody></table></div>
        <p>格式:平均超額報酬 · 勝率(跑贏大盤的比例),n=已滿該天數的次數。{seeded}</p></details>
    </div>
  </details>
"""


WX_TW_NOTE = "<br>回測(2016–2026):週線死叉之後60個交易日平均只輸同期平均0.9%、且只在2021年後成立,金叉約0%。當作中期趨勢的參考,不是買賣訊號。"


def _us_guide(results_path: Path, n_universe: int) -> str:
    """US guide: plain definitions plus the US backtest's 60-day numbers when they exist."""
    bt = {}
    try:
        bt = json.loads(results_path.read_text(encoding="utf-8"))["signals"]
    except (OSError, ValueError, KeyError):
        pass

    def line(codes: list[str]) -> str:
        vals = [bt[c]["60"]["all"] for c in codes if c in bt and bt[c]["60"]["all"].get("n")]
        if not vals:
            return "美股回測還沒跑完。"
        n = sum(v["n"] for v in vals)
        mean = sum(v["excess_mean"] * v["n"] for v in vals) / n
        med = sum(v["excess_median"] * v["n"] for v in vals) / n
        hit = sum(v["hit"] * v["n"] for v in vals) / n
        return f"美股回測:之後60個交易日平均{mean * 100:+.1f}%、中位數{med * 100:+.1f}%、勝率{hit * 100:.0f}%(n={n})。"

    rows = [
        ("強勢趨勢", "var(--rise)", "創新高、RSI超買、突破布林上軌(日線與週線)。", STRONG),
        ("弱勢趨勢", "var(--fall)", "創新低、RSI超賣、跌破布林下軌(日線與週線)。", WEAK),
        ("RSI超買", "", "近14日的漲跌幅裡上漲占七成以上,漲勢一面倒。", ["rsi_overbought"]),
        ("RSI超賣", "", "近14日的漲跌幅裡下跌占七成以上,跌勢一面倒。", ["rsi_oversold"]),
        ("月線乖離", "var(--warn)", "收盤價離20日均線多遠,分≥15%、≥25%、≥35%三級;負乖離≥25%:", ["bias_neg_25", "bias_neg_35"]),
        ("成交量異常", "var(--vol)", "成交量是5日均量的2倍以上。", ["volume_spike"]),
        ("週線交叉", "", "5週線與20週線交叉,只在週收盤判斷;死叉:", ["wma_death_cross"]),
        ("參考類", "", "均線、MACD交叉與站上/跌破5日線、月線。", ["ma_golden_cross", "ma_death_cross", "macd_golden_cross", "macd_death_cross"]),
    ]
    body = "".join(
        (f'<dt style="color:{c}">' if c else "<dt>") + f"{t}</dt><dd>{d}{line(codes)}</dd>" for t, c, d, codes in rows)
    return f"""
  <details class="guide">
    <summary>訊號怎麼看(美股)</summary>
    <div class="guide-body">
      <dl>{body}</dl>
      <p>回測方法跟台股版相同:每個訊號之後的報酬減掉同一天{n_universe}檔的平均。美股用還原權息價格,但股票池仍是現在的成分股(事後贏家),強勢訊號可能被高估。台股回測的結論不能直接套用到美股。</p>
    </div>
  </details>
"""


MARKET_TW = {
    "key": "tw", "title": "台股訊號板", "desc": "台灣50與中型100成分股每日技術指標監測,收盤後自動更新",
    "subhead": "台灣50 + 中型100 成分股 · 每個交易日收盤後自動更新", "universe": "台灣50+中型100",
    "placeholder": "搜尋代號或名稱(例如 2330 或 台積電),查任一檔目前指標數值", "source": "FinMind",
}
MARKET_US = {
    "key": "us", "title": "美股訊號板", "desc": "Nasdaq-100與費城半導體成分股每日技術指標監測",
    "subhead": "Nasdaq-100 + 費城半導體成分股 · 美股每個交易日收盤後更新(台灣早上)", "universe": "Nasdaq-100+費半",
    "placeholder": "搜尋代號或名稱(例如 NVDA 或 Micron),查任一檔目前指標數值", "source": "Yahoo Finance(還原權息價格)",
}


def build_artifact_html(run_date: str, alerts: list[dict], universe: list[dict], news_map: dict | None = None,
                         snapshots: list[dict] | None = None, history: dict | None = None,
                         series: dict | None = None, tracking: dict | None = None, market: dict | None = None,
                         breadth: dict | None = None, chips: dict | None = None) -> str:
    """Standalone page matching the published Claude Artifact's design (red=偏多/rise, green=偏空/fall per TWSE convention). The scheduled task reads this file's content and republishes it to the same artifact URL each trading day."""
    m = market or MARKET_TW
    # Stocks with no price for the day (delisted, taken private, data gap) are not evaluated; count what was.
    n_eval = len(snapshots) if snapshots else len(universe)
    seen = {s["stock_id"] for s in snapshots or []}
    missing = [s for s in universe if s["stock_id"] not in seen] if snapshots else []
    missing_html = ('<p class="label" style="margin:6px 0 0" title="名單內但當天沒有報價,未納入計算">缺 '
                    + "、".join(html.escape(s["name"]) for s in missing[:4]) + ("…" if len(missing) > 4 else "") + "</p>"
                    ) if missing else ""
    us = m["key"] == "us"
    guide_html = _us_guide(Path(__file__).resolve().parent.parent / "backtest" / "results_us" / "results.json", n_eval) if us else GUIDE_HTML
    wx_html = WEEKLY_CROSS_HTML.replace(WX_TW_NOTE, "") if us else WEEKLY_CROSS_HTML
    lists_js = LISTS_JS.replace("tw-signal-lists", f"{m['key']}-signal-lists")
    notes_js = NOTES_JS.replace("tw-signal-notes", f"{m['key']}-signal-notes")
    rsi_note = {k: v.split(";")[0] for k, v in RSI_NOTE.items()} if us else RSI_NOTE
    thermo_note = "美股版的超賣比例門檻沿用台股的分級,尚未用美股資料驗證" if us else None
    narrative = build_market_narrative(alerts, universe, n_eval)
    payload = _build_unified_payload(alerts, universe, news_map, snapshots)
    triggered_count = len({a["stock_id"] for a in alerts if a["signal"] not in NOISY_CODES})
    hist_json = json.dumps(history or {"codes": [], "days": []}, ensure_ascii=False, separators=(",", ":"))
    series_json = json.dumps(series or {"dates": [], "v": {}}, ensure_ascii=False, separators=(",", ":"))
    siglabel_json = json.dumps(SIGNAL_SECTION_TITLE, ensure_ascii=False)
    weekday = "日一二三四五六"[__import__("datetime").date.fromisoformat(run_date).isoweekday() % 7]

    return f"""<title>{m["title"]}</title>
<meta name="description" content="{m["desc"]}">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Serif+4:opsz,wght@8..60,500;8..60,600&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>
:root {{
  --bg: #f3f2ee; --paper: #fbfaf7; --ink: #1d2027; --ink-soft: #55585f; --ink-faint: #8b8e94;
  --line: #dedbd2; --line-strong: #c7c3b6; --accent: #2b4c59; --accent-soft: #e3ebec;
  --rise: #b23a34; --rise-soft: #f5e4e2; --fall: #2f6b45; --fall-soft: #e2ecdf;
  --warn: #a3701f; --warn-soft: #f4e9d6; --info: #2f5f82; --info-soft: #e3edf3;
  --vol: #5f4f87; --vol-soft: #e9e4f2; --shadow: 0 1px 2px rgba(29,32,39,0.06), 0 8px 20px rgba(29,32,39,0.05);
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --bg: #14161a; --paper: #1c1f24; --ink: #ece9e2; --ink-soft: #a9acb3; --ink-faint: #71747b;
    --line: #33363d; --line-strong: #454852; --accent: #8fb8c7; --accent-soft: #223338;
    --rise: #e08078; --rise-soft: #3a2523; --fall: #85c397; --fall-soft: #223a29;
    --warn: #e0b263; --warn-soft: #3a2f1a; --info: #8dbde0; --info-soft: #1f313e;
    --vol: #bba8e0; --vol-soft: #2e2740; --shadow: 0 1px 2px rgba(0,0,0,0.3), 0 8px 24px rgba(0,0,0,0.35);
  }}
}}
:root[data-theme="dark"] {{
  --bg: #14161a; --paper: #1c1f24; --ink: #ece9e2; --ink-soft: #a9acb3; --ink-faint: #71747b;
  --line: #33363d; --line-strong: #454852; --accent: #8fb8c7; --accent-soft: #223338;
  --rise: #e08078; --rise-soft: #3a2523; --fall: #85c397; --fall-soft: #223a29;
  --warn: #e0b263; --warn-soft: #3a2f1a; --info: #8dbde0; --info-soft: #1f313e;
  --vol: #bba8e0; --vol-soft: #2e2740; --shadow: 0 1px 2px rgba(0,0,0,0.3), 0 8px 24px rgba(0,0,0,0.35);
}}
* {{ box-sizing: border-box; }}
html, body {{ background: var(--bg); }}
body {{ margin: 0; padding: 28px 20px 48px; background: var(--bg); color: var(--ink);
  font-family: "IBM Plex Sans", "PingFang TC", "Noto Sans TC", sans-serif; font-variant-numeric: tabular-nums; }}
.wrap {{ max-width: 880px; margin: 0 auto; }}
.masthead {{ display: flex; align-items: baseline; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 4px; }}
.masthead h1 {{ font-family: "Source Serif 4", Georgia, serif; font-weight: 600; font-size: clamp(26px, 4vw, 32px); margin: 0; letter-spacing: -0.01em; }}
.masthead .date {{ font-family: "IBM Plex Mono", monospace; font-size: 13px; color: var(--ink-faint); white-space: nowrap; }}
.subhead {{ color: var(--ink-soft); font-size: 14px; margin: 0 0 20px; }}
.narrative {{ background: var(--paper); border: 1px solid var(--line); border-radius: 10px; padding: 16px 18px;
  line-height: 1.75; font-size: 14.5px; color: var(--ink); margin-bottom: 20px; box-shadow: var(--shadow); }}
.stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 18px; }}
.stat {{ background: var(--paper); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; }}
.stat .label {{ font-size: 12px; color: var(--ink-faint); margin: 0 0 6px; letter-spacing: 0.02em; }}
.stat .value {{ font-family: "IBM Plex Mono", monospace; font-size: 26px; font-weight: 500; margin: 0; line-height: 1; }}
.stat .value.rise {{ color: var(--rise); }}
.stat .value.fall {{ color: var(--fall); }}
.search {{ display: flex; gap: 8px; margin-bottom: 16px; }}
.search input {{ flex: 1; padding: 9px 14px; border-radius: 8px; border: 1px solid var(--line-strong); background: var(--paper); color: var(--ink); font-size: 14px; font-family: inherit; }}
.search button {{ font-family: inherit; font-size: 13px; padding: 7px 14px; border-radius: 8px; border: 1px solid var(--line-strong); background: var(--paper); color: var(--ink-soft); cursor: pointer; }}
.scopes {{ display: flex; gap: 0; margin-bottom: 10px; border-bottom: 1px solid var(--line-strong); overflow-x: auto; }}
.scopes button {{ font-family: inherit; font-size: 15px; font-weight: 500; padding: 9px 16px 8px; background: none; border: 0;
  border-bottom: 3px solid transparent; margin-bottom: -1px; color: var(--ink-soft); cursor: pointer; white-space: nowrap; }}
.scopes button:hover {{ color: var(--ink); }}
.scopes button.active {{ color: var(--accent); border-bottom-color: var(--accent); font-weight: 600; }}
.scopes button:focus-visible {{ outline: 2px solid var(--accent); outline-offset: -2px; }}
.scopes .n {{ font-family: "IBM Plex Mono", monospace; font-size: 12px; color: var(--ink-faint); margin-left: 4px; font-weight: 400; }}
.below {{ margin-top: 28px; }}
.filters {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }}
.filters button {{ font-family: inherit; font-size: 13px; padding: 7px 14px; border-radius: 999px;
  border: 1px solid var(--line-strong); background: var(--paper); color: var(--ink); cursor: pointer; transition: border-color .12s, background .12s; }}
.filters button:hover {{ border-color: var(--accent); }}
.filters button.active {{ background: var(--accent); border-color: var(--accent); color: var(--paper); }}
.table-wrap {{ overflow-x: auto; border: 1px solid var(--line); border-radius: 10px; background: var(--paper); box-shadow: var(--shadow); }}
table {{ border-collapse: collapse; width: 100%; font-size: 13.5px; min-width: 560px; }}
thead th {{ text-align: left; padding: 10px 14px; color: var(--ink-faint); font-weight: 500; font-size: 12px;
  letter-spacing: 0.03em; border-bottom: 1px solid var(--line-strong); background: var(--paper); position: sticky; top: 0; }}
tbody tr {{ border-bottom: 1px solid var(--line); }}
tbody tr:last-child {{ border-bottom: none; }}
tbody tr:hover {{ background: var(--bg); }}
td {{ padding: 9px 14px; vertical-align: top; }}
td.code {{ font-family: "IBM Plex Mono", monospace; font-weight: 500; white-space: nowrap; }}
td.name {{ white-space: nowrap; }}
td.industry {{ color: var(--ink-soft); white-space: nowrap; font-size: 12.5px; }}
.badge {{ display: inline-block; border-radius: 6px; padding: 3px 9px; font-size: 12px; margin: 2px 5px 2px 0; white-space: nowrap; font-family: "IBM Plex Mono", monospace; }}
.news {{ margin-top: 5px; font-size: 12px; max-width: 280px; }}
.news a {{ color: var(--accent); text-decoration: none; display: block; margin: 2px 0; white-space: normal; }}
.news a:hover {{ text-decoration: underline; }}
.cards {{ display: flex; flex-direction: column; gap: 14px; }}
.stock-card {{ background: var(--paper); border: 1px solid var(--line); border-radius: 10px; padding: 18px; box-shadow: var(--shadow); }}
.stock-card-head {{ display: flex; align-items: baseline; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }}
.stock-card-head .code {{ font-family: "IBM Plex Mono", monospace; font-weight: 500; font-size: 17px; }}
.stock-card-head .name {{ font-size: 17px; }}
.stock-card-head .industry {{ font-size: 12px; color: var(--ink-faint); }}
.stock-card-badges {{ margin-bottom: 12px; }}
.mini-grid {{ display: grid; grid-template-columns: repeat(6, 1fr); gap: 10px; margin-bottom: 10px; }}
.more-stats {{ margin: 0 0 4px; }}
.more-stats summary {{ cursor: pointer; font-size: 13px; font-weight: 500; color: var(--accent); padding: 6px 0; width: fit-content; }}
.more-stats summary:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
.more-stats .ms-peek {{ font-family: "IBM Plex Mono", monospace; font-weight: 400; color: var(--ink-soft); margin-left: 10px; font-size: 12.5px; }}
.more-stats[open] .ms-peek {{ display: none; }}
.more-stats .mini-grid {{ margin-top: 6px; }}
.mini-stat {{ background: var(--bg); border-radius: 8px; padding: 9px 11px; }}
.mini-stat .label {{ font-size: 11px; color: var(--ink-faint); margin: 0 0 3px; }}
.mini-stat .value {{ font-family: "IBM Plex Mono", monospace; font-size: 15px; font-weight: 500; margin: 0; }}
#empty-msg {{ display: none; color: var(--ink-faint); font-size: 13px; padding: 20px; text-align: center; }}
@media (max-width: 560px) {{ .mini-grid {{ grid-template-columns: repeat(2, 1fr); }} }}
.legend {{ display: flex; flex-wrap: wrap; gap: 14px; margin-top: 14px; font-size: 12px; color: var(--ink-faint); }}
.legend span {{ display: inline-flex; align-items: center; gap: 5px; }}
.dot {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; }}
footer {{ margin-top: 28px; font-size: 12px; color: var(--ink-faint); border-top: 1px solid var(--line); padding-top: 14px; }}
@media (max-width: 560px) {{ .stats {{ grid-template-columns: repeat(2, 1fr); }} body {{ padding: 20px 14px 40px; }} }}
{trend_ui.TREND_CSS}
{WEEKLY_CROSS_CSS}
{NAV_CSS}
{GUIDE_CSS}
{LISTS_CSS}
{NOTES_CSS}
{TRACK_CSS}
{SUMMARY_CSS}
{BREADTH_CSS}
{CHIPS_CSS}
</style>

<div class="wrap">
{NAV_HTML}
  <div class="masthead">
    <h1>{m["title"]}</h1>
    <span class="date">{run_date}(週{weekday})</span>
  </div>
  <p class="subhead">{m["subhead"]}</p>
  {_summary_html(alerts, universe, n_eval)}
{_breadth_html(breadth, alerts, m)}
  <div class="stats">
    <div class="stat"><p class="label">監測檔數</p><p class="value">{n_eval}</p>{missing_html}</div>
    <div class="stat"><p class="label">觸發訊號</p><p class="value">{triggered_count}</p></div>
    <div class="stat"><p class="label">強勢趨勢</p><p class="value rise">{len({a["stock_id"] for a in alerts if a["signal"] in STRONG_SET})}</p></div>
    <div class="stat"><p class="label">弱勢趨勢</p><p class="value fall">{len({a["stock_id"] for a in alerts if a["signal"] in WEAK_SET})}</p></div>
  </div>
{_thermo_html(alerts, n_eval, thermo_note)}
  <div class="search">
    <input type="text" id="search-input" placeholder="{m["placeholder"]}">
    <button type="button" id="search-clear">清除</button>
  </div>

  <div id="scopes" class="scopes" role="tablist" aria-label="範圍"></div>
  <div id="filters" class="filters"></div>
  <p id="list-note" class="list-note" hidden></p>
{NOTES_HTML}
  <div id="table-wrap" class="table-wrap">
    <table>
      <thead><tr><th>代號</th><th>名稱</th><th>產業</th><th>觸發訊號 <span class="th-hint">點任一列看個股</span></th></tr></thead>
      <tbody id="rows"></tbody>
    </table>
  </div>
  <div id="cards" class="cards" style="display:none"></div>
  <p id="empty-msg"></p>
  <div class="legend">
    <span><i class="dot" style="background:var(--rise)"></i>強勢趨勢:創新高/RSI超買/突破布林上軌(日線與週線)</span>
    <span><i class="dot" style="background:var(--fall)"></i>弱勢趨勢:創新低/RSI超賣/跌破布林下軌(日線與週線)</span>
    <span><i class="dot" style="background:var(--vol)"></i>成交量異常</span>
    <span><i class="dot" style="background:var(--warn)"></i>月線乖離≥15%/25%/35%(紅=漲離、綠=跌離;顏色越深級數越高)</span>
    <span><i class="dot" style="background:var(--line-strong)"></i>參考:均線/MACD/週線交叉、站上/跌破5日線與月線({"" if us else "回測預測力接近0;"}5日線不計入觸發檔數)</span>
  </div>
  <div class="below">
{CHIPS_HTML if chips else ""}
{wx_html}
{trend_ui.TREND_HTML}
{guide_html}{_track_html(tracking, n_eval)}
  </div>
  <footer>資料來源:{m["source"]} · 指標:MA交叉/收盤穿越5日線與月線/RSI/MACD/布林通道/成交量/新高新低,日線與週線各算一套(週線用5週vs20週、60週新高低,只在週收盤判斷;卡片上週線數值為含本週的暫時值),任一觸發即列入 · 搜尋可查全部{n_eval}檔目前數值 · 僅供個人參考,非投資建議</footer>
</div>

<script>
const STOCKS = {json.dumps(payload, ensure_ascii=False)};
const CHIPS = {json.dumps(chips, ensure_ascii=False, separators=(",", ":")) if chips else "null"};
const STOCK_BY_ID = Object.fromEntries(STOCKS.map(s => [s.stock_id, s]));
const RUN_DATE = {json.dumps(run_date)};
const CATS = {json.dumps(ARTIFACT_CATEGORIES, ensure_ascii=False)};
const HIST = {hist_json};
const SER = {series_json};
const VOL_UNIT = {json.dumps('' if us else ' 張')};
const SIGLABEL = {siglabel_json};
const TREND_METRICS = {json.dumps(TREND_METRICS, ensure_ascii=False)};
const BULL_CODES = {json.dumps(sorted(BULLISH_SIGNALS))};
const BEAR_CODES = {json.dumps(sorted(BEARISH_SIGNALS))};
const NOISY = new Set({json.dumps(sorted(NOISY_CODES))});
const RSI_NOTE = {json.dumps(rsi_note, ensure_ascii=False)};
const isCore = s => s.signals.some(g => !NOISY.has(g.code));
{trend_ui.TREND_JS}
{CHIPS_JS}
{_SEARCH_SCRIPT}
function codeCategory(code) {{ for (const key in CATS) {{ if (CATS[key].codes.includes(code)) return key; }} return null; }}
function stockCats(stock) {{ const s = new Set(); stock.signals.forEach(sig => {{ for (const k in CATS) {{ if (CATS[k].codes.includes(sig.code)) s.add(k); }} }}); return s; }}
function badgeStyle(cat) {{
  return cat ? `background:var(${{CATS[cat].varBg}});color:var(${{CATS[cat].varText}})` : "background:var(--bg);color:var(--ink-soft)";
}}
{_CARD_HTML_FN_ARTIFACT}
{WEEKLY_CROSS_JS}

// Two levels: the scope tabs (全部 / 我的持股 / 我的關注) pick which stocks, the chips below pick a signal.
let activeScope = "all";
let activeFilter = "all";
let searchQuery = "";
const SCOPES = [["all", "全部"], ["hold", "我的持股"], ["watch", "我的關注"], ["notes", "我的筆記"]];

function scopeBase() {{
  if (activeScope === "notes") return STOCKS.filter(s => hasNote(s.stock_id));
  return activeScope === "all" ? STOCKS : STOCKS.filter(s => inList(activeScope, s.stock_id));
}}

function renderFilters() {{
  const tabs = document.getElementById("scopes");
  const el = document.getElementById("filters");
  if (searchQuery.trim()) {{ tabs.style.display = "none"; el.style.display = "none"; return; }}
  tabs.style.display = "flex"; el.style.display = "flex";
  tabs.innerHTML = "";
  SCOPES.forEach(([key, label]) => {{
    const btn = document.createElement("button"); btn.type = "button"; btn.setAttribute("role", "tab");
    btn.setAttribute("aria-selected", key === activeScope ? "true" : "false");
    const n = key === "all" ? STOCKS.filter(isCore).length : key === "notes" ? noteCount() : LISTS[key].length;
    btn.innerHTML = `${{label}}<span class="n">${{n}}</span>`;
    btn.className = key === activeScope ? "active" : "";
    btn.addEventListener("click", () => {{ navTo({{ q: "", s: key, f: "all" }}); }});
    tabs.appendChild(btn);
  }});
  if (activeScope === "notes") {{ el.style.display = "none"; return; }}
  const base = scopeBase();
  const counts = {{ all: activeScope === "all" ? base.filter(isCore).length : base.length }};
  Object.keys(CATS).forEach(k => {{ counts[k] = base.filter(a => a.signals.length && stockCats(a).has(k)).length; }});
  el.innerHTML = "";
  const mine = activeScope !== "all";
  const items = [["all", mine ? "全部個股" : "全部訊號"]].concat(Object.keys(CATS).map(k => [k, CATS[k].label]));
  items.forEach(([key, label]) => {{
    // inside 我的持股/我的關注 only show the signals that actually appear in that list
    if (mine && key !== "all" && !counts[key] && key !== activeFilter) return;
    const btn = document.createElement("button"); btn.type = "button";
    btn.textContent = `${{label}} (${{counts[key]}})`;
    btn.className = key === activeFilter ? "active" : "";
    btn.addEventListener("click", () => {{ navTo({{ q: "", s: activeScope, f: key }}); }});
    el.appendChild(btn);
  }});
}}

function getVisible() {{
  if (searchQuery.trim()) {{
    const exact = STOCKS.filter(s => s.stock_id === searchQuery.trim());
    return exact.length ? exact : STOCKS.filter(s => matchesSearch(s, searchQuery));
  }}
  const base = scopeBase();
  if (activeFilter === "all") return activeScope === "all" ? base.filter(isCore) : base;
  return base.filter(s => s.signals.length && stockCats(s).has(activeFilter));
}}

function render() {{
  renderFilters();
  const visible = getVisible();
  const searching = searchQuery.trim().length > 0;
  document.getElementById("trend").hidden = searching;
  document.getElementById("wx").hidden = searching || document.getElementById("wx").dataset.empty === "1";
  const cpBox = document.getElementById("chips-panel");
  if (cpBox) {{ if (searching) cpBox.hidden = true; else renderChipsPanel(); }}
  renderNav();
  listNote();
  renderNotesView();
  const emptyMsg = document.getElementById("empty-msg");
  const tableWrap = document.getElementById("table-wrap");
  const cardsWrap = document.getElementById("cards");
  if (activeScope === "notes" && !searching) {{
    emptyMsg.style.display = "none"; tableWrap.style.display = "none"; cardsWrap.style.display = "none";
    return;
  }}

  if (!visible.length) {{
    emptyMsg.style.display = "block";
    emptyMsg.textContent = searching
      ? `查無「${{searchQuery}}」相關股票(僅收錄{m["universe"]}共{n_eval}檔)`
      : (activeScope !== "all" && !scopeBase().length) ? `${{LIST_LABEL[activeScope]}}還是空的。`
      : activeScope !== "all" ? `${{LIST_LABEL[activeScope]}}裡今天沒有這類訊號。`
      : "今日無觸發訊號。";
  }} else {{
    emptyMsg.style.display = "none";
  }}

  tableWrap.style.display = searching ? "none" : "block";
  cardsWrap.style.display = searching ? "flex" : "none";

  if (searching) {{
    const typing = document.activeElement && document.activeElement.matches && document.activeElement.matches("[data-ed]");
    if (!(typing && cardsWrap.contains(document.activeElement))) cardsWrap.innerHTML = visible.map(cardHtml).join("");
    return;
  }}

  const rows = document.getElementById("rows"); rows.innerHTML = "";
  visible.forEach(stock => {{
    const tr = document.createElement("tr");
    const badges = stock.signals.map(sigBadge).join("") || '<span class="no-sig">今日無訊號</span>';
    const news = (stock.news || []).map(n => `<a href="${{n.link}}" target="_blank" rel="noopener">↗ ${{n.title}}</a>`).join("");
    const newsHtml = news ? `<div class="news">${{news}}</div>` : "";
    tr.innerHTML = `{_ROW_HTML_ARTIFACT}`;
    tr.className = "row-link"; tr.tabIndex = 0;
    tr.title = `看 ${{stock.name}} 的指標與走勢`;
    tr.addEventListener("click", (e) => {{ if (!e.target.closest("a")) openStock(stock.stock_id); }});
    tr.addEventListener("keydown", (e) => {{ if (e.key === "Enter") openStock(stock.stock_id); }});
    rows.appendChild(tr);
  }});
}}

document.getElementById("search-input").addEventListener("input", (e) => {{
  if (!searchQuery.trim() && e.target.value.trim()) NAV_STACK.push(navState());
  searchQuery = e.target.value; keepSearch(render);
}});
document.getElementById("search-clear").addEventListener("click", () => {{
  if (!searchQuery) return;
  NAV_STACK.push(navState()); searchQuery = ""; document.getElementById("search-input").value = ""; keepSearch(render);
}});
{NAV_JS}
{lists_js}
{notes_js}
renderTrend();
renderWeeklyCross();
render();
</script>
"""


def write_artifact_source(report_dir: str, run_date: str, alerts: list[dict], universe: list[dict],
                           news_map: dict | None = None, snapshots: list[dict] | None = None,
                           history: dict | None = None, series: dict | None = None, tracking: dict | None = None,
                           breadth: dict | None = None, chips: dict | None = None) -> str:
    Path(report_dir).mkdir(parents=True, exist_ok=True)
    path = Path(report_dir) / f"{run_date}_artifact.html"
    path.write_text(build_artifact_html(run_date, alerts, universe, news_map, snapshots, history, series, tracking,
                                        breadth=breadth, chips=chips), encoding="utf-8")
    return str(path)


def build_summary_text(run_date: str, alerts: list[dict], fetch_stats: dict, universe: list[dict]) -> str:
    listed = [a for a in alerts if a["signal"] not in NOISY_CODES]  # 5日線 crosses: counted in the narrative only
    by_stock = _group_by_stock(listed)
    groups = _group_by_signal(listed)

    lines = [
        f"📊 台股監測報表 {run_date}",
        f"資料更新:成功{fetch_stats['ok']} 略過{fetch_stats['skipped']} 失敗{fetch_stats['failed']} / 共{fetch_stats['total']}檔",
        "",
        build_market_narrative(alerts, universe, len(universe)),
    ]
    if not by_stock:
        return "\n".join(lines)

    lines.append("")
    lines.append("【依訊號類型】")
    for code in SIGNAL_ORDER:
        items = groups.get(code, [])
        if not items:
            continue
        names = "、".join(f"{a['stock_id']}{a['stock_name']}" for a in items)
        lines.append(f"▪ {SIGNAL_SECTION_TITLE[code]}({len(items)}):{names}")

    lines.append("")
    lines.append("【依個股彙總】")
    for sid, v in by_stock.items():
        lines.append(f"• {sid} {v['name']}:{'、'.join(v['signals'])}")
    return "\n".join(lines)
