#!/usr/bin/env python3
"""Write a small daily Markdown report for the stock radar GitHub repo."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def pct(v, digits=1, signed=False):
    if v is None:
        return "—"
    return f"{v:+.{digits}f}%" if signed else f"{v:.{digits}f}%"


def num(v, digits=1, signed=False):
    if v is None:
        return "—"
    return f"{v:+.{digits}f}" if signed else f"{v:.{digits}f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "stock_dashboard.json")
    parser.add_argument("--out", type=Path, default=ROOT / "reports" / "latest.md")
    parser.add_argument("--archive-dir", type=Path, default=ROOT / "reports" / "archive")
    parser.add_argument("--site-url", default="https://gongson.github.io/a-share-stock-radar/")
    args = parser.parse_args()
    data = json.loads(args.data.read_text(encoding="utf-8"))
    stocks = data["stocks"]
    eligible = [s for s in stocks if s.get("gates", {}).get("hardPass")]
    eligible.sort(key=lambda s: s.get("score") or -1, reverse=True)
    directions = data["directions"]
    meta = data["meta"]
    counts = {k: sum(1 for s in stocks if s["indicators"][k].get("score") is not None) for k in ("A1", "A2", "A3", "C2", "C6")}
    news_events = sum(s["news"].get("eventCount", 0) for s in stocks)
    d1_nonzero = sum(1 for s in stocks if abs(s["news"].get("D1", 0)) > 1e-12)
    lines = [
        "# A股个股趋势雷达 · 每日快照",
        "",
        f"**在线看板：** [{args.site_url}]({args.site_url})",
        "",
        f"- 数据日：**{data['asOf']}**",
        f"- 生成时间：{data['generatedAt']}",
        f"- 新闻盘前截止：{meta.get('news', {}).get('cutoff')}",
        f"- 版本：{data['version']}",
        "- **重要提示：权重、门槛、角色规则均为原型，尚未经过滚动回测校准；不是投资建议。**",
        "",
        "## 今日方向层",
        "",
        "| 排名 | 方向 | 类型 | 热度 Hot | DirScore | 成员 | 通过硬门槛 | 均分 |",
        "|---:|---|---|---:|---:|---:|---:|---:|",
    ]
    for d in directions:
        lines.append(
            f"| {d['rank']} | {d['name']} | {d.get('typeLabel') or ''} | {num(d.get('Hot'))} | "
            f"{num((d.get('DirScore') or 0) * 100)} | {d.get('memberCount')} | {d.get('eligibleCount')} | {num(d.get('avgScore'))} |"
        )
    lines += [
        "",
        "方向层是原型等权：情绪 25% + 资金 25% + 集中度 25% + 风险安全 25%，最多五个、不补位。",
        "",
        f"## 可执行清单 Top 20（通过 E4/E5 硬门槛共 {len(eligible)} 只）",
        "",
        "| # | 标的 | 方向 | 角色 | 综合 | 趋势 | 资金 | 情绪 | 基本面 | 风险强度 | 覆盖 | 5日 | 新闻D1 |",
        "|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for i, s in enumerate(eligible[:20], 1):
        lines.append(
            f"| {i} | {s['name']} {s['code']} | {s['directionName']} | {s['role']} | {num(s.get('score'))} | "
            f"{num(s['scores'].get('trend'))} | {num(s['scores'].get('flow'))} | {num(s['scores'].get('sentiment'))} | "
            f"{num(s['scores'].get('fundamental'))} | {num(s['scores'].get('risk'))} | {pct(s.get('coverage'))} | "
            f"{pct(s.get('price', {}).get('ret5'), 1, True)} | {num(s['news'].get('D1'), 2, True)} |"
        )
    lines += [
        "",
        "## 数据覆盖与限制",
        "",
        f"- 候选池：{meta.get('candidateCount')} 只（五个方向合并去重）；通过 E4/E5：{len(eligible)} 只。",
        f"- 产品分项关键词初筛：A1/A2 有值 {counts['A1']} 只；A3 近90日公开证据 {counts['A3']} 只，其余忽略且不扣分。",
        f"- 预告/快报同比 C2：{counts['C2']} 只；分析师预期修正 C6：{counts['C6']} 只；无覆盖不回退中性。",
        f"- 新闻层：近7日 {news_events} 个去重事件组，{d1_nonzero} 只 D1 非零；D1–D5 不计入综合分、不回测、不归档。",
        "- 来源：Tushare（行情/资金/财务/龙虎榜/筹码/研究预测）与巨潮资讯公告、Tushare major_news；新闻来源覆盖有限。",
        "- E6 供给压力已删除；A3 无近期证据忽略。E4/E5 为代理门槛，仍需人工回看原始公告。",
        "",
        "## 自动更新",
        "",
        "GitHub Actions 每天北京时间约 08:00 抓取、计算、构建并部署 GitHub Pages。任一步骤失败时不会用不完整数据覆盖线上站点。",
        "",
    ]
    text = "\n".join(lines)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    args.archive_dir.mkdir(parents=True, exist_ok=True)
    (args.archive_dir / f"{data['asOf']}.md").write_text(text, encoding="utf-8")
    print(f"[report] wrote {args.out} and {args.archive_dir / (data['asOf'] + '.md')}")


if __name__ == "__main__":
    main()
