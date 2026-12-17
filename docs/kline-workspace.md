# K 线工作台 / K-line workspace

入口：Web 导航“K 线”，路径 `/kline`，可用 `/kline?code=600519` 直接查看。

本页面不需要模型 API Key，行情来自真实公开数据。使用现有 React、TypeScript、Recharts 组件；A 股红涨绿跌，主题继承现有界面。原分析、问股、持仓和历史 API 保持独立。

## 操作

输入沪深京股票代码或选择现有自选股。日 K / 周 K / 月 K 按钮切换周期，前复权 / 不复权下拉切换价格口径。MA5、MA10、MA20、MA60 可独立显示；副图切换 MACD、RSI 或 KDJ。成交量始终显示。

滚轮以鼠标位置为中心缩放；在价格图上按住鼠标拖动平移。也可使用 + / − 按钮、底部 Brush 区间选择、最近 100 根或全部。价格图取得焦点后，左右键平移、上下键缩放。

## 数据口径

新增 API：`GET /api/v1/stocks/{code}/chart?period=daily|weekly|monthly&adjustment=qfq|none&years=8`。只支持 A 股股票；指数与其他市场返回 422。years 可选 2–20，日历范围之外明确报错。

每个完整日线序列只取一个数据源。东方财富 AkShare stock_zh_a_hist 优先，新浪 stock_zh_a_daily 回退；两者均显式指定复权参数。东财原始成交量“手”乘 100 换为“股”，新浪已经是“股”；成交额均为元。复权不缩放成交量。没有拿不复权源冒充前复权，也不混合来源拼接价格。

数据源有硬等待上限和最多两个尝试，成功日线序列在进程内缓存五分钟，上限 16 个窗口。重新加载会重新读取 API，但缓存有效期内不强制绕过上游缓存。

交易日期由项目 XSHG 交易日历校验。使用北京时间的最近已收盘交易日作为截断；盘中不包含当天未收盘日 K。股票停牌或源缺失导致的缺口不填充，返回 warnings。日历不可用时停止图表取数；上游全失败返回 503，并清空之前股票/口径的图表，不生成模拟数据。

周线按自然交易周分组（周一到周五，跨年以所在周分组），月线按自然月分组。开盘取实际首交易记录，收盘取实际末交易记录，最高/最低取极值，成交量/成交额合计。K 线日期为末实际交易日，不伪造节假日价格。missing_sessions 和 is_partial 用于标记缺口或尚未结束的周期；缺口也可能源自停牌，不能直接判定为源错误。完整交易日的日 K 不等于当前周/月已经结束。

所有指标在周期聚合后计算，缩放和拖动仅改变可见范围，不重新从可见窗口起算。至少获取八个完整自然年加当年，为月 MA60 留出预热历史；新股或短历史不足时指标为 null。

- MA：5/10/20/60 根收盘价简单平均。
- MACD：复用 StockTrendAnalyzer 的 EMA12−EMA26，DEA=EMA9(DIF)，柱体=2×(DIF−DEA)；DIF 至少 26 根，DEA/柱体至少 34 根。
- RSI14：Wilder 平滑，前 14 次涨跌均值初始化；仅涨为 100，仅跌为 0，无涨跌为 50，预热期留空。与旧分析页 RSI6/12/24 的默认窗口不同。
- KDJ(9,3,3)：9 根最高/最低计算 RSV；K/D 初值 50，分别按 2/3 上值 + 1/3 新值递推；J=3K−2D。零价格区间 RSV=50，预热期留空。J 可超出 0–100，不强行裁剪。

## 验证与局限

数学/日历回归覆盖 OHLCV 聚合、国庆休市、重复日期、股/手单位、指标预热与 RSI 边界。真实行情抽查 600519 和 000001：各 2124 根日 K，独立核对 449 根周 K、106 根月 K；以新浪公开 qfq-factor 对照不复权 OHLC，逐根验证前复权和成交量，OHLC 舍入差为 0。

上述实际验收截至 2026-10-08（日 K 截断时为 2026-10-09 盘中）。没有虚构实时行情，也没有宣称免费源永远可用；东财在本机网络失败，验收实际使用新浪回退。前复权历史可因后续分红变化，历史复现应保存当时行情快照。没有验证北交所所有股票、长期停牌股和所有除权事件。

## English summary

The independent `/kline` page reuses Recharts for A-share candles, MA5/10/20/60, MACD, Wilder RSI14, KDJ, shares volume, mouse-wheel zoom and drag/Brush pan. The additive chart API explicitly requests forward-adjusted or unadjusted daily prices, validates XSHG sessions and aggregates weekly/monthly OHLCV before computing indicators. Partial periods and missing sessions are exposed. No prices are fabricated or forward-filled. Existing analysis/profile APIs are unchanged. Public providers may be unavailable; errors are visible rather than replaced by demo data.
