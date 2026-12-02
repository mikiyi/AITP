# MCP 示例

AITP 有两层 MCP 能力，用法不同：

| 场景 | 用什么 | 传输 |
| --- | --- | --- |
| 让外部 Agent（Cursor 等）查 AITP 里的项目、用例、缺陷、执行结论 | AITP 内置 MCP 端点 `/api/v1/mcp` | HTTP POST + JSON-RPC |
| 让 AI 驱动真实浏览器做探索性测试 / UI 自愈 | `backend/scripts/browser_mcp_server.py` | stdio |

`backend/scripts/mock_mcp_server.py` 是同一套协议的无浏览器桩，供门禁、E2E 和演示使用。

## 1. AITP 内置 MCP 端点

启用与发令牌：设置 → AI 设置 → MCP（开启后生成令牌，令牌只展示一次）。
端点只接受本机回环访问；写工具（`bugs.draft.create`）只写入缺陷待审区，仍需在 AITP 里人工确认。

- 协议版本与客户端协商（2024-11-05 / 2025-03-26 / 2025-06-18），支持批量请求，通知不回包。
- 令牌可绑定项目白名单；页面可设每分钟调用上限（0 = 不限，默认 120）。
- 开启「本地访问口令」后 MCP 仍可用：MCP 有自己的回环 + 令牌边界，不参与浏览器口令。

可用工具（只读为主）：

```text
# 只读：资产与证据
projects.list / projects.context / quality.dashboard
cases.search / cases.get / requirements.search / requirements.get
traceability.matrix / plans.list / runs.recent / runs.summary / runs.cases
reports.list / reports.get / bugs.search
knowledge.search / environments.list / automation.scripts
exploratory.sessions / uiheal.events / release_gates.list
insights.failure_clusters / insights.case_impact / cases.dedup

# 草稿（需开「允许写入」）
bugs.draft.create / knowledge.draft.create / todo.create

# 执行（需同时开「允许写入」与「允许执行」；生产环境还需「允许生产执行」）
automation.run / scenarios.run / schedules.trigger / pipeline.start
```

另支持 MCP 原生 `resources`（项目上下文 / 用例 / 轮次 / 报告 / 知识）与
`prompts`（需求评审 / 用例生成 / 失败归因 / 回归清单）。

Cursor 配置示例：把 `cursor-mcp.json` 合进 Cursor 的 MCP 配置，替换 `<AITP_MCP_TOKEN>`。

手工验证：

```bash
curl -s http://127.0.0.1:8760/api/v1/mcp \
  -H "Authorization: Bearer <AITP_MCP_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

## 2. 浏览器 MCP 服务（stdio）

探索性测试与 UI 自愈默认通过它驱动真实 Chromium：

```bash
pip install playwright
python -m playwright install chromium
python backend/scripts/browser_mcp_server.py          # 默认有头
AITP_MCP_HEADLESS=1 python backend/scripts/browser_mcp_server.py  # 无头
```

Claude Desktop 配置示例见 `claude-desktop-browser.json`（把 `<AITP_HOME>` 换成仓库绝对路径，
Windows 上 `command` 建议写 `python.exe` 的完整路径）。

钉住的工具集：`browser_navigate` / `browser_click` / `browser_type` / `browser_snapshot` /
`browser_screenshot` / `browser_console_messages` / `browser_network_requests` /
`browser_find` / `browser_probe`。其中 `browser_find` / `browser_probe` 缺失时，
UI 自愈自动关闭，场景步骤维持原来的失败行为。

## 3. 演示用桩

```bash
python backend/scripts/mock_mcp_server.py
```

`AITP_MCP_HEAL_FAIL`、`AITP_MCP_HEAL_LOCATOR`、`AITP_MCP_HEAL_CANDIDATES` 可确定性注入
「定位器失效 → 找到候选 → 验证通过」的自愈链路，5 分钟演示见根目录 `DEMO.md`。
