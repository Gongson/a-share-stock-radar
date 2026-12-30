#!/usr/bin/env python3
"""Compute the V0.2.1 stock-level dashboard from local raw snapshots.

The output is a self-contained JSON payload for the stock-radar front end.
All scoring parameters are prototype values: they are deliberately kept
outside the raw history and can be changed in the browser.
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import json
import math
import pickle
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT.parent
DEFAULT_STOCK_RAW = ROOT / "data" / "cache" / "stock_raw.pkl.gz"
DEFAULT_NEWS_RAW = ROOT / "data" / "cache" / "news_raw.pkl.gz"
DEFAULT_DIRECTIONS = ROOT / "data" / "directions.json"
DEFAULT_OUT = ROOT / "data" / "stock_dashboard.json"
SHANGHAI = ZoneInfo("Asia/Shanghai")

DEFAULT_WEIGHTS = {"trend": 40.0, "flow": 25.0, "sentiment": 15.0, "fundamental": 10.0, "risk": 10.0}
SCORE_WEIGHTS = {"trend": 0.40, "flow": 0.25, "sentiment": 0.15, "fundamental": 0.10, "risk": 0.10}
DEFAULT_GATES = {"minAdv": 0.5, "minFfmc": 20.0, "minListed": 60, "minTotal": 0.0, "minTrend": 0.0,
                 "maxRisk": 100.0, "minCoverage": 0.0}

DIRECTION_SPECS = {
    "BK1782.DC": {
        "core": ["禽流感", "禽用", "兽用", "动物保健", "动物疫苗"],
        "key": ["流感疫苗", "流感", "疫苗", "生物制品", "检测", "诊断", "试剂", "抗病毒", "兽药"],
        "related": ["医药", "药业", "中成药", "胶囊", "针剂", "注射液", "血液制品", "原料药", "药品", "医疗", "健康", "养殖"],
        "a3": ["禽流感", "禽用", "兽用", "动物", "家禽", "流感", "疫苗", "生物制品", "兽药", "检测", "诊断", "防疫", "养殖", "生物安全"],
    },
    "BK0983.DC": {
        "core": ["核级", "核电", "核能", "核工业", "核安全", "辐射", "辐照", "防化", "核技术", "核污染", "中广核", "中核"],
        "key": ["防护", "净化", "吸附", "分离", "检测", "监测", "阀门", "泵", "环保", "应急", "新材料", "加速器", "仪表", "仪器", "传感"],
        "related": ["环保", "水务", "固废", "危废", "风电", "铸件", "机电", "重装", "软件", "材料", "专用设备", "通用设备"],
        "a3": ["核电", "核能", "核级", "核工业", "核技术", "核安全", "核污染", "核设施", "核医学", "中广核", "中核", "辐射", "辐照", "防化", "防护", "净化", "吸附", "分离", "检测", "监测", "应急", "加速器", "核废", "放射性"],
    },
    "BK1145.DC": {
        "core": ["谐波", "减速器", "执行器", "丝杠", "滚柱", "无框力矩", "关节", "机器人", "伺服", "编码器", "精密传动"],
        "key": ["电机", "轴承", "齿轮", "传动", "智能装备", "自动化", "精密", "数控", "机床", "传感器", "控制器", "驱动"],
        "related": ["汽车零部件", "机械", "零部件", "工业", "设备", "工具", "材料", "电子", "电器", "仪器"],
        "a3": ["机器人", "人形", "执行器", "减速器", "谐波", "丝杠", "滚柱", "无框力矩", "关节", "伺服", "精密传动", "电机", "编码器", "智能装备", "自动化", "数控", "机床"],
    },
    "BK1133.DC": {
        "core": ["ERP", "企业资源计划", "管理软件", "企业级软件", "工业软件", "信创", "工业互联网"],
        "key": ["软件", "系统集成", "服务外包", "云服务", "云计算", "数据库", "操作系统", "数字化", "信息化", "管理平台"],
        "related": ["信息技术", "技术服务", "供应链", "电商", "互联网", "数据", "人工智能", "咨询", "运维", "软件开发"],
        "a3": ["ERP", "企业资源", "管理软件", "企业级软件", "工业软件", "信创", "工业互联网", "软件", "系统集成", "数字化", "信息化", "云计算", "SaaS", "数据库", "数据要素"],
    },
    "BK0980.DC": {
        "core": ["不良资产", "不良债权", "债转股", "AMC", "困境资产", "金融资产投资", "资产经营"],
        "key": ["资产管理", "资产处置", "债务重组", "重整", "融资租赁", "投资管理", "债权", "保理", "化债"],
        "related": ["证券", "信托", "银行", "保险", "期货", "金融", "投资", "房地产", "城市更新", "基建", "建筑", "环保", "水务", "能源", "矿业", "实业"],
        "a3": ["不良资产", "债务重组", "债转股", "化债", "AMC", "资产管理", "资产处置", "重整", "困境", "债权", "保理", "融资租赁", "应收账款", "城投"],
    },
}

AGGREGATE_SEGMENTS = {"产品", "其他业务", "其他", "合计特别调整", "主营业务", "合计", "分部间抵销",
                      "其他业务收入", "其他收入", "其他（补充）", "其他(补充)", "主营业务收入"}

E5_HARD_PATTERNS = ["立案", "行政处罚", "财务造假", "资金占用", "违规担保", "重大诉讼", "重大仲裁",
                    "债务违约", "无法表示意见", "否定意见", "退市风险", "终止上市", "暂停上市", "破产",
                    "被实施其他风险警示", "被实施退市风险警示", "涉嫌犯罪", "被采取强制措施", "违规占用"]
D5_HARD_PATTERNS = E5_HARD_PATTERNS + ["业绩爆雷", "业绩预告修正", "业绩快报修正", "业绩下修", "商誉减值",
                                       "大额计提", "预亏", "首亏", "重大损失"]
SEVERE_NEWS_PATTERNS = ["立案", "财务造假", "退市", "终止上市", "破产", "债务违约", "无法表示意见", "否定意见",
                        "资金占用", "违规担保", "重大诉讼", "重大仲裁", "被处罚", "行政处罚"]
NEGATIVE_NEWS_PATTERNS = ["处罚", "警示函", "监管函", "监管措施", "诉讼", "仲裁", "冻结", "亏损", "预亏", "下修",
                          "预减", "下滑", "下降", "减持", "风险提示", "终止", "失败", "延期", "问询", "关注函",
                          "更正", "辞职", "质押", "违约", "逾期", "减值", "爆雷", "被立案", "调查"]
POSITIVE_STRONG_PATTERNS = ["重大突破", "重大合同", "获批上市", "获得注册证", "注册证获批", "首台套", "填补国内空白"]
POSITIVE_PATTERNS = ["获批", "批准", "注册证", "注册申请", "注册批件", "注册受理", "获准注册", "药品注册", "医疗器械注册", "受理", "中标", "签订", "签署", "订单", "合同", "投产", "量产",
                     "送样", "认证", "合作", "增持", "回购", "预增", "扭亏", "增长", "交付", "定点", "验收", "扩产"]
EVIDENCE_PATTERNS = {
    1.0: ["已实现收入", "形成收入", "已实现销售", "收入贡献", "已形成利润", "贡献利润"],
    0.75: ["正式订单", "订单", "合同", "中标", "签订", "签署", "试产", "验收", "供货", "定点", "量产", "交付"],
    0.5: ["送样", "认证", "注册证", "注册申请", "注册受理", "注册批件", "获准注册", "药品注册", "医疗器械注册", "获批", "批准", "受理", "临床", "试验", "投产", "扩产", "产能", "样品", "验证"],
    0.25: ["规划", "意向", "战略合作", "合作", "框架协议", "备忘录", "MOU", "拟投资", "拟建设", "投资协议"],
}
NON_EVENT_DOC_PATTERNS = ["法律意见书", "核查意见", "专项说明", "审计报告", "评估报告", "财务报表", "募集说明书",
                          "保荐机构", "持续督导", "验资报告", "内部控制审计", "独立董事意见", "公司章程（", "公司章程("]

INDICATOR_CATALOG = [
    ("A1", "主线业务纯度", "方向归属与角色", "已映射产品收入占已披露产品收入的比例；仅作公开信息初筛。"),
    ("A2", "产业链地位", "方向归属与角色", "按产品分项关键词分级：一般配套 / 关键环节；无法由关键词确认的卡位环节不强行给满分。"),
    ("A3", "受益可验证度", "方向归属与角色", "近90自然日公开公告的受益证据；无证据忽略，不记0、不扣分。"),
    ("A4", "个股角色", "方向归属与角色", "根据硬门槛、趋势、容量、事件弹性规则生成的暂定角色。"),
    ("B1", "方向内相对强弱", "市场行为", "3/5/10/20日相对方向其余成员的超额收益，方向内百分位等权。"),
    ("B2", "领涨性与带动性", "市场行为", "10日方向上涨日个股收益分位 + 个股领先方向次日收益的Spearman相关。"),
    ("B3", "回调抗跌性", "市场行为", "最近20日方向下跌日的超额收益均值，方向内百分位。"),
    ("B4", "分歧修复速度", "市场行为", "方向近60日峰谷回撤事件后，自身价格修复速度按回撤深度加权。"),
    ("B5", "趋势结构完整度", "市场行为", "10/20日 signed efficiency ratio：区间收益 / 区间绝对路径长度。"),
    ("B6", "量价健康度", "市场行为", "20日收益与成交额对数的Spearman相关。"),
    ("B7", "成交活跃度与容量", "市场行为", "20日成交额中位数在方向内的百分位；不把容量不足当强势。"),
    ("B8", "大单资金行为", "市场行为", "5日大单净额占成交额比例的均值与为正天数占比。"),
    ("B9", "短线情绪弹性", "市场行为", "5日涨停数、20日最高连板、过去10日涨停次日溢价、5日炸板率；仅事件样本评分。"),
    ("B10", "龙虎榜与机构席位行为", "市场行为", "20日龙虎榜净额、机构席位净买、大宗交易溢价、上榜频率；仅事件样本评分。"),
    ("B11", "筹码状态与获利盘压力", "市场行为", "成本85%与15%分位价差越小得分越高；获利盘仅背景展示。"),
    ("C1", "收入与利润增长", "基本面验证", "营收同比、扣非净利润同比及二者较上一报告期变化；同行业同报告期百分位。"),
    ("C2", "业绩预告与业绩快报", "基本面验证", "最新预告中值或业绩快报同比；同行业同报告期百分位。"),
    ("C3", "盈利质量", "基本面验证", "经营现金流/净利润、毛利率同比、ROE同比、扣非净利润占比；同行业同报告期百分位。"),
    ("C4", "财务安全", "基本面验证", "负债率、商誉、应收、存货、现金对流动负债覆盖；安全方向同行业同报告期百分位。"),
    ("C5", "估值透支度", "基本面验证", "PE_TTM历史250日分位与PB同行业分位；综合时反向，分数越高=估值越不透支。"),
    ("C6", "分析师预期变化", "基本面验证", "当前30日与前30日同一预测期EPS中位数变化；两窗口各至少2份预测。"),
    ("D1", "7日事件冲击总分", "事件新闻参考", "关联性×情绪档位×来源可信度×时间衰减，事件去重、单事件封顶±1后加总；不计入综合分。"),
    ("D2", "正向/负向冲击拆解", "事件新闻参考", "分别汇总事件冲击正值与负值，防止净值为正掩盖利空。"),
    ("D3", "最新重大事件冲击", "事件新闻参考", "最近2个可见交易日首次出现的事件中取绝对冲击最大者。"),
    ("D4", "事件提及量与关注度", "事件新闻参考", "按关联性与时间衰减加权的事件提及，log1p压缩；不带情绪方向。"),
    ("D5", "负面硬事件标记", "事件新闻参考", "近7日是否命中监管立案/处罚、财务造假、违约、重大诉讼、退市或业绩爆雷等硬负面。"),
    ("E1", "拥挤/过热风险", "风险与硬约束", "5日换手率均值与5日收益在自身近120日历史中的分位；越高越差。"),
    ("E2", "高位量价背离/滞涨", "风险与硬约束", "20日高位×[历史量能分位×(1−当日收益方向分位)+上影线比例]。"),
    ("E3", "波动与回撤风险", "风险与硬约束", "20日波动率与20日回撤的方向内百分位；越高越差。"),
    ("E4", "流动性硬约束", "风险与硬约束", "上市≥60交易日、ADVmed20≥0.5亿元、自由流通市值≥20亿元、非停牌、非连续封板。"),
    ("E5", "风险警示与治理风险", "风险与硬约束", "ST/*ST/退市、非标审计，以及近90日监管立案/处罚、资金占用、重大诉讼等公告。"),
]


def finite(x):
    return isinstance(x, (int, float, np.floating, np.integer)) and math.isfinite(float(x))


def safe_float(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def pct_round(x, digits=2):
    return round(float(x), digits) if finite(x) else None


def num_or_none(x, digits=6):
    return round(float(x), digits) if finite(x) else None


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def midrank_percentile(value, values):
    arr = sorted(v for v in values if finite(v))
    n = len(arr)
    if not n or not finite(value):
        return None
    lo = bisect.bisect_left(arr, value)
    hi = bisect.bisect_right(arr, value)
    return (lo + 0.5 * (hi - lo)) / n


def rank_percentile_map(values):
    items = sorted((k, float(v)) for k, v in values.items() if finite(v))
    n = len(items)
    if not n:
        return {}
    out = {}
    i = 0
    while i < n:
        j = i + 1
        while j < n and abs(items[j][1] - items[i][1]) <= 1e-14:
            j += 1
        q = (i + 0.5 * (j - i)) / n
        for k in range(i, j):
            out[items[k][0]] = q
        i = j
    return out


def rankdata(a):
    a = np.asarray(a, dtype=float)
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(len(a), dtype=float)
    i = 0
    while i < len(a):
        j = i + 1
        while j < len(a) and a[order[j]] == a[order[i]]:
            j += 1
        ranks[order[i:j]] = (i + j - 1) / 2.0 + 1.0
        i = j
    return ranks


def spearman(x, y):
    pairs = [(float(a), float(b)) for a, b in zip(x, y) if finite(a) and finite(b)]
    if len(pairs) < 3:
        return None
    xs = np.array([p[0] for p in pairs])
    ys = np.array([p[1] for p in pairs])
    rx, ry = rankdata(xs), rankdata(ys)
    rx -= rx.mean()
    ry -= ry.mean()
    den = math.sqrt(float(np.sum(rx * rx) * np.sum(ry * ry)))
    if den <= 1e-15:
        return None
    return clamp(float(np.sum(rx * ry) / den), -1.0, 1.0)


def mean_valid(vals):
    vals = [float(v) for v in vals if finite(v)]
    return sum(vals) / len(vals) if vals else None


def linear_weights(w):
    total = sum(max(0.0, float(v)) for v in w.values())
    if total <= 0:
        return dict(SCORE_WEIGHTS)
    return {k: max(0.0, float(v)) / total for k, v in w.items()}


def load_pickle(path: Path):
    with gzip.open(path, "rb") as f:
        return pickle.load(f)


def latest_report(rows, code, asof, fields, report_type=False):
    """Return {end_date: row}, PIT at asof, picking the latest revision per period."""
    best = {}
    for row in rows:
        if row.get("ts_code") != code:
            continue
        ann = str(row.get("ann_date") or "")
        end = str(row.get("end_date") or "")
        if not end or ann > asof or end > asof:
            continue
        if report_type and str(row.get("report_type") or "1") != "1":
            continue
        score = (ann, sum(1 for f in fields if row.get(f) is not None))
        old = best.get(end)
        if old is None or score >= old[0]:
            best[end] = (score, row)
    return {end: pair[1] for end, pair in best.items()}


def build_period_maps(rows, asof, fields, report_type=False):
    by_code = defaultdict(list)
    for row in rows:
        by_code[row.get("ts_code")].append(row)
    return {code: latest_report(rr, code, asof, fields, report_type) for code, rr in by_code.items()}


def latest_period(period_map):
    if not period_map:
        return None, None
    end = max(period_map)
    return end, period_map[end]


def prior_year_end(end):
    return str(int(end[:4]) - 1) + end[4:] if end and len(end) >= 8 else None


def normalize_records(records, metrics, min_n=20):
    """Percentile normalise one latest-period record per code by industry×period."""
    ind_groups = defaultdict(lambda: defaultdict(list))
    all_groups = defaultdict(lambda: defaultdict(list))
    rec_by_code = {}
    for rec in records:
        code = rec["code"]
        rec_by_code[code] = rec
        for m in metrics:
            v = rec.get(m)
            if finite(v):
                ind_groups[(rec.get("industry"), rec.get("end"))][m].append(float(v))
                all_groups[rec.get("end")][m].append(float(v))
    for d in list(ind_groups.values()) + list(all_groups.values()):
        for arr in d.values():
            arr.sort()
    out = {}
    for code, rec in rec_by_code.items():
        out[code] = {}
        for m in metrics:
            v = rec.get(m)
            if not finite(v):
                continue
            arr = ind_groups[(rec.get("industry"), rec.get("end"))][m]
            fallback = False
            n = len(arr)
            if len(arr) < min_n:
                arr = all_groups[rec.get("end")][m]
                fallback = True
                n = len(arr)
            out[code][m] = {"q": midrank_percentile(v, arr), "value": float(v),
                            "fallback": fallback, "n": n}
    return out


def classify_evidence(title):
    for level in (1.0, 0.75, 0.5, 0.25):
        if any(k in title for k in EVIDENCE_PATTERNS[level]):
            return level
    return None


def classify_hard_negative(title, patterns):
    hits = [p for p in patterns if p in title]
    # Routine governance *policies* about preventing fund occupation are not
    # adverse events.  Require an actual event context for those two labels.
    if any(k in title for k in ("防范", "管理办法", "管理制度", "实施细则", "专项制度", "制度》")):
        hits = [h for h in hits if h not in ("资金占用", "违规担保", "违规占用")]
    return hits


def classify_news_sentiment(title):
    if any(k in title for k in SEVERE_NEWS_PATTERNS):
        return -1.0
    if any(k in title for k in NEGATIVE_NEWS_PATTERNS):
        return -0.5
    # Equity-incentive cancellation and supporting legal/audit documents are
    # not directional catalysts even when they contain words such as 回购/注册.
    if "回购注销" in title or "注销部分限制性股票" in title or any(k in title for k in NON_EVENT_DOC_PATTERNS):
        return 0.0
    if any(k in title for k in POSITIVE_STRONG_PATTERNS):
        return 1.0
    if any(k in title for k in POSITIVE_PATTERNS):
        return 0.5
    return 0.0


def source_credibility(source):
    s = str(source or "")
    if any(k in s for k in ["巨潮", "证监会", "交易所", "国务院", "人民政府", "国家药监局", "国家核安全局", "发改委", "工信部"]):
        return 1.0, "A"
    if any(k in s for k in ["证券时报", "上海证券报", "中国证券报", "证券日报", "财联社", "第一财经", "财新",
                            "21世纪经济报道", "每日经济新闻", "经济观察报", "新华网", "新华财经", "新华丝路",
                            "中国新闻网", "中新经纬", "央视网", "人民网", "中国证券网"]):
        return 0.85, "B"
    if any(k in s for k in ["雪球", "微博", "微信", "自媒体", "股吧"]):
        return 0.25, "D"
    if any(k in s for k in ["新浪", "同花顺", "东方财富", "华尔街见闻", "网易", "腾讯", "凤凰", "格隆汇", "老虎", "金融界", "和讯"]):
        return 0.60, "C"
    return 0.60, "C"


def norm_title(title):
    title = re.sub(r"<[^>]+>", "", str(title or ""))
    return re.sub(r"[\W_]+", "", title, flags=re.UNICODE).lower()


def announcement_group_key(title):
    """Collapse same-day supporting disclosures of the same corporate action."""
    if "限制性股票" in title or "股票期权" in title or "激励计划" in title:
        return "__equity_incentive__"
    if "回购" in title and ("注销" in title or "债权人" in title):
        return "__buyback_cancel__"
    if "变更注册资本" in title or "减少注册资本" in title or "通知债权人" in title:
        return "__capital_change__"
    if "股东会" in title:
        return "__shareholder_meeting__"
    if "董事会" in title and "决议" in title:
        return "__board_resolution__"
    if "监事会" in title and "决议" in title:
        return "__supervisor_resolution__"
    return None


def product_purity(rows, spec):
    """Return A1/A2 proxy information from the latest disclosed product segments."""
    by_end = defaultdict(list)
    for row in rows:
        if str(row.get("bz_code") or "P") == "P":
            by_end[str(row.get("end_date") or "")].append(row)
    if not by_end:
        return None
    end = max(by_end)
    segs = by_end[end]
    total_row = next((r for r in segs if str(r.get("bz_item") or "").strip() == "产品"
                      and safe_float(r.get("bz_sales")) is not None), None)
    parts = [r for r in segs if str(r.get("bz_item") or "").strip() not in AGGREGATE_SEGMENTS]
    denominator = safe_float(total_row.get("bz_sales")) if total_row else None
    if denominator is None or denominator <= 0:
        denominator = sum(safe_float(r.get("bz_sales")) or 0.0 for r in parts if (safe_float(r.get("bz_sales")) or 0) > 0)
    if not denominator or denominator <= 0:
        return None
    matched = []
    for row in parts:
        label = str(row.get("bz_item") or "").strip()
        sales = safe_float(row.get("bz_sales"))
        if not label or sales is None:
            continue
        low = label.lower()
        if any(k.lower() in low for k in spec["core"]):
            matched.append({"label": label, "sales": sales, "tier": "core", "pos": 2 / 3})
        elif any(k.lower() in low for k in spec["key"]):
            matched.append({"label": label, "sales": sales, "tier": "key", "pos": 2 / 3})
        elif any(k.lower() in low for k in spec["related"]):
            matched.append({"label": label, "sales": sales, "tier": "related", "pos": 1 / 3})
    if not matched:
        return {"unverified": True, "end": end, "labels": []}
    numerator = sum(x["sales"] for x in matched if x["sales"] > 0)
    purity = clamp(numerator / denominator, 0.0, 1.0)
    best = sorted(matched, key=lambda x: (x["pos"], x["sales"]), reverse=True)[0]
    matched.sort(key=lambda x: x["sales"], reverse=True)
    return {"unverified": False, "end": end, "purity": purity, "position": best["pos"],
            "positionLabel": "关键环节（关键词初筛）" if best["pos"] >= 2 / 3 else "一般配套（关键词初筛）",
            "matched": matched[:6], "matchedRevenue": numerator, "productRevenue": denominator}


def direction_market_metrics(codes, direction_id, dates, series, limit_events, flows, lhb, block, cyq,
                             top_inst, info):
    """Compute raw B1-B11 and E3 cross-sectional inputs for one direction."""
    n_dates = len(dates)
    date_i = {d: i for i, d in enumerate(dates)}
    recent = dates[-25:]
    peers = [c for c in codes if c in series]
    if not peers:
        return {}
    out = {c: {} for c in peers}

    def direction_returns(day_idx):
        arr = [series[c]["ret"][day_idx] for c in peers if finite(series[c]["ret"][day_idx])]
        return sum(arr) / len(arr) if arr else None

    direction_daily = np.array([direction_returns(i) if i >= 1 else np.nan for i in range(n_dates)], dtype=float)

    # B1: multi-horizon excess return vs the other direction members.
    for c in peers:
        p = series[c]["adj_close"]
        for h in (3, 5, 10, 20):
            out[c][f"excess_{h}"] = None
            if n_dates <= h or not finite(p[-1]) or not finite(p[-1 - h]):
                continue
            ri = math.log(p[-1] / p[-1 - h])
            rr = []
            for other in peers:
                po = series[other]["adj_close"]
                if other != c and finite(po[-1]) and finite(po[-1 - h]) and po[-1 - h] > 0:
                    rr.append(math.log(po[-1] / po[-1 - h]))
            if rr:
                out[c][f"excess_{h}"] = ri - sum(rr) / len(rr)

    # B2: up-day capture and lead/lag correlation.
    start10 = max(1, n_dates - 10)
    up_days = [i for i in range(start10, n_dates) if finite(direction_daily[i]) and direction_daily[i] > 0]
    daily_q = {}
    for d_i in range(max(1, n_dates - 20), n_dates):
        vals = {c: series[c]["ret"][d_i] for c in peers if finite(series[c]["ret"][d_i])}
        daily_q[d_i] = rank_percentile_map(vals)
    for c in peers:
        lup_vals = [daily_q[d][c] for d in up_days if c in daily_q.get(d, {})]
        lup = sum(lup_vals) / len(lup_vals) if len(lup_vals) >= 4 else None
        lead = []
        follow = []
        for s in range(start10, n_dates - 1):
            ri = series[c]["ret"][s]
            vals = [series[o]["ret"][s + 1] for o in peers if o != c and finite(series[o]["ret"][s + 1])]
            if finite(ri) and vals:
                lead.append(float(ri))
                follow.append(sum(vals) / len(vals))
        lag = spearman(lead, follow) if len(lead) >= 8 else None
        out[c]["b2_lup"] = lup
        out[c]["b2_llag"] = lag

    # B3: down-day resilience.
    start20 = max(1, n_dates - 20)
    down_days = [i for i in range(start20, n_dates) if finite(direction_daily[i]) and direction_daily[i] < 0]
    for c in peers:
        vals = []
        for d in down_days:
            ri = series[c]["ret"][d]
            peers_vals = [series[o]["ret"][d] for o in peers if o != c and finite(series[o]["ret"][d])]
            if finite(ri) and peers_vals:
                vals.append(float(ri) - sum(peers_vals) / len(peers_vals))
        out[c]["b3_def"] = sum(vals) / len(vals) if len(vals) >= 4 else None

    # B4: direction drawdown episodes over the last 60 returns.
    start60 = max(1, n_dates - 61)
    path = [0.0]
    for i in range(start60 + 1, n_dates):
        r = direction_daily[i]
        if finite(r):
            path.append(path[-1] + float(r))
        else:
            path.append(path[-1])
    # Index k in path corresponds to close date index start60 + k.
    episodes = []
    peak_k, peak_v = 0, path[0]
    in_dd, trough_k, trough_v = False, 0, 0.0
    for k in range(1, len(path)):
        v = path[k]
        if not in_dd:
            if v >= peak_v:
                peak_k, peak_v = k, v
            elif peak_v - v >= 0.03:
                in_dd, trough_k, trough_v = True, k, v
            else:
                # Track a shallower declining path from the same peak.
                if v < peak_v and peak_v - v >= 0.03:
                    in_dd, trough_k, trough_v = True, k, v
        else:
            if v < trough_v:
                trough_k, trough_v = k, v
            if v >= peak_v:
                depth = peak_v - trough_v
                if depth >= 0.03:
                    episodes.append((peak_k, trough_k, depth))
                in_dd = False
                peak_k, peak_v = k, v
    if in_dd and peak_v - trough_v >= 0.03:
        episodes.append((peak_k, trough_k, peak_v - trough_v))
    for c in peers:
        price = series[c]["adj_close"]
        num = den = 0.0
        count = 0
        for pk, tk, depth in episodes:
            pi = start60 + pk
            qi = start60 + tk
            if pi >= n_dates or qi >= n_dates or not finite(price[pi]):
                continue
            tau = n_dates - 1 - qi + 1
            for u in range(qi, n_dates):
                if finite(price[u]) and price[u] >= price[pi] and u >= qi:
                    tau = u - qi
                    break
            num += depth / (1.0 + tau)
            den += depth
            count += 1
        out[c]["b4_events"] = count
        out[c]["b4_speed"] = num / den if den > 0 and count > 0 else None
        out[c]["b4_episodes"] = [{"peak": dates[start60 + p], "trough": dates[start60 + t], "depth": d}
                                 for p, t, d in episodes]

    # B5/B6/B7 on each stock's own history.
    for c in peers:
        p = series[c]["adj_close"]
        ret = series[c]["ret"]
        for h in (10, 20):
            if n_dates > h and finite(p[-1]) and finite(p[-1 - h]) and p[-1 - h] > 0:
                r = np.array(ret[-h:], dtype=float)
                r = r[np.isfinite(r)]
                denom = float(np.sum(np.abs(r))) + 1e-12
                out[c][f"er_{h}"] = math.log(p[-1] / p[-1 - h]) / denom if len(r) >= max(5, h - 2) else None
            else:
                out[c][f"er_{h}"] = None
        r20 = np.array(ret[-20:], dtype=float)
        a20 = np.array(series[c]["amount"][-20:], dtype=float)
        valid = np.isfinite(r20) & np.isfinite(a20) & (a20 > 0)
        out[c]["b6_vp"] = spearman(r20[valid], np.log(a20[valid])) if valid.sum() >= 15 else None
        av = a20[np.isfinite(a20) & (a20 > 0)]
        out[c]["adv_med"] = float(np.median(av)) if len(av) >= 15 else None
        out[c]["adv_n"] = int(len(av))

    # B8: five most recent days of large-order flow.
    for c in peers:
        ratios = []
        for dt in dates[-5:]:
            f = flows.get(dt, {}).get(c)
            i = date_i.get(dt)
            if f is None or i is None:
                continue
            amount = series[c]["amount"][i]
            if finite(amount) and amount > 0 and finite(f):
                ratios.append(float(f) * 10.0 / float(amount))
        out[c]["b8_fbar"] = mean_valid(ratios) if len(ratios) >= 4 else None
        out[c]["b8_fpos"] = (sum(1 for v in ratios if v > 0) / len(ratios)) if len(ratios) >= 4 else None
        out[c]["b8_n"] = len(ratios)

    # B9: limit-up / failed-board events.
    for c in peers:
        is_st_name = "ST" in str((info.get(c) or {}).get("name") or "").upper() or "退" in str((info.get(c) or {}).get("name") or "")
        k5 = 0
        z5 = 0
        max_height = 0
        for dt in dates[-5:]:
            ev = limit_events.get(c, {}).get(dt, [])
            k5 += sum(1 for e in ev if str(e.get("limit")) == "U")
            z5 += sum(1 for e in ev if str(e.get("limit")) == "Z")
        for dt in dates[-20:]:
            ev = limit_events.get(c, {}).get(dt, [])
            for e in ev:
                if str(e.get("limit")) == "U" and finite(e.get("limit_times")):
                    max_height = max(max_height, int(e.get("limit_times")))
        has_event = False
        for dt in dates[-20:]:
            if any(str(e.get("limit")) in ("U", "Z") for e in limit_events.get(c, {}).get(dt, [])):
                has_event = True
                break
        premia = []
        for s_idx in range(max(1, n_dates - 11), n_dates - 1):
            dt = dates[s_idx]
            if not any(str(e.get("limit")) == "U" for e in limit_events.get(c, {}).get(dt, [])):
                continue
            nxt = dates[s_idx + 1]
            open_adj = series[c]["open_adj"][s_idx + 1]
            close_adj = series[c]["adj_close"][s_idx]
            if finite(open_adj) and finite(close_adj) and open_adj > 0 and close_adj > 0:
                premia.append(math.log(open_adj / close_adj))
        out[c]["b9_event"] = has_event and not is_st_name
        out[c]["b9_k5"] = k5
        out[c]["b9_z5"] = z5
        out[c]["b9_h20"] = max_height
        out[c]["b9_popen"] = mean_valid(premia) if premia else None
        out[c]["b9_fr5"] = z5 / (k5 + z5) if (k5 + z5) > 0 else 0.0

    # B10: LHB, institutional seats and block trades.
    for c in peers:
        total_amount = 0.0
        for dt in dates[-20:]:
            i = date_i.get(dt)
            if i is not None and finite(series[c]["amount"][i]):
                total_amount += float(series[c]["amount"][i]) * 1000.0
        lhb_net = 0.0
        lhb_days = 0
        inst_net = 0.0
        inst_days = 0
        inst_seen = 0
        for dt in dates[-20:]:
            rows = lhb.get(dt, {}).get(c) or []
            if rows:
                lhb_days += 1
                row = max(rows, key=lambda x: safe_float(x.get("amount")) or 0.0)
                lhb_net += safe_float(row.get("net_amount")) or 0.0
            irows = top_inst.get(dt, {}).get(c) or []
            if irows:
                inst_seen += 1
                uniq = {}
                for row in irows:
                    key = (str(row.get("exalter")), safe_float(row.get("buy")), safe_float(row.get("sell")),
                           safe_float(row.get("net_buy")))
                    uniq[key] = row
                if any("机构专用" in str(row.get("exalter") or "") for row in uniq.values()):
                    inst_days += 1
                for row in uniq.values():
                    if "机构专用" in str(row.get("exalter") or ""):
                        inst_net += safe_float(row.get("net_buy")) or 0.0
        bt_num = bt_den = 0.0
        bt_days = 0
        for dt in dates[-20:]:
            rows = block.get(dt, {}).get(c) or []
            if not rows:
                continue
            bt_days += 1
            i = date_i.get(dt)
            close_raw = series[c]["close"][i] if i is not None else None
            if not finite(close_raw) or close_raw <= 0:
                continue
            for row in rows:
                price = safe_float(row.get("price"))
                amt = safe_float(row.get("amount"))
                if price and price > 0 and amt and amt > 0:
                    bt_num += amt * math.log(price / float(close_raw))
                    bt_den += amt
        out[c]["b10_lhb_event"] = lhb_days > 0
        out[c]["b10_inst_available"] = lhb_days > 0
        out[c]["b10_block_event"] = bt_days > 0
        out[c]["b10_event"] = lhb_days > 0 or bt_days > 0
        out[c]["b10_lhb_net"] = lhb_net / total_amount if lhb_days > 0 and total_amount > 0 else None
        out[c]["b10_inst_net"] = inst_net / total_amount if lhb_days > 0 and total_amount > 0 else None
        out[c]["b10_bt_prem"] = bt_num / bt_den if bt_days > 0 and bt_den > 0 else None
        out[c]["b10_lhb_freq"] = lhb_days / 20.0 if lhb_days > 0 else None
        out[c]["b10_lhb_days"] = lhb_days
        out[c]["b10_block_days"] = bt_days
        out[c]["b10_inst_days"] = inst_days
        out[c]["b10_inst_seen"] = inst_seen

    # B11: chip concentration.
    for c in peers:
        q = cyq.get(c) or {}
        lo, hi = safe_float(q.get("cost_15pct")), safe_float(q.get("cost_85pct"))
        out[c]["b11_cs"] = math.log(hi / lo) if lo and hi and lo > 0 and hi > 0 else None
        out[c]["b11_winner"] = safe_float(q.get("winner_rate"))
        out[c]["b11_weight_avg"] = safe_float(q.get("weight_avg"))
        out[c]["b11_cost15"] = lo
        out[c]["b11_cost85"] = hi

    return out, direction_daily, daily_q


def compute_fundamentals(raw, asof, candidate_set, industry):
    """C1-C6 at the latest PIT report, with all-market industry×period percentiles."""
    fin = raw["finance"]
    ind_fields = ["or_yoy", "dt_netprofit_yoy", "netprofit_yoy", "grossprofit_margin", "roe",
                  "debt_to_assets", "profit_dedt"]
    income_fields = ["revenue", "n_income", "n_income_attr_p"]
    balance_fields = ["total_share", "accounts_receiv", "inventories", "goodwill", "total_cur_liab",
                      "total_assets", "total_hldr_eqy_exc_min_int"]
    cash_fields = ["n_cashflow_act"]
    ind_by = build_period_maps(fin["fina_indicator_vip"], asof, ind_fields)
    income_by = build_period_maps(fin["income_vip"], asof, income_fields, report_type=True)
    balance_by = build_period_maps(fin["balancesheet_vip"], asof, balance_fields, report_type=True)
    cash_by = build_period_maps(fin["cashflow_vip"], asof, cash_fields, report_type=True)
    result = {c: {} for c in candidate_set}
    candidates = set(candidate_set)

    # ---------- C1 growth + change vs previous report ----------
    records = []
    c1_raw = {}
    for code, pm in ind_by.items():
        ind = industry.get(code)
        if not ind:
            continue
        end, row = latest_period(pm)
        if not end:
            continue
        ends = sorted(pm)
        prev = pm.get(ends[-2]) if len(ends) >= 2 else None
        grev = safe_float(row.get("or_yoy"))
        gnp = safe_float(row.get("dt_netprofit_yoy"))
        if gnp is None:
            gnp = safe_float(row.get("netprofit_yoy"))
        vals = {"grev": grev / 100.0 if grev is not None else None,
                "gnp": gnp / 100.0 if gnp is not None else None}
        if prev:
            p_grev = safe_float(prev.get("or_yoy"))
            p_gnp = safe_float(prev.get("dt_netprofit_yoy"))
            if p_gnp is None:
                p_gnp = safe_float(prev.get("netprofit_yoy"))
            vals["dgrev"] = vals["grev"] - p_grev / 100.0 if vals["grev"] is not None and p_grev is not None else None
            vals["dgnp"] = vals["gnp"] - p_gnp / 100.0 if vals["gnp"] is not None and p_gnp is not None else None
        else:
            vals["dgrev"] = vals["dgnp"] = None
        rec = {"code": code, "end": end, "industry": ind, **vals}
        records.append(rec)
        if code in candidates:
            c1_raw[code] = {"end": end, "metrics": vals}
    c1_norm = normalize_records(records, ["grev", "gnp", "dgrev", "dgnp"])
    for code in candidates:
        raw_info = c1_raw.get(code)
        qs = c1_norm.get(code, {})
        valid = [(m, qs[m]) for m in ["grev", "gnp", "dgrev", "dgnp"] if m in qs and finite(qs[m]["q"])]
        result[code]["C1"] = {
            "end": raw_info["end"] if raw_info else None,
            "metrics": raw_info["metrics"] if raw_info else {},
            "q": qs,
            "score": mean_valid([q["q"] * 100 for _, q in valid]) if len(valid) >= 2 else None,
            "valid": len(valid),
        }

    # ---------- C2 forecast / express ----------
    forecast_by = defaultdict(list)
    express_by = defaultdict(list)
    for row in fin["forecast_vip"]:
        if str(row.get("ann_date") or "") <= asof:
            forecast_by[row.get("ts_code")].append(row)
    for row in fin["express_vip"]:
        if str(row.get("ann_date") or "") <= asof:
            express_by[row.get("ts_code")].append(row)

    def latest_event(rows):
        if not rows:
            return None
        max_ann = max(str(r.get("ann_date") or "") for r in rows)
        same = [r for r in rows if str(r.get("ann_date") or "") == max_ann]
        same.sort(key=lambda r: (str(r.get("update_flag") or "0"), str(r.get("end_date") or ""),
                                 sum(v is not None for v in r.values())))
        return same[-1]

    records2 = []
    c2_raw = {}
    for code in set(forecast_by) | set(express_by) | set(ind_by):
        ind = industry.get(code)
        if not ind:
            continue
        fc = latest_event(forecast_by.get(code, []))
        ex = latest_event(express_by.get(code, []))
        chosen = None
        growth = None
        if ex is not None and (fc is None or str(ex.get("ann_date")) >= str(fc.get("ann_date"))):
            end = str(ex.get("end_date") or "")
            ni = safe_float(ex.get("n_income"))
            prev_ni = safe_float(income_by.get(code, {}).get(prior_year_end(end), {}).get("n_income"))
            chosen = ex
            if ni is not None and prev_ni is not None and prev_ni > 0:
                growth = ni / prev_ni - 1.0
            source = "express"
        elif fc is not None:
            lo, hi = safe_float(fc.get("p_change_min")), safe_float(fc.get("p_change_max"))
            chosen = fc
            if lo is not None and hi is not None:
                growth = 0.5 * (lo + hi) / 100.0
            source = "forecast"
            end = str(fc.get("end_date") or "")
        if chosen is None or growth is None or not finite(growth):
            continue
        rec = {"code": code, "end": end, "industry": ind, "g": growth}
        records2.append(rec)
        if code in candidates:
            c2_raw[code] = {"end": end, "source": source, "growth": growth,
                            "ann_date": str(chosen.get("ann_date") or ""),
                            "type": chosen.get("type") if source == "forecast" else "业绩快报"}
    c2_norm = normalize_records(records2, ["g"])
    for code in candidates:
        info = c2_raw.get(code)
        q = c2_norm.get(code, {}).get("g")
        result[code]["C2"] = {"info": info, "q": q,
                               "score": q["q"] * 100 if q and finite(q.get("q")) else None}

    # ---------- C3 earnings quality ----------
    records3 = []
    c3_raw = {}
    for code, pm in ind_by.items():
        ind = industry.get(code)
        if not ind:
            continue
        end, row = latest_period(pm)
        if not end:
            continue
        income_row = income_by.get(code, {}).get(end) or {}
        cash_row = cash_by.get(code, {}).get(end) or {}
        ni = safe_float(income_row.get("n_income_attr_p"))
        if ni is None:
            ni = safe_float(income_row.get("n_income"))
        cfo = safe_float(cash_row.get("n_cashflow_act"))
        prev = pm.get(prior_year_end(end))
        vals = {}
        vals["cashconv"] = cfo / ni if cfo is not None and ni is not None and ni > 0 else None
        gm = safe_float(row.get("grossprofit_margin"))
        pgm = safe_float(prev.get("grossprofit_margin")) if prev else None
        vals["gmdelta"] = gm - pgm if gm is not None and pgm is not None else None
        roe = safe_float(row.get("roe"))
        proe = safe_float(prev.get("roe")) if prev else None
        vals["roedelta"] = roe - proe if roe is not None and proe is not None else None
        dedt = safe_float(row.get("profit_dedt"))
        vals["dedt_ratio"] = dedt / ni if dedt is not None and ni is not None and ni > 0 else None
        records3.append({"code": code, "end": end, "industry": ind, **vals})
        if code in candidates:
            c3_raw[code] = {"end": end, "metrics": vals}
    c3_norm = normalize_records(records3, ["cashconv", "gmdelta", "roedelta", "dedt_ratio"])
    for code in candidates:
        raw_info = c3_raw.get(code, {"end": None, "metrics": {}})
        qs = c3_norm.get(code, {})
        valid = [m for m in ["cashconv", "gmdelta", "roedelta", "dedt_ratio"] if m in qs]
        result[code]["C3"] = {"end": raw_info["end"], "metrics": raw_info["metrics"], "q": qs,
                               "score": mean_valid([qs[m]["q"] * 100 for m in valid]) if len(valid) >= 2 else None,
                               "valid": len(valid)}

    # ---------- C4 financial safety ----------
    records4 = []
    c4_raw = {}
    for code, pm in balance_by.items():
        ind = industry.get(code)
        if not ind:
            continue
        end, bal = latest_period(pm)
        if not end:
            continue
        fin_row = ind_by.get(code, {}).get(end) or {}
        income_row = income_by.get(code, {}).get(end) or {}
        cash_row = cash_by.get(code, {}).get(end) or {}
        eq = safe_float(bal.get("total_hldr_eqy_exc_min_int"))
        rev = safe_float(income_row.get("revenue"))
        debt = safe_float(fin_row.get("debt_to_assets"))
        gw = safe_float(bal.get("goodwill")) or 0.0
        recv = safe_float(bal.get("accounts_receiv")) or 0.0
        inv = safe_float(bal.get("inventories")) or 0.0
        cash = safe_float(cash_row.get("n_cashflow_act"))
        cl = safe_float(bal.get("total_cur_liab"))
        vals = {}
        vals["lev_safe"] = 1.0 - debt / 100.0 if debt is not None else None
        vals["gw_safe"] = 1.0 - gw / eq if eq is not None and eq > 0 else None
        vals["recv_safe"] = 1.0 - recv / rev if rev is not None and rev > 0 else None
        vals["inv_safe"] = 1.0 - inv / rev if rev is not None and rev > 0 else None
        vals["cashcov"] = cash / cl if cash is not None and cl is not None and cl > 0 else None
        raw_vals = {"lev": debt / 100.0 if debt is not None else None,
                    "gw_ratio": gw / eq if eq is not None and eq > 0 else None,
                    "recv_ratio": recv / rev if rev is not None and rev > 0 else None,
                    "inv_ratio": inv / rev if rev is not None and rev > 0 else None,
                    "cashcov": vals["cashcov"]}
        records4.append({"code": code, "end": end, "industry": ind, **vals})
        if code in candidates:
            c4_raw[code] = {"end": end, "metrics": vals, "raw": raw_vals}
    c4_norm = normalize_records(records4, ["lev_safe", "gw_safe", "recv_safe", "inv_safe", "cashcov"])
    for code in candidates:
        raw_info = c4_raw.get(code, {"end": None, "metrics": {}, "raw": {}})
        qs = c4_norm.get(code, {})
        valid = [m for m in ["lev_safe", "gw_safe", "recv_safe", "inv_safe", "cashcov"] if m in qs]
        result[code]["C4"] = {"end": raw_info["end"], "metrics": raw_info["metrics"], "q": qs,
                               "raw": raw_info["raw"],
                               "score": mean_valid([qs[m]["q"] * 100 for m in valid]) if len(valid) >= 2 else None,
                               "valid": len(valid)}

    # ---------- C5 valuation stretch (reversed in the final S3 score) ----------
    pb_ind = defaultdict(list)
    pb_all = []
    for code, obj in raw["dailyBasicAll"].items():
        pb = safe_float((obj or {}).get("pb"))
        ind = industry.get(code)
        if pb is not None and pb > 0 and ind:
            pb_ind[ind].append(pb)
            pb_all.append(pb)
    for arr in pb_ind.values():
        arr.sort()
    pb_all.sort()
    for code in candidates:
        panel = raw.get("panels", {}).get(code, {})
        pe_hist = panel.get("basic", {}).get("pe_ttm", np.array([]))
        pe_arr = np.asarray(pe_hist, dtype=float)
        pe_arr = pe_arr[np.isfinite(pe_arr) & (pe_arr > 0)]
        pe_arr = pe_arr[-250:]
        pe_cur = safe_float(pe_arr[-1]) if len(pe_arr) else None
        vpe = midrank_percentile(pe_cur, pe_arr) if pe_cur is not None and len(pe_arr) >= 60 else None
        pb_cur = safe_float((raw["dailyBasicAll"].get(code) or {}).get("pb"))
        if pb_cur is None or pb_cur <= 0:
            pb_cur = safe_float(panel.get("basic", {}).get("pb", np.array([]))[-1]) if len(panel.get("basic", {}).get("pb", [])) else None
        ind = industry.get(code)
        arr = pb_ind.get(ind, [])
        fallback = False
        if len(arr) < 20:
            arr = pb_all
            fallback = True
        vpb = midrank_percentile(pb_cur, arr) if pb_cur is not None and pb_cur > 0 and arr else None
        vals = [x for x in (vpe, vpb) if x is not None]
        overprice = mean_valid(vals)
        result[code]["C5"] = {"pe": pe_cur, "pb": pb_cur, "vpe": vpe, "vpb": vpb,
                               "overprice": overprice, "pb_fallback": fallback,
                               "score": 100.0 * (1.0 - overprice) if overprice is not None else None}

    # ---------- C6 analyst EPS revisions ----------
    t_date = date(int(asof[:4]), int(asof[4:6]), int(asof[6:8]))
    cur_start = t_date - timedelta(days=29)
    prev_end = cur_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=29)
    by_code_q = defaultdict(lambda: defaultdict(lambda: {"cur": [], "prev": []}))
    for row in fin["report_rc"]:
        d = str(row.get("report_date") or "")
        if len(d) != 8:
            continue
        try:
            rd = date(int(d[:4]), int(d[4:6]), int(d[6:8]))
        except ValueError:
            continue
        eps = safe_float(row.get("eps"))
        quarter = str(row.get("quarter") or "")
        if eps is None or not quarter or rd > t_date:
            continue
        if cur_start <= rd <= t_date:
            by_code_q[row.get("ts_code")][quarter]["cur"].append(eps)
        elif prev_start <= rd <= prev_end:
            by_code_q[row.get("ts_code")][quarter]["prev"].append(eps)
    records6 = []
    c6_raw = {}
    for code, quarters in by_code_q.items():
        ind = industry.get(code)
        if not ind:
            continue
        qualified = []
        for qn, bucket in quarters.items():
            if len(bucket["cur"]) < 2 or len(bucket["prev"]) < 2:
                continue
            mt = re.fullmatch(r"(\d{4})Q([1-4])", qn)
            if not mt:
                continue
            mc, mp = statistics.median(bucket["cur"]), statistics.median(bucket["prev"])
            if mp <= 0:
                continue
            year, qtr = int(mt.group(1)), int(mt.group(2))
            key = (0 if year >= t_date.year else 1, abs(year - t_date.year), -qtr)
            qualified.append((key, qn, year, mc, mp, mc / mp - 1.0,
                              len(bucket["cur"]), len(bucket["prev"])))
        if not qualified:
            continue
        qualified.sort(key=lambda x: x[0])
        _, qn, year, mc, mp, growth, nc, npv = qualified[0]
        records6.append({"code": code, "end": str(year), "industry": ind, "rev": growth})
        if code in candidates:
            c6_raw[code] = {"quarter": qn, "year": year, "growth": growth, "eps_now": mc,
                            "eps_prev": mp, "count_now": nc, "count_prev": npv}
    c6_norm = normalize_records(records6, ["rev"])
    for code in candidates:
        raw_info = c6_raw.get(code)
        q = c6_norm.get(code, {}).get("rev")
        result[code]["C6"] = {"info": raw_info, "q": q,
                               "score": q["q"] * 100 if q and finite(q.get("q")) else None}
    return result


def parse_iso_datetime(value):
    try:
        dt = datetime.fromisoformat(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=SHANGHAI)
        return dt.astimezone(SHANGHAI)
    except (TypeError, ValueError):
        try:
            ts = float(value)
            return datetime.fromtimestamp(ts, SHANGHAI)
        except (TypeError, ValueError, OSError):
            return None


def announcement_date(rec):
    dt = parse_iso_datetime(rec.get("time"))
    if dt is None:
        ep = safe_float(rec.get("epoch"))
        if ep is not None:
            dt = datetime.fromtimestamp(ep, SHANGHAI)
    return dt.date() if dt else None


def news_articles_by_code(news, names, candidate_set, cutoff, dates, asof):
    """Associate direct-company articles and aggregate event impacts D1-D5."""
    window_start = cutoff - timedelta(days=7)
    ann_by = news.get("announcements") or {}
    articles = defaultdict(list)
    for code in candidate_set:
        for rec in ann_by.get(code, []):
            d = announcement_date(rec)
            if d is None or d < window_start.date() or d > cutoff.date():
                continue
            title = str(rec.get("title") or "").strip()
            if any(k in title for k in NON_EVENT_DOC_PATTERNS):
                continue
            articles[code].append({
                "title": title,
                "date": d.isoformat(), "url": rec.get("url"), "source": rec.get("source") or "巨潮资讯",
                "cred": 1.0, "tier": "A", "sent": classify_news_sentiment(rec.get("title") or ""),
                "hard": classify_hard_negative(rec.get("title") or "", D5_HARD_PATTERNS),
                "kind": "announcement", "group": announcement_group_key(title),
            })
    # Only direct company mentions; broad industry news is intentionally not assigned.
    names_lower = sorted(((code, str(obj.get("name") or "").replace(" ", "")) for code, obj in names.items()
                          if code in candidate_set and len(str(obj.get("name") or "").strip()) >= 3),
                         key=lambda x: len(x[1]), reverse=True)
    for rec in news.get("majorNews") or []:
        dt = parse_iso_datetime(rec.get("time"))
        if dt is None or dt < window_start or dt > cutoff:
            continue
        title = str(rec.get("title") or "").strip()
        flat = title.replace(" ", "")
        for code, name in names_lower:
            if name and name in flat:
                cred, tier = source_credibility(rec.get("source") or rec.get("src"))
                articles[code].append({
                    "title": title, "date": dt.date().isoformat(), "url": rec.get("url"),
                    "source": rec.get("source") or rec.get("src") or "未知来源",
                    "cred": cred, "tier": tier, "sent": classify_news_sentiment(title),
                    "hard": classify_hard_negative(title, D5_HARD_PATTERNS), "kind": "news", "group": None,
                })
    asof_d = date(int(asof[:4]), int(asof[4:6]), int(asof[6:8]))
    # D3: the current premarket cutoff is the next visible session when it is after the last close.
    if cutoff.date() > asof_d:
        d = cutoff.date()
        while d.weekday() >= 5:
            d += timedelta(days=1)
        sessions = {asof, d.strftime("%Y%m%d")}
    else:
        sessions = set(dates[-2:])
    result = {}
    for code in candidate_set:
        arts = articles.get(code, [])
        groups = defaultdict(list)
        for art in arts:
            nt = norm_title(art["title"])
            if not nt:
                continue
            groups[(art["date"], art.get("group") or nt)].append(art)
        events = []
        d1 = d2p = d2n = attention = 0.0
        hard_any = False
        for (edate, _), group in groups.items():
            compact = edate.replace("-", "")
            age = sum(1 for x in dates if edate_compact(edate) < x <= asof)
            decay = 2.0 ** (-age / 2.0) if dates else 1.0
            raw_sum = sum(a["sent"] * a["cred"] for a in group)  # relevance a=1 for direct subject
            impact = clamp(raw_sum * decay, -1.0, 1.0)
            mentions = sum(a["cred"] for a in group)
            attention += decay * math.log1p(mentions)
            d1 += impact
            d2p += max(impact, 0.0)
            d2n += min(impact, 0.0)
            is_hard = any(a["hard"] for a in group)
            hard_any = hard_any or is_hard
            top = max(group, key=lambda a: (a["cred"], a["kind"] == "announcement"))
            events.append({
                "title": top["title"], "date": edate, "time": top["date"], "source": top["source"],
                "url": top["url"], "tier": top["tier"], "cred": top["cred"], "sent": top["sent"],
                "impact": impact, "decay": decay, "age": age, "mentions": len(group),
                "hard": is_hard, "kind": top["kind"],
            })
        events.sort(key=lambda e: (e["date"], abs(e["impact"])), reverse=True)
        latest_candidates = [e for e in events if e["date"].replace("-", "") in sessions and abs(e["impact"]) > 1e-12]
        latest = max(latest_candidates, key=lambda e: abs(e["impact"])) if latest_candidates else None
        result[code] = {
            "D1": d1, "D2pos": d2p, "D2neg": d2n, "D3": latest["impact"] if latest else None,
            "latestEvent": latest, "D4": attention, "D5": hard_any, "eventCount": len(events),
            "events": events[:16], "articles": len(arts),
        }
    return result


def edate_compact(edate):
    return str(edate).replace("-", "")


def a3_evidence(announcements, spec, cutoff):
    """Recent 90-day, direction-relevant public evidence; absent evidence stays ignored."""
    start = cutoff.date() - timedelta(days=89)
    found = []
    seen = set()
    for rec in announcements or []:
        d = announcement_date(rec)
        if d is None or d < start or d > cutoff.date():
            continue
        title = str(rec.get("title") or "")
        if not any(k.lower() in title.lower() for k in spec["a3"]):
            continue
        level = classify_evidence(title)
        if level is None or title in seen:
            continue
        seen.add(title)
        found.append({"title": title, "date": d.isoformat(), "url": rec.get("url"), "level": level})
    found.sort(key=lambda x: (x["level"], x["date"]), reverse=True)
    return found


def governance_evidence(announcements, cutoff):
    start = cutoff.date() - timedelta(days=89)
    found = []
    seen = set()
    for rec in announcements or []:
        d = announcement_date(rec)
        if d is None or d < start or d > cutoff.date():
            continue
        title = str(rec.get("title") or "")
        hits = classify_hard_negative(title, E5_HARD_PATTERNS)
        if not hits or title in seen:
            continue
        seen.add(title)
        found.append({"title": title, "date": d.isoformat(), "url": rec.get("url"), "hits": hits})
    found.sort(key=lambda x: x["date"], reverse=True)
    return found


def latest_audit(rows, asof):
    eligible = []
    for rec in rows or []:
        ann = str(rec.get("ann_date") or "")
        end = str(rec.get("end_date") or "")
        if ann and ann <= asof and end and end <= asof:
            eligible.append((end, ann, rec))
    if not eligible:
        return None
    eligible.sort(key=lambda x: (x[0], x[1]))
    return eligible[-1][2]


def audit_is_nonstandard(result):
    text = str(result or "")
    if "标准无保留意见" in text and not any(k in text for k in ("强调", "持续经营", "其他事项", "保留意见（")):
        return False
    return bool(text)


def self_risk_metrics(series):
    """E1-E3 self-history inputs (E3 direction percentiles are added later)."""
    out = {}
    for code, s in series.items():
        p = s["adj_close"]
        ret = s["ret"]
        turnover = s["turnover"]
        amount = s["amount"]
        n = len(p)
        hist_to, hist_r5 = [], []
        for j in range(max(5, n - 120), n):
            vals = turnover[j - 4:j + 1]
            vals = vals[np.isfinite(vals)]
            if len(vals) >= 4:
                hist_to.append(float(np.mean(vals)))
            if finite(p[j]) and finite(p[j - 5]) and p[j - 5] > 0:
                hist_r5.append(math.log(p[j] / p[j - 5]))
        cur_vals = turnover[-5:]
        cur_vals = cur_vals[np.isfinite(cur_vals)]
        cur_to = float(np.mean(cur_vals)) if len(cur_vals) >= 4 else None
        cur_r5 = math.log(p[-1] / p[-6]) if n > 5 and finite(p[-1]) and finite(p[-6]) and p[-6] > 0 else None
        q_to = midrank_percentile(cur_to, hist_to) if cur_to is not None and len(hist_to) >= 60 else None
        q_r5 = midrank_percentile(cur_r5, hist_r5) if cur_r5 is not None and len(hist_r5) >= 60 else None
        e1 = 0.5 * (q_to + q_r5) if q_to is not None and q_r5 is not None else None
        close20 = p[-20:]
        hpos = bool(finite(p[-1]) and np.any(np.isfinite(close20)) and p[-1] >= 0.95 * np.nanmax(close20))
        amt_hist = amount[-120:]
        amt_hist = amt_hist[np.isfinite(amt_hist) & (amt_hist > 0)]
        hv = midrank_percentile(amount[-1], amt_hist) if finite(amount[-1]) and len(amt_hist) >= 60 else None
        hi, lo, op, cl = s["high_adj"][-1], s["low_adj"][-1], s["open_adj"][-1], s["adj_close"][-1]
        us = 0.0
        if finite(hi) and finite(lo) and finite(op) and finite(cl) and hi > lo and hi > 0:
            mx = max(op, cl)
            if mx > 0:
                us = clamp(math.log(hi / mx) / math.log(hi / lo), 0.0, 1.0)
        r20 = ret[-20:]
        r20 = r20[np.isfinite(r20)]
        sigma = float(np.std(r20, ddof=1)) if len(r20) >= 15 else None
        p20 = p[-20:]
        p20 = p20[np.isfinite(p20) & (p20 > 0)]
        dd = math.log(float(np.max(p20)) / float(p[-1])) if len(p20) >= 15 and finite(p[-1]) and p[-1] > 0 else None
        out[code] = {
            "to5": cur_to, "r5": cur_r5, "q_to": q_to, "q_r5": q_r5, "e1": e1,
            "hpos": hpos, "hv": hv, "us": us, "sigma20": sigma, "dd20": dd,
            "e1_hist_n": len(hist_r5),
        }
    return out


def score_direction_components(m):
    """Percentile-normalise B1-B11 and E3 inside one direction."""
    codes = list(m)
    qmaps = {}

    def qmap(name, values, transform=None):
        raw = {}
        for c in codes:
            v = values(c)
            if v is not None and finite(v):
                raw[c] = transform(v) if transform else v
        qmaps[name] = rank_percentile_map(raw)

    for h in (3, 5, 10, 20):
        qmap(f"excess_{h}", lambda c, h=h: m[c].get(f"excess_{h}"))
    qmap("b2_llag", lambda c: m[c].get("b2_llag"))
    qmap("b3_def", lambda c: m[c].get("b3_def"))
    qmap("b4_speed", lambda c: m[c].get("b4_speed"))
    for h in (10, 20):
        qmap(f"er_{h}", lambda c, h=h: m[c].get(f"er_{h}"))
    qmap("b6_vp", lambda c: m[c].get("b6_vp"))
    qmap("adv_med", lambda c: m[c].get("adv_med"), lambda v: math.log1p(v))
    qmap("b8_fbar", lambda c: m[c].get("b8_fbar"))
    qmap("b8_fpos", lambda c: m[c].get("b8_fpos"))
    event9 = [c for c in codes if m[c].get("b9_event")]
    for name, fn in {
        "b9_k5": lambda c: m[c].get("b9_k5"),
        "b9_h20": lambda c: m[c].get("b9_h20"),
        "b9_popen": lambda c: m[c].get("b9_popen"),
        "b9_fr5": lambda c: 1.0 - m[c].get("b9_fr5") if finite(m[c].get("b9_fr5")) else None,
    }.items():
        qmaps[name] = rank_percentile_map({c: fn(c) for c in event9 if finite(fn(c))})
    event10 = [c for c in codes if m[c].get("b10_event")]
    for name, fn in {
        "b10_lhb_net": lambda c: m[c].get("b10_lhb_net"),
        "b10_inst_net": lambda c: m[c].get("b10_inst_net"),
        "b10_bt_prem": lambda c: m[c].get("b10_bt_prem"),
        "b10_lhb_freq": lambda c: m[c].get("b10_lhb_freq"),
    }.items():
        qmaps[name] = rank_percentile_map({c: fn(c) for c in event10 if finite(fn(c))})
    qmap("b11_neg_cs", lambda c: m[c].get("b11_cs"), lambda v: -v)
    qmap("e3_sigma", lambda c: m[c].get("e3_sigma"))
    qmap("e3_dd", lambda c: m[c].get("e3_dd"))

    scores = {}
    for c in codes:
        sc = {}
        hs = [qmaps[f"excess_{h}"].get(c) for h in (3, 5, 10, 20)]
        hs = [q for q in hs if q is not None]
        sc["B1"] = mean_valid(q * 100 for q in hs) if len(hs) >= 3 else None
        lup, lag = m[c].get("b2_lup"), qmaps["b2_llag"].get(c)
        sc["B2"] = (0.5 * (lup + lag) * 100.0) if lup is not None and lag is not None else None
        q = qmaps["b3_def"].get(c)
        sc["B3"] = q * 100 if q is not None else None
        q = qmaps["b4_speed"].get(c)
        sc["B4"] = q * 100 if q is not None else None
        ers = [qmaps[f"er_{h}"].get(c) for h in (10, 20)]
        ers = [q for q in ers if q is not None]
        sc["B5"] = mean_valid(q * 100 for q in ers) if len(ers) >= 1 else None
        q = qmaps["b6_vp"].get(c)
        sc["B6"] = q * 100 if q is not None else None
        q = qmaps["adv_med"].get(c)
        sc["B7"] = q * 100 if q is not None else None
        fb, fp = qmaps["b8_fbar"].get(c), qmaps["b8_fpos"].get(c)
        sc["B8"] = (0.5 * (fb + fp) * 100.0) if fb is not None and fp is not None else None
        if m[c].get("b9_event"):
            parts = [qmaps[k].get(c) for k in ("b9_k5", "b9_h20", "b9_popen", "b9_fr5")]
            parts = [q for q in parts if q is not None]
            sc["B9"] = mean_valid(q * 100 for q in parts) if parts else None
        else:
            sc["B9"] = None
        if m[c].get("b10_event"):
            parts = [qmaps[k].get(c) for k in ("b10_lhb_net", "b10_inst_net", "b10_bt_prem", "b10_lhb_freq")]
            parts = [q for q in parts if q is not None]
            sc["B10"] = mean_valid(q * 100 for q in parts) if parts else None
        else:
            sc["B10"] = None
        q = qmaps["b11_neg_cs"].get(c)
        sc["B11"] = q * 100 if q is not None else None
        qs, qd = qmaps["e3_sigma"].get(c), qmaps["e3_dd"].get(c)
        sc["E3"] = (0.5 * (qs + qd) * 100.0) if qs is not None and qd is not None else None
        scores[c] = sc
    return scores, qmaps


def fpct(v, digits=2, signed=False):
    if not finite(v):
        return "—"
    return (f"{v:+.{digits}f}%" if signed else f"{v:.{digits}f}%")


def fnum(v, digits=2, signed=False):
    if not finite(v):
        return "—"
    return f"{v:+.{digits}f}" if signed else f"{v:.{digits}f}"


def indicator(score=None, value=None, display="—", status="missing", note="", sub=None, evidence=None):
    obj = {"score": pct_round(score) if score is not None else None,
           "value": num_or_none(value, 8), "display": display, "status": status, "note": note or ""}
    if sub:
        obj["sub"] = sub
    if evidence:
        obj["evidence"] = evidence
    return obj


def sub_item(label, value=None, display="—", score=None):
    return {"label": label, "value": num_or_none(value, 8), "display": display, "score": pct_round(score) if score is not None else None}


def composite_score(scores, weights):
    num = den = 0.0
    for g, w in weights.items():
        s = scores.get(g)
        if s is None:
            continue
        w = max(0.0, float(w))
        den += w
        num += (-w * s) if g == "risk" else (w * s)
    # Group scores are already 0-100; missing groups are excluded and the
    # remaining weights are renormalised. The risk group enters with a minus.
    return clamp(num / den, 0.0, 100.0) if den > 0 else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=DEFAULT_STOCK_RAW)
    parser.add_argument("--news", type=Path, default=DEFAULT_NEWS_RAW)
    parser.add_argument("--directions", type=Path, default=DEFAULT_DIRECTIONS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    raw = load_pickle(args.raw)
    news_raw = load_pickle(args.news)
    directions = json.loads(args.directions.read_text(encoding="utf-8"))
    dates = raw["meta"]["dates"]
    asof = raw["meta"]["asOf"]
    n_dates = len(dates)
    info = raw["stockInfo"]
    industry = raw.get("industryL1") or {}
    selected = directions["selected"]
    candidate_set = set(raw["panels"])
    news_meta = news_raw.get("meta") or {}
    cutoff = parse_iso_datetime(news_meta.get("cutoff")) or datetime.now(SHANGHAI)
    dir_specs = {d["id"]: DIRECTION_SPECS.get(d["id"], {"core": [], "key": [], "related": [], "a3": []})
                 for d in selected}
    names = {c: info.get(c, {}) for c in candidate_set}
    chart_dates = dates[-60:]
    start_chart = n_dates - 60

    # ---------- Candidate membership and primary direction ----------
    code_dirs = defaultdict(list)
    for d in selected:
        for c in directions["directionMembers"].get(d["id"], []):
            if c in candidate_set and d["id"] not in code_dirs[c]:
                code_dirs[c].append(d["id"])
    dir_rank = {d["id"]: d["rank"] for d in selected}
    primary = {c: min(ids, key=lambda x: dir_rank[x]) for c, ids in code_dirs.items()}
    dir_by_id = {d["id"]: d for d in selected}
    dir_names = {d["id"]: d["fullName"] for d in selected}

    # ---------- Series for all candidates ----------
    series = {}
    for c in candidate_set:
        panel = raw["panels"][c]
        daily, basic, adj = panel["daily"], panel["basic"], panel["adj"]
        close = np.asarray(daily["close"], dtype=float)
        adjf = np.asarray(adj, dtype=float)
        adj_close = close * adjf
        ret = np.full(n_dates, np.nan, dtype=float)
        valid = np.isfinite(adj_close) & (adj_close > 0)
        for i in range(1, n_dates):
            if valid[i] and valid[i - 1]:
                ret[i] = math.log(adj_close[i] / adj_close[i - 1])
        series[c] = {
            "close": close, "open": np.asarray(daily["open"], dtype=float),
            "high": np.asarray(daily["high"], dtype=float), "low": np.asarray(daily["low"], dtype=float),
            "amount": np.asarray(daily["amount"], dtype=float), "vol": np.asarray(daily["vol"], dtype=float),
            "turnover": np.asarray(basic.get("turnover_rate_f"), dtype=float) if basic.get("turnover_rate_f") is not None else np.full(n_dates, np.nan),
            "free_share": np.asarray(basic.get("free_share"), dtype=float) if basic.get("free_share") is not None else np.full(n_dates, np.nan),
            "pe": np.asarray(basic.get("pe_ttm"), dtype=float) if basic.get("pe_ttm") is not None else np.full(n_dates, np.nan),
            "pb": np.asarray(basic.get("pb"), dtype=float) if basic.get("pb") is not None else np.full(n_dates, np.nan),
            "adj": adjf, "adj_close": adj_close,
            "high_adj": np.asarray(daily["high"], dtype=float) * adjf,
            "low_adj": np.asarray(daily["low"], dtype=float) * adjf,
            "open_adj": np.asarray(daily["open"], dtype=float) * adjf,
            "ret": ret,
        }

    # ---------- Event tables ----------
    date_i = {d: i for i, d in enumerate(dates)}
    limit_events = defaultdict(dict)
    for dt, mp in (raw.get("limitByDate") or {}).items():
        for c, evs in (mp or {}).items():
            if c not in candidate_set:
                continue
            if isinstance(evs, dict):
                evs = [evs]
            limit_events[c][dt] = evs
    flows = raw.get("moneyflowByDate") or {}
    lhb = raw.get("topListByDate") or {}
    block = raw.get("blockTradeByDate") or {}
    top_inst = raw.get("topInstByDate") or {}
    cyq = raw.get("cyq") or {}
    self_risk = self_risk_metrics(series)

    # ---------- Fundamentals, news, announcements ----------
    fundamentals = compute_fundamentals(raw, asof, candidate_set, industry)
    news_by_code = news_articles_by_code(news_raw, names, candidate_set, cutoff, dates, asof)
    announcements = news_raw.get("announcements") or {}
    mainbz_by_code = defaultdict(list)
    for row in (raw.get("finance") or {}).get("mainbz") or []:
        mainbz_by_code[row.get("ts_code")].append(row)

    # ---------- Direction-level market scores ----------
    metrics_by_dir, scores_by_dir, direction_daily, direction_paths, dir_qmaps = {}, {}, {}, {}, {}
    for d in selected:
        did = d["id"]
        members = [c for c in directions["directionMembers"].get(did, []) if c in candidate_set]
        m, d_daily, d_q = direction_market_metrics(members, did, dates, series, limit_events, flows, lhb, block, cyq,
                                                   top_inst, info)
        for c in list(m):
            e = self_risk[c]
            m[c]["e1"] = e["e1"]
            rank = d_q.get(n_dates - 1, {}).get(c)
            if e["hpos"]:
                e2 = (0.5 * e["hv"] * (1.0 - rank) + 0.5 * e["us"]) if e["hv"] is not None and rank is not None else None
            else:
                e2 = 0.0
            m[c]["e2"] = e2
            m[c]["e3_sigma"] = e["sigma20"]
            m[c]["e3_dd"] = e["dd20"]
        scores, qmaps = score_direction_components(m)
        metrics_by_dir[did] = m
        scores_by_dir[did] = scores
        direction_daily[did] = d_daily
        dir_qmaps[did] = qmaps
        path = [100.0]
        for i in range(start_chart + 1, n_dates):
            r = d_daily[i] if i < len(d_daily) else None
            path.append(path[-1] * math.exp(float(r)) if finite(r) else path[-1])
        direction_paths[did] = path if len(path) == 60 else [100.0] * 60

    # ---------- Per-stock dashboard records ----------
    stocks = []
    for c in sorted(candidate_set):
        did = primary[c]
        d = dir_by_id[did]
        spec = dir_specs[did]
        nm = str(names[c].get("name") or c)
        market = names[c].get("market") or ""
        m = metrics_by_dir[did].get(c, {})
        sc = scores_by_dir[did].get(c, {})
        e = self_risk[c]
        f = fundamentals.get(c, {})
        nd = news_by_code.get(c, {})
        s = series[c]

        # --- A: public-information validation, not in the composite ---
        prod = product_purity(mainbz_by_code.get(c, []), spec)
        a3ev = a3_evidence(announcements.get(c, []), spec, cutoff)
        indicators = {}
        if prod and not prod["unverified"]:
            indicators["A1"] = indicator(
                score=prod["purity"] * 100.0, value=prod["purity"],
                display=fpct(prod["purity"] * 100.0, 1), status="proxy",
                note=f"基于{prod['end']}产品分项公开披露；按方向关键词映射，仅作初筛，不等同于利润/订单弹性。",
                sub=[sub_item(x["label"], x["sales"], f"收入 {x['sales'] / 1e8:.2f}亿元 · {x['tier']}") for x in prod["matched"][:5]])
            indicators["A2"] = indicator(
                score=prod["position"] * 100.0, value=prod["position"], display=prod["positionLabel"], status="proxy",
                note="仅根据产品分项关键词分级：核心/专用标签给关键环节，一般标签给一般配套；未自动授予“卡位不可替代”，需研究复核。",
                sub=[sub_item(x["label"], x["pos"], x["tier"]) for x in prod["matched"][:4]])
        else:
            reason = "未匹配到方向产品标签" if prod and prod.get("unverified") else "无可用产品分项披露"
            indicators["A1"] = indicator(display="未验证", status="missing", note=f"{reason}；不因名称含概念词给高纯度。")
            indicators["A2"] = indicator(display="待研究", status="missing", note=f"{reason}；无法判断时不强判产业链地位。")
        if a3ev:
            best_level = max(x["level"] for x in a3ev)
            indicators["A3"] = indicator(
                score=best_level * 100.0, value=best_level, display=f"证据等级 {best_level:.2f}", status="proxy",
                note=f"近90自然日有{len(a3ev)}条方向相关公告；取最高证据等级。仅为公告标题初筛。",
                evidence=a3ev[:5])
        else:
            indicators["A3"] = indicator(display="忽略（无近期证据）", status="ignored",
                                         note="近90自然日未筛到方向相关的订单/合同/注册/认证/投产等公开证据；不记0、不扣分、不阻断。")

        # --- B indicators ---
        b1sub = [sub_item(f"超额收益{h}日", m.get(f"excess_{h}"), fpct((m.get(f"excess_{h}") or 0) * 100, 2, True)) for h in (3, 5, 10, 20)]
        indicators["B1"] = indicator(sc.get("B1"), None, "方向内超额收益分位", "scored" if sc.get("B1") is not None else "missing",
                                     "3/5/10/20日相对方向其余成员的超额收益；各窗口方向内百分位等权。", b1sub)
        indicators["B2"] = indicator(sc.get("B2"), None, f"上涨捕获 {m.get('b2_lup', 0):.2f} · 领先相关 {fnum(m.get('b2_llag'), 2)}" if m.get("b2_lup") is not None else "—",
                                     "scored" if sc.get("B2") is not None else "missing", "10日方向上涨日收益分位与领先滞后Spearman相关；相关不等于因果。",
                                     [sub_item("Lup 上涨日收益分位", m.get("b2_lup"), fnum((m.get("b2_lup") or 0) * 100, 1)), sub_item("Llag 领先滞后相关", m.get("b2_llag"), fnum(m.get("b2_llag"), 3))])
        indicators["B3"] = indicator(sc.get("B3"), m.get("b3_def"), fpct((m.get("b3_def") or 0) * 100, 2, True) if m.get("b3_def") is not None else "—",
                                     "scored" if sc.get("B3") is not None else "missing", "最近20日方向下跌日，相对其余成员的平均超额；至少4个下跌日。")
        b4_events = m.get("b4_episodes") or []
        indicators["B4"] = indicator(sc.get("B4"), m.get("b4_speed"), f"修复速度 {fnum(m.get('b4_speed'), 3)} · {m.get('b4_events', 0)}次回撤事件" if m.get("b4_speed") is not None else "无方向回撤事件",
                                     "scored" if sc.get("B4") is not None else "not_applicable",
                                     "最近60日方向累计路径中≥3%对数回撤；按回撤深度加权，衡量自身价格回到事件前自身高点的速度。",
                                     [sub_item("回撤幅度", x["depth"], f"自 {x['peak']} 至 {x['trough']} · {x['depth'] * 100:.1f}%") for x in b4_events[:4]])
        indicators["B5"] = indicator(sc.get("B5"), None, f"ER10 {fnum(m.get('er_10'), 3)} · ER20 {fnum(m.get('er_20'), 3)}",
                                     "scored" if sc.get("B5") is not None else "missing", "signed efficiency ratio = 区间收益 / 区间绝对路径长度；10/20日方向内分位等权。",
                                     [sub_item("ER10", m.get("er_10"), fnum(m.get("er_10"), 3)), sub_item("ER20", m.get("er_20"), fnum(m.get("er_20"), 3))])
        indicators["B6"] = indicator(sc.get("B6"), m.get("b6_vp"), f"20日量价秩相关 {fnum(m.get('b6_vp'), 3)}",
                                     "scored" if sc.get("B6") is not None else "missing", "20日收益与成交额对数Spearman相关，至少15个有效配对。")
        adv_yi = m["adv_med"] / 100000.0 if m.get("adv_med") is not None else None
        indicators["B7"] = indicator(sc.get("B7"), m.get("adv_med"), f"20日成交额中位数 {adv_yi:.2f}亿元" if adv_yi is not None else "—",
                                     "scored" if sc.get("B7") is not None else "missing", "成交额中位数取对数后的方向内分位；容量约束另见E4，不把容量不足当强势。",
                                     [sub_item("ADVmed20", m.get("adv_med"), f"{adv_yi:.2f}亿元" if adv_yi is not None else "—")] if adv_yi is not None else None)
        indicators["B8"] = indicator(sc.get("B8"), m.get("b8_fbar"), f"5日净额比均值 {fpct((m.get('b8_fbar') or 0) * 100, 2, True)} · 正流入 {m.get('b8_fpos', 0) * 100:.0f}%" if m.get("b8_fbar") is not None else "—",
                                     "scored" if sc.get("B8") is not None else "missing", "大单净额/成交额：5日均值与为正天数占比；资金单位已统一为元后计算；至少4日。",
                                     [sub_item("Fbar", m.get("b8_fbar"), fpct((m.get("b8_fbar") or 0) * 100, 2, True) if m.get("b8_fbar") is not None else "—"), sub_item("Fpos", m.get("b8_fpos"), fpct((m.get("b8_fpos") or 0) * 100, 0) if m.get("b8_fpos") is not None else "—")])
        b9_valid = m.get("b9_event")
        indicators["B9"] = indicator(sc.get("B9"), None,
                                     (f"5日涨停 {m.get('b9_k5', 0)}次 · 最高连板 {m.get('b9_h20', 0)} · 炸板率 {m.get('b9_fr5', 0) * 100:.0f}%" if b9_valid else "近20日无涨停/炸板事件（不评分）"),
                                     "scored" if sc.get("B9") is not None else "not_applicable",
                                     "仅在近20日有涨停或炸板事件时评分；无事件不记0。子项为5日涨停数、20日最高连板、过去10日涨停次日开盘溢价、5日炸板率。",
                                     [sub_item("K5 涨停数", m.get("b9_k5"), str(m.get("b9_k5", 0))), sub_item("H20 最高连板", m.get("b9_h20"), str(m.get("b9_h20", 0))), sub_item("Popen 次日开盘溢价", m.get("b9_popen"), fpct((m.get("b9_popen") or 0) * 100, 2, True) if m.get("b9_popen") is not None else "无样本"), sub_item("FR5 炸板率", m.get("b9_fr5"), fpct((m.get("b9_fr5") or 0) * 100, 0) if m.get("b9_fr5") is not None else "—")])
        b10_valid = m.get("b10_event")
        b10_bt_text = (fpct((m.get("b10_bt_prem") or 0) * 100, 2, True) if m.get("b10_bt_prem") is not None else "无大宗")
        indicators["B10"] = indicator(sc.get("B10"), None,
                                      (f"龙虎榜 {m.get('b10_lhb_days', 0)}日 · 机构净买/成交额 {fpct((m.get('b10_inst_net') or 0) * 100, 2, True)} · 大宗溢价 {b10_bt_text}" if b10_valid else "近20日无龙虎榜/大宗交易事件（不评分）"),
                                      "scored" if sc.get("B10") is not None else "not_applicable",
                                      "仅事件样本评分；同日龙虎榜多条原因取成交额最大一行；机构席位先去除完全相同重复行，再按“机构专用”汇总；无大宗交易不影响龙虎榜子项。",
                                      [sub_item("龙虎榜净额/20日成交额", m.get("b10_lhb_net"), fpct((m.get("b10_lhb_net") or 0) * 100, 2, True) if m.get("b10_lhb_net") is not None else "不适用"), sub_item("机构席位净买/20日成交额", m.get("b10_inst_net"), fpct((m.get("b10_inst_net") or 0) * 100, 2, True) if m.get("b10_inst_net") is not None else "不适用"), sub_item("大宗加权溢价", m.get("b10_bt_prem"), fpct((m.get("b10_bt_prem") or 0) * 100, 2, True) if m.get("b10_bt_prem") is not None else "无大宗"), sub_item("上榜频率", m.get("b10_lhb_freq"), fpct((m.get("b10_lhb_freq") or 0) * 100, 0) if m.get("b10_lhb_freq") is not None else "不适用")])
        indicators["B11"] = indicator(sc.get("B11"), m.get("b11_cs"), f"成本85/15价差 ln={fnum(m.get('b11_cs'), 3)} · 获利盘 {fpct(m.get('b11_winner'), 1) if m.get('b11_winner') is not None else '—'}",
                                      "scored" if sc.get("B11") is not None else "missing", "成本85%与15%分位价差越小，筹码越集中、得分越高。winner_rate与价格/成本均值为非单调背景，不并入正向分。",
                                      [sub_item("收益盘winner_rate", m.get("b11_winner"), fpct(m.get("b11_winner"), 1) if m.get("b11_winner") is not None else "—"), sub_item("成本均值", m.get("b11_weight_avg"), fnum(m.get("b11_weight_avg"), 2))])

        # --- C indicators ---
        c1 = f.get("C1") or {}
        c1q, c1m = c1.get("q", {}), c1.get("metrics", {})
        c1sub = [sub_item(lbl, c1m.get(key), (fpct((c1m.get(key) or 0) * 100, 2, True) + f" · 分位 {c1q.get(key, {}).get('q', 0) * 100:.0f}") if c1m.get(key) is not None else "缺失")
                 for key, lbl in (("grev", "营收同比"), ("gnp", "扣非净利同比"), ("dgrev", "营收同比环比变化"), ("dgnp", "扣非同比环比变化"))]
        indicators["C1"] = indicator(c1.get("score"), None,
                                     f"营收 {fpct((c1m.get('grev') or 0) * 100, 1, True) if c1m.get('grev') is not None else '—'} · 扣非 {fpct((c1m.get('gnp') or 0) * 100, 1, True) if c1m.get('gnp') is not None else '—'}",
                                     "scored" if c1.get("score") is not None else "missing", f"最新报告 {c1.get('end') or '—'}；至少2/4个子项可用。同申万一级×同报告期百分位，样本不足时用同报告期全市场并标注。", c1sub)
        c2info = f.get("C2", {}).get("info")
        c2score = f.get("C2", {}).get("score")
        indicators["C2"] = indicator(c2score, c2info.get("growth") if c2info else None,
                                     (f"{c2info['source']} · {c2info.get('type') or ''} · 同比 {fpct(c2info['growth'] * 100, 2, True)}" if c2info else "无可用预告/快报"),
                                     "scored" if c2score is not None else "missing", "取最新公告日的预告或快报，同日优先快报；预告取区间中值，快报同比用去年同期净利润计算（仅上年同期>0）。同行业×同报告期百分位。",
                                     [sub_item("增速", c2info.get("growth"), fpct(c2info["growth"] * 100, 2, True)), sub_item("预测期", None, c2info.get("end") or "—")] if c2info else None)
        c3 = f.get("C3") or {}
        c3q, c3m = c3.get("q", {}), c3.get("metrics", {})
        c3sub = [sub_item(lbl, c3m.get(key), (f"值 {fnum(c3m.get(key), 3)} · 分位 {c3q.get(key, {}).get('q', 0) * 100:.0f}") if c3m.get(key) is not None else "缺失")
                 for key, lbl in (("cashconv", "经营现金流/净利润"), ("gmdelta", "毛利率同比变化(pct)"), ("roedelta", "ROE同比变化(pct)"), ("dedt_ratio", "扣非净利占比（即1−非经常项占比）"))]
        indicators["C3"] = indicator(c3.get("score"), None, f"现金流/净利 {fnum(c3m.get('cashconv'), 2)} · 毛利率同比 {fnum(c3m.get('gmdelta'), 2)}pct · ROE同比 {fnum(c3m.get('roedelta'), 2)}pct",
                                     "scored" if c3.get("score") is not None else "missing", f"最新报告 {c3.get('end') or '—'}；至少2/4个子项可用；亏损时现金流与扣非占比子项缺失，不补0。", c3sub)
        c4 = f.get("C4") or {}
        c4q, c4raw = c4.get("q", {}), c4.get("raw", {})
        c4sub = [sub_item(lbl, c4raw.get(key), (f"值 {fpct((c4raw.get(key) or 0) * 100, 2)} · 分位 {c4q.get(mk, {}).get('q', 0) * 100:.0f}") if c4raw.get(key) is not None else "缺失")
                 for key, mk, lbl in (("lev", "lev_safe", "资产负债率"), ("gw_ratio", "gw_safe", "商誉/权益"), ("recv_ratio", "recv_safe", "应收账款/营收"), ("inv_ratio", "inv_safe", "存货/营收"), ("cashcov", "cashcov", "经营现金流/流动负债"))]
        indicators["C4"] = indicator(c4.get("score"), None, f"负债率 {fpct((c4raw.get('lev') or 0) * 100, 1)} · 商誉/权益 {fpct((c4raw.get('gw_ratio') or 0) * 100, 1)} · 现金覆盖 {fnum(c4raw.get('cashcov'), 2)}",
                                     "scored" if c4.get("score") is not None else "missing", f"最新报告 {c4.get('end') or '—'}；安全方向百分位（低负债/低商誉/低应收/低存货/高现金覆盖）；至少2/5项可用。银行保险等特殊口径未单列。", c4sub)
        c5 = f.get("C5") or {}
        indicators["C5"] = indicator(c5.get("score"), c5.get("overprice"),
                                     f"PE历史分位 {fpct((c5.get('vpe') or 0) * 100, 0) if c5.get('vpe') is not None else '不适用'} · PB行业分位 {fpct((c5.get('vpb') or 0) * 100, 0) if c5.get('vpb') is not None else '不适用'}",
                                     "scored" if c5.get("score") is not None else "missing", "PE_TTM仅取>0的历史250日（至少60个有效值），PB取同申万一级行业当日（不足20只回退全市场）。数值越高越贵；综合分已反向，分数越高=估值越不透支。",
                                     [sub_item("PE_TTM", c5.get("pe"), fnum(c5.get("pe"), 2)), sub_item("PB", c5.get("pb"), fnum(c5.get("pb"), 2)), sub_item("估值透支均值", c5.get("overprice"), fpct((c5.get("overprice") or 0) * 100, 1) if c5.get("overprice") is not None else "—")])
        c6info = f.get("C6", {}).get("info")
        c6score = f.get("C6", {}).get("score")
        indicators["C6"] = indicator(c6score, c6info.get("growth") if c6info else None,
                                     (f"{c6info['quarter']} · EPS中值 {fnum(c6info.get('eps_prev'), 3)}→{fnum(c6info.get('eps_now'), 3)} · 修正 {fpct(c6info['growth'] * 100, 2, True)}" if c6info else "覆盖不足（未计分）"),
                                     "scored" if c6score is not None else "missing", "当前30日与前30日同一预测期EPS中位数变化，两个窗口各至少2份有效预测且前值>0；同行业×预测财年百分位，覆盖不足不回退中性。无覆盖≠负面。",
                                     [sub_item("覆盖数（当前/前窗）", None, f"{c6info.get('count_now')} / {c6info.get('count_prev')}")] if c6info else None)

        # --- D indicators (independent reference layer) ---
        d1, d2p, d2n, d4 = nd.get("D1", 0.0), nd.get("D2pos", 0.0), nd.get("D2neg", 0.0), nd.get("D4", 0.0)
        latest = nd.get("latestEvent")
        indicators["D1"] = indicator(None, d1, fnum(d1, 3, True), "info", "7日事件净冲击；新闻独立参考，不计入综合分、不回测、不归档。")
        indicators["D2"] = indicator(None, None, f"正向 +{d2p:.3f} / 负向 {d2n:.3f}", "info", "正负冲击分别汇总；净值为正不代表没有重大利空。")
        indicators["D3"] = indicator(None, nd.get("D3"), (f"{fnum(nd.get('D3'), 3, True)} · {latest['title']}" if latest else "近2个可见交易日无新增重大事件"), "info" if latest else "not_applicable",
                                     "最近2个可见交易日中绝对冲击最大的新增事件；盘前新增按下一可见交易日处理。")
        indicators["D4"] = indicator(None, d4, f"关注度 {fnum(d4, 2)} · {nd.get('eventCount', 0)}个事件 / {nd.get('articles', 0)}篇文章", "info", "事件提及量按关联性与时间衰减加权，log1p压缩；不带情绪方向，高关注可为负。")
        indicators["D5"] = indicator(None, 1 if nd.get("D5") else 0, "命中硬负面" if nd.get("D5") else "近7日未命中", "fail" if nd.get("D5") else "info",
                                     "仅基于当前可用来源的公告标题与直接提及公司的新闻；未覆盖≠无风险，需回看原始公告。",
                                     evidence=[{"title": ev["title"], "date": ev["date"], "url": ev.get("url"), "source": ev.get("source")} for ev in nd.get("events", []) if ev.get("hard")][:5])

        # --- Gates E4/E5 ---
        list_date = str(names[c].get("list_date") or "")
        listed_days = sum(1 for d0 in dates if d0 >= list_date) if list_date else len(dates)
        adv_med = m.get("adv_med")
        adv_yi2 = adv_med / 100000.0 if adv_med is not None else None
        free_share_last = s["free_share"][-1]
        close_last = s["close"][-1]
        ffmc_yi = float(free_share_last * close_last / 10000.0) if finite(free_share_last) and finite(close_last) and free_share_last > 0 and close_last > 0 else None
        suspended = not (finite(close_last) and finite(s["amount"][-1]) and s["amount"][-1] > 0)
        latest_limits = limit_events.get(c, {}).get(asof, [])
        limit_streak = any(str(x.get("limit")) in ("U", "D") and (safe_float(x.get("limit_times")) or 0) >= 2 for x in latest_limits)
        e4_reasons = []
        if adv_yi2 is None:
            e4_reasons.append("ADV中位数缺失")
        elif adv_yi2 < DEFAULT_GATES["minAdv"]:
            e4_reasons.append(f"ADV中位 {adv_yi2:.2f}亿元 < {DEFAULT_GATES['minAdv']:.2f}亿元")
        if ffmc_yi is None:
            e4_reasons.append("自由流通市值缺失")
        elif ffmc_yi < DEFAULT_GATES["minFfmc"]:
            e4_reasons.append(f"自由流通市值 {ffmc_yi:.1f}亿元 < {DEFAULT_GATES['minFfmc']:.0f}亿元")
        if listed_days < DEFAULT_GATES["minListed"]:
            e4_reasons.append(f"上市 {listed_days} 交易日 < {DEFAULT_GATES['minListed']}")
        if suspended:
            e4_reasons.append("当前停牌/无有效成交")
        if limit_streak:
            e4_reasons.append("当前连续涨跌停（≥2板），存在不可成交风险")
        e4_pass = not e4_reasons

        e5_reasons, e5_evidence = [], []
        if "ST" in nm.upper() or "退" in nm:
            e5_reasons.append("ST/*ST/退市风险名称")
        audit = latest_audit((raw.get("finance", {}).get("audit") or {}).get(c) or [], asof)
        audit_result = audit.get("audit_result") if audit else None
        audit_nonstandard = audit_is_nonstandard(audit_result)
        if audit_nonstandard:
            e5_reasons.append(f"非标审计：{audit_result}")
            e5_evidence.append({"title": f"审计意见：{audit_result}", "date": audit.get("ann_date"), "url": None, "source": "Tushare fina_audit"})
        gov_ev = governance_evidence(announcements.get(c, []), cutoff)
        if gov_ev:
            e5_reasons.append("近90日治理/监管硬负面公告")
            e5_evidence.extend(gov_ev[:4])
        d_hard_events = [ev for ev in nd.get("events", []) if ev.get("hard")]
        if d_hard_events and not gov_ev:
            e5_reasons.append("近7日新闻层负面硬事件")
            e5_evidence.extend({"title": ev["title"], "date": ev["date"], "url": ev.get("url"), "source": ev.get("source")} for ev in d_hard_events[:3])
        e5_pass = not e5_reasons
        hard_pass = e4_pass and e5_pass
        gates = {
            "e4Pass": e4_pass, "e4Reasons": e4_reasons, "e5Pass": e5_pass, "e5Reasons": e5_reasons,
            "hardPass": hard_pass, "e4Lock": bool(suspended or limit_streak), "e4LockReasons": [r for r in e4_reasons if "封板" in r or "停牌" in r],
            "listedDays": listed_days, "advYi": pct_round(adv_yi2, 4), "ffmcYi": pct_round(ffmc_yi, 2),
            "suspended": suspended, "limitStreak": limit_streak,
            "st": "ST" in nm.upper() or "退" in nm,
            "auditResult": audit_result, "auditDate": audit.get("ann_date") if audit else None,
            "auditNonstandard": audit_nonstandard,
            "governanceEvidence": e5_evidence[:6],
        }
        indicators["E4"] = indicator(None, 1 if e4_pass else 0, "通过" if e4_pass else "不通过", "pass" if e4_pass else "fail",
                                     "；".join(e4_reasons) if e4_reasons else "上市天数、流动性、自由流通市值、停牌与连续封板检查通过。默认阈值可在页面调整（连续封板/停牌为固定锁）。",
                                     [sub_item("上市交易日", listed_days, f"{listed_days}日"), sub_item("ADVmed20", adv_yi2, f"{adv_yi2:.2f}亿元" if adv_yi2 is not None else "—"), sub_item("自由流通市值", ffmc_yi, f"{ffmc_yi:.1f}亿元" if ffmc_yi is not None else "—")])
        indicators["E5"] = indicator(None, 1 if e5_pass else 0, "通过" if e5_pass else "不通过", "pass" if e5_pass else "fail",
                                     "；".join(e5_reasons) if e5_reasons else "名称、最新年度审计意见与近90日治理/监管硬负面公告检查通过。",
                                     evidence=e5_evidence[:6])

        # --- E1-E3 ---
        e1 = e.get("e1")
        e2 = m.get("e2")
        e3 = sc.get("E3")
        indicators["E1"] = indicator(e1 * 100 if e1 is not None else None, e1, f"5日换手均值 {fnum(e.get('to5'), 2)}% · 5日收益 {fpct((e.get('r5') or 0) * 100, 2, True)}",
                                     "scored" if e1 is not None else "missing", "5日换手均值与5日收益在自身近120个交易日历史中的分位（至少60个有效观测）；风险越高越差。",
                                     [sub_item("换手历史分位", e.get("q_to"), fpct((e.get("q_to") or 0) * 100, 0) if e.get("q_to") is not None else "—"), sub_item("5日收益历史分位", e.get("q_r5"), fpct((e.get("q_r5") or 0) * 100, 0) if e.get("q_r5") is not None else "—")])
        indicators["E2"] = indicator(e2 * 100 if e2 is not None else None, e2, f"20日高位 {'是' if e.get('hpos') else '否'} · 量能历史分位 {fpct((e.get('hv') or 0) * 100, 0) if e.get('hv') is not None else '—'} · 上影线 {fpct((e.get('us') or 0) * 100, 1)}",
                                     "scored" if e2 is not None else "missing", "Hpos=当前收盘≥0.95×20日最高；高位时结合历史量能分位×(1−当日收益方向分位)与上影线比例。风险正向。")
        indicators["E3"] = indicator(e3, e.get("sigma20"), f"20日波动率 {fpct((e.get('sigma20') or 0) * 100, 2)} · 20日回撤 {fpct((e.get('dd20') or 0) * 100, 2)}",
                                     "scored" if e3 is not None else "missing", "20日收益样本标准差与20日回撤的方向内分位平均；风险正向。")

        # --- Group scores & coverage ---
        b_ids = [f"B{i}" for i in range(1, 12)]
        c_ids = [f"C{i}" for i in range(1, 7)]
        trend_items = [indicators[k]["score"] for k in ("B1", "B2", "B3", "B4", "B5")]
        flow_items = [indicators[k]["score"] for k in ("B6", "B7", "B8", "B11")]
        sent_applicable = [k for k in ("B9", "B10") if m.get(k.lower() + "_event")]
        sent_items = [indicators[k]["score"] for k in sent_applicable if indicators[k]["score"] is not None]
        fund_items = [indicators[k]["score"] for k in c_ids]
        risk_items = [indicators[k]["score"] for k in ("E1", "E2", "E3")]
        group_scores = {
            "trend": mean_valid(trend_items) if any(v is not None for v in trend_items) else None,
            "flow": mean_valid(flow_items) if any(v is not None for v in flow_items) else None,
            "sentiment": mean_valid(sent_items) if sent_items else None,
            "fundamental": mean_valid(fund_items) if any(v is not None for v in fund_items) else None,
            "risk": mean_valid(risk_items) if any(v is not None for v in risk_items) else None,
        }
        group_cover = {
            "trend": sum(v is not None for v in trend_items) / 5 * 100,
            "flow": sum(v is not None for v in flow_items) / 4 * 100,
            "sentiment": (len(sent_items) / len(sent_applicable) * 100) if sent_applicable else None,
            "fundamental": sum(v is not None for v in fund_items) / 6 * 100,
            "risk": sum(v is not None for v in risk_items) / 3 * 100,
        }
        cov_num = cov_den = 0.0
        for g, cv in group_cover.items():
            if cv is not None:
                cov_num += SCORE_WEIGHTS[g] * cv
                cov_den += SCORE_WEIGHTS[g]
        coverage = cov_num / cov_den if cov_den else None
        score = composite_score(group_scores, SCORE_WEIGHTS)

        # --- A4 role ---
        b1 = indicators["B1"]["score"]
        b2 = indicators["B2"]["score"]
        b7 = indicators["B7"]["score"]
        b9 = indicators["B9"]["score"]
        a1v = indicators["A1"]["score"]
        r5_pct = (s["adj_close"][-1] / s["adj_close"][-6] - 1) * 100 if n_dates > 5 and finite(s["adj_close"][-1]) and finite(s["adj_close"][-6]) and s["adj_close"][-6] > 0 else None
        if not hard_pass:
            role, role_reason = "门槛外/人工复核", "E4或E5硬门槛未通过，先处理可交易性/风险，再看分数。"
        elif b9 is not None and b9 >= 75 and b1 is not None and b1 >= 60:
            role, role_reason = "情绪先锋", "涨停/炸板事件弹性分位≥75，且方向内相对强弱≥60。"
        elif b1 is not None and b1 >= 75 and b7 is not None and b7 >= 55 and b2 is not None and b2 >= 60:
            role, role_reason = "趋势核心/容量中军", "相对强弱≥75、成交容量≥55、领涨性≥60。"
        elif b1 is not None and b1 >= 62:
            role, role_reason = "二线核心", "相对强弱≥62，但未同时满足核心的容量/领涨条件。"
        elif b1 is not None and b1 >= 50 and r5_pct is not None and r5_pct > 0:
            role, role_reason = "补涨", "相对强弱≥50且近5日上涨，但强度尚未达到二线核心阈值。"
        elif a1v is not None and a1v < 8 and b1 is not None and b1 < 50:
            role, role_reason = "跟风/待验证", "产品纯度初筛<8%且相对强弱<50；名称概念暴露不等于真实受益，需验证。"
        else:
            role, role_reason = "待定", "证据或市场行为处于中间区间，等待方向阶段进一步确认。"
        indicators["A4"] = indicator(None, None, role, "info", role_reason + " 角色阈值是原型规则，未回测校准。",
                                     [sub_item("相对强弱B1", b1, fnum(b1, 1)), sub_item("领涨性B2", b2, fnum(b2, 1)), sub_item("容量B7", b7, fnum(b7, 1)), sub_item("事件弹性B9", b9, fnum(b9, 1) if b9 is not None else "无事件")])

        # --- Status ---
        if not hard_pass:
            status = "门槛拦截"
        elif score is not None and score >= 72:
            status = "重点跟踪"
        elif score is not None and score >= 60:
            status = "观察"
        elif score is not None and score >= 48:
            status = "弱信号"
        else:
            status = "低分观察"

        # --- Price and chart context ---
        adjc = s["adj_close"]
        ret5_g = (adjc[-1] / adjc[-6] - 1) * 100 if finite(adjc[-1]) and finite(adjc[-6]) and adjc[-6] > 0 else None
        ret20_g = (adjc[-1] / adjc[-21] - 1) * 100 if n_dates > 20 and finite(adjc[-1]) and finite(adjc[-21]) and adjc[-21] > 0 else None
        ret60_g = (adjc[-1] / adjc[-61] - 1) * 100 if n_dates > 60 and finite(adjc[-1]) and finite(adjc[-61]) and adjc[-61] > 0 else None
        start_adj = adjc[start_chart]
        price_path = [round(100.0 * float(adjc[i]) / float(start_adj), 4) if finite(adjc[i]) and finite(start_adj) and start_adj > 0 else None for i in range(start_chart, n_dates)]
        chart = {"dates": chart_dates, "price": price_path, "peer": [round(x, 4) for x in direction_paths[did]]}

        stock = {
            "code": c, "name": nm, "market": market, "industry": industry.get(c),
            "directionIds": code_dirs[c], "directionId": did, "directionName": dir_names[did],
            "role": role, "status": status, "scores": group_scores, "score": pct_round(score),
            "scoreValid": bool(hard_pass), "coverage": pct_round(coverage, 1),
            "groupCoverage": {k: pct_round(v, 1) for k, v in group_cover.items()},
            "gates": gates, "indicators": indicators,
            "price": {"close": pct_round(s["close"][-1], 2), "ret5": pct_round(ret5_g), "ret20": pct_round(ret20_g), "ret60": pct_round(ret60_g),
                      "advYi": pct_round(adv_yi, 3), "advMed": num_or_none(adv_yi),
                      "ffmcYi": pct_round(ffmc_yi, 2), "listedDays": listed_days},
            "news": {"D1": round(nd.get("D1", 0.0), 4), "D2pos": round(nd.get("D2pos", 0.0), 4), "D2neg": round(nd.get("D2neg", 0.0), 4),
                     "D3": pct_round(nd.get("D3"), 4), "D4": round(nd.get("D4", 0.0), 4), "D5": bool(nd.get("D5")),
                     "eventCount": nd.get("eventCount", 0), "articles": nd.get("articles", 0), "latest": nd.get("latestEvent"),
                     "events": nd.get("events", [])},
            "chart": chart,
            "aEvidence": {"product": prod, "recent": a3ev[:5], "governance": e5_evidence[:6]},
            "source": {"asOf": asof, "financialReport": f.get("C1", {}).get("end") or f.get("C2", {}).get("info", {}).get("end")},
        }
        stocks.append(stock)

    # ---------- Default ranking follows V0.2.1 S5, after hard gates first ----------
    stocks.sort(key=lambda x: (not x["gates"]["hardPass"], -(x["score"] if x["score"] is not None else -1), x["code"]))
    for i, st in enumerate(stocks, 1):
        st["baselineRank"] = i
        st["baselineRankEligible"] = i if st["gates"]["hardPass"] else None

    # ---------- Direction cards ----------
    dir_cards = []
    for d in selected:
        did = d["id"]
        d_stocks = [x for x in stocks if x["directionId"] == did]
        members_all = directions["directionMembers"].get(did, [])
        eligible = [x for x in d_stocks if x["gates"]["hardPass"]]
        valid_scores = [x["score"] for x in d_stocks if x["score"] is not None]
        dir_cards.append({
            "id": did, "name": d["fullName"], "typeLabel": d.get("typeLabel"), "state": d.get("state"),
            "type": d.get("type"), "groupLabel": d.get("groupLabel"),
            "rank": d.get("rank"), "Hot": d.get("Hot"), "DirScore": d.get("DirScore"),
            "components": d.get("components"), "S": d.get("S"), "C": d.get("C"), "nEff": d.get("nEff"),
            "memberCount": len(members_all), "primaryCount": len(d_stocks), "eligibleCount": len(eligible),
            "avgScore": pct_round(mean_valid(valid_scores), 2) if valid_scores else None,
            "topStock": (max(eligible, key=lambda x: x["score"] or -1)["name"] if eligible else None),
            "method": "方向层原型：情绪25% + 资金25% + 集中度25% + 风险安全25%，重叠≥0.5去重，最多5个、不补位。",
        })

    # ---------- Metadata ----------
    catalog = [{"id": i, "name": n, "group": g, "definition": desc} for i, n, g, desc in INDICATOR_CATALOG]
    for row in catalog:
        row["shortGroup"] = row["group"].split(" ")[0]
    eligible_count = sum(1 for x in stocks if x["gates"]["hardPass"])
    payload = {
        "mode": "stock-live", "version": "V0.2.1", "asOf": f"{asof[:4]}-{asof[4:6]}-{asof[6:8]}",
        "generatedAt": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        "title": "个股趋势雷达 · A股短线趋势跟随",
        "meta": {
            "candidateCount": len(stocks), "eligibleCount": eligible_count, "directionCount": len(selected),
            "observationCount": len(dates), "recentDates": dates[-25:], "chartDates": chart_dates,
            "weightsDefault": DEFAULT_WEIGHTS, "scoreWeights": SCORE_WEIGHTS,
            "scoreFormula": "Score=100×Σ(w_g×组内可用项百分位均值)，风险组以减号进入；缺失组剔除后按可用权重重归一，涨跌停/停牌等硬门槛另行标记。",
            "weightsStatus": "原型未校准：趋势40/资金25/情绪15/基本面10/风险10；最终权重需滚动回测后确定。",
            "gatesDefault": DEFAULT_GATES,
            "gatesNote": "E4默认：上市≥60交易日、ADV中位≥0.5亿元、自由流通市值≥20亿元、非停牌、非连续≥2板封板。E5默认：非ST/*ST/退市、最新年报标准无保留审计、近90日无治理/监管硬负面。阈值未回测校准。",
            "roleNote": "角色为原型规则；A1/A2为关键词初筛、A3仅在有近期证据时参考，均不计入综合分。角色阈值待V0.3校准。",
            "directionSelection": {
                "method": directions.get("method"), "candidateWeights": directions.get("candidateWeights"),
                "asOf": directions.get("asOf"), "selected": [{"rank": d["rank"], "name": d["fullName"], "DirScore": pct_round(d["DirScore"], 4)} for d in selected],
            },
            "news": {
                "cutoff": cutoff.isoformat(timespec="seconds"),
                "window7Start": news_meta.get("window7Start"),
                "announcementRows": sum(len(v) for v in announcements.values()),
                "majorNewsRows": news_meta.get("majorNewsRows"), "sources": news_meta.get("sources"),
                "coverageNote": news_meta.get("coverageNote") or "新闻来源覆盖有限，仅作参考。",
                "method": "关联性×情绪档位(重大利好1/相关利好0.5/中性0/相关利空−0.5/重大利空−1)×来源可信度×时间衰减；H=2交易日；同主体同事实去重、单事件封顶±1。D1不计入综合分，不做滚动回测，不做历史归档。",
                "limitations": "公告来源为巨潮资讯（公司直接公告、来源可信度A）；新闻来源仅Tushare major_news当前可见源。只匹配公司直接主体（关联性1.0），未把泛行业新闻分配给全部成份股。D5和E5基于标题关键词，不等同于完整正文/监管数据库审查。",
            },
            "indicatorCatalog": catalog,
            "dataStatus": {
                "stockRawGeneratedAt": raw["meta"].get("generatedAt"), "stockRawStats": raw["meta"].get("stats"),
                "themeSelection": "行业热点雷达本地快照，数据日期 2026-12-29；方向选择见 directions.json。",
                "scoringUniverse": "161只候选股（5个方向、合并去重）；评分方向取首次入选（排名最高）方向；秦川机床同时属于机器人执行器与化债(AMC)，去重后按机器人执行器主方向评分，但在两方向成员关系中均保留。",
                "pit": "财务行按ann_date≤asof与报告期取最新修订；C2快报同比使用上年同期income净利润；C6研报按report_date窗口；分析师覆盖不足不回退中性。",
                "limits": [
                    "B4等方向路径使用当前方向成员回看历史，存在成员漂移/幸存者偏差；概念成分仅保留近期25日快照，方向选择沿用行业雷达口径。",
                    "A1/A2由fina_mainbz产品分项关键词自动映射，无法分辨低毛利、权益比例与并表口径；未匹配时标未验证，不伪造纯度。",
                    "E4的连续封板为当前连续涨停/跌停≥2板代理；E5覆盖面受公告标题和当前新闻来源限制，未覆盖不等于无风险。",
                    "C6若预测期分散或财年口径不同，仅取覆盖足够且离当前最近的预测期；无覆盖可能降低覆盖率。",
                    "B9/B10在无事件时不评分且不扣分；事件样本数量随方向变化，小样本百分位需谨慎。",
                    "行业雷达V1.1既有评分仍沿用原口径，未因V0.2.1的对数收益数据处理而整体重算；本页市场行为B项使用复权对数收益。",
                ],
            },
            "technical": {"rawPath": str(args.raw), "newsPath": str(args.news), "directionsPath": str(args.directions)},
        },
        "directions": dir_cards,
        "stocks": stocks,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    print(f"[compute] wrote {args.out} size={args.out.stat().st_size / 1024 / 1024:.2f}MB stocks={len(stocks)} eligible={eligible_count} directions={len(selected)}", flush=True)
    print("[compute] direction counts:", [(d["name"], d["memberCount"], d["eligibleCount"]) for d in dir_cards], flush=True)
    print("[compute] baseline top10:", [(x["baselineRank"], x["code"], x["name"], x["role"], x["score"]) for x in stocks[:10]], flush=True)
    print("[compute] hard gate failures:", [(x["code"], x["name"], x["gates"]["e4Reasons"], x["gates"]["e5Reasons"]) for x in stocks if not x["gates"]["hardPass"]], flush=True)


if __name__ == "__main__":
    main()
