import argparse
import datetime
import json
import os
import sys
from pathlib import Path

import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import breadth, chips, db, fetch_data, history, indicators, screener, report, notify_telegram, tracking  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def load_settings() -> dict:
    cfg = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"))

    # Secrets never live in the committed config file — in CI (GitHub Actions)
    # they come from repo Secrets as env vars; locally settings.yaml (gitignored)
    # can just hold real values directly and these overrides are no-ops.
    if os.environ.get("FINMIND_TOKEN"):
        cfg["finmind"]["token"] = os.environ["FINMIND_TOKEN"]
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        cfg["notify"]["telegram"]["bot_token"] = os.environ["TELEGRAM_BOT_TOKEN"]
    if os.environ.get("TELEGRAM_CHAT_ID"):
        cfg["notify"]["telegram"]["chat_id"] = os.environ["TELEGRAM_CHAT_ID"]
    return cfg


def load_universe(path: str) -> list[dict]:
    data = json.loads((ROOT / path).read_text(encoding="utf-8"))
    return data["stocks"]


def already_published(run_date: str) -> bool:
    page = ROOT / "docs" / "index.html"
    if not page.exists():
        return False
    return f'<span class="date">{run_date}(' in page.read_text(encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="台股K線技術指標監測系統")
    parser.add_argument("--limit", type=int, default=None, help="僅處理前N檔股票(測試用)")
    parser.add_argument("--skip-fetch", action="store_true", help="略過抓取,直接用DB既有資料計算(測試用)")
    parser.add_argument("--date", type=str, default=None, help="指定目標日期,格式YYYY-MM-DD(預設自動找最近一個有資料的交易日)")
    parser.add_argument("--force", action="store_true", help="即使該日報表已發布過也重新執行並重發通知")
    parser.add_argument("--no-notify", action="store_true", help="不發送 Telegram(補資料、重算時用)")
    args = parser.parse_args()

    cfg = load_settings()
    universe = load_universe(cfg["universe_file"])
    if args.limit:
        universe = universe[: args.limit]

    conn = db.connect(str(ROOT / cfg["db_path"]))

    if args.date:
        run_date = args.date
    else:
        run_date = fetch_data.latest_trading_day(token=cfg["finmind"]["token"])
        if run_date is None:
            print("[skip] 最近10天都查無交易資料,不產生報表也不發送通知。")
            return
        if not args.force and already_published(run_date):
            print(f"[skip] {run_date} 的報表已經發布過,不重複執行也不重發通知。")
            return
        print(f"[run] 目標交易日: {run_date}", file=sys.stderr)

    fetch_stats = {"ok": 0, "failed": 0, "skipped": len(universe), "total": len(universe)}
    if not args.skip_fetch:
        if not fetch_data.is_trading_day(run_date, token=cfg["finmind"]["token"]):
            print(f"[skip] {run_date} 無交易資料(非交易日),不產生報表也不發送通知。")
            return

        def progress(i, total, stock_id, status):
            if i % 20 == 0 or i == total:
                print(f"[fetch] {i}/{total} {stock_id} {status}", file=sys.stderr)

        fetch_stats = fetch_data.fetch_universe(
            conn,
            universe,
            run_date,
            token=cfg["finmind"]["token"],
            requests_per_hour=cfg["finmind"]["requests_per_hour"],
            lookback_days=cfg["finmind"]["lookback_days"],
            progress_cb=progress,
        )
        print(f"[fetch] done: {fetch_stats}", file=sys.stderr)

    # A non-trading day (weekend or holiday) has no bar for run_date even
    # though the weekday cron still fires; skip everything past this point
    # rather than re-notifying on stale data from the last trading day.
    cur = conn.execute("SELECT COUNT(*) FROM daily_price WHERE date=?", (run_date,))
    has_data_today = cur.fetchone()[0] > 0
    if not has_data_today:
        print(f"[skip] {run_date} 無交易資料(非交易日),不產生報表也不發送通知。")
        return
    effective_date = run_date

    ind_cfg = cfg["indicators"]
    all_alerts = []
    all_snapshots = []
    tails = {}
    name_map = {s["stock_id"]: s["name"] for s in universe}

    for stock in universe:
        stock_id = stock["stock_id"]
        df = db.load_price_history(conn, stock_id, min_rows=ind_cfg["new_high_low_period"])
        if df is None:
            continue
        df = indicators.compute_all(df, ind_cfg)
        if df.iloc[-1]["date"] != effective_date:
            continue

        tails[stock_id] = history.with_wma5(df)[list(history.SERIES_COLS)].tail(history.SERIES_DAYS)

        weekly = indicators.weekly_table(df, ind_cfg)

        snapshot = indicators.latest_snapshot(df)
        snapshot.update(indicators.weekly_snapshot(weekly, ind_cfg))
        snapshot.update({"stock_id": stock_id, "name": name_map.get(stock_id, "")})
        all_snapshots.append(snapshot)

        signals = (screener.screen_stock(df, ind_cfg) + screener.screen_weekly(df, weekly, ind_cfg)
                   + screener.screen_weekly_provisional(df, weekly, ind_cfg))
        for s in signals:
            all_alerts.append(
                {
                    "stock_id": stock_id,
                    "stock_name": name_map.get(stock_id, ""),
                    "signal": s["signal"],
                    "detail": s["detail"],
                }
            )

    news_map = {}
    news_cfg = cfg.get("news", {})
    if news_cfg.get("enabled") and all_alerts:
        triggered_ids = sorted({a["stock_id"] for a in all_alerts})

        def news_progress(i, total, stock_id):
            if i % 10 == 0 or i == total:
                print(f"[news] {i}/{total} {stock_id}", file=sys.stderr)

        news_map = fetch_data.fetch_news_for_stocks(
            triggered_ids,
            effective_date,
            token=cfg["finmind"]["token"],
            requests_per_hour=cfg["finmind"]["requests_per_hour"],
            max_per_stock=news_cfg.get("max_per_stock", 3),
            progress_cb=news_progress,
        )
        print(f"[news] done: {len(triggered_ids)} 檔已查詢", file=sys.stderr)

    db.save_alerts(conn, effective_date, all_alerts)

    # Trend history: rebuild any missing past days from the price DB, then record today.
    hist_path = ROOT / "docs" / "history.json"
    hist = history.load(hist_path)
    hist_days = cfg.get("history_days", 120)
    added = history.replay_missing(
        conn, universe, ind_cfg, hist, exclude={effective_date}, max_days=hist_days,
        min_rows=ind_cfg["new_high_low_period"],
    )
    history.put_day_from_alerts(hist, effective_date, len(all_snapshots), all_alerts)
    history.trim(hist, hist_days)
    history.save(hist_path, hist)
    print(f"[history] {len(hist['days'])} 天紀錄(本次回補 {added} 天)", file=sys.stderr)

    # Live tracking: keep every day's real signals (never trimmed) and score how they did since.
    track = None
    try:
        log_path = ROOT / "docs" / "track_log.json"
        log = tracking.load_log(log_path, seed=hist)
        tracking.record_day(log, effective_date, len(all_snapshots), all_alerts)
        tracking.save_log(log_path, log)
        track = tracking.compute(conn, log, [s["stock_id"] for s in universe], ROOT / "backtest" / "results" / "results.json")
        (ROOT / "docs" / "tracking.json").write_text(json.dumps(track, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[tracking] {len(log['days'])} 天訊號紀錄,自 {track.get('since')}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 - tracking must never block the daily report
        print(f"[tracking] skipped: {exc}", file=sys.stderr)
    series = history.build_series(tails, vol_unit=1000)  # 股 -> 張
    breadth_data = None
    try:  # breadth never blocks the report; the benchmark costs one FinMind request
        bench = None
        try:
            start = (datetime.date.fromisoformat(effective_date) - datetime.timedelta(days=60)).isoformat()
            rows = fetch_data.fetch_stock_price("0050", start, effective_date, token=cfg["finmind"]["token"])
            bench = pd.Series({r["date"]: r["close"] for r in rows if r.get("close")})
        except Exception as exc:  # noqa: BLE001
            print(f"[breadth] 0050 unavailable: {exc}", file=sys.stderr)
        breadth_data = breadth.compute(conn, [s["stock_id"] for s in universe], effective_date, bench, "0050")
    except Exception as exc:  # noqa: BLE001
        print(f"[breadth] skipped: {exc}", file=sys.stderr)
    chip_data = chips.run(conn, [s["stock_id"] for s in universe], effective_date, ROOT / "docs" / "chips_weekly.json")
    csv_path = report.write_csv_report(str(ROOT / cfg["report_dir"]), effective_date, all_alerts)
    html_path = report.write_html_report(str(ROOT / cfg["report_dir"]), effective_date, all_alerts, universe, news_map, all_snapshots)
    artifact_path = report.write_artifact_source(str(ROOT / cfg["report_dir"]), effective_date, all_alerts, universe, news_map, all_snapshots,
                                              history=hist, series=series, tracking=track,
                                              breadth=breadth_data, chips=chip_data)
    summary = report.build_summary_text(effective_date, all_alerts, fetch_stats, universe)

    # Stable path for GitHub Pages (docs/ on main) — overwritten every run,
    # independent of the dated reports/ files above.
    docs_dir = ROOT / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "index.html").write_text(Path(artifact_path).read_text(encoding="utf-8"), encoding="utf-8")

    print(summary)
    print(f"\n[report] CSV: {csv_path}")
    print(f"[report] HTML: {html_path}")
    print(f"[report] Pages: {docs_dir / 'index.html'}")
    artifact_url = cfg.get("artifact", {}).get("url", "")
    if artifact_url:
        print(f"[artifact] ARTIFACT_PENDING source={artifact_path} url={artifact_url}")

    # A Telegram failure must never block the report/Pages publish that already happened above.
    tg_cfg = cfg["notify"]["telegram"]
    if args.no_notify:
        print("[notify] --no-notify: skipped telegram", file=sys.stderr)
    elif tg_cfg.get("enabled") and tg_cfg.get("bot_token") and tg_cfg.get("chat_id"):
        try:
            notify_telegram.send_telegram(tg_cfg["bot_token"], tg_cfg["chat_id"], summary)
            print("[notify] telegram sent", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001
            print(f"[notify] telegram FAILED: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
