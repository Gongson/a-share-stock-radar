#!/usr/bin/env python3
"""Fetch the raw Tushare snapshot for the stock-radar dashboard (V0.2.1)."""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import pickle
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np


ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT.parent
THEME_ROOT = WORKSPACE / "theme-radar"
DEFAULT_THEME_RAW = THEME_ROOT / "data" / "cache" / "raw_snapshot.pkl.gz"
DEFAULT_DIRECTIONS = ROOT / "data" / "directions.json"
DEFAULT_OUT = ROOT / "data" / "cache" / "stock_raw.pkl.gz"
SHANGHAI = ZoneInfo("Asia/Shanghai")


def load_token() -> str:
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if token:
        return token
    for path in (ROOT / ".env", WORKSPACE / ".env", THEME_ROOT / ".env", Path.cwd() / ".env"):
        if path.exists():
            raw = path.read_text(encoding="utf-8-sig")
            m = re.search(r"(?m)^\s*TUSHARE_TOKEN\s*=\s*([^\r\n]+)", raw)
            if m:
                token = m.group(1).strip().strip("'\"")
                if token:
                    return token
    raise RuntimeError("TUSHARE_TOKEN not found")


class RateLimiter:
    def __init__(self, max_per_minute: int):
        self.interval = 60.0 / max_per_minute
        self.next_at = 0.0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at)
            self.next_at = at + self.interval
        if at > now:
            time.sleep(at - now)


class TushareClient:
    def __init__(self, token, max_per_minute=420):
        self.token = token
        self.url = "https://api.tushare.pro"
        self.limiter = RateLimiter(max_per_minute)
        self.lock = threading.Lock()
        self.calls = 0
        self.retries = 0

    def api(self, name, params=None, fields="", retry=4):
        last_err = None
        for attempt in range(retry + 1):
            self.limiter.wait()
            with self.lock:
                self.calls += 1
            try:
                req = urllib.request.Request(
                    self.url,
                    data=json.dumps({"api_name": name, "token": self.token, "params": params or {}, "fields": fields}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                if payload.get("code") == 0:
                    data = payload.get("data") or {}
                    return data.get("fields") or [], data.get("items") or []
                msg = str(payload.get("msg") or "")
                last_err = RuntimeError(f"{name} code={payload.get('code')} msg={msg[:160]}")
                retryable = (
                    re.search(r"每分钟|频率|超过|限流|繁忙|超时|系统|稍后|timeout|rate", msg, re.I)
                    or payload.get("code") in (40203, 40204, 50000)
                )
                if not retryable or attempt == retry:
                    raise last_err
                with self.lock:
                    self.retries += 1
                time.sleep(min(30, 1.5 * 1.8**attempt))
            except Exception as exc:
                last_err = exc
                if attempt == retry:
                    raise
                with self.lock:
                    self.retries += 1
                time.sleep(min(20, 1.5 * 1.7**attempt))
        raise last_err or RuntimeError(f"{name} failed")


def to_float(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else math.nan
    except (TypeError, ValueError):
        return math.nan


def rows_as_dicts(fields, items):
    return [dict(zip(fields, row)) for row in items]


def fetch_stock_panel(client, code, dates, fields_daily, fields_basic):
    start, end = dates[0], dates[-1]
    T = len(dates)
    daily = {k: np.full(T, np.nan, dtype=np.float64) for k in ("open", "high", "low", "close", "pre_close", "vol", "amount")}
    basic = {k: np.full(T, np.nan, dtype=np.float64) for k in ("turnover_rate_f", "free_share", "circ_mv", "pe_ttm", "pb")}
    adj = np.full(T, np.nan, dtype=np.float64)
    date_i = {d: i for i, d in enumerate(dates)}

    f, items = client.api("daily", {"ts_code": code, "start_date": start, "end_date": end}, fields_daily)
    for row in items:
        d = str(row[f.index("trade_date")])
        if d in date_i:
            i = date_i[d]
            for k in daily:
                daily[k][i] = to_float(row[f.index(k)])

    f, items = client.api(
        "daily_basic",
        {"ts_code": code, "start_date": start, "end_date": end},
        fields_basic,
    )
    for row in items:
        d = str(row[f.index("trade_date")])
        if d in date_i:
            i = date_i[d]
            for k in basic:
                basic[k][i] = to_float(row[f.index(k)])

    f, items = client.api("adj_factor", {"ts_code": code, "start_date": start, "end_date": end}, "ts_code,trade_date,adj_factor")
    for row in items:
        d = str(row[f.index("trade_date")])
        if d in date_i:
            adj[date_i[d]] = to_float(row[f.index("adj_factor")])

    return code, {"daily": daily, "basic": basic, "adj": adj}


def vip_rows(client, endpoint, period, fields, page_size=5000):
    frames = []
    fields_out = None
    offset = 0
    page = 0
    while True:
        f, items = client.api(endpoint, {"period": period, "limit": str(page_size), "offset": str(offset)}, fields)
        if fields_out is None:
            fields_out = f
        if not items:
            break
        frames.extend(rows_as_dicts(f, items))
        page += 1
        if len(items) < page_size or page >= 30:
            break
        offset += page_size
    return fields_out or [], frames


def fetch_recent_rows(client, name, dates, fields, filter_codes=None):
    """Fetch all rows for recent dates, grouped as list-of-rows per stock and date."""
    out = {}
    def one(d):
        offset = 0
        f = fields.split(",")
        result = {}
        while True:
            f, items = client.api(name, {"trade_date": d, "limit": "10000", "offset": str(offset)}, fields)
            if not items:
                break
            for row in items:
                code = str(row[f.index("ts_code")])
                if not (code.endswith(".SH") or code.endswith(".SZ")):
                    continue
                if filter_codes is not None and code not in filter_codes:
                    continue
                item = {k: row[f.index(k)] for k in f if k not in ("trade_date", "ts_code")}
                result.setdefault(code, []).append(item)
            if len(items) < 10000 or offset >= 30000:
                break
            offset += 10000
        return d, result
    with ThreadPoolExecutor(max_workers=6) as pool:
        for d, result in pool.map(one, dates):
            out[d] = result
    return out


def fetch_audit(client, code):
    fields = "ts_code,ann_date,end_date,audit_result"
    f, items = client.api("fina_audit", {"ts_code": code}, fields)
    return code, rows_as_dicts(f, items)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--theme-raw", type=Path, default=DEFAULT_THEME_RAW)
    parser.add_argument("--directions", type=Path, default=DEFAULT_DIRECTIONS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--max-per-minute", type=int, default=420)
    args = parser.parse_args()

    started = time.time()
    directions = json.loads(args.directions.read_text(encoding="utf-8"))
    with gzip.open(args.theme_raw, "rb") as f:
        theme = pickle.load(f)
    dates = theme["meta"]["dates"]
    asof = dates[-1]
    if asof.replace("-", "") != str(directions["asOf"]).replace("-", ""):
        raise RuntimeError(f"directions asOf={directions['asOf']} vs theme raw={asof}")
    recent_dates = dates[-min(25, len(dates)):]

    candidates = sorted({c for arr in directions["directionMembers"].values() for c in arr})
    candidate_set = set(candidates)
    print(f"[start] asOf={asof} candidates={len(candidates)} sessions={len(dates)}", flush=True)

    client = TushareClient(load_token(), args.max_per_minute)

    f, items = client.api("stock_basic", {"list_status": "L"}, "ts_code,name,list_date,market")
    stock_info = {}
    for row in rows_as_dicts(f, items):
        code = str(row["ts_code"])
        if code.endswith(".SH") or code.endswith(".SZ"):
            stock_info[code] = {"name": str(row["name"] or ""), "list_date": str(row["list_date"] or ""), "market": str(row["market"] or "")}

    fields_daily = "ts_code,trade_date,open,high,low,close,pre_close,vol,amount"
    fields_basic = "ts_code,trade_date,turnover_rate_f,free_share,circ_mv,pe_ttm,pb"
    panels = {}
    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(fetch_stock_panel, client, c, dates, fields_daily, fields_basic) for c in candidates]
        for fut in as_completed(futures):
            code, panel = fut.result()
            panels[code] = panel
            done += 1
            if done % 20 == 0 or done == len(candidates):
                print(f"[stock panels] {done}/{len(candidates)} elapsed={time.time()-started:.0f}s", flush=True)

    limit_fields = "trade_date,ts_code,limit,limit_times"
    limit_by_date = fetch_recent_rows(client, "limit_list_d", recent_dates, limit_fields, candidate_set)
    print(f"[limits] dates={len(limit_by_date)} elapsed={time.time()-started:.0f}s", flush=True)

    top_list_fields = "trade_date,ts_code,net_amount,amount"
    top_list_by_date = fetch_recent_rows(client, "top_list", recent_dates, top_list_fields, candidate_set)
    top_inst_fields = "trade_date,ts_code,exalter,net_buy,buy,sell"
    top_inst_by_date = fetch_recent_rows(client, "top_inst", recent_dates, top_inst_fields, candidate_set)
    block_fields = "trade_date,ts_code,price,vol,amount"
    block_by_date = fetch_recent_rows(client, "block_trade", recent_dates, block_fields, candidate_set)
    print(f"[lhb/block] dates={len(top_list_by_date)}/{len(top_inst_by_date)}/{len(block_by_date)} elapsed={time.time()-started:.0f}s", flush=True)

    # Latest chip data for all A-shares; keep candidate rows.
    cyq_fields = "ts_code,trade_date,cost_5pct,cost_15pct,cost_50pct,cost_85pct,cost_95pct,weight_avg,winner_rate"
    f, items = client.api("cyq_perf", {"trade_date": asof, "limit": "10000", "offset": "0"}, cyq_fields)
    cyq = {}
    for row in rows_as_dicts(f, items):
        code = str(row["ts_code"])
        if code in candidate_set:
            cyq[code] = {k: row[k] for k in f if k not in ("ts_code", "trade_date")}

    # All-market latest daily_basic: used for valuation percentile within SW L1 industries.
    f, items = client.api("daily_basic", {"trade_date": asof, "limit": "10000", "offset": "0"}, "ts_code,pb,circ_mv,pe_ttm")
    daily_basic_all = {}
    for row in rows_as_dicts(f, items):
        code = str(row["ts_code"])
        if code.endswith(".SH") or code.endswith(".SZ"):
            daily_basic_all[code] = {k: to_float(row[k]) for k in ("pb", "circ_mv", "pe_ttm")}

    # Recent big-order flow from the theme snapshot, filtered to candidates.
    moneyflow_by_date = {}
    for d in recent_dates:
        src = theme.get("moneyflowByDate", {}).get(d, {})
        moneyflow_by_date[d] = {c: float(v) for c, v in src.items() if c in candidate_set and isinstance(v, (int, float)) and math.isfinite(float(v))}
    print(f"[chip/funds] flow_dates={len(moneyflow_by_date)} elapsed={time.time()-started:.0f}s", flush=True)

    # Financial reports: market-wide VIP interfaces; keep all A-share rows for industry percentiles.
    # The latest complete quarter at 2026-12-29 is 2026Q3, with prior periods for acceleration / YoY.
    periods = ["20250331", "20250630", "20250930", "20251231", "20260331", "20260630", "20260930"]
    finance = {}
    finance_specs = {
        "fina_indicator_vip": "ts_code,ann_date,end_date,or_yoy,tr_yoy,dt_netprofit_yoy,netprofit_yoy,grossprofit_margin,roe,debt_to_assets,profit_dedt",
        "income_vip": "ts_code,ann_date,end_date,report_type,revenue,total_revenue,n_income,n_income_attr_p",
        "balancesheet_vip": "ts_code,ann_date,end_date,report_type,total_share,accounts_receiv,inventories,goodwill,total_cur_liab,total_assets,total_hldr_eqy_exc_min_int",
        "cashflow_vip": "ts_code,ann_date,end_date,report_type,n_cashflow_act",
    }
    finance["_periods"] = periods
    for endpoint, fields in finance_specs.items():
        rows = []
        for period in periods:
            _, chunk = vip_rows(client, endpoint, period, fields)
            rows.extend(chunk)
            print(f"[finance] {endpoint} {period} rows={len(chunk)}", flush=True)
        rows = [r for r in rows if str(r.get("ts_code", "")).endswith((".SH", ".SZ"))]
        finance[endpoint] = rows

    forecasts = []
    for period in ("20251231", "20260331", "20260630", "20260930", "20261231"):
        _, chunk = vip_rows(client, "forecast_vip", period, "ts_code,ann_date,end_date,type,p_change_min,p_change_max,net_profit_min,net_profit_max,last_parent_net,first_ann_date,update_flag")
        forecasts.extend(r for r in chunk if str(r.get("ts_code", "")).endswith((".SH", ".SZ")))
    finance["forecast_vip"] = forecasts
    print(f"[finance] forecast rows={len(forecasts)}", flush=True)

    express = []
    for period in ("20250331", "20250630", "20250930", "20251231", "20260331", "20260630", "20260930"):
        _, chunk = vip_rows(client, "express_vip", period, "ts_code,ann_date,end_date,n_income,yoy_net_profit")
        express.extend(r for r in chunk if str(r.get("ts_code", "")).endswith((".SH", ".SZ")))
    finance["express_vip"] = express
    print(f"[finance] express rows={len(express)}", flush=True)

    # Segment data for candidate A1 analysis.
    mainbz = []
    for period in ("20251231", "20260630"):
        _, chunk = vip_rows(client, "fina_mainbz_vip", period, "ts_code,end_date,bz_item,bz_code,bz_sales,bz_profit")
        mainbz.extend(r for r in chunk if r.get("ts_code") in candidate_set)
    finance["mainbz"] = mainbz
    print(f"[finance] mainbz candidate rows={len(mainbz)}", flush=True)

    # Analyst forecasts for candidate revisions. Fetch all reports in the last 60 days, keep all stocks for percentiles.
    asof_date = datetime.strptime(asof, "%Y%m%d").date()
    start_rc = (asof_date - timedelta(days=60)).strftime("%Y%m%d")
    rc_fields = "ts_code,name,report_date,quarter,eps,rating,tp,org_name"
    offset = 0
    rc_rows = []
    while True:
        # report_rc accepts date ranges via start_date/end_date; pass period through a dedicated call.
        f, items = client.api(
            "report_rc",
            {"start_date": start_rc, "end_date": asof, "limit": "5000", "offset": str(offset)},
            rc_fields,
        )
        if not items:
            break
        rc_rows.extend(rows_as_dicts(f, items))
        if len(items) < 5000 or offset >= 100000:
            break
        offset += 5000
    finance["report_rc"] = [r for r in rc_rows if str(r.get("ts_code", "")).endswith((".SH", ".SZ"))]
    print(f"[finance] report_rc rows={len(rc_rows)}", flush=True)

    # Audit records for candidate stocks (annual reports available in the dataset).
    audits = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for code, rows in pool.map(lambda c: fetch_audit(client, c), candidates):
            audits[code] = rows
    finance["audit"] = audits
    print(f"[finance] audit candidates={len(audits)} elapsed={time.time()-started:.0f}s", flush=True)

    # Industry L1 membership at asof for finance comparison groups.
    l1 = {}
    for rec in theme.get("industryRecords", []):
        in_date = rec.get("in_date") or ""
        out_date = rec.get("out_date") or ""
        if in_date and in_date > asof:
            continue
        if out_date and out_date <= asof:
            continue
        l1[rec["ts_code"]] = rec.get("l1_name") or ""

    snapshot = {
        "meta": {
            "asOf": asof,
            "dates": dates,
            "recentDates": recent_dates,
            "historyDays": len(dates),
            "generatedAt": datetime.now(SHANGHAI).isoformat(),
            "stats": {"calls": client.calls, "retries": client.retries, "elapsedSec": round(time.time()-started, 1)},
            "candidateCount": len(candidates),
        },
        "stockInfo": stock_info,
        "panels": panels,
        "limitByDate": limit_by_date,
        "topListByDate": top_list_by_date,
        "topInstByDate": top_inst_by_date,
        "blockTradeByDate": block_by_date,
        "cyq": cyq,
        "dailyBasicAll": daily_basic_all,
        "moneyflowByDate": moneyflow_by_date,
        "finance": finance,
        "industryL1": l1,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.out, "wb", compresslevel=5) as f:
        pickle.dump(snapshot, f, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"[done] {args.out} size={args.out.stat().st_size/1024/1024:.1f}MB calls={client.calls} retries={client.retries} elapsed={time.time()-started:.0f}s", flush=True)


if __name__ == "__main__":
    main()
