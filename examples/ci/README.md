# 把 AITP 接进你的 CI

AITP 提供 CI 专用入口，CI 只需要两个值：AITP 地址与 CI 令牌。

1. **生成令牌**：AITP → 设置 → CI 与通知 → 生成 CI 令牌（只展示一次，可绑定项目、设有效期）。
2. **配置变量**：
   - `AITP_BASE_URL`：例如 `http://127.0.0.1:8760`（Runner 能访问到的地址）。
   - `AITP_CI_TOKEN`：上一步生成的令牌，保存为 Secret / Masked 变量。
   - `AITP_PROJECT_ID` / `AITP_ENV_ID`：轮次所属项目与测试环境。
   - `AITP_SCRIPT_IDS`：要跑的自动化脚本 id，逗号分隔，可留空只跑接口用例。
3. **复制模板**：
   - GitHub Actions：`examples/ci/github-actions.yml` → 被测仓库 `.github/workflows/aitp.yml`
   - GitLab CI：`examples/ci/gitlab-ci.yml` → 被测仓库 `.gitlab-ci.yml`

模板流程一致：

```text
POST /api/v1/ci/runs          # 建轮次并投递接口 / 自动化执行
GET  /api/v1/ci/runs/{id}     # 轮询进度与通过 / 失败数
```

请求头统一带 `X-AITP-CI-Token`，令牌只存哈希、可随时吊销；接口白名单与项目范围由
AITP 的 CI 边界门禁（`check_ci_boundary`）守住。有失败用例时模板以非 0 退出，让 CI 变红。

> 本仓库自己的 CI（跑 AITP 门禁）在 `.github/workflows/gates.yml`、`.gitlab-ci.yml`
> 与 `.workflow/gates.yml`（Gitee Go），和这里的「被测项目触发 AITP」不是同一件事。
