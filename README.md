# AITestPlatform (AITP)

个人版 AI 测试工作台 —— **单用户、本地优先、离线可用**、**提示词工程、大模型调用数据脱敏**的质量管控工具。

当前版本 **v2.9.1**

把 AI 实验室、测试用例、缺陷、日志分析、SQL 分析、回归、报告、知识库、任务清单、工作台配置利用 AI 的 LLM 辅助测试工作，收进同一条闭环：**需求 → 测试点 → 用例 → 执行 → 缺陷 → 回归 → 报告 → 知识沉淀**。

- 数据全部保存在本机 SQLite（`data/aitp.db`），默认仅本机可访问
- AI 能力支持本地大模型（Ollama）及多种云端供应商
- 没有云端模型时自动降级到本地规则
- **技术栈**：后端 Python 3.11 + Flask + SQLite；前端 Vue 3 + TypeScript + Element Plus + Pinia + Vite；端到端用 Playwright

## 核心功能

### AI 实验室
- 23 项 AI 能力：需求确认、测试点脑图、用例生成、XMind 转用例、缺陷分析、日志排查、SQL 分析、回归清单、报告生成、接口测试设计、自动化脚本生成、性能脚本生成等
- 知识库问答助手：支持纯检索、纯 LLM、混合三种模式
- 输出结构校验与生成去重

### 测试资产
- 项目与版本管理（含项目干系人）
- 需求管理：支持文档与图片附件、批量拆分导入
- 测试节点层级：可配置 1-6 级角色
- 测试用例：树形浏览、xlsx 导入导出、覆盖矩阵
- 缺陷管理：编号全局唯一（BUG-/AI_BUG-/Auto_BUG-）、截图上传
- 断言库与数据库查询检查点
- 知识库：待审池 → 正式库、版本化、引用保护
- 回归清单与执行矩阵

### AI 质量评测（v2.8.0+）
- 评测集管理：private/holdout/public 三种可见性
- 18 项指标：任务成功率、错误率、幻觉率、风险加权错误率、指令遵循率、工具调用 F1 等
- 跑批生命周期：run_key 幂等提交、心跳超时接管、断点续跑
- 发布门禁：四档结论（insufficient/warn/pass/fail）

### UI 自愈（v2.9.0+）
- 三档模式：关闭 / 仅给建议 / 自动验证后重试
- 元素改版后自动定位替代方案
- 事件审批与批量处理

### 需求→用例流水线（v2.9.0+）
- 固定三步：需求评审 → 测试点拆解 → 用例生成
- 草稿隔离、人工闸门、采纳后物化
- 覆盖审计与生成去重

### 自动化
- 脚本资产：Web/App/接口自动化、性能、数据库脚本
- 场景自动化：Web 场景/App 场景/接口场景
- 定时调度与执行结果回写

### 探索性测试
- MCP 驱动真实浏览器探索
- 证据包：截图、日志切片、网络快照、控制台错误

### MCP 服务端
- JSON-RPC 2.0 协议
- 只读工具优先，可选写权限
- Bearer 令牌认证与调用留痕

### 外部平台导入
- 禅道 / Jira / TestLink 只读单向导入

## 快速开始

**Windows**
```bat
start.bat
```

**macOS / Linux**
```bash
./start.sh
```

首次运行会创建虚拟环境、安装依赖、构建前端，随后在 <http://127.0.0.1:8760> 启动。

停止服务：
```bat
stop.bat          :: Windows
```
```bash
./stop.sh         # macOS / Linux
```

### Docker 部署
```bash
docker compose up -d --build
docker compose logs -f
docker compose down
```

### 离线安装包
```bash
python tools/package_offline.py
```

## 环境要求

- Python 3.11+（推荐 3.11/3.12）
- SQLite 3.34+ 且带 FTS5 trigram
- Node.js 20+（仅首次构建前端需要）

## 质量门禁

```bash
python backend/scripts/run_all_checks.py
```

共 92 项确定性门禁，覆盖全站核心功能。

## 端到端测试

```bash
cd frontend && npx playwright install chromium
cd frontend && npx playwright test
```

当前 29 个 spec / 99 条用例，隔离环境运行。

## 目录结构

```
backend/
  aitp/
    api/          52 个蓝图 / 577 个接口
    ai/           适配器、脱敏、成本、输出校验
    common/       常量、校验、分页、安全工具
    db/           连接与迁移（93 份）
    repositories/ 参数化 SQL 仓储层
    services/     业务服务层
    prompts/      提示词模板库
    eval/         AI 评测子包
frontend/
  src/
    api/          统一请求层
    components/   通用组件
    views/        页面组件
  e2e/            Playwright 端到端测试
data/             运行时数据
knowledge/        知识库 Markdown 落盘
```

## 许可证

本项目采用 [Apache License 2.0](./LICENSE) 开源。