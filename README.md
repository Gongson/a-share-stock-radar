# 个股趋势雷达 · Stock Radar V0.2.1

一个独立的深色、可交互 A 股短线趋势跟随看板。它先读取最新行业热点雷达，自动选出最多 5 个合格方向，再对合并去重后的完整 A 股候选池计算 31 项指标，并允许在浏览器中实时调整权重、门槛、筛选、排序与联动焦点。

> 当前是 **可解释的原型评分**：分项公式与真实数据已经落地，但最终权重、门槛和角色阈值尚未经过滚动回测校准。不是投资建议。

**公网看板：** <https://gongson.github.io/a-share-stock-radar/>  
**公开仓库：** <https://github.com/Gongson/a-share-stock-radar>  
GitHub Actions 每天北京时间约 08:00 自动抓取、计算并重新部署；当前首次公开版本已验证可访问。

## 当前快照

- 数据日：**2026-12-29**；新闻盘前截止：`2026-12-30T01:03:57+08:00`
- 自动选出方向（按方向分排序）：
  1. 禽流感（16 只成员，6 只通过硬门槛）
  2. 核污染防治（31 只，15 只）
  3. 机器人执行器（39 只，27 只）
  4. ERP概念（22 只，11 只）
  5. 化债(AMC)概念（54 只，30 只）
- 合并去重：**161 只候选股**；其中 **89 只通过默认 E4/E5 硬门槛**
- 每只股票：**31 项指标**（A 4 + B 11 + C 6 + D 5 + E 5）
- 默认权重原地综合分前 5：深科达、优利德、金桥信息、上海电气、风范股份；分数约 75–79
- 秦川机床同时属于机器人执行器与化债(AMC)概念：方向成员关系保留双方向，个股主评分按排名更高的机器人执行器方向，避免重复排名

## 启动

在 `stock-radar` 目录执行：

```powershell
node server.mjs
```

打开 <http://127.0.0.1:8792/>。

如果当前终端没有 Node，可使用本机 DSH runtime 的 Node：

```powershell
& 'C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe' server.mjs
```

可用接口：

- `GET /api/health`
- `GET /api/dashboard`
- `POST /api/refresh`：重新读取 `data/stock_dashboard.json`，不重新抓取原始数据

## 页面交互

1. **方向**：点击方向卡片或筛选 chip，排名、矩阵、候选池与焦点候选同步过滤。
2. **焦点**：六张评分卡随权重变化重算；短线情绪无涨停/龙虎榜事件时显示“不适用”，不补 0。风险强度越高越差，按减号进入综合分。
3. **参数实验室**：
   - 五组权重滑块：趋势领导、量价资金、短线情绪、基本面、风险；滑块为相对权重，显示归一后的有效权重；
   - 四个原型预设：趋势优先、资金优先、均衡原型、风险优先；
   - E4 阈值：ADV 中位数、自由流通市值、上市交易日；展示阈值：综合分、趋势分、风险上限、覆盖率；
   - “只看通过硬门槛”；搜索；角色筛选；按方向/角色/指标排序。
4. **排名**：点击表头可切换排序，点击行选中个股；通过硬门槛的股票排在前，门槛外记录保留并明确标记，分数仅供诊断。
5. **矩阵**：横纵轴可在综合、趋势、资金、情绪、基本面、风险之间切换；气泡大小 = 20 日成交额容量；可按主方向或角色着色；点击气泡切换焦点。
6. **31 项指标**：按 A/B/C/D/E 过滤；每张卡展示状态、原始值或分数、说明、子项与公告证据链接。E4 在页面上随阈值动态重判。
7. **方法**：公式摘要、数据来源、限制与未回测警告。

所有参数修改只发生在当前浏览器内存，刷新后恢复原型初值。

## 综合分口径

严格对应 V0.2.1 S2–S5 的结构：

```
Score = 100 × Σ(w_g × 组内可用项百分位均值) ÷ Σ(可用组权重)
其中风险组带负号
```

默认五组相对权重：

| 组 | 指标 | 默认权重 | 有效权重 |
|---|---|---:|---:|
| 趋势领导 | B1–B5 | 40 | 40% |
| 量价资金 | B6/B7/B8/B11 | 25 | 25% |
| 短线情绪 | B9–B10 | 15 | 15% |
| 基本面验证 | C1–C6 | 10 | 10% |
| 风险强度 | E1–E3 | 10 | 10%，减法进入 |

等价于市场行为 80% + 基本面 10% − 风险 10%。缺失组不补 0，剔除后按可用组重归一。因此当前综合分最高分低于 100 是公式的正常结果。

B9/B10 只在近 20 日出现事件时评分；无涨停/炸板或龙虎榜/大宗事件时属于不适用，不算缺失，也不扣分。

## 硬门槛

默认 E4：

- 上市 ≥ 60 个样本交易日
- 20 日成交额中位数 ≥ 0.5 亿元
- 自由流通市值 ≥ 20 亿元（自由流通股本 × 收盘价）
- 非当前停牌/无有效成交
- 非当前连续涨跌停 ≥ 2 板（作为“封板不可成交”的代理，固定锁，不在滑块中调整）

默认 E5：

- 非 ST / *ST / 退市风险名称
- 最新年度审计意见为“标准无保留意见”
- 近 90 个自然日公告标题未命中监管立案、行政处罚、财务造假、资金占用、违规担保、重大诉讼/仲裁、债务违约、退市风险等治理硬负面
- 近 7 日新闻层 D5 硬负面若未被公告证据覆盖，也触发 E5

“防范大股东资金占用制度/管理办法”这类制度建设公告不会被当成资金占用事件。

E4 的流动性阈值可在页面调整；E5 的固定证据和停牌/连续封板锁不通过滑块修改。

## 数据与实现

### 管线

1. `pipeline/select_directions.py`：读取 `../theme-radar/data/dashboard.json` 与行业雷达原始快照，自动选方向，写出 `data/directions.json`。
2. `pipeline/fetch_stock_raw.py`：抓取候选股 260 个交易日行情与复权、换手/股本/估值、25 日涨跌停、龙虎榜、机构席位、大宗交易、筹码分布、资金流；抓取全市场财务、业绩预告/快报、主营分项、分析师预测与审计意见。写出 `data/cache/stock_raw.pkl.gz`。
3. `pipeline/fetch_news_raw.py`：通过巨潮资讯公开检索抓取 161 只候选过去 365 天公告标题，同时抓取 Tushare `major_news` 近 7 日长篇财经新闻。写出 `data/cache/news_raw.pkl.gz`。
4. `pipeline/compute_stock_dashboard.py`：按 V0.2.1 计算方向层、31 项指标、分数、门槛、事件参考和展示图表数据。写出 `data/stock_dashboard.json`。
5. `pipeline/build_static.py`：将当前 JSON 注入静态页面并复制 CSS/JS 到 `dist/`。

重新计算当前快照：

```powershell
$py = 'C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$env:PYTHONUTF8 = '1'
& $py pipeline/select_directions.py
& $py pipeline/fetch_stock_raw.py
& $py pipeline/fetch_news_raw.py
& $py pipeline/compute_stock_dashboard.py
```

注意：

- Tushare token 从工作区现有 `theme-radar/.env` 读取，不写入本目录、JSON、前端或日志。
- `fetch_stock_raw.py` 的 VIP 财务接口使用 `page_size=5000`，避免 Tushare 单次上限导致报表被截断。
- 巨潮公告来自公开检索接口；Tushare `news`、`anns_d`、`research_report`、`cctv_news` 当前账户返回无权限，没有伪造接入。
- 新闻层只用当前可见来源；当前覆盖不是全来源覆盖。`major_news` 上一次抓取在接近限制前取得 5598 条近 7 日新闻，但未保证 Tushare 侧每条历史更新都完整。

### 数据源与单位

- 行情与市场行为：`daily`、`adj_factor`、`daily_basic`、`daily_basic`（全市场估值）、`moneyflow`、`limit_list_d`、`top_list`、`top_inst`、`block_trade`、`cyq_perf`
- 财务：`fina_indicator_vip`、`income_vip`、`balancesheet_vip`、`cashflow_vip`、`forecast_vip`、`express_vip`、`fina_mainbz_vip`、`fina_audit`、`report_rc`
- 公开信息：巨潮资讯全文公告检索、Tushare `major_news`
- 价格收益：复权收盘价对数收益；`daily.amount` 千元，资金流万元，处理时统一换算
- 财务时点：按 `ann_date ≤ asof` 与报告期取最新修订；C2 快报同比使用上年同期 `income` 的净利润计算
- 可比口径：C1/C2/C3/C4 使用申万一级行业 × 同报告期；行业样本不足 20 只回退同报告期全市场；C6 使用同行业 × 预测财年
- 估值：C5 的 PE 取该股近 250 个交易日中 PE_TTM>0 的历史分位（至少 60 个有效值）；PB 取同行业当日分位（行业不足 20 只回退全市场）；综合分中 C5 已反向

### 当前数据覆盖

- B1、B3、B4、B5、B6、B7、B8、B11、C1、C3、C4、C5、E1、E2、E3：161 只均有值
- B2：92 只有值，其余因最近 10 日方向上涨日不足或领先-滞后有效配对数不足
- B9：40 只事件样本；B10：35 只事件样本
- C2：93 只有效预告/快报同比；C6：5 只有效分析师预期修正（两窗口各至少 2 份、前值>0）；无覆盖不回退中性，诚实降低覆盖
- A1/A2：106 只匹配到产品分项关键词；55 只标“未验证/待研究”，不伪造纯度
- A3：5 只在近 90 日有方向相关、可机读的证据标题；其余忽略、不扣分、不阻断
- 新闻：91 只近 7 日出现直接主体事件，共 260 个去重事件组（公告 + 新闻）

## 限制与未完成项

1. **未滚动回测**：权重、阈值、角色规则均为原型；不应把当前排名理解为已验证策略。
2. **方向历史成员漂移**：B4 等方向路径按当前成员回看历史，存在幸存者偏差；概念成分仅有近期 25 日快照。
3. **A 类为公开信息初筛**：A1/A2 依赖 `fina_mainbz` 产品分项关键词，不能识别低毛利、权益比例、并表与真正订单弹性；A3 只按公告标题和 90 日窗口，不做正文 NLP。
4. **新闻层只是参考**：当前来源为巨潮公告 + Tushare major_news 可见源；只用公司直接主体关联，不把泛行业新闻分配至全部成分股；标题关键词情绪与事件去重是启发式；不做新闻回测与历史归档。
5. **E4/E5 是代理约束**：连续封板为当前连续涨跌停≥2 板代理，无法判断是否真实封死；审计/诉讼/处罚覆盖受标题和当前来源限制，未覆盖不等于无风险；仍需人工回看原始公告。
6. **B9/B10 小样本**：事件样本按方向划分后可能很少，百分位不稳定；B10 同日多原因龙虎榜只保留成交额最大一行，机构席位先去重；标题级事件聚合可能仍把同一事实的多份公告视作多个事件。
7. **C6 覆盖低**：分析师预测来源当前覆盖有限，不能解读为没有预期变化。
8. **行业雷达旧口径**：行业雷达既有 V1.1 评分沿用原口径，未因 V0.2.1 对数收益数据处理而整体重算；本页 B 项使用复权对数收益。
9. **不包含供给压力**：E6 已按 V0.2.1 删除；质押、减持、解禁、回购等接口只保留为数据源背景，不参与当前指标或门槛。

## GitHub Pages 自动更新

- 公开仓库：`Gongson/a-share-stock-radar`
- 公网看板：<https://gongson.github.io/a-share-stock-radar/>
- 工作流：`.github/workflows/daily-pages.yml`
- 定时：`00:00 UTC` = **北京时间每天 08:00**；也支持手动 `workflow_dispatch` 和向 `main` 推送代码触发
- Secret：`TUSHARE_TOKEN`，仅在抓取步骤通过环境变量读取，不写入代码、前端、缓存或报告
- Pages source：**GitHub Actions**
- 工作流每次会先检出公开的行业雷达 `Gongson/a-share-theme-radar`，抓取行业雷达原始快照并计算方向层，再自动选方向、抓取个股与新闻、计算31项指标、生成静态 `dist/` 并部署
- 任一抓取、计算或构建步骤失败时，工作流不会上传不完整产物，因此不会覆盖线上成功版本
- 每个定时或手动运行都会更新并提交 `reports/latest.md` 与 `reports/archive/<数据日>.md`，让公开仓库保持日常活动；不要把 `data/cache/`、`data/stock_dashboard.json` 或 `dist/` 提交进仓库
- GitHub Actions 的 cron 可能有数分钟排队延迟；周末、节假日时行业雷达和个股管线会自动回退到最近有日线的交易日

首次部署前，仓库需要：

1. `Settings → Secrets and variables → Actions` 新建 `TUSHARE_TOKEN`；
2. `Settings → Pages → Build and deployment → Source` 选择 **GitHub Actions**；
3. 手动运行一次 `Actions → Daily stock radar → Run workflow`，或向 `main` 推送代码；
4. 等 `build` 与 `deploy` 两个 job 变绿后访问公网地址。

## 静态构建与发布

```powershell
$py 'pipeline/build_static.py'
# 或：npm run build:static
```

输出：

- `dist/index.html`：已注入当前 JSON，使用相对资源路径
- `dist/styles.css`
- `dist/app.js`

`dist/` 可直接放到任意静态站点或 GitHub Pages 子路径。若沿用行业雷达的 GitHub Pages 发布节奏，建议将本目录的 `dist/` 作为独立静态产物部署，并在发布说明中同时标注：

`dist/index.html` 使用普通脚本与相对资源路径，也可以直接双击本地打开；但浏览器直接打开文件时公告外链需要联网，实时刷新与 `/api/*` 仅在使用 `server.mjs` 时可用。

- 数据日与新闻截止时点
- “原型权重/阈值未回测校准”
- 新闻来源覆盖有限、A1/A2 关键词初筛、C6 覆盖率低

## 目录

```
stock-radar/
  pipeline/
    select_directions.py
    fetch_stock_raw.py
    fetch_news_raw.py
    compute_stock_dashboard.py
    build_static.py
  data/
    directions.json
    stock_dashboard.json
    cache/stock_raw.pkl.gz
    cache/news_raw.pkl.gz
  public/
    index.html
    styles.css
    app.js
  server.mjs
  package.json
  README.md
```
