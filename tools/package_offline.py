"""离线安装包打包脚本（跨平台）。

产出一个可直接拷进内网机器的 zip：

    aitp-offline-v2.9.3-windows-amd64.zip
    ├─ backend/ frontend/ ...          源码（含预构建 static，安装后不需要 Node）
    ├─ wheelhouse/                     当前平台的依赖轮子（pip download）
    ├─ install_offline.sh / .bat       建 venv + 离线装依赖
    ├─ MANIFEST.json                   版本、平台、Python、打包时间
    └─ README-OFFLINE.md               安装与启动步骤

    python tools/package_offline.py                 # 当前平台完整包（含依赖轮子）
    python tools/package_offline.py --no-wheels     # 只验包结构，安装时需联网装依赖
    python tools/package_offline.py --build         # 强制重建前端
    python tools/package_offline.py --out dist      # 指定输出目录

依赖：仅标准库；前端构建与依赖下载才需要本机 npm / pip 与网络。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from typing import Iterable

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(r'__version__\s*=\s*"([^"]+)"')

SKIP_DIRS = {
    ".git", ".venv", "venv", "__pycache__", ".mypy_cache", "node_modules",
    "data", "knowledge", "logs", "docs", "test-results", ".screenshots",
    "dist", "build", "eval_outputs", "playwright-mcp", ".playwright-mcp",
    ".idea", ".vscode", "frontend/test-results",
}
SKIP_SUFFIXES = {".pyc", ".pyo", ".db", ".log", ".tmp", ".bak", ".orig"}
SKIP_NAMES = {".env", ".DS_Store", "Thumbs.db", "results.json", ".state.json"}


def read_version() -> str:
    text = (ROOT / "backend" / "aitp" / "__init__.py").read_text(encoding="utf-8")
    match = VERSION_RE.search(text)
    if not match:
        raise SystemExit("无法从 backend/aitp/__init__.py 读取 __version__")
    return match.group(1)


def run_checked(cmd: list[str], cwd: pathlib.Path) -> None:
    print(f"    $ {' '.join(cmd)}  (cwd={cwd})", flush=True)
    # Windows 上 npm 是 npm.cmd，CreateProcess 不能直接执行批处理，必须过 shell
    if os.name == "nt" and cmd[0].lower().endswith((".cmd", ".bat")):
        subprocess.run(subprocess.list2cmdline(cmd), cwd=str(cwd), check=True, shell=True)
        return
    subprocess.run(cmd, cwd=str(cwd), check=True)


def ensure_frontend(force: bool) -> None:
    static_index = ROOT / "backend" / "aitp" / "static" / "index.html"
    if static_index.exists() and not force:
        print("[前端] 已存在 static 构建产物，跳过构建（--build 可强制重建）", flush=True)
        return
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("未找到 npm：请先安装 Node.js 20+，或在有构建产物的机器上打包")
    print("[前端] 构建中 ...", flush=True)
    run_checked([npm, "run", "build:only"], ROOT / "frontend")
    if not static_index.exists():
        raise SystemExit("前端构建结束但 backend/aitp/static/index.html 不存在")


def download_wheels(dest: pathlib.Path) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    print("[依赖] 下载当前平台轮子到 wheelhouse ...", flush=True)
    run_checked(
        [sys.executable, "-m", "pip", "download", "-r", "requirements.txt",
         "-d", str(dest), "--only-binary=:all:"],
        ROOT,
    )
    return len(list(dest.iterdir()))


_SIMPLE_SKIP = {name for name in SKIP_DIRS if "/" not in name}
_MULTI_SKIP = sorted(entry for entry in SKIP_DIRS if "/" in entry)


def _skip_dir(rel: pathlib.PurePosixPath) -> bool:
    if any(part in _SIMPLE_SKIP for part in rel.parts):
        return True
    text = rel.as_posix()
    return any(text == entry or text.startswith(entry + "/") for entry in _MULTI_SKIP)


def _skip_file(rel: pathlib.PurePosixPath) -> bool:
    if rel.name in SKIP_NAMES or rel.suffix in SKIP_SUFFIXES:
        return True
    return _skip_dir(rel)


def iter_files(root: pathlib.Path) -> Iterable[pathlib.Path]:
    """按 os.walk 剪枝遍历；pathlib.rglob 会钻进 node_modules/.venv 拖死打包。"""
    for dirpath, dirnames, filenames in os.walk(root):
        current = pathlib.Path(dirpath)
        dirnames[:] = sorted(
            name for name in dirnames
            if not _skip_dir(pathlib.PurePosixPath((current / name).relative_to(root).as_posix()))
        )
        for name in sorted(filenames):
            rel = pathlib.PurePosixPath((current / name).relative_to(root).as_posix())
            if _skip_file(rel):
                continue
            yield current / name


def copy_tree(dest: pathlib.Path) -> int:
    count = 0
    for path in iter_files(ROOT):
        target = dest / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        count += 1
    return count


def write_installers(pkg: pathlib.Path, has_wheels: bool) -> None:
    pip_line = (
        "pip install --no-index --find-links wheelhouse -r requirements.txt"
        if has_wheels else
        "pip install -r requirements.txt"
    )
    sh = f"""#!/usr/bin/env bash
# AITP 离线安装：建虚拟环境并安装依赖（前端已预构建，不需要 Node）
set -euo pipefail
cd "$(dirname "$0")"
PY="${{PYTHON:-python3}}"
"$PY" -m venv .venv
. .venv/bin/activate
{pip_line}
echo
echo "依赖安装完成。运行 ./start.sh 启动，浏览器打开 http://127.0.0.1:8760"
"""
    (pkg / "install_offline.sh").write_text(sh, encoding="utf-8", newline="\n")

    bat = f"""@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
py -3 -m venv .venv 2>nul || python -m venv .venv
if not exist ".venv\\Scripts\\activate.bat" (
  echo 创建虚拟环境失败：请安装 Python 3.11+ 并加入 PATH
  exit /b 1
)
call ".venv\\Scripts\\activate.bat"
{pip_line}
echo.
echo 依赖安装完成。运行 start.bat 启动，浏览器打开 http://127.0.0.1:8760
exit /b 0
"""
    (pkg / "install_offline.bat").write_text(bat, encoding="utf-8", newline="\r\n")

    readme = f"""# AITP 离线安装包 v{read_version()}

1. 确认本机有 Python 3.11+（Python 3.12 也可以）。
2. 安装依赖：
   - Windows：双击 `install_offline.bat`
   - macOS / Linux：`bash install_offline.sh`
3. 启动：
   - Windows：双击 `start.bat`
   - macOS / Linux：`./start.sh`
4. 浏览器打开 <http://127.0.0.1:8760>。

前端已预构建，安装与启动都不需要 Node.js。
{"依赖轮子已随包提供，安装过程不联网。" if has_wheels else "本包不含依赖轮子，安装依赖时需要联网访问 PyPI。"}
数据落在 `data/`（SQLite、密钥、日志），知识库 Markdown 落在 `knowledge/`，升级时保留这两个目录即可。
"""
    (pkg / "README-OFFLINE.md").write_text(readme, encoding="utf-8", newline="\n")


def sha256_of(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_zip(pkg: pathlib.Path, zip_path: pathlib.Path) -> None:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(pkg.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(pkg).as_posix())


def main() -> int:
    parser = argparse.ArgumentParser(description="打包 AITP 离线安装 zip")
    parser.add_argument("--out", default="dist", help="输出目录，默认 dist/")
    parser.add_argument("--no-wheels", action="store_true", help="不下载依赖轮子（安装需联网）")
    parser.add_argument("--build", action="store_true", help="强制重建前端")
    parser.add_argument("--keep-work", action="store_true", help="保留未压缩的临时目录")
    args = parser.parse_args()

    version = read_version()
    platform_tag = f"{platform.system().lower()}-{platform.machine().lower()}"
    name = f"aitp-offline-v{version}-{platform_tag}"
    out_dir = (ROOT / args.out).resolve()
    pkg = out_dir / name
    zip_path = out_dir / f"{name}.zip"

    if pkg.exists():
        shutil.rmtree(pkg)
    pkg.mkdir(parents=True)

    ensure_frontend(args.build)
    wheel_count = 0 if args.no_wheels else download_wheels(pkg / "wheelhouse")

    print("[复制] 源码与预构建产物 ...", flush=True)
    file_count = copy_tree(pkg)
    write_installers(pkg, has_wheels=not args.no_wheels)

    manifest = {
        "name": "AITP",
        "version": version,
        "builtAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "arch": platform.machine(),
        "wheels": wheel_count,
        "files": file_count,
    }
    (pkg / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )

    print("[压缩] 生成 zip ...", flush=True)
    make_zip(pkg, zip_path)
    size_mb = zip_path.stat().st_size / 1024 / 1024
    digest = sha256_of(zip_path)
    if not args.keep_work:
        shutil.rmtree(pkg)

    print()
    print(f"完成：{zip_path}")
    print(f"版本 {version} · {platform_tag} · {file_count} 个文件 · {wheel_count} 个轮子")
    print(f"大小 {size_mb:.1f} MB · SHA256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
