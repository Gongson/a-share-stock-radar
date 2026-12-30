#!/usr/bin/env python3
"""Fetch public announcements/news for candidate stocks.

Sources currently available:
- CNINFO (巨潮资讯) full-text announcement search, public endpoint.
- Tushare major_news (long-form financial news headlines), if permission allows.

The broader source list requested in V0.2.1 is not yet fully available.  The
dashboard must show coverage transparently rather than present this as all-source
news coverage.
"""
from __future__ import annotations

import argparse
import gzip
import html
import json
import math
import os
import pickle
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STOCK_RAW = ROOT / "data" / "cache" / "stock_raw.pkl.gz"
DEFAULT_OUT = ROOT / "data" / "cache" / "news_raw.pkl.gz"
SHANGHAI = ZoneInfo("Asia/Shanghai")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
CNINFO_HEADERS = {"User-Agent": UA, "Referer": "https://www.cninfo.com.cn/"}


def strip_html(s):
    s = html.unescape(str(s or ""))
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", s).strip()


def ms_to_datetime(ms):
    try:
        return datetime.fromtimestamp(float(ms) / 1000.0, tz=SHANGHAI)
    except Exception:
        return None


def http_json(url, headers, retries=3, timeout=30):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last = e
            time.sleep(min(8, 1.5 * (attempt + 1)))
    raise last


def fetch_company_announcements(code, name, start_date, end_date):
    """Fetch CNINFO full-text announcement search results for one issuer."""
    code6 = code.split(".")[0]
    queries = [name]
    cleaned = re.sub(r"^\*?ST", "", name).strip()
    if cleaned and cleaned != name:
        queries.append(cleaned)
    seen = {}
    for searchkey in queries:
        page = 1
        while page <= 30:
            params = {
                "searchkey": searchkey,
                "sdate": start_date,
                "edate": end_date,
                "isfulltext": "false",
                "sortName": "pubdate",
                "sortType": "desc",
                "pageNum": str(page),
                "pageSize": "50",
            }
            url = "https://www.cninfo.com.cn/new/fulltextSearch/full?" + urllib.parse.urlencode(params)
            try:
                payload = http_json(url, CNINFO_HEADERS)
            except Exception:
                break
            anns = payload.get("announcements") or []
            if not anns:
                break
            for a in anns:
                if str(a.get("secCode")) != code6:
                    continue
                title = strip_html(a.get("announcementTitle"))
                ts = ms_to_datetime(a.get("announcementTime"))
                if not title or ts is None:
                    continue
                key = (title, ts.isoformat())
                if key in seen:
                    continue
                seen[key] = {
                    "title": title,
                    "time": ts.isoformat(),
                    "epoch": ts.timestamp(),
                    "url": "https://static.cninfo.com.cn/" + str(a.get("adjunctUrl") or ""),
                    "source": "巨潮资讯",
                    "code": code,
                }
            total = int(payload.get("totalAnnouncement") or 0)
            if len(anns) < 50 or page * 50 >= total or page >= 30:
                break
            page += 1
            time.sleep(0.12)
    return sorted(seen.values(), key=lambda x: x["epoch"], reverse=True)


def load_token():
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if token:
        return token
    for p in (ROOT / ".env", ROOT.parent / ".env", ROOT.parent / "theme-radar" / ".env"):
        if p.exists():
            m = re.search(r"(?m)^\s*TUSHARE_TOKEN\s*=\s*([^\r\n]+)", p.read_text(encoding="utf-8-sig"))
            if m:
                t = m.group(1).strip().strip("'\"")
                if t:
                    return t
    raise RuntimeError("TUSHARE_TOKEN not found")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stock-raw", type=Path, default=DEFAULT_STOCK_RAW)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--cutoff", default=None, help="ISO datetime, default now Asia/Shanghai")
    args = ap.parse_args()

    started = time.time()
    snapshot = pickle.load(gzip.open(args.stock_raw, "rb"))
    info = snapshot["stockInfo"]
    # Only the selected-direction candidate pool, not the whole A-share list.
    candidates = sorted(snapshot["panels"])
    now = datetime.fromisoformat(args.cutoff).astimezone(SHANGHAI) if args.cutoff else datetime.now(SHANGHAI)
    start7 = now - timedelta(days=7)
    start365 = now - timedelta(days=365)
    print(f"[start] cutoff={now.isoformat()} candidates={len(candidates)}", flush=True)

    announcements = {}
    done = 0
    def one(code):
        name = info[code]["name"]
        rows = fetch_company_announcements(
            code, name, (now - timedelta(days=365)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")
        )
        return code, rows
    with ThreadPoolExecutor(max_workers=4) as pool:
        for code, rows in pool.map(one, candidates):
            announcements[code] = rows
            done += 1
            if done % 10 == 0 or done == len(candidates):
                print(f"[cninfo] {done}/{len(candidates)} elapsed={time.time()-started:.0f}s", flush=True)

    # Tushare major_news: long-form financial news headlines, available in this account.
    # Tushare limits a single request; paginate in offset increments of 800.
    token = load_token()
    major_rows = []
    offset = 0
    pages = 0
    while pages < 30:
        req_params = {
            "start_date": start7.strftime("%Y-%m-%d %H:%M:%S"),
            "end_date": now.strftime("%Y-%m-%d %H:%M:%S"),
            "limit": "800",
            "offset": str(offset),
        }
        req = urllib.request.Request(
            "https://api.tushare.pro",
            data=json.dumps({"api_name": "major_news", "token": token, "params": req_params, "fields": "title,pub_time,src,url"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=90) as r:
            payload = json.loads(r.read().decode("utf-8"))
        if payload.get("code") != 0:
            print(f"[major_news] code={payload.get('code')} {str(payload.get('msg'))[:120]}", flush=True)
            break
        items = (payload.get("data") or {}).get("items") or []
        if not items:
            break
        for title, pub_time, src, url in items:
            ts = None
            try:
                ts = datetime.strptime(str(pub_time), "%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI)
            except Exception:
                pass
            if ts is None:
                continue
            major_rows.append({
                "title": strip_html(title),
                "time": ts.isoformat(),
                "epoch": ts.timestamp(),
                "src": str(src or ""),
                "url": str(url or ""),
                "source": str(src or ""),
            })
        pages += 1
        print(f"[major_news] page={pages} rows={len(items)} total={len(major_rows)}", flush=True)
        if len(items) < 800:
            break
        offset += 800
        time.sleep(0.15)

    # Dedupe major_news by title / source / publish time.
    uniq = {}
    for row in major_rows:
        key = (row["title"], row["time"], row["src"])
        uniq[key] = row
    major_rows = sorted(uniq.values(), key=lambda x: x["epoch"], reverse=True)

    out = {
        "meta": {
            "fetchedAt": datetime.now(SHANGHAI).isoformat(),
            "cutoff": now.isoformat(),
            "window7Start": start7.isoformat(),
            "window365Start": start365.isoformat(),
            "candidates": len(candidates),
            "announcementsByCandidate": len(announcements),
            "majorNewsRows": len(major_rows),
            "sources": ["巨潮资讯（全文公告检索）", "Tushare major_news（长篇财经新闻）"],
            "coverageNote": "东方财富、新浪财经、雪球、英为财情、四大证券报、政府网站等指定来源尚未全部接入；当前新闻层仅作为部分来源的参考。",
        },
        "announcements": announcements,
        "majorNews": major_rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(args.out, "wb", compresslevel=5) as f:
        pickle.dump(out, f, protocol=pickle.HIGHEST_PROTOCOL)
    print(f"[done] {args.out} size={args.out.stat().st_size/1024/1024:.1f}MB majorNews={len(major_rows)} announcements={sum(len(v) for v in announcements.values())} elapsed={time.time()-started:.0f}s", flush=True)


if __name__ == "__main__":
    main()
