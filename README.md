# DailyStockAI｜股票研究与监测系统

这是基于 [Daily Stock Analysis](https://github.com/ZhuLinsen/daily_stock_analysis) 的本地项目快照，用于学校技术实验室招新展示。项目将行情采集、规则筛选、分析报告、跟踪告警和复盘连接起来。上游项目采用 MIT 许可证；保留原许可证与第三方声明。本地扩展和文档整理使用了 AI 辅助开发。界面沿用上游 DSA 标识。

## 技术栈与架构

- 后端：Python、FastAPI、Pydantic、SQLAlchemy、SQLite。
- 前端：React、TypeScript、Vite、Tailwind CSS、Recharts；仓库另有 Electron 桌面端源代码，本包验收针对 Web。
- 行情：`data_provider/` 提供多源适配，由业务模块按各自口径获取快照、报价或日线。
- 分析：Python 规则和指标；可选 LiteLLM、Ollama 或项目支持的本地 CLI 后端，按用途分别配置。

```mermaid
flowchart LR
  Web[React 工作台] --> API[FastAPI 路由]
  API --> S[业务服务]
  S --> Q[多源行情适配]
  S --> F[Python 选股与技术指标]
  S --> T[异步分析任务]
  T --> M[可配置模型]
  M --> R[报告与结构化建议]
  R --> DB[(SQLite)]
  S --> DB
  W[告警轮询] --> DB
  W --> Q
  W --> N[可选通知]
```

## 目录导览

```text
DailyStockAI/
├── main.py、server.py、webui.py    启动入口
├── api/                           API 路由与数据契约
├── src/                           分析逻辑、服务、存储
├── data_provider/                 行情适配器
├── apps/                          Web 与桌面端源码
├── bot/、strategies/、templates/   消息渠道、策略、报告模板
├── tests/、evals/                  测试和评估
├── scripts/、docker/              辅助脚本与容器配置
└── docs/                          专题文档和实机截图
```

## 运行截图

以下截图来自本地空数据库演示环境，未加载个人报告或持仓。

![今日待办与首页](docs/images/home.png)

![条件选股工作台](docs/images/screening.png)

## 核心功能与边界

| 功能 | 实现与限制 |
| --- | --- |
| 条件选股 | Python 板块及因子筛选、行业配额、排名和覆盖率；普通筛选不调用模型。可选 AI 排序失败时回退因子排序。 |
| K 线 | 日、周、月线，前复权/不复权，均线、MACD、RSI、KDJ 与成交量；以数据日期和实际覆盖解释结果。 |
| 报告与 AI 建议 | 异步生成，支持查看已有报告和结构化 DecisionSignal；读取与生成分离，模型能力需要用户自行配置。 |
| 持仓 | 基于录入交易及流水计算成本、现金、权益和风险；报价失败可保留旧值并标注。 |
| 跟踪与复盘 | 区分风险、建议变化、已有告警记录和待更新报告；建议可显式确认转换为固定价格告警。启用规则不等于后台正在轮询。回测需要合格的历史数据与时间口径。 |

系统不会自动下单。行情源可能限流或无数据，空数据库不会提供现成个人报告、自选或持仓；未配置模型时不演示新生成报告。

## Windows 快速运行

解压后，在项目根目录打开 PowerShell（建议 Python 3.12；构建前端需要 Node.js 20.19+ 或兼容版本及 npm）：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c constraints-windows-py312.txt
Copy-Item .env.example .env
Push-Location apps/dsa-web
npm ci
npm run build
Pop-Location
.\.venv\Scripts\python.exe main.py --webui-only
```

访问 http://127.0.0.1:8000/ ，Ctrl+C 停止。若端口冲突，启动前设置 `$env:WEBUI_PORT = '8765'`。构建会生成 static 目录。需重建时在 `apps/dsa-web` 执行 `npm ci` 和 `npm run build`。依赖保留项目原有平台条件、extras 和带哈希的公开 wheel；约束文件固定这台 Windows/Python 3.12 的直接依赖，未锁定全部间接依赖。安装需要访问依赖仓库。

用 VS Code 打开解压目录。实际密钥、账户及代理应按需在自己的环境配置，不放入源码或公开交付。建议展示顺序：选股配置与覆盖说明 → K 线 → 讲解决策建议和价格告警；历史报告和告警触发仅在拥有真实记录时展示。

## 后续可优化

提高行情缓存命中与历史股票池覆盖；扩展基于交易日历的样本外验证；为不同进程的监控增加可验证心跳；增强结构化模型输出校验。以上为计划，不代表已实现。

运行验证记录见 [交付验证](docs/verification.md)。
