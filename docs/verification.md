# Web 交付验证

验证环境为 Windows、Python 3.12 与 Node.js 24。使用已安装的虚拟环境和前端依赖，在隔离目录构建 Vite 资源、使用示例环境变量和新建空数据库启动服务。没有执行全新系统安装。

- pip check 通过。保留上游依赖的平台标记、extras、版本限制及公开 wheel 哈希，补充 Pydantic 2 的直接依赖。Windows 约束文件仅记录直接依赖版本。
- 首页和条件选股页在 Edge 完成渲染。健康检查、今日待办、选股配置及监控状态接口返回 HTTP 200。
- 隔离副本使用 pytest 运行 tests/test_daily_workflow.py 和 tests/test_screening_workbench.py，共 62 项通过，4 项警告。夹具验证包含建议转告警、重复确认、价格缺失、选股及降级路径。未创建真实告警。
- 未验证全部历史测试、桌面打包、外部行情连续可用性、付费或本地模型生成、定时通知及真实交易结果。演示图来自空库页面。

在项目根目录安装 requirements-dev.txt 后可运行以下检查。

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_daily_workflow.py tests/test_screening_workbench.py -q
```
