const DATA = JSON.parse(document.getElementById("initial-data").textContent);
const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
const safeUrl = (value) => {
  try {
    const u = new URL(String(value || ""), window.location.origin);
    return ["http:", "https:"].includes(u.protocol) ? u.href : "";
  } catch {
    return "";
  }
};
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const finite = (v) => typeof v === "number" && Number.isFinite(v);
const fmt = (v, digits = 1, signed = false) => {
  if (!finite(v)) return "—";
  return signed ? `${v > 0 ? "+" : ""}${v.toFixed(digits)}` : v.toFixed(digits);
};
const pct = (v, digits = 1, signed = false) => {
  if (!finite(v)) return "—";
  return `${v > 0 && signed ? "+" : ""}${v.toFixed(digits)}%`;
};
const toneClass = (value, good = 55, hot = 75) => value == null ? "tone-neutral" : value >= hot ? "tone-hot" : value >= good ? "tone-warm" : "tone-cool";
const signedClass = (v) => !finite(v) || Math.abs(v) < 1e-9 ? "tone-neutral" : v > 0 ? "tone-hot" : "tone-cool";

const DIR_COLORS = ["#5ee7d4", "#7fa9ff", "#ffb45c", "#b79cff", "#ff7b91"];
const dirColor = new Map(DATA.directions.map((d, i) => [d.id, DIR_COLORS[i % DIR_COLORS.length]]));
const dirById = new Map(DATA.directions.map((d) => [d.id, d]));
const stockByCode = new Map(DATA.stocks.map((s) => [s.code, s]));
const catalog = new Map(DATA.meta.indicatorCatalog.map((c) => [c.id, c]));
const ROLE_COLORS = {
  "趋势核心/容量中军": "#ffb45c",
  "二线核心": "#7fa9ff",
  "情绪先锋": "#ff7b91",
  "补涨": "#b79cff",
  "跟风/待验证": "#8da1bf",
  "待定": "#6f809c",
  "门槛外/人工复核": "#596a84",
};
const WEIGHT_GROUPS = {
  trend: { label: "趋势领导", en: "B1–B5", color: "#5ee7d4", hint: "相对强弱、领涨、抗跌、修复、趋势效率" },
  flow: { label: "量价资金", en: "B6/B7/B8/B11", color: "#7fa9ff", hint: "量价、成交容量、大单资金、筹码集中" },
  sentiment: { label: "短线情绪", en: "B9–B10", color: "#ffb45c", hint: "涨停/炸板弹性与龙虎榜事件;无事件不评分" },
  fundamental: { label: "基本面验证", en: "C1–C6", color: "#b79cff", hint: "低权重验证增长、质量、安全与预期;C5估值反向" },
  risk: { label: "风险强度", en: "E1–E3", color: "#ff7b91", hint: "越高越差,按减号进入综合分" },
};
const WEIGHT_PRESETS = [
  { name: "趋势优先", weights: { trend: 55, flow: 20, sentiment: 15, fundamental: 5, risk: 5 } },
  { name: "资金优先", weights: { trend: 25, flow: 45, sentiment: 15, fundamental: 10, risk: 5 } },
  { name: "均衡原型", weights: { trend: 40, flow: 25, sentiment: 15, fundamental: 10, risk: 10 } },
  { name: "风险优先", weights: { trend: 30, flow: 20, sentiment: 10, fundamental: 10, risk: 30 } },
];
const SORT_OPTIONS = [
  ["score", "综合分"], ["trend", "趋势领导"], ["flow", "量价资金"], ["sentiment", "短线情绪"],
  ["fundamental", "基本面"], ["risk", "风险强度(低到高)"], ["coverage", "数据覆盖"], ["news", "新闻D1"],
];
const CATEGORIES = {
  A: { name: "方向归属与角色", en: "DIRECTION & ROLE", color: "#b79cff", scoreNote: "公开信息初筛 · 不计入综合分" },
  B: { name: "市场行为", en: "MARKET BEHAVIOUR", color: "#5ee7d4", scoreNote: "趋势 / 量价资金 / 短线情绪" },
  C: { name: "基本面验证", en: "FUNDAMENTAL CHECK", color: "#7fa9ff", scoreNote: "低权重 · 不等待长期兑现" },
  D: { name: "事件新闻参考", en: "EVENT PULSE", color: "#ffb45c", scoreNote: "独立参考 · 不进综合分" },
  E: { name: "风险与硬约束", en: "RISK & GATES", color: "#ff7b91", scoreNote: "E1–E3软风险 · E4/E5硬门槛" },
};
const STATUS_LABEL = {
  scored: "已计分", proxy: "初筛", missing: "数据缺失", not_applicable: "不适用", ignored: "忽略",
  info: "参考", pass: "通过", fail: "未通过",
};
const GATE_CONTROLS = [
  { key: "minAdv", label: "ADV中位≥", unit: "亿", min: 0, max: 10, step: 0.05, hint: "20日成交额中位数" },
  { key: "minFfmc", label: "自由流通市值≥", unit: "亿", min: 0, max: 200, step: 5, hint: "自由流通股本×收盘价" },
  { key: "minListed", label: "上市≥", unit: "交易日", min: 0, max: 260, step: 10, hint: "按样本内交易日计" },
  { key: "minTotal", label: "综合分≥", unit: "", min: 0, max: 100, step: 1, hint: "展示筛选,不改硬门槛" },
  { key: "minTrend", label: "趋势分≥", unit: "", min: 0, max: 100, step: 1, hint: "展示筛选" },
  { key: "maxRisk", label: "风险强度≤", unit: "", min: 0, max: 100, step: 5, hint: "展示筛选" },
  { key: "minCoverage", label: "覆盖率≥", unit: "%", min: 0, max: 100, step: 5, hint: "展示筛选" },
];

const state = {
  weights: { ...DATA.meta.weightsDefault },
  gates: { ...DATA.meta.gatesDefault },
  direction: "all",
  search: "",
  role: "all",
  sort: "score",
  sortDir: "desc",
  hardOnly: false,
  selected: (DATA.stocks.find((s) => s.gates.hardPass) || DATA.stocks[0]).code,
  indicatorGroup: "ALL",
  axisX: "trend",
  axisY: "flow",
  matrixColor: "direction",
};
let chartState = null;
let toastTimer = null;
function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => el.classList.remove("show"), 2300);
}

function computeScore(stock) {
  let num = 0;
  let den = 0;
  for (const [group, weight] of Object.entries(state.weights)) {
    const value = stock.scores?.[group];
    if (!finite(value)) continue;
    const w = Math.max(0, Number(weight) || 0);
    den += w;
    num += group === "risk" ? -w * value : w * value;
  }
  return den > 0 ? clamp(num / den, 0, 100) : null;
}

function gateInfo(stock) {
  const g = stock.gates;
  const t = state.gates;
  const e4Reasons = [];
  if (!finite(g.advYi)) e4Reasons.push("ADV中位数缺失");
  else if (g.advYi < t.minAdv) e4Reasons.push(`ADV中位 ${g.advYi.toFixed(2)}亿元 < ${Number(t.minAdv).toFixed(2)}亿元`);
  if (!finite(g.ffmcYi)) e4Reasons.push("自由流通市值缺失");
  else if (g.ffmcYi < t.minFfmc) e4Reasons.push(`自由流通市值 ${g.ffmcYi.toFixed(1)}亿元 < ${Number(t.minFfmc).toFixed(0)}亿元`);
  if (g.listedDays < t.minListed) e4Reasons.push(`上市 ${g.listedDays} 交易日 < ${t.minListed}`);
  if (g.suspended) e4Reasons.push("当前停牌/无有效成交");
  if (g.limitStreak) e4Reasons.push("当前连续涨跌停(≥2板),存在不可成交风险");
  const e4Pass = e4Reasons.length === 0;
  const e5Pass = Boolean(g.e5Pass);
  return { e4Pass, e5Pass, hardPass: e4Pass && e5Pass, e4Reasons, e5Reasons: g.e5Reasons || [] };
}

function sortValue(row, key) {
  if (key === "score") return row.score;
  if (key === "coverage") return row.stock.coverage;
  if (key === "news") return row.stock.news?.D1;
  return row.stock.scores?.[key] ?? null;
}

function computeView() {
  const search = state.search.trim().toLowerCase();
  const rows = [];
  for (const stock of DATA.stocks) {
    const score = computeScore(stock);
    const gate = gateInfo(stock);
    if (state.direction !== "all" && !stock.directionIds.includes(state.direction)) continue;
    if (state.role !== "all" && stock.role !== state.role) continue;
    if (state.hardOnly && !gate.hardPass) continue;
    if (search) {
      const hay = `${stock.code} ${stock.name} ${stock.directionName} ${stock.role} ${stock.status} ${stock.industry || ""}`.toLowerCase();
      if (!hay.includes(search)) continue;
    }
    if (state.gates.minTotal > 0 && (score == null || score < state.gates.minTotal)) continue;
    if (state.gates.minTrend > 0 && (stock.scores?.trend == null || stock.scores.trend < state.gates.minTrend)) continue;
    if (state.gates.maxRisk < 100 && (stock.scores?.risk == null || stock.scores.risk > state.gates.maxRisk)) continue;
    if (state.gates.minCoverage > 0 && (stock.coverage == null || stock.coverage < state.gates.minCoverage)) continue;
    rows.push({ stock, score, gate, rank: null });
  }
  rows.sort((a, b) => {
    if (a.gate.hardPass !== b.gate.hardPass) return a.gate.hardPass ? -1 : 1;
    const va = sortValue(a, state.sort);
    const vb = sortValue(b, state.sort);
    if (!finite(va) && !finite(vb)) return (b.score ?? -1) - (a.score ?? -1) || a.stock.code.localeCompare(b.stock.code);
    if (!finite(va)) return 1;
    if (!finite(vb)) return -1;
    if (va !== vb) return state.sortDir === "asc" ? va - vb : vb - va;
    return (b.score ?? -1) - (a.score ?? -1) || a.stock.code.localeCompare(b.stock.code);
  });
  let rank = 0;
  for (const row of rows) if (row.gate.hardPass) row.rank = ++rank;
  return { rows, total: DATA.stocks.length, eligibleCount: rows.filter((r) => r.gate.hardPass).length };
}

function effectiveWeights() {
  const entries = Object.entries(state.weights).map(([k, v]) => [k, Math.max(0, Number(v) || 0)]);
  const sum = entries.reduce((a, [, v]) => a + v, 0) || 1;
  return Object.fromEntries(entries.map(([k, v]) => [k, v / sum]));
}

function syncSelected(view, ensure = false) {
  if (ensure && view.rows.length && !view.rows.some((r) => r.stock.code === state.selected)) {
    const best = view.rows.find((r) => r.gate.hardPass) || view.rows[0];
    state.selected = best.stock.code;
  }
  if (!stockByCode.has(state.selected)) state.selected = (view.rows[0] || { stock: DATA.stocks[0] }).stock.code;
}

function renderStatic() {
  const meta = DATA.meta;
  $("topAsOf").textContent = DATA.asOf;
  $("heroTagPool").textContent = `自动选出 ${meta.directionCount} 个方向 · ${meta.candidateCount} 只完整候选`;
  $("directionCount").textContent = `${meta.directionCount} 个`;
  $("footerMeta").textContent = `数据截至 ${DATA.asOf} · 生成于 ${DATA.generatedAt} · ${DATA.version} · Tushare + 巨潮资讯 + Tushare major_news · 原型未回测校准`;
  const annRows = Number(meta.news?.announcementRows || 0).toLocaleString("zh-CN");
  const majorRows = Number(meta.news?.majorNewsRows || 0).toLocaleString("zh-CN");
  const c2 = DATA.stocks.filter((s) => s.indicators.C2.score != null).length;
  const c6 = DATA.stocks.filter((s) => s.indicators.C6.score != null).length;
  $("dataBannerBody").innerHTML = [
    `行情与市场行为：Tushare日线、复权、daily_basic、资金流、涨跌停、龙虎榜、大宗交易与筹码，截至${DATA.asOf}，161只候选中${DATA.stocks.filter((s) => s.scores.trend != null).length}只有完整趋势数据。`,
    `财务验证：最新PIT报告。C1增长 / C3质量 / C4安全覆盖${DATA.stocks.filter((s) => s.indicators.C1.score != null).length}只；C2业绩预告/快报${c2}只；C6分析师预期${c6}只（覆盖不足不回退中性）。`,
    `公开信息：巨潮资讯${annRows}条公告（过去365天）+ Tushare major_news ${majorRows}条（近7日）；公告用于A3近期证据与E5硬风险，新闻只做事件参考。`,
    `当前新闻来源不是全来源覆盖；A1/A2依赖产品分项关键词初筛，A3无近期证据则忽略；新闻分数D1–D5不进入综合分、不回测、不归档。`,
  ].map((x) => `<div>${esc(x)}</div>`).join("");
  const methodCards = [
    {
      no: "01", title: "方向层：先过滤故事，再找相对位置", tag: "最多5个 · 不补位",
      text: `以最新行业热点雷达的“确认热点 / 观察升温”为候选，结合<b>情绪、资金、集中度、风险安全</b>做原型打分，并在重叠≥0.5时去重。选出 <b>${meta.directionCount} 个方向、${meta.candidateCount} 只合并候选</b>；不因为不足5个而降低标准。`,
      text2: "方向分只决定准入与背景，行业雷达预算分仍沿用V1.1原口径；股票层B项使用复权对数收益重算。",
    },
    {
      no: "02", title: "个股层：市场行为主导，基本面低权重", tag: "风险按减号进入",
      text: "综合分 = 100 × Σ(组权重 × 组内可用指标百分位均值)，其中<b>市场行为（趋势+量价资金+情绪）占原型80%，基本面10%，风险10%且取负</b>。组内只对可用项平均；B9/B10无事件时不记0，直接不适用。",
      text2: "任何权重调整都只在当前页面内存中重算；最终权重、门槛与角色阈值需滚动回测校准。",
    },
    {
      no: "03", title: "证据层：把公开信息与新闻独立放", tag: "A初筛 / D参考",
      text: "A1业务纯度、A2产业链地位由公开产品分项与关键词初筛；A3仅在近90日有合同、订单、注册、认证等证据时使用，<b>无证据忽略、不扣分、不阻断</b>。A4是暂定角色规则。",
      text2: "D新闻层以巨潮公告和Tushare major_news为可用来源，按关联性×情绪×可信度×衰减、事件去重与单事件±1封顶，只作盘前参考。",
    },
  ];
  $("methodGrid").innerHTML = methodCards.map((m) => `<div class="method-card"><div class="method-no">${esc(m.no)}</div><h3>${esc(m.title)}</h3><p>${m.text}</p><p>${esc(m.text2)}</p><span class="method-tag">${esc(m.tag)}</span></div>`).join("");
  const limits = [...(meta.dataStatus?.limits || []), meta.weightsStatus, meta.gatesNote].filter(Boolean);
  $("limitsBody").innerHTML = `<div class="limits-list">${limits.map((x) => `<div class="limit-item">${esc(x)}</div>`).join("")}</div>`;
  $("labNote").innerHTML = `<b>原型公式</b> Score = 100 × Σ(wᵍ × 可用组百分位) ÷ Σ(可用组权重)，风险组带负号。缺失组不补0，剔除后重归一。当前只保存于页面内存，刷新后恢复 <code>${esc(meta.weightsStatus)}</code>。`;
}

function presetActive(weights) {
  return WEIGHT_PRESETS.some((p) => Object.keys(WEIGHT_GROUPS).every((k) => Number(p.weights[k]) === Number(weights[k])));
}

function initControls() {
  $("directionSelect").innerHTML = `<option value="all">全部方向</option>` + DATA.directions.map((d) => `<option value="${esc(d.id)}">${esc(d.name)}</option>`).join("");
  $("roleSelect").innerHTML = `<option value="all">全部角色</option>` + [...new Set(DATA.stocks.map((s) => s.role))].sort().map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("");
  $("sortSelect").innerHTML = SORT_OPTIONS.map(([k, label]) => `<option value="${k}">${esc(label)}</option>`).join("");
  const axisOptions = [["score", "综合分"], ["trend", "趋势领导"], ["flow", "量价资金"], ["sentiment", "短线情绪"], ["fundamental", "基本面"], ["risk", "风险强度"]];
  $("axisX").innerHTML = axisOptions.map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("");
  $("axisY").innerHTML = axisOptions.map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("");
  $("axisX").value = state.axisX;
  $("axisY").value = state.axisY;
  $("weightPresets").innerHTML = WEIGHT_PRESETS.map((p, i) => `<button class="chip-btn preset" type="button" data-preset="${i}">${esc(p.name)} <small>${Object.values(p.weights).join("/")}</small></button>`).join("");
  const weightCards = Object.entries(WEIGHT_GROUPS).map(([key, g]) => `
    <div class="weight-card" style="--c:${g.color}">
      <div class="weight-head"><span>${esc(g.label)}</span><b id="wv-${key}">${state.weights[key]}</b></div>
      <small>${esc(g.en)} · ${esc(g.hint)}</small>
      <input type="range" min="0" max="60" step="5" value="${state.weights[key]}" data-weight="${key}" aria-label="${esc(g.label)}权重" />
      <div class="weight-effective"><span>有效权重</span><b id="we-${key}">—</b></div>
    </div>`).join("");
  $("weightGrid").innerHTML = weightCards;
  $("gateGrid").innerHTML = GATE_CONTROLS.map((g) => `
    <div class="threshold-card">
      <div class="th-top"><span>${esc(g.label)}</span><b id="gv-${g.key}">—</b></div>
      <small>${esc(g.hint)}</small>
      <input type="range" min="${g.min}" max="${g.max}" step="${g.step}" value="${state.gates[g.key]}" data-gate="${g.key}" aria-label="${esc(g.label)}" />
    </div>`).join("");
  syncControls();
}

function gateDisplay(key, value) {
  if (key === "minAdv") return `${Number(value).toFixed(2)}亿`;
  if (key === "minFfmc") return `${Number(value).toFixed(0)}亿`;
  if (key === "minListed") return `${Number(value).toFixed(0)}日`;
  if (key === "minCoverage") return `${Number(value).toFixed(0)}%`;
  return Number(value).toFixed(0);
}

function syncWeightLabels() {
  const eff = effectiveWeights();
  for (const key of Object.keys(WEIGHT_GROUPS)) {
    const raw = $("wv-" + key);
    const e = $("we-" + key);
    if (raw) raw.textContent = state.weights[key];
    if (e) e.textContent = `${(eff[key] * 100).toFixed(1)}%`;
  }
  document.querySelectorAll("#weightPresets [data-preset]").forEach((btn, i) => {
    const preset = WEIGHT_PRESETS[i];
    btn.classList.toggle("active", preset && Object.keys(WEIGHT_GROUPS).every((k) => Number(preset.weights[k]) === Number(state.weights[k])));
  });
}

function syncGateLabels() {
  for (const g of GATE_CONTROLS) {
    const label = $("gv-" + g.key);
    if (label) label.textContent = gateDisplay(g.key, state.gates[g.key]);
  }
}

function syncControls() {
  for (const key of Object.keys(WEIGHT_GROUPS)) {
    const input = document.querySelector(`[data-weight="${key}"]`);
    if (input) input.value = state.weights[key];
  }
  for (const g of GATE_CONTROLS) {
    const input = document.querySelector(`[data-gate="${g.key}"]`);
    if (input) input.value = state.gates[g.key];
  }
  $("directionSelect").value = state.direction;
  $("roleSelect").value = state.role;
  $("sortSelect").value = state.sort;
  $("axisX").value = state.axisX;
  $("axisY").value = state.axisY;
  $("matrixColor").value = state.matrixColor;
  $("hardOnly").checked = state.hardOnly;
  $("searchInput").value = state.search;
  syncWeightLabels();
  syncGateLabels();
}

function renderHero(view) {
  const passCount = DATA.stocks.filter((s) => gateInfo(s).hardPass).length;
  const stats = [
    { label: "完整候选池", value: DATA.meta.candidateCount, small: "5方向合并去重", tone: "#ffb45c" },
    { label: "当前硬门槛通过", value: passCount, small: `共 ${DATA.meta.candidateCount} 只 · 阈值可调`, tone: "#5ee7d4" },
    { label: "自动选出方向", value: DATA.meta.directionCount, small: "不补位", tone: "#7fa9ff" },
    { label: "个股指标", value: 31, small: "A4 + B11 + C6 + D5 + E5", tone: "#b79cff" },
  ];
  $("heroStats").innerHTML = stats.map((s) => `<div class="hero-stat" style="--tone:${s.tone}"><span>${esc(s.label)}</span><strong>${esc(s.value)}</strong><small>${esc(s.small)}</small></div>`).join("");
  const top = view.rows.filter((r) => r.gate.hardPass).sort((a, b) => (b.score ?? -1) - (a.score ?? -1))[0];
  $("heroTopStock").innerHTML = top ? `
    <div class="ht-label">CURRENT TOP · 按当前原型权重</div>
    <div class="ht-main"><div class="ht-name">${esc(top.stock.name)}<small>${esc(top.stock.code)}</small></div><div class="ht-score">${fmt(top.score, 1)}</div></div>
    <div class="ht-meta">${esc(top.stock.directionName)} · ${esc(top.stock.role)} · 覆盖 ${fmt(top.stock.coverage, 0)}% · 风险强度 ${fmt(top.stock.scores.risk, 1)}（越低越好）</div>` : `<div class="ht-label">CURRENT TOP</div><div class="ht-meta" style="margin-top:8px">当前筛选下没有通过硬门槛的股票。</div>`;
}

function renderDirections(view) {
  const active = state.direction;
  $("directionFilter").innerHTML = [
    `<button class="chip-btn ${active === "all" ? "active" : ""}" type="button" data-direction="all">全部方向 <small>${DATA.meta.candidateCount}只</small></button>`,
    ...DATA.directions.map((d) => `<button class="chip-btn ${active === d.id ? "active" : ""}" type="button" data-direction="${esc(d.id)}"><i class="dir-dot" style="--dir:${dirColor.get(d.id)}"></i>${esc(d.name)} <small>${d.memberCount}只</small></button>`),
  ].join("");
  $("directionCards").innerHTML = DATA.directions.map((d) => {
    const color = dirColor.get(d.id);
    const comps = d.components || {};
    const members = d.memberCount;
    const eligible = DATA.stocks.filter((s) => s.directionIds.includes(d.id) && gateInfo(s).hardPass).length;
    const top = DATA.stocks.filter((s) => s.directionId === d.id && gateInfo(s).hardPass).sort((a, b) => b.score - a.score)[0];
    const bars = [
      ["情绪", comps.emotion],
      ["资金", comps.funds],
      ["集中", comps.concentration],
      ["安全", comps.risk],
    ].map(([label, value]) => `<div class="dir-bar"><span>${label}</span><div class="dir-bar-track"><i style="width:${clamp((value || 0) * 100, 0, 100)}%"></i></div><b>${finite(value) ? (value * 100).toFixed(0) : "—"}</b></div>`).join("");
    return `<button class="direction-card ${active === d.id ? "active" : ""}" type="button" data-direction="${esc(d.id)}" style="--dir:${color}">
      <div class="dir-head"><span class="dir-rank">#${d.rank}</span><span class="dir-state">${esc(d.state)}</span></div>
      <div><div class="dir-name">${esc(d.name)}</div><span class="dir-kind">${esc(d.typeLabel)} · ${esc(d.groupLabel || d.type || "概念")}</span></div>
      <div class="dir-score-row"><div class="dir-score">${fmt((d.DirScore || 0) * 100, 1)}<small>DirScore</small></div><div class="dir-hot">Hot<b>${fmt(d.Hot, 1)}</b></div></div>
      <div class="dir-bars">${bars}</div>
      <div class="dir-foot"><span>成员 <b>${members}</b></span><span>通过 <b>${eligible}</b></span><span>均分 <b>${fmt(d.avgScore, 1)}</b></span></div>
      <div class="dir-top">领先：<b>${top ? esc(top.name) : "当前无通过门槛的个股"}</b></div>
    </button>`;
  }).join("");
}

function gaugeMarkup(value, tone, label = "分") {
  const r = 42;
  const c = 2 * Math.PI * r;
  const v = finite(value) ? clamp(value, 0, 100) : 0;
  return `<div class="gauge" style="--tone:${tone}">
    <svg viewBox="0 0 100 100" aria-hidden="true"><circle class="gauge-track" cx="50" cy="50" r="${r}"></circle><circle class="gauge-value" cx="50" cy="50" r="${r}" stroke-dasharray="${c.toFixed(2)}" stroke-dashoffset="${(c * (1 - v / 100)).toFixed(2)}"></circle></svg>
    <div class="gauge-num"><b>${finite(value) ? value.toFixed(1) : "—"}</b><small>${finite(value) ? "/100" : label}</small></div>
  </div>`;
}

function renderScoreCards(row) {
  const stock = row.stock;
  const gate = row.gate;
  const eff = effectiveWeights();
  const cards = [
    { key: "score", label: "综合分", en: "COMPOSITE", value: row.score, tone: "#ffb45c", desc: gate.hardPass ? `当前筛选第 ${row.rank ?? "—"} 名 · 覆盖 ${fmt(stock.coverage, 0)}%` : "门槛外 · 分数仅供诊断，不能直接执行", small: "加权" },
    { key: "trend", label: "趋势领导", en: "TREND LEADERSHIP", value: stock.scores.trend, tone: "#5ee7d4", desc: `有效权重 ${(eff.trend * 100).toFixed(1)}% · B1–B5` },
    { key: "flow", label: "量价资金", en: "FLOW & CAPACITY", value: stock.scores.flow, tone: "#7fa9ff", desc: `有效权重 ${(eff.flow * 100).toFixed(1)}% · 量价/容量/大单/筹码` },
    { key: "sentiment", label: "短线情绪", en: "EVENT ELASTICITY", value: stock.scores.sentiment, tone: "#ff8f5e", desc: finite(stock.scores.sentiment) ? `有效权重 ${(eff.sentiment * 100).toFixed(1)}% · 涨停与事件样本` : "无涨停/龙虎榜事件 · 不评分、不补0", small: "无事件" },
    { key: "fundamental", label: "基本面验证", en: "FUNDAMENTAL CHECK", value: stock.scores.fundamental, tone: "#b79cff", desc: `有效权重 ${(eff.fundamental * 100).toFixed(1)}% · 低权重验证` },
    { key: "risk", label: "风险强度", en: "RISK INTENSITY", value: stock.scores.risk, tone: "#ff6f83", desc: `有效权重 ${(eff.risk * 100).toFixed(1)}% · 越高越差，按减号进入` },
  ];
  $("scoreCards").innerHTML = cards.map((c) => `
    <div class="score-card" style="--tone:${c.tone}">
      ${gaugeMarkup(c.value, c.tone, c.small || "无")}
      <div class="score-info"><div class="score-head"><span class="score-label">${esc(c.label)}</span></div><span class="score-en">${esc(c.en)}</span><p class="score-desc">${esc(c.desc)}</p></div>
    </div>`).join("");
}

function chartPath(values, points) {
  let d = "";
  values.forEach((v, i) => {
    if (i >= points.length || !finite(points[i]?.y)) return;
    d += `${d ? "L" : "M"}${points[i].x.toFixed(2)},${points[i].y.toFixed(2)}`;
  });
  return d;
}

function renderPriceChart(stock) {
  const chart = stock.chart || {};
  const price = chart.price || [];
  const peer = chart.peer || [];
  const dates = chart.dates || [];
  const vals = [...price, ...peer].filter(finite);
  if (!vals.length) {
    $("priceChart").innerHTML = `<div class="matrix-empty">没有可用的复权价格序列。</div>`;
    chartState = null;
    return;
  }
  const minRaw = Math.min(...vals);
  const maxRaw = Math.max(...vals);
  const pad = Math.max(0.5, (maxRaw - minRaw) * 0.08);
  const min = minRaw - pad;
  const max = maxRaw + pad;
  const W = 760, H = 300, L = 47, R = 16, T = 17, B = 31;
  const plotW = W - L - R, plotH = H - T - B;
  const xAt = (i) => L + (i / Math.max(1, price.length - 1)) * plotW;
  const yAt = (v) => T + (max - v) / Math.max(1e-9, max - min) * plotH;
  const pPoints = price.map((v, i) => ({ x: xAt(i), y: finite(v) ? yAt(v) : null }));
  const ePoints = peer.map((v, i) => ({ x: xAt(i), y: finite(v) ? yAt(v) : null }));
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => ({ y: T + t * plotH, value: max - t * (max - min) }));
  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => ({ x: L + t * plotW, i: Math.round(t * (price.length - 1)) }));
  const baseY = H - B;
  const area = chartPath(price, pPoints) + `L${xAt(price.length - 1).toFixed(2)},${baseY}L${xAt(0).toFixed(2)},${baseY}Z`;
  $("priceChart").innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="${esc(stock.name)}60日复权价格与方向路径">
      <defs><linearGradient id="priceArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffb45c" stop-opacity=".22"/><stop offset="1" stop-color="#ffb45c" stop-opacity="0"/></linearGradient></defs>
      ${yTicks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${t.y}" y2="${t.y}" class="chart-grid-line"/><text x="${L - 8}" y="${t.y + 3.5}" text-anchor="end" class="chart-axis-text">${t.value.toFixed(1)}</text>`).join("")}
      ${xTicks.map((t) => `<line x1="${t.x}" x2="${t.x}" y1="${T}" y2="${baseY}" class="chart-grid-line" opacity=".55"/><text x="${t.x}" y="${H - 9}" text-anchor="middle" class="chart-axis-text">${esc((dates[t.i] || "").slice(5))}</text>`).join("")}
      <path d="${area}" fill="url(#priceArea)"></path>
      <path d="${chartPath(peer, ePoints)}" fill="none" stroke="#5ee7d4" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" opacity=".85"></path>
      <path d="${chartPath(price, pPoints)}" fill="none" stroke="#ffb45c" stroke-width="2.3" stroke-linejoin="round" stroke-linecap="round"></path>
      <circle cx="${pPoints.at(-1).x}" cy="${pPoints.at(-1).y}" r="3.2" fill="#ffd28a" stroke="#0a1322" stroke-width="1.5"></circle>
      <line id="priceHoverLine" class="chart-hover-line" x1="0" x2="0" y1="${T}" y2="${baseY}" visibility="hidden"></line>
      <circle id="priceHoverA" r="4" fill="#ffb45c" stroke="#0a1322" stroke-width="1.5" visibility="hidden"></circle>
      <circle id="priceHoverB" r="4" fill="#5ee7d4" stroke="#0a1322" stroke-width="1.5" visibility="hidden"></circle>
      <rect id="priceHit" x="${L}" y="${T}" width="${plotW}" height="${plotH}" fill="transparent"></rect>
    </svg>`;
  $("chartSub").textContent = `起点归一为100 · ${esc(stock.directionName)}等权 · 不含交易成本`;
  $("chartChip").textContent = `${stock.chart.dates?.length || 0}个交易日 · ${fmt(stock.price?.ret60, 1, true)}% / 方向 ${fmt(price.length ? peer.at(-1) - 100 : null, 1, true)}%`;
  const rect = { left: L, right: W - R, top: T, bottom: baseY };
  chartState = { stock, dates, price, peer, pPoints, ePoints, rect, W, H };
  $("priceTip").hidden = true;
}

function svgPointFromEvent(svg, event) {
  const r = svg.getBoundingClientRect();
  const scale = Math.min(r.width / chartState.W, r.height / chartState.H);
  const offX = (r.width - chartState.W * scale) / 2;
  const offY = (r.height - chartState.H * scale) / 2;
  return { x: (event.clientX - r.left - offX) / scale, y: (event.clientY - r.top - offY) / scale };
}

function handlePriceMove(event) {
  if (!chartState) return;
  const svg = $("priceChart").querySelector("svg");
  if (!svg) return;
  const pt = svgPointFromEvent(svg, event);
  if (pt.x < chartState.rect.left || pt.x > chartState.rect.right || pt.y < chartState.rect.top || pt.y > chartState.rect.bottom) {
    $("priceTip").hidden = true;
    $("priceHoverLine")?.setAttribute("visibility", "hidden");
    $("priceHoverA")?.setAttribute("visibility", "hidden");
    $("priceHoverB")?.setAttribute("visibility", "hidden");
    return;
  }
  const i = clamp(Math.round((pt.x - chartState.rect.left) / (chartState.rect.right - chartState.rect.left) * (chartState.price.length - 1)), 0, chartState.price.length - 1);
  const p = chartState.pPoints[i], e = chartState.ePoints[i];
  const line = $("priceHoverLine"), a = $("priceHoverA"), b = $("priceHoverB");
  line.setAttribute("x1", p.x); line.setAttribute("x2", p.x); line.setAttribute("visibility", "visible");
  for (const [dot, point, color] of [[a, p, "#ffb45c"], [b, e, "#5ee7d4"]]) {
    dot.setAttribute("cx", point.x); dot.setAttribute("cy", point.y); dot.setAttribute("fill", color); dot.setAttribute("visibility", finite(point.y) ? "visible" : "hidden");
  }
  const tip = $("priceTip");
  tip.hidden = false;
  tip.innerHTML = `<div class="tt-date">${esc(chartState.dates[i] || "")}</div><div class="tt-row"><span><i style="--c:#ffb45c"></i>个股</span><b>${fmt(chartState.price[i], 2)}</b></div><div class="tt-row"><span><i style="--c:#5ee7d4"></i>方向</span><b>${fmt(chartState.peer[i], 2)}</b></div>`;
  const wrap = $("priceChart").getBoundingClientRect();
  tip.style.left = `${clamp(event.clientX - wrap.left + 14, 8, wrap.width - 176)}px`;
  tip.style.top = `${clamp(event.clientY - wrap.top - 34, 8, wrap.height - 88)}px`;
}

function handlePriceLeave() {
  $("priceTip").hidden = true;
  $("priceHoverLine")?.setAttribute("visibility", "hidden");
  $("priceHoverA")?.setAttribute("visibility", "hidden");
  $("priceHoverB")?.setAttribute("visibility", "hidden");
}

const returnColor = (v) => !finite(v) || Math.abs(v) < 1e-9 ? "#dce8fa" : v > 0 ? "#ff9b9b" : "#74e5b5";

function renderFocus(row) {
  const stock = row.stock;
  const gate = row.gate;
  renderScoreCards(row);
  renderPriceChart(stock);
  $("focusMini").textContent = `${stock.name} · ${stock.code}`;
  $("focusSub").textContent = `${stock.directionName} · ${stock.role} · ${stock.status} · 硬门槛${gate.hardPass ? "通过" : "未通过"}`;
  $("focusGateChip").className = `panel-chip ${gate.hardPass ? "tone-good" : "tone-risk"}`;
  $("focusGateChip").textContent = gate.hardPass ? "E4 / E5 通过" : "门槛外 · 仅供诊断";
  const price = stock.price || {};
  const metrics = [
    { label: "最新收盘", value: fmt(price.close, 2), sub: "不复权，元", color: "#edf5ff" },
    { label: "5日收益", value: pct(price.ret5, 2, true), sub: "复权对数收益", color: returnColor(price.ret5) },
    { label: "20日收益", value: pct(price.ret20, 2, true), sub: "复权对数收益", color: returnColor(price.ret20) },
    { label: "60日收益", value: pct(price.ret60, 2, true), sub: "复权对数收益", color: returnColor(price.ret60) },
    { label: "20日ADV中位", value: finite(price.advYi) ? `${price.advYi.toFixed(2)}亿` : "—", sub: "容量与硬门槛E4", color: finite(price.advYi) && price.advYi >= state.gates.minAdv ? "#dce8fa" : "#ff9caa" },
    { label: "自由流通市值", value: finite(price.ffmcYi) ? `${price.ffmcYi.toFixed(1)}亿` : "—", sub: "FFMC · 自由流通股本×价", color: finite(price.ffmcYi) && price.ffmcYi >= state.gates.minFfmc ? "#dce8fa" : "#ff9caa" },
    { label: "有效因子覆盖", value: `${fmt(stock.coverage, 1)}%`, sub: "仅计B/C/E可用项", color: stock.coverage >= 60 ? "#dce8fa" : "#ffd28a" },
    { label: "7日新闻净冲击", value: fmt(stock.news?.D1, 3, true), sub: "D1 · 独立参考", color: stock.news?.D1 > 0 ? "#ffb27f" : stock.news?.D1 < 0 ? "#8fdcf1" : "#dce8fa" },
  ];
  const dirTags = stock.directionIds.map((id) => `<span class="focus-tag dir" style="--tag:${dirColor.get(id)}">${esc(dirById.get(id)?.name || id)}</span>`).join("");
  const reasons = [...gate.e4Reasons, ...gate.e5Reasons];
  const gateBox = reasons.length
    ? `<ul class="gate-reasons">${reasons.slice(0, 8).map((x) => `<li>${esc(x)}</li>`).join("")}${reasons.length > 8 ? `<li>另有 ${reasons.length - 8} 项，详见指标明细。</li>` : ""}</ul>`
    : `<ul class="gate-reasons"><li>E4 流动性与可交易性检查通过；E5 名称、审计与近90日治理硬负面检查通过。</li></ul>`;
  $("focusProfile").innerHTML = `
    <div class="focus-profile">
      <div class="profile-title-row">
        <div class="profile-name">${esc(stock.name)}<small>${esc(stock.code)} · ${esc(stock.market || "")}${stock.industry ? " · " + esc(stock.industry) : ""}</small></div>
        <div class="profile-status"><span class="pill ${gate.hardPass ? "tone-good" : "tone-risk"}">${gate.hardPass ? `当前筛选 #${row.rank ?? "—"}` : "门槛外"}</span><span class="pill tone-neutral">${esc(stock.status)}</span></div>
      </div>
      <div class="focus-tags">${dirTags}<span class="focus-tag role">${esc(stock.role)}</span><span class="focus-tag">${esc(stock.industries || stock.industry || "申万行业")}</span></div>
      <div class="focus-metrics">${metrics.map((m) => `<div class="profile-metric" style="--val:${m.color}"><span>${esc(m.label)}</span><b>${esc(m.value)}</b><small>${esc(m.sub)}</small></div>`).join("")}</div>
      <div class="gate-box ${gate.hardPass ? "pass" : "fail"}">
        <div class="gate-title"><span>E4 流动性约束 · E5 风险警示与治理</span><span class="pill ${gate.hardPass ? "tone-good" : "tone-risk"}">${gate.hardPass ? "通过" : "未通过"}</span></div>
        ${gateBox}
      </div>
      <p class="profile-note"><b>角色规则：</b>${esc(stock.indicators.A4.note)}</p>
      <div class="profile-actions"><a href="#indicators">打开31项指标明细 →</a><span class="pill tone-neutral">数据日期 ${esc(DATA.asOf)}</span><span class="pill tone-neutral">覆盖率 ${fmt(stock.coverage, 1)}%</span></div>
    </div>`;
}

function evidenceLink(item) {
  const title = esc(item.title || "公告/事件");
  const url = safeUrl(item.url);
  const date = item.date ? `<small>${esc(item.date)}${item.source ? " · " + esc(item.source) : ""}</small>` : "";
  return `<div class="evidence-item"><b>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${title}</a>` : title}</b>${date}</div>`;
}

function renderNews(row) {
  const stock = row.stock;
  const news = stock.news || {};
  const events = news.events || [];
  const metaNews = DATA.meta.news || {};
  $("newsSub").textContent = `近7日事件新闻参考 · 盘前截至 ${String(metaNews.cutoff || "").replace("T", " ").slice(0, 16)} · 不进综合分`;
  $("newsChip").className = `panel-chip ${news.D5 ? "tone-risk" : "tone-neutral"}`;
  $("newsChip").textContent = `D1 ${fmt(news.D1, 3, true)} · ${news.eventCount ?? 0}个事件`;
  $("newsNote").textContent = `${metaNews.method || ""} ${metaNews.limitations || ""}`;
  const eventRows = events.slice(0, 8).map((ev) => {
    const cls = ev.impact > 0 ? "pos" : ev.impact < 0 ? "neg" : "";
    const url = safeUrl(ev.url);
    const title = esc(ev.title || "");
    return `<div class="news-item ${ev.hard ? "news-hard" : ""}">
      <div class="news-impact ${cls}">${fmt(ev.impact, 2, true)}</div>
      <div><div class="news-title">${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${title}</a>` : title}${ev.hard ? `<span class="news-flag">硬负面</span>` : ""}</div><div class="news-meta">${esc(ev.date || "")} · ${esc(ev.source || "")} · 来源${esc(ev.tier || "")}级 · 情绪${fmt(ev.sent, 1, true)} · ${esc(ev.kind === "announcement" ? "公司公告" : "新闻")}</div></div>
      <div class="pill tone-neutral">${esc(ev.age)}日龄</div>
    </div>`;
  }).join("");
  const newsHtml = `
    <div class="news-column">
      <div class="news-summary">
        <div class="news-stat" style="--val:${news.D1 > 0 ? "#ffb27f" : news.D1 < 0 ? "#8fdcf1" : "#eef4ff"}"><span>D1 净冲击</span><b>${fmt(news.D1, 3, true)}</b></div>
        <div class="news-stat" style="--val:#ffb27f"><span>D2 正向 / 负向</span><b>+${fmt(news.D2pos, 2)} / ${fmt(news.D2neg, 2)}</b></div>
        <div class="news-stat"><span>D4 关注度</span><b>${fmt(news.D4, 2)}</b></div>
        <div class="news-stat" style="--val:${news.D5 ? "#ff9caa" : "#8fe8c3"}"><span>D5 负面硬事件</span><b>${news.D5 ? "命中" : "未命中"}</b></div>
      </div>
      <div class="news-list">${eventRows || `<div class="news-empty">近7个自然日没有可用来源直接提及该公司的事件。</div>`}</div>
      ${(news.eventCount || 0) > 8 ? `<p class="panel-note">当前仅展示影响或时间靠前的8个事件；D1/D2/D4已纳入全部${news.eventCount}个去重事件。</p>` : ""}
      <div class="coverage-note"><b>来源边界：</b>${esc(metaNews.coverageNote || "")}</div>
    </div>`;
  const prod = stock.aEvidence?.product;
  const recent = stock.aEvidence?.recent || [];
  const gov = stock.aEvidence?.governance || [];
  const productHtml = prod && !prod.unverified ? `
    <div class="evidence-list">
      <div class="evidence-item"><b>产品收入初筛 · ${esc(prod.end || "最新期")}</b><small>A1 纯度 ${fmt(stock.indicators.A1.score, 1)}% · A2 ${esc(prod.positionLabel || "一般配套")}</small></div>
      ${(prod.matched || []).slice(0, 4).map((m) => `<div class="evidence-item"><b>${esc(m.label)}</b><small>${esc(m.tier)} · ${fmt(m.sales / 1e8, 2)}亿元</small></div>`).join("")}
    </div>` : `<div class="evidence-empty">产品分项未匹配到该方向标签；A1/A2标为未验证/待研究，不因名称含概念词给高纯度。</div>`;
  const recentHtml = recent.length ? `<div class="evidence-list">${recent.slice(0, 4).map((ev) => `<div class="evidence-item"><b>${safeUrl(ev.url) ? `<a href="${esc(safeUrl(ev.url))}" target="_blank" rel="noopener noreferrer">${esc(ev.title)}</a>` : esc(ev.title)}</b><small>${esc(ev.date)} · 证据等级 ${fmt(ev.level, 2)}</small></div>`).join("")}</div>` : `<div class="evidence-empty">近90自然日未筛到方向相关公开证据 → A3忽略。不记0、不扣分、不阻断。</div>`;
  const govHtml = gov.length ? `<div class="evidence-list">${gov.slice(0, 4).map((ev) => evidenceLink(ev)).join("")}</div>` : `<div class="evidence-empty">当前来源未命中治理/监管或审计硬负面；未覆盖不等于无风险。</div>`;
  $("newsSection").innerHTML = `${newsHtml}
    <div class="evidence-column">
      <div class="evidence-block"><div class="evidence-head"><span>A1 / A2 公开业务初筛</span><small>历史公告与产品分项可用</small></div>${productHtml}</div>
      <div class="evidence-block"><div class="evidence-head"><span>A3 近期受益证据</span><small>仅近90自然日 · 可选</small></div>${recentHtml}</div>
      <div class="evidence-block"><div class="evidence-head"><span>E5 审计与治理硬风险</span><small>最新年报审计 + 近90日公告</small></div>${govHtml}
        <div class="evidence-empty" style="margin-top:6px">审计意见：${esc(stock.gates.auditResult || "未取得")}${stock.gates.auditDate ? `（公告日 ${esc(stock.gates.auditDate)}）` : ""}</div>
      </div>
    </div>`;
}

function updateSortHeaders() {
  const base = { score: "综合", trend: "趋势", flow: "资金", sentiment: "情绪", fundamental: "基本面", risk: "风险", coverage: "覆盖" };
  document.querySelectorAll("#rankTable th[data-sort]").forEach((th) => {
    const key = th.dataset.sort;
    const arrow = state.sort === key ? (state.sortDir === "asc" ? " ↑" : " ↓") : "";
    th.textContent = (base[key] || key) + arrow;
  });
}

function renderRanking(view) {
  $("rankCount").textContent = `${view.rows.length} / ${DATA.meta.candidateCount}`;
  $("filterSummary").textContent = `展示 ${view.rows.length} 只 · 通过门槛 ${view.eligibleCount} 只`;
  $("labStatus").textContent = `${view.rows.length} / ${DATA.meta.candidateCount}`;
  $("labStatusSub").textContent = `${view.eligibleCount} 通过硬门槛 · ${DATA.meta.directionCount} 个方向`;
  updateSortHeaders();
  if (!view.rows.length) {
    $("rankBody").innerHTML = `<tr><td colspan="14" class="table-empty no-results">当前筛选没有股票。降低门槛或清除搜索条件后再试。</td></tr>`;
    return;
  }
  $("rankBody").innerHTML = view.rows.map((row) => {
    const s = row.stock;
    const color = dirColor.get(s.directionId) || "#ffb45c";
    const risk = s.scores.risk;
    const riskCls = risk == null ? "" : risk <= 35 ? "low" : risk <= 60 ? "mid" : "";
    const gateTitle = [...row.gate.e4Reasons, ...row.gate.e5Reasons].join("；") || "E4 / E5 通过";
    return `<tr class="${row.gate.hardPass ? "" : "rank-failed"} ${row.stock.code === state.selected ? "selected" : ""}" data-code="${esc(s.code)}">
      <td class="rank-num">${row.rank ?? "—"}</td>
      <td><div class="rank-name"><b>${esc(s.name)}${s.status === "重点跟踪" ? '<span class="mini-tag">重点</span>' : ""}</b><small>${esc(s.code)} · 基线#${s.baselineRank} · 覆盖${fmt(s.coverage, 0)}%</small></div></td>
      <td><span class="dir-cell"><i class="dir-dot" style="--dir:${color}"></i>${esc(s.directionName)}${s.directionIds.length > 1 ? `<span class="mini-tag">双方向</span>` : ""}</span></td>
      <td class="role-cell ${s.role.includes("趋势核心") ? "core" : s.role.includes("门槛外") ? "fail" : ""}">${esc(s.role)}</td>
      <td class="score-cell main">${fmt(row.score, 1)}</td>
      <td class="score-cell">${fmt(s.scores.trend, 1)}</td>
      <td class="score-cell">${fmt(s.scores.flow, 1)}</td>
      <td class="score-cell">${fmt(s.scores.sentiment, 1)}</td>
      <td class="score-cell">${fmt(s.scores.fundamental, 1)}</td>
      <td class="score-cell risk-cell ${riskCls}">${fmt(risk, 1)}</td>
      <td><span class="coverage-mini"><i><b style="width:${clamp(s.coverage || 0, 0, 100)}%"></b></i>${fmt(s.coverage, 0)}%</span></td>
      <td style="color:${s.news.D1 > 0 ? "#ffb27f" : s.news.D1 < 0 ? "#8fdcf1" : "#8ea3c0"}">${fmt(s.news.D1, 2, true)}</td>
      <td class="gate-cell"><span class="gate-badge ${row.gate.hardPass ? "pass" : "fail"}" title="${esc(gateTitle)}">${row.gate.hardPass ? "通过" : "未通过"}</span></td>
      <td style="color:${returnColor(s.price.ret5)}">${pct(s.price.ret5, 1, true)}</td>
    </tr>`;
  }).join("");
}

function renderTopBars(view) {
  const rows = view.rows.filter((r) => r.gate.hardPass).sort((a, b) => (b.score ?? -1) - (a.score ?? -1)).slice(0, 10);
  $("topBarsSub").textContent = `综合分排序 · 当前筛选通过 ${view.eligibleCount} 只`;
  if (!rows.length) {
    $("topBars").innerHTML = `<div class="leader-empty">当前筛选没有通过硬门槛的股票。</div>`;
    return;
  }
  $("topBars").innerHTML = rows.map((row, i) => {
    const s = row.stock;
    return `<div class="hbar-row ${s.code === state.selected ? "selected" : ""}" data-code="${esc(s.code)}" role="button" tabindex="0" style="--hbar:${dirColor.get(s.directionId) || "#ffb45c"}">
      <span class="hbar-rank">${String(i + 1).padStart(2, "0")}</span>
      <div class="hbar-main">
        <div class="hbar-top"><span class="hbar-name">${esc(s.name)}</span></div>
        <div class="hbar-sub">${esc(s.code)} · ${esc(s.directionName)} · ${esc(s.role)}</div>
        <div class="hbar-track"><i style="width:${clamp(row.score || 0, 0, 100)}%"></i></div>
      </div>
      <div class="hbar-score"><b>${fmt(row.score, 1)}</b><small>${pct(s.price.ret5, 1, true)} · 5日</small></div>
    </div>`;
  }).join("");
}

const AXIS_LABEL = {
  score: "综合分", trend: "趋势领导", flow: "量价资金", sentiment: "短线情绪",
  fundamental: "基本面验证", risk: "风险强度",
};

function renderMatrix(view) {
  const xKey = state.axisX;
  const yKey = state.axisY;
  $("matrixSub").textContent = `横轴 ${AXIS_LABEL[xKey] || xKey} · 纵轴 ${AXIS_LABEL[yKey] || yKey} · 气泡=20日ADV中位`;
  const plotted = view.rows.filter((r) => {
    const s = r.stock;
    return finite(s.scores[xKey]) && finite(s.scores[yKey]);
  });
  $("matrixChip").textContent = `${plotted.length}只`;
  $("matrixCount").textContent = `${plotted.length}只`;
  const colors = state.matrixColor === "direction"
    ? (id) => dirColor.get(id) || "#8da1bf"
    : (id, s) => ROLE_COLORS[s.role] || "#8da1bf";
  if (!plotted.length) {
    $("matrixSvg").innerHTML = `<div class="matrix-empty">当前轴组合或筛选条件下没有可绘制的股票。</div>`;
    $("matrixLegend").innerHTML = "";
    $("matrixNote").textContent = "";
    return;
  }
  const W = 720, H = 420, L = 54, R = 18, T = 20, B = 48;
  const pw = W - L - R, ph = H - T - B;
  const xAt = (v) => L + clamp(v, 0, 100) / 100 * pw;
  const yAt = (v) => T + (100 - clamp(v, 0, 100)) / 100 * ph;
  const maxAdv = Math.max(...plotted.map((r) => r.stock.price?.advYi || 0), 0.01);
  const radius = (r) => {
    const v = r.stock.price?.advYi || 0;
    return (2.8 + 8.8 * Math.sqrt(Math.max(0, v) / maxAdv)) * (r.gate.hardPass ? 1 : 0.68);
  };
  const topLabels = new Set(plotted.filter((r) => r.gate.hardPass).sort((a, b) => (b.score ?? -1) - (a.score ?? -1)).slice(0, 6).map((r) => r.stock.code));
  const dots = plotted.map((r) => {
    const s = r.stock;
    const xv = s.scores[xKey], yv = s.scores[yKey];
    const cx = xAt(xv), cy = yAt(yv);
    const color = colors(s.directionId, s);
    const rr = radius(r);
    const selected = s.code === state.selected;
    return `<g class="matrix-dot" data-code="${esc(s.code)}" tabindex="0" role="button" aria-label="${esc(s.name)} ${esc(AXIS_LABEL[xKey])}${fmt(xv, 1)} ${esc(AXIS_LABEL[yKey])}${fmt(yv, 1)}">
      <circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${rr.toFixed(1)}" fill="${color}" fill-opacity="${r.gate.hardPass ? 0.55 : 0.16}" stroke="${selected ? "#fff" : color}" stroke-width="${selected ? 2.3 : 1}" ${r.gate.hardPass ? "" : 'stroke-dasharray="2 3"'}></circle>
      ${topLabels.has(s.code) || selected ? `<text class="matrix-dot-label" x="${(cx + rr + 3).toFixed(1)}" y="${(cy + 3).toFixed(1)}">${esc(s.name)}</text>` : ""}
    </g>`;
  }).join("");
  const horizontalTicks = [0, 25, 50, 75, 100];
  const crossLines = [];
  if (xKey === "trend" && state.gates.minTrend > 0) crossLines.push(`<line class="matrix-cross" x1="${xAt(state.gates.minTrend)}" x2="${xAt(state.gates.minTrend)}" y1="${T}" y2="${T + ph}"></line>`);
  if (xKey === "risk" && state.gates.maxRisk < 100) crossLines.push(`<line class="matrix-cross" x1="${xAt(state.gates.maxRisk)}" x2="${xAt(state.gates.maxRisk)}" y1="${T}" y2="${T + ph}"></line>`);
  if (yKey === "risk" && state.gates.maxRisk < 100) crossLines.push(`<line class="matrix-cross" x1="${L}" x2="${L + pw}" y1="${yAt(state.gates.maxRisk)}" y2="${yAt(state.gates.maxRisk)}"></line>`);
  $("matrixSvg").innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="分组分数气泡矩阵">
    ${horizontalTicks.map((v) => `<line x1="${L}" x2="${W - R}" y1="${yAt(v)}" y2="${yAt(v)}" class="matrix-grid-line ${v === 0 || v === 100 ? "zero" : ""}"></line><line x1="${xAt(v)}" x2="${xAt(v)}" y1="${T}" y2="${T + ph}" class="matrix-grid-line ${v === 0 || v === 100 ? "zero" : ""}"></line><text x="${L - 9}" y="${yAt(v) + 3}" text-anchor="end" class="matrix-axis-label">${v}</text><text x="${xAt(v)}" y="${H - 27}" text-anchor="middle" class="matrix-axis-label">${v}</text>`).join("")}
    <text x="${L + pw / 2}" y="${H - 8}" text-anchor="middle" class="matrix-axis-label">${esc(AXIS_LABEL[xKey] || xKey)}（0–100，方向内/行业分位）→</text>
    <text x="14" y="${T + ph / 2}" text-anchor="middle" transform="rotate(-90 14 ${T + ph / 2})" class="matrix-axis-label">${esc(AXIS_LABEL[yKey] || yKey)}（0–100）→</text>
    ${crossLines.join("")}
    ${dots}
  </svg>`;
  const legendItems = [];
  if (state.matrixColor === "direction") {
    for (const d of DATA.directions) legendItems.push([dirColor.get(d.id), d.name]);
  } else {
    for (const [role, color] of Object.entries(ROLE_COLORS)) {
      if (plotted.some((r) => r.stock.role === role)) legendItems.push([color, role]);
    }
  }
  $("matrixLegend").innerHTML = legendItems.map(([color, label]) => `<span><i class="legend-dot" style="background:${color}"></i>${esc(label)}</span>`).join("") + `<span><i class="legend-dot" style="background:#6f809c"></i>门槛外淡化</span>`;
  $("matrixNote").textContent = `横纵坐标为方向内/行业分位或风险强度，数值0–100。硬门槛通过的气泡实心，门槛外气泡缩小并淡化。虚线表示当前趋势下限或风险上限（若其与所选轴相关）。点击气泡切换焦点。`;
}

function indicatorStatusLabel(status) {
  return STATUS_LABEL[status] || status || "参考";
}

function renderIndicators(row) {
  const stock = row.stock;
  const gate = row.gate;
  $("indicatorCoverage").textContent = `${fmt(stock.coverage, 1)}%`;
  $("indicatorSub").textContent = `有效因子覆盖 · 角色 ${stock.role}`;
  const counts = { ALL: DATA.meta.indicatorCatalog.length };
  for (const g of ["A", "B", "C", "D", "E"]) counts[g] = DATA.meta.indicatorCatalog.filter((c) => c.id.startsWith(g)).length;
  const tabs = [["ALL", "全部", counts.ALL], ["A", "A 方向与角色", counts.A], ["B", "B 市场行为", counts.B], ["C", "C 基本面", counts.C], ["D", "D 事件新闻", counts.D], ["E", "E 风险门槛", counts.E]];
  $("indicatorFilter").innerHTML = tabs.map(([key, label, n]) => `<button class="filter-btn ${state.indicatorGroup === key ? "active" : ""}" type="button" data-ind-group="${key}">${esc(label)} <span style="opacity:.55;margin-left:3px">${n}</span></button>`).join("");
  const groups = [];
  for (const g of ["A", "B", "C", "D", "E"]) {
    const meta = CATEGORIES[g];
    const ids = DATA.meta.indicatorCatalog.filter((c) => c.id.startsWith(g)).map((c) => c.id);
    const cards = ids.map((id) => indicatorCard(stock, id, gate, meta)).join("");
    let groupScore;
    if (g === "A") groupScore = `<span>公开信息初筛 · 不计入综合分</span>`;
    else if (g === "B") groupScore = `<span>趋势 ${fmt(stock.scores.trend, 1)} · 资金 ${fmt(stock.scores.flow, 1)} · 情绪 ${fmt(stock.scores.sentiment, 1) || "—"}</span>`;
    else if (g === "C") groupScore = `基本面验证组内均值 <b>${fmt(stock.scores.fundamental, 1)}</b>`;
    else if (g === "D") groupScore = `<span>独立参考 · 不进入综合分、不回测、不归档</span>`;
    else groupScore = `风险强度 <b>${fmt(stock.scores.risk, 1)}</b> <span>· 越高越差</span>`;
    groups.push(`<section class="indicator-group" data-group="${g}" ${state.indicatorGroup !== "ALL" && state.indicatorGroup !== g ? "hidden" : ""}>
      <div class="group-head"><div><div class="group-title"><span class="cat-no">${g}</span>${esc(meta.name)}</div><span class="cat-en">${esc(meta.en)} · ${esc(meta.scoreNote)}</span></div><div class="group-score">${groupScore}</div></div>
      <div class="ind-grid">${cards}</div>
    </section>`);
  }
  $("indicatorGroups").innerHTML = groups.join("");
}

function indicatorCard(stock, id, gate, category) {
  const v = stock.indicators[id] || {};
  const meta = catalog.get(id) || { name: id, group: "", definition: "" };
  const group = id[0];
  let status = v.status || "missing";
  let score = v.score;
  let display = v.display || "—";
  let note = v.note || "";
  if (id === "E4") {
    status = gate.e4Pass ? "pass" : "fail";
    score = null;
    display = gate.e4Pass ? "通过" : "不通过";
    note = gate.e4Reasons.length ? gate.e4Reasons.join("；") : "上市天数、ADV、自由流通市值、停牌与连续封板检查通过。阈值可在页面调整。";
  } else if (id === "E5") {
    status = gate.e5Pass ? "pass" : "fail";
    score = null;
    display = gate.e5Pass ? "通过" : "不通过";
    note = gate.e5Reasons.length ? gate.e5Reasons.join("；") : "名称、最新年报审计与近90日治理/监管硬负面检查通过。";
  }
  let main;
  if (finite(score)) {
    main = `<div class="ind-value">${score.toFixed(1)}<span class="unit">/100</span></div>`;
  } else if (id === "D1") {
    main = `<div class="ind-value raw">${fmt(v.value, 3, true)}</div>`;
  } else if (id === "D2") {
    main = `<div class="ind-value raw">${esc(display)}</div>`;
  } else if (id === "D3") {
    main = `<div class="ind-value raw">${v.value == null ? "无新增重大事件" : fmt(v.value, 3, true)}</div>`;
  } else if (id === "D4") {
    main = `<div class="ind-value raw">${fmt(v.value, 2)}</div>`;
  } else if (id === "D5") {
    main = `<div class="ind-value flag">${v.value ? "命中" : "未命中"}</div>`;
  } else {
    main = `<div class="ind-value raw">${esc(display)}</div>`;
  }
  const rawLine = finite(score) && display && display !== "—" ? `<div class="ind-rawline">${esc(display)}</div>`
    : (id === "D3" && v.value != null ? `<div class="ind-rawline">${esc(display)}</div>` : "");
  const bar = finite(score) ? `<div class="ind-bar"><i style="--p:${clamp(score, 0, 100)}%"></i></div>` : "";
  const subHtml = (v.sub || []).map((s) => `<div class="ind-subrow"><span>${esc(s.label)}</span><b>${esc(s.display ?? s.value ?? "—")}</b></div>`).join("");
  const evidenceHtml = (v.evidence || []).map((ev) => {
    const url = safeUrl(ev.url);
    return `<div class="ind-evidence">${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(ev.title || "查看证据")}</a>` : `<span>${esc(ev.title || "")}</span>`}<small>${esc(ev.date || "")}${ev.source ? " · " + esc(ev.source) : ""}</small></div>`;
  }).join("");
  const definitions = `<p class="ind-definition">${esc(meta.definition || "")}</p>`;
  const details = `<details class="ind-details"><summary>${v.sub?.length || v.evidence?.length ? "子项 / 证据" : "口径说明"}</summary><div class="ind-detail-body">${subHtml}${evidenceHtml}${definitions}</div></details>`;
  return `<article class="ind-card" data-group="${group}" data-indicator="${esc(id)}" style="--cat-color:${category.color}">
    <div class="ind-top"><span class="ind-id">${esc(id)}</span><span class="ind-name">${esc(meta.name)}</span><span class="ind-pill pill status-pill status-${esc(status)}">${esc(indicatorStatusLabel(status))}</span></div>
    ${main}
    ${bar}
    ${rawLine}
    <p class="ind-note">${esc(note)}</p>
    ${details}
  </article>`;
}

let refreshPending = false;
let pendingEnsure = false;
function refreshView({ ensure = false } = {}) {
  const view = computeView();
  syncSelected(view, ensure);
  let row = view.rows.find((r) => r.stock.code === state.selected);
  if (!row) {
    const stock = stockByCode.get(state.selected) || DATA.stocks[0];
    row = { stock, score: computeScore(stock), gate: gateInfo(stock), rank: null };
  }
  renderHero(view);
  renderDirections(view);
  renderFocus(row);
  renderNews(row);
  renderRanking(view);
  renderTopBars(view);
  renderMatrix(view);
  renderIndicators(row);
  syncWeightLabels();
  syncGateLabels();
}

function scheduleRefresh(ensure = false) {
  pendingEnsure = pendingEnsure || ensure;
  if (refreshPending) return;
  refreshPending = true;
  window.requestAnimationFrame(() => {
    refreshPending = false;
    const ensure = pendingEnsure;
    pendingEnsure = false;
    refreshView({ ensure });
  });
}

function setDirection(id) {
  state.direction = id;
  $("directionSelect").value = id;
  refreshView({ ensure: true });
}

function selectStock(code) {
  if (!stockByCode.has(code)) return;
  state.selected = code;
  refreshView({ ensure: false });
}

function applySort(key) {
  if (state.sort === key) state.sortDir = state.sortDir === "desc" ? "asc" : "desc";
  else {
    state.sort = key;
    state.sortDir = key === "risk" ? "asc" : "desc";
  }
  $("sortSelect").value = state.sort;
  refreshView({ ensure: false });
}

function bindEvents() {
  $("reloadBtn").addEventListener("click", () => {
    $("reloadBtn").classList.add("spinning");
    window.location.reload();
  });
  $("weightGrid").addEventListener("input", (event) => {
    const input = event.target.closest("[data-weight]");
    if (!input) return;
    const key = input.dataset.weight;
    state.weights[key] = Number(input.value);
    $("wv-" + key).textContent = input.value;
    const eff = effectiveWeights();
    for (const g of Object.keys(WEIGHT_GROUPS)) {
      const el = $("we-" + g);
      if (el) el.textContent = `${(eff[g] * 100).toFixed(1)}%`;
    }
    scheduleRefresh(false);
  });
  $("weightPresets").addEventListener("click", (event) => {
    const btn = event.target.closest("[data-preset]");
    if (!btn) return;
    const preset = WEIGHT_PRESETS[Number(btn.dataset.preset)];
    if (!preset) return;
    state.weights = { ...preset.weights };
    for (const key of Object.keys(WEIGHT_GROUPS)) {
      const input = document.querySelector(`[data-weight="${key}"]`);
      if (input) input.value = state.weights[key];
    }
    syncWeightLabels();
    scheduleRefresh(false);
    toast(`已切换为「${preset.name}」原型权重`);
  });
  $("gateGrid").addEventListener("input", (event) => {
    const input = event.target.closest("[data-gate]");
    if (!input) return;
    const key = input.dataset.gate;
    state.gates[key] = Number(input.value);
    $("gv-" + key).textContent = gateDisplay(key, input.value);
    scheduleRefresh(true);
  });
  $("searchInput").addEventListener("input", (event) => {
    state.search = event.target.value;
    scheduleRefresh(true);
  });
  $("directionSelect").addEventListener("change", (event) => setDirection(event.target.value));
  $("roleSelect").addEventListener("change", (event) => {
    state.role = event.target.value;
    scheduleRefresh(true);
  });
  $("hardOnly").addEventListener("change", (event) => {
    state.hardOnly = event.target.checked;
    scheduleRefresh(true);
  });
  $("sortSelect").addEventListener("change", (event) => {
    state.sort = event.target.value;
    state.sortDir = state.sort === "risk" ? "asc" : "desc";
    refreshView({ ensure: false });
  });
  const directionClick = (event) => {
    const el = event.target.closest("[data-direction]");
    if (!el) return;
    setDirection(el.dataset.direction);
  };
  $("directionFilter").addEventListener("click", directionClick);
  $("directionCards").addEventListener("click", directionClick);
  $("rankTable").querySelector("thead").addEventListener("click", (event) => {
    const th = event.target.closest("th[data-sort]");
    if (th) applySort(th.dataset.sort);
  });
  $("rankBody").addEventListener("click", (event) => {
    const tr = event.target.closest("tr[data-code]");
    if (tr) selectStock(tr.dataset.code);
  });
  $("topBars").addEventListener("click", (event) => {
    const el = event.target.closest("[data-code]");
    if (el) selectStock(el.dataset.code);
  });
  $("topBars").addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const el = event.target.closest("[data-code]");
    if (el) { event.preventDefault(); selectStock(el.dataset.code); }
  });
  $("axisX").addEventListener("change", (event) => {
    state.axisX = event.target.value;
    refreshView({ ensure: false });
  });
  $("axisY").addEventListener("change", (event) => {
    state.axisY = event.target.value;
    refreshView({ ensure: false });
  });
  $("matrixColor").addEventListener("change", (event) => {
    state.matrixColor = event.target.value;
    refreshView({ ensure: false });
  });
  $("matrixSvg").addEventListener("mousemove", (event) => {
    const g = event.target.closest(".matrix-dot");
    const tip = $("matrixTip");
    if (!g) { tip.hidden = true; return; }
    const row = computeView().rows.find((x) => x.stock.code === g.dataset.code);
    if (!row) { tip.hidden = true; return; }
    const s = row.stock;
    tip.innerHTML = `<div class="tt-title">${esc(s.name)} <span style="color:#8195b2;font-weight:400">${esc(s.code)}</span></div>
      <div class="tt-row"><span>${esc(s.directionName)}</span><b>${esc(s.role)}</b></div>
      <div class="tt-row"><span>${esc(AXIS_LABEL[state.axisX])}</span><b>${fmt(s.scores[state.axisX], 1)}</b></div>
      <div class="tt-row"><span>${esc(AXIS_LABEL[state.axisY])}</span><b>${fmt(s.scores[state.axisY], 1)}</b></div>
      <div class="tt-row"><span>综合分</span><b>${fmt(row.score, 1)}</b></div>
      <div class="tt-row"><span>20日ADV</span><b>${fmt(s.price?.advYi, 2)}亿</b></div>
      <div class="tt-row"><span>硬门槛</span><b style="color:${row.gate.hardPass ? "#8cebc2" : "#ff9caa"}">${row.gate.hardPass ? "通过" : "未通过"}</b></div>
      <div class="tt-note">${row.gate.hardPass ? "点击气泡切换焦点" : [...row.gate.e4Reasons, ...row.gate.e5Reasons].slice(0, 2).map(esc).join(" · ")}</div>`;
    tip.hidden = false;
    const wrap = $("matrixSvg").getBoundingClientRect();
    tip.style.left = `${clamp(event.clientX - wrap.left + 14, 8, Math.max(8, wrap.width - 210))}px`;
    tip.style.top = `${clamp(event.clientY - wrap.top - 30, 8, Math.max(8, wrap.height - 130))}px`;
  });
  $("matrixSvg").addEventListener("mouseleave", () => { $("matrixTip").hidden = true; });
  $("matrixSvg").addEventListener("click", (event) => {
    const g = event.target.closest(".matrix-dot");
    if (g) selectStock(g.dataset.code);
  });
  $("indicatorFilter").addEventListener("click", (event) => {
    const btn = event.target.closest("[data-ind-group]");
    if (!btn) return;
    state.indicatorGroup = btn.dataset.indGroup;
    const view = computeView();
    let row = view.rows.find((r) => r.stock.code === state.selected);
    if (!row) {
      const stock = stockByCode.get(state.selected) || DATA.stocks[0];
      row = { stock, score: computeScore(stock), gate: gateInfo(stock), rank: null };
    }
    renderIndicators(row);
  });
  $("resetBtn").addEventListener("click", () => {
    state.weights = { ...DATA.meta.weightsDefault };
    state.gates = { ...DATA.meta.gatesDefault };
    state.direction = "all";
    state.search = "";
    state.role = "all";
    state.sort = "score";
    state.sortDir = "desc";
    state.hardOnly = false;
    state.indicatorGroup = "ALL";
    state.axisX = "trend";
    state.axisY = "flow";
    state.matrixColor = "direction";
    state.selected = (DATA.stocks.find((s) => s.gates.hardPass) || DATA.stocks[0]).code;
    syncControls();
    refreshView({ ensure: true });
    toast("已恢复原型初值");
  });
  $("priceChart").addEventListener("pointermove", handlePriceMove);
  $("priceChart").addEventListener("pointerleave", handlePriceLeave);
}

renderStatic();
initControls();
bindEvents();
refreshView({ ensure: false });
