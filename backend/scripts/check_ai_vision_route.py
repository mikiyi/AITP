"""图片选路门禁：auto / local_only / 非法值回落 / 无本机视觉时丢图且不外发。

覆盖：
- 选路函数：auto 保持既有「视觉候选提前」行为；local_only 收窄到本机视觉档案；
  local_only 且无本机视觉时丢图并给出「未发送给任何第三方」说明；
  无图片时选路完全不介入（纯文本不受影响）；
- 配置读取：未给连接、合法值、非法值三种情况；
- 能力矩阵：mode / imageTarget / localOnlyBlocked 三段契约随配置变化。

    python backend/scripts/check_ai_vision_route.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码为 1。
"""

from __future__ import annotations

import pathlib
import shutil
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.ai import vision  # noqa: E402
from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from aitp.repositories.sys_config_repo import SysConfigRepository  # noqa: E402
from flask import Flask  # noqa: E402
from werkzeug.test import TestResponse  # noqa: E402

JsonDict = dict[str, Any]

_passed = 0
_failed = 0
_failures: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> bool:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"[PASS] {name}")
        return True
    _failed += 1
    _failures.append(name)
    print(f"[FAIL] {name}  {detail}")
    return False


class Api:
    def __init__(self, app: Flask) -> None:
        self.client = app.test_client()

    def call(self, method: str, path: str, payload: JsonDict | None = None,
             **kwargs: Any) -> tuple[TestResponse, JsonDict]:
        resp = self.client.open(path, method=method, json=payload, **kwargs)
        body = resp.get_json(silent=True)
        if body is None:
            body = {"code": -1, "message": "非 JSON 响应", "data": None}
        return resp, cast(JsonDict, body)

    def data(self, method: str, path: str, payload: JsonDict | None = None,
             **kwargs: Any) -> Any:
        _, body = self.call(method, path, payload, **kwargs)
        if body.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(
                f"{method} {path} 期望成功，实际 code={body.get('code')} msg={body.get('message')}"
            )
        return body.get("data")


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "check_vision.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1",
        port=8760,
        debug=False,
        db_path=db_path,
        log_path=workdir / "check_vision.log",
        deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


def fake(egress: str, supports: bool, name: str) -> Any:
    """轻量候选替身：选路只读 supports_vision / egress 两个字段。"""
    return SimpleNamespace(
        supports_vision=supports, egress=egress, profile_name=name, model=f"{name}-model",
    )


def test_order() -> None:
    """选路函数：三种模式 + 无图 + 全不支持视觉。"""
    cloud = fake("third_party", True, "cloud")
    local = fake("none", True, "local")
    text = fake("none", False, "text")

    cands, imgs, note = vision.order_for_images(
        [cloud, text, local], ["img"], vision.MODE_AUTO)
    check("auto：视觉候选提前且图片保留",
          list(cands) == [cloud, local, text] and imgs == ["img"] and note == "", str(cands))

    cands, imgs, note = vision.order_for_images(
        [cloud, text, local], ["img"], vision.MODE_LOCAL_ONLY)
    check("local_only：候选收窄到本机视觉档案",
          list(cands) == [local] and imgs == ["img"] and note == "", str(cands))

    cands, imgs, note = vision.order_for_images(
        [cloud, text], ["img"], vision.MODE_LOCAL_ONLY)
    check("local_only 无本机视觉：丢图且说明不外发",
          list(cands) == [cloud, text] and imgs == []
          and "未发送给任何第三方" in note, note)

    cands, imgs, note = vision.order_for_images(
        [cloud, text], [], vision.MODE_LOCAL_ONLY)
    check("无图片时选路不介入", list(cands) == [cloud, text] and imgs == [] and note == "",
          str(cands))

    cands, imgs, note = vision.order_for_images([text], ["img"], vision.MODE_AUTO)
    check("全部不支持视觉：丢图并说明", imgs == [] and "跳过图片" in note, note)


def test_mode(workdir: pathlib.Path) -> None:
    """配置读取：无连接 / 合法值 / 非法值。"""
    check("未给连接时回落 auto", vision.read_mode(None) == vision.MODE_AUTO)
    db_path = workdir / "mode.db"
    init_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        repo = SysConfigRepository(conn)
        repo.set_value(vision.MODE_KEY, vision.MODE_LOCAL_ONLY)
        check("配置 local_only 生效", vision.read_mode(conn) == vision.MODE_LOCAL_ONLY)
        repo.set_value(vision.MODE_KEY, "weird-value")
        check("非法值回落 auto", vision.read_mode(conn) == vision.MODE_AUTO)
        repo.set_value(vision.MODE_KEY, vision.MODE_AUTO)
        check("显式 auto 生效", vision.read_mode(conn) == vision.MODE_AUTO)
    finally:
        conn.close()


def test_api(api: Api, db_path: pathlib.Path) -> None:
    """能力矩阵契约：mode / imageTarget / localOnlyBlocked 随配置变化。"""
    created = api.data("POST", "/api/v1/settings/ai/profiles", {
        "name": f"CHECK视觉选路-{int(time.time())}",
        "provider": "ollama",
        "baseUrl": "http://127.0.0.1:11434",
        "model": "check-vl",
        "isLocal": True,
        "supportsVision": True,
    })
    profile_id = int(created["id"])
    try:
        cap = api.data("GET", "/api/v1/settings/ai/status")["capabilities"]["vision"]
        check("默认 auto 且图片目标为视觉档案",
              cap["mode"] == "auto" and cap["imageTarget"] is not None
              and cap["localOnlyBlocked"] is False, str(cap))
        check("默认 auto 的图片目标是本机视觉档案",
              cap["imageTarget"]["egress"] == "none", str(cap["imageTarget"]))

        api.data("PUT", "/api/v1/settings/config", {"items": [
            {"key": vision.MODE_KEY, "value": "local_only", "valueType": "string"},
        ]})
        cap = api.data("GET", "/api/v1/settings/ai/status")["capabilities"]["vision"]
        check("local_only 生效且图片目标仍为本机",
              cap["mode"] == "local_only" and cap["imageTarget"] is not None
              and cap["imageTarget"]["egress"] == "none" and cap["localOnlyBlocked"] is False,
              str(cap))

        api.data("PUT", f"/api/v1/settings/ai/profiles/{profile_id}",
                 {"supportsVision": False})
        cap = api.data("GET", "/api/v1/settings/ai/status")["capabilities"]["vision"]
        check("无本机视觉时禁用图片理解并给出不外发说明",
              cap["available"] is False and cap["localOnlyBlocked"] is True
              and cap["imageTarget"] is None
              and "未发送给任何第三方" in cap["reason"], str(cap))

        conn = sqlite3.connect(db_path)
        try:
            conn.execute("DELETE FROM sys_config WHERE config_key = ?", (vision.MODE_KEY,))
            conn.commit()
        finally:
            conn.close()
        cap = api.data("GET", "/api/v1/settings/ai/status")["capabilities"]["vision"]
        check("删键后回退 auto", cap["mode"] == "auto", str(cap))
    finally:
        api.data("DELETE", f"/api/v1/settings/ai/profiles/{profile_id}")


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_check_vision_"))
    try:
        db_path = workdir / "check_vision.db"
        api = Api(build_app(workdir))
        test_order()
        test_mode(workdir)
        test_api(api, db_path)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\n图片选路校验: PASS={_passed} FAIL={_failed}")
    if _failed:
        print("失败项：" + "；".join(_failures))
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
