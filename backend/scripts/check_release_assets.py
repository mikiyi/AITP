"""发布资产一致性门禁（V2.9.1 发布收尾）。

    python backend/scripts/check_release_assets.py

纯本地静态检查，不建库、不起服务、不联网。断言：
  1) 版本在 后端 __version__ / 迁移 APP_VERSION / MCP SERVER_VERSION /
     package.json（含 lock）/ 中英 README / 应用内帮助文档 一致；
  2) Dockerfile 与 docker-compose.yml 的构建、端口、挂卷、健康检查语义；
  3) .dockerignore 排除运行时数据与密钥，不误伤构建所需目录；
  4) 离线包脚本可编译、含轮子与安装脚本，且没有本机私有路径；
  5) DEMO.md、GitLab CI、GitHub Action、CI/MCP 示例逐项在位；
  6) README / 帮助文档确实记录了发布收尾能力与当前门禁规模。
"""

from __future__ import annotations

import json
import pathlib
import re
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]

_passed = 0
_failed = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"[PASS] {name}")
    else:
        _failed += 1
        print(f"[FAIL] {name}  {detail}")


def read(rel: str) -> str:
    path = ROOT / rel
    if not path.exists():
        check(f"文件存在：{rel}", False)
        return ""
    return path.read_text(encoding="utf-8")


def first(pattern: str, text: str) -> str:
    match = re.search(pattern, text)
    return match.group(1) if match else ""


def load_json(rel: str) -> Any:
    text = read(rel)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        check(f"JSON 可解析：{rel}", False, str(exc))
        return None


def main() -> int:
    init_version = first(r'__version__\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"', read("backend/aitp/__init__.py"))
    app_version = first(r'APP_VERSION\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"', read("backend/aitp/db/migrator.py"))
    mcp_version = first(r'SERVER_VERSION\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"', read("backend/aitp/api/mcp.py"))
    package = load_json("frontend/package.json")
    lock = load_json("frontend/package-lock.json")
    pkg_version = str(package.get("version") if isinstance(package, dict) else "")
    lock_version = str(lock.get("version") if isinstance(lock, dict) else "")
    lock_root = ""
    if isinstance(lock, dict):
        packages = lock.get("packages")
        if isinstance(packages, dict):
            root_entry = packages.get("")
            if isinstance(root_entry, dict):
                lock_root = str(root_entry.get("version") or "")
    readme = read("README.md")
    readme_en = read("README.en.md")
    help_text = read("frontend/src/views/settings/productHelpContent.ts")
    readme_version = first(r"当前版本 \*\*v([0-9]+\.[0-9]+\.[0-9]+)\*\*", readme)
    readme_en_version = first(r"Current version \*\*v([0-9]+\.[0-9]+\.[0-9]+)\*\*", readme_en)
    help_version = first(
        r"RELEASE_NOTES[\s\S]{0,200}?version:\s*'v([0-9]+\.[0-9]+\.[0-9]+)'", help_text
    )

    versions = {
        "后端起版本": init_version,
        "迁移常量": app_version,
        "MCP 服务": mcp_version,
        "package.json": pkg_version,
        "package-lock": lock_version,
        "package-lock 根包": lock_root,
        "README": readme_version,
        "README.en": readme_en_version,
        "帮助文档": help_version,
    }
    for label, value in versions.items():
        check(f"版本已读取：{label}", bool(value), f"value={value!r}")
    check("版本九处一致", len(set(versions.values())) == 1, f"实际 {versions}")
    version = init_version or "0.0.0"

    # ---- Dockerfile ----
    dockerfile = read("Dockerfile")
    check("Dockerfile 多阶段构建", dockerfile.count("FROM ") >= 2)
    check("前端用 Node 20 构建", bool(re.search(r"FROM node:20", dockerfile)))
    check("运行时为 Python 3.11", bool(re.search(r"FROM python:3\.11", dockerfile)))
    check("Dockerfile 构建前端", "npm run build" in dockerfile)
    check("静态产物来自构建阶段", bool(re.search(r"COPY --from=\w+ .*static", dockerfile)))
    check("安装 Python 依赖", "pip install" in dockerfile and "requirements.txt" in dockerfile)
    check("容器内显式允许非回环", "AITP_ALLOW_PUBLIC_BIND=1" in dockerfile and "AITP_HOST=0.0.0.0" in dockerfile)
    check("声明健康检查", "HEALTHCHECK" in dockerfile)
    check("声明数据与知识卷", "/app/data" in dockerfile and "/app/knowledge" in dockerfile)
    check("入口指向 backend/run.py", "backend/run.py" in dockerfile)
    check("安装中文字体", "fonts-noto-cjk" in dockerfile)
    check("打包说明文档", "DEMO.md" in dockerfile)

    # ---- docker-compose ----
    compose = read("docker-compose.yml")
    check("compose 只映射回环端口", "127.0.0.1:8760:8760" in compose and "0.0.0.0:8760" not in compose)
    check("compose 挂载数据目录", "./data:/app/data" in compose)
    check("compose 挂载知识目录", "./knowledge:/app/knowledge" in compose)
    check("compose 挂载日志目录", "./logs:/app/logs" in compose)
    check("compose 使用当前目录构建", "build:" in compose and "context: ." in compose)
    check("compose 健康检查", "healthcheck:" in compose and "/api/v1/health" in compose)
    check("compose 重启策略", "restart: unless-stopped" in compose)

    # ---- .dockerignore ----
    dockerignore = read(".dockerignore")
    ignore_lines = {
        line.strip() for line in dockerignore.splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for entry in ("data", "knowledge", "logs", ".git", ".venv", "node_modules", ".env", "docs"):
        check(f".dockerignore 排除 {entry}", entry in ignore_lines)
    check(".dockerignore 不排除 DEMO.md", "DEMO.md" not in ignore_lines)
    check(".dockerignore 不排除 frontend", "frontend" not in ignore_lines and "frontend/" not in ignore_lines)
    check(".dockerignore 不排除 backend", "backend" not in ignore_lines and "backend/" not in ignore_lines)

    # ---- 离线包脚本 ----
    offline_path = ROOT / "tools" / "package_offline.py"
    check("离线包脚本存在", offline_path.exists())
    offline = offline_path.read_text(encoding="utf-8") if offline_path.exists() else ""
    if offline:
        try:
            compile(offline, "tools/package_offline.py", "exec")
            check("离线包脚本可编译", True)
        except SyntaxError as exc:
            check("离线包脚本可编译", False, str(exc))
    check("离线包包含 wheelhouse", "wheelhouse" in offline)
    check("离线包生成 POSIX 安装脚本", "install_offline.sh" in offline)
    check("离线包生成 Windows 安装脚本", "install_offline.bat" in offline)
    check("离线包写 MANIFEST", "MANIFEST.json" in offline)
    check("离线安装走 --no-index", "--no-index" in offline)
    check("离线包跨平台判定", "os.name" in offline and "zipfile" in offline)
    check(
        "离线包无本机绝对路径",
        not re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]", offline)
        and not re.search(r"(?:^|[^A-Za-z])/(?:Users|home|root)/", offline),
    )
    check(".gitignore 忽略 dist/", "/dist/" in read(".gitignore"))

    # ---- DEMO ----
    demo = read("DEMO.md")
    for token in ("5 分钟", "seed_demo.py", "docker compose", "AI 流水线", "采纳", "examples/ci", "examples/mcp"):
        check(f"DEMO.md 覆盖：{token}", token in demo)

    # ---- CI ----
    gitlab = read(".gitlab-ci.yml")
    check("GitLab CI 存在 gates job", bool(re.search(r"^gates:", gitlab, re.MULTILINE)))
    check("GitLab CI 跑全量门禁", "run_all_checks.py" in gitlab)
    check("GitLab CI 排除长时审计门禁", "--skip-name check_isolation_matrix" in gitlab)
    check("GitLab CI 归档 JSON 报告", "logs/gates.json" in gitlab)
    github = read(".github/workflows/gates.yml")
    check("GitHub Action 存在 gates job", bool(re.search(r"^  gates:", github, re.MULTILINE)))
    check("GitHub Action 跑全量门禁", "run_all_checks.py" in github)
    gitee = read(".workflow/gates.yml")
    check("Gitee Go 流水线在位", "run_all_checks" in gitee)
    ci_readme = read("examples/ci/README.md")
    check("CI 示例说明令牌请求头", "X-AITP-CI-Token" in ci_readme)
    for rel in ("examples/ci/github-actions.yml", "examples/ci/gitlab-ci.yml"):
        text = read(rel)
        check(f"{rel} 触发 CI 轮次", "/api/v1/ci/runs" in text)
        check(f"{rel} 轮询并按失败退出", "failed" in text and "raise SystemExit" in text)

    # ---- MCP ----
    mcp_readme = read("examples/mcp/README.md")
    check("MCP 示例说明内置端点", "/api/v1/mcp" in mcp_readme)
    check("MCP 示例说明浏览器服务", "browser_mcp_server.py" in mcp_readme)
    check("MCP 示例说明 mock 服务", "mock_mcp_server.py" in mcp_readme)
    check("浏览器 MCP 脚本存在", (ROOT / "backend/scripts/browser_mcp_server.py").exists())
    check("mock MCP 脚本存在", (ROOT / "backend/scripts/mock_mcp_server.py").exists())
    cursor = load_json("examples/mcp/cursor-mcp.json")
    servers = cursor.get("mcpServers") if isinstance(cursor, dict) else None
    aitp_entry = servers.get("aitp") if isinstance(servers, dict) else None
    check("Cursor 示例 JSON 结构", isinstance(aitp_entry, dict))
    if isinstance(aitp_entry, dict):
        check("Cursor 示例指向内置端点", str(aitp_entry.get("url") or "").endswith("/api/v1/mcp"))
        headers = aitp_entry.get("headers")
        auth = str(headers.get("Authorization") or "") if isinstance(headers, dict) else ""
        check("Cursor 示例带 Bearer 占位", auth.startswith("Bearer <"))
    claude = load_json("examples/mcp/claude-desktop-browser.json")
    claude_servers = claude.get("mcpServers") if isinstance(claude, dict) else None
    browser_entry = claude_servers.get("aitp-browser") if isinstance(claude_servers, dict) else None
    check("Claude Desktop 示例结构", isinstance(browser_entry, dict))
    if isinstance(browser_entry, dict):
        args = browser_entry.get("args")
        arg_text = " ".join(str(item) for item in args) if isinstance(args, list) else ""
        check("Claude Desktop 指向浏览器 MCP", "browser_mcp_server.py" in arg_text)
        env = browser_entry.get("env")
        check("Claude Desktop 默认无头", isinstance(env, dict) and env.get("AITP_MCP_HEADLESS") == "1")
    for rel in ("examples/ci/README.md", "examples/ci/github-actions.yml",
                "examples/ci/gitlab-ci.yml", "examples/mcp/cursor-mcp.json",
                "examples/mcp/claude-desktop-browser.json", "examples/mcp/README.md"):
        text = read(rel)
        check(f"{rel} 不含真实模型 Key", "sk-" not in text and "Bearer ey" not in text)

    # ---- 文档同步 ----
    check("中文 README 记录当前版本", f"v{version}" in readme)
    check("英文 README 记录当前版本", f"v{version}" in readme_en)
    check("中文 README 记录 Docker 部署", "### Docker 部署" in readme)
    check("中文 README 记录离线安装包", "### 离线安装包" in readme)
    check("中文 README 链接 DEMO", "DEMO.md" in readme)
    check("中文 README 链接 CI 示例", "examples/ci" in readme)
    check("中文 README 链接 MCP 示例", "examples/mcp" in readme)
    check("英文 README 记录 Docker", "### Docker" in readme_en)
    check("英文 README 记录离线包", "### Offline package" in readme_en)
    check("英文 README 链接 DEMO", "DEMO.md" in readme_en)
    check("帮助文档记录当前版本", f"v{version}" in help_text)
    check("帮助文档记录发布资产门禁", "check_release_assets" in help_text)

    script_count = len(sorted((ROOT / "backend" / "scripts").glob("check_*.py")))
    check("README 门禁规模与脚本数一致", f"runner 实际执行 {script_count} 项" in readme,
          f"实际 check_*.py={script_count}")
    check("帮助文档门禁规模与脚本数一致", f"value: '{script_count} 个'" in help_text,
          f"实际 check_*.py={script_count}")
    check("README 门禁表包含本门禁", "`check_release_assets.py`" in readme)

    print(f"\n发布资产：PASS={_passed} FAIL={_failed}")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
