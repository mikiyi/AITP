"""模块树验收脚本（BUG-43 回归门禁）。

在临时库上验证：
- /modules/tree 出参契约：任意深度都带 camelCase 的 id/nodeType/parentId
- 创建未传 nodeType 时按父级顺推：顶级=module、模块下=submodule、子模块下=feature
- 显式 nodeType 被尊重；功能点下再挂子节点被深度上限拒绝
- 节点能力绑定接口对合法 id 正常（不再出现 undefined 路径）
- 手工单标签需求按「标签 → 需求标题」补全并关联，版本/项目过滤与幂等性保持
- 迁移 059：按深度回填层级角色，软删行不受影响

    python backend/scripts/check_module_tree.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码为 1。
"""

from __future__ import annotations

import pathlib
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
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
    db_path = workdir / "check_module_tree.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1",
        port=8760,
        debug=False,
        db_path=db_path,
        log_path=workdir / "check_module_tree.log",
        deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


def walk(nodes: list[JsonDict], depth: int = 1) -> Iterator[tuple[JsonDict, int]]:
    for node in nodes:
        yield node, depth
        yield from walk(node.get("children") or [], depth + 1)


def check_tree_contract(api: Api, project_id: int) -> None:
    top = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "模块A", "nodeType": "module",
    })
    mid = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "子模块A", "nodeType": "submodule",
        "parentId": top["id"],
    })
    api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "功能A", "nodeType": "feature",
        "parentId": mid["id"],
    })
    tree = api.data("GET", f"/api/v1/modules/tree?projectId={project_id}")["tree"]
    levels = list(walk(tree))
    check("树回传三级结构", len(levels) == 3, str(len(levels)))
    check("任意深度都带 camelCase 契约字段",
          all(isinstance(n.get("id"), int) and n.get("nodeType") in
              ("module", "submodule", "feature") and "parentId" in n
              for n, _ in levels),
          str([{k: n.get(k) for k in ("id", "nodeType", "node_type")} for n, _ in levels])[:300])
    check("深度与角色对应",
          [n.get("nodeType") for n, _ in levels] == ["module", "submodule", "feature"],
          str([n.get("nodeType") for n, _ in levels]))
    check("节点带路径与引用计数",
          all(str(n.get("path") or "").count("/") >= d - 1 and "references" in n
              for n, d in levels),
          str([n.get("path") for n, _ in levels])[:200])

    caps = api.data("GET", f"/api/v1/modules/{mid['id']}/capabilities")
    check("合法 id 的能力绑定接口正常", isinstance(caps, dict), str(caps)[:200])


def check_create_defaults(api: Api, project_id: int) -> None:
    top = api.data("POST", "/api/v1/modules", {"projectId": project_id, "name": "默认顶级"})
    check("未传层级顶级默认 module", top.get("nodeType") == "module", str(top)[:200])
    mid = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "默认二级", "parentId": top["id"],
    })
    check("模块下未传层级默认 submodule", mid.get("nodeType") == "submodule", str(mid)[:200])
    leaf = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "默认三级", "parentId": mid["id"],
    })
    check("子模块下未传层级默认 feature", leaf.get("nodeType") == "feature", str(leaf)[:200])

    explicit = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "显式功能", "parentId": top["id"],
        "nodeType": "feature",
    })
    check("显式层级被尊重", explicit.get("nodeType") == "feature", str(explicit)[:200])

    _, body = api.call("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "越界四级", "parentId": leaf["id"],
    })
    check("功能点下挂子节点被拒绝", body.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(body)[:200])

    # B6 回归锁：子树级联删除；子树内仍有用例/缺陷/知识时整棵拒绝
    case_row = api.data("POST", "/api/v1/test-cases", {
        "projectId": project_id, "title": "子树保护用例", "moduleId": mid["id"],
        "caseType": "ui", "priority": "P2",
    })
    _, blocked = api.call("DELETE", f"/api/v1/modules/{mid['id']}?projectId={project_id}")
    check("子树挂用例时整棵拒绝删除", blocked.get("code") == ErrorCode.RESOURCE_REFERENCED,
          str(blocked)[:200])
    _, batch_blocked = api.call("POST", "/api/v1/modules/batch-delete", {
        "projectId": project_id, "ids": [top["id"]],
    })
    check("批量删除同样校验子树数据", batch_blocked.get("code") == ErrorCode.RESOURCE_REFERENCED,
          str(batch_blocked)[:200])
    api.data("DELETE", f"/api/v1/test-cases/{case_row['id']}?projectId={project_id}")
    removed = api.data("DELETE", f"/api/v1/modules/{leaf['id']}?projectId={project_id}")
    check("清空数据后叶子节点可删除", removed.get("deleted") is True, str(removed)[:200])
    _, again = api.call("DELETE", f"/api/v1/modules/{leaf['id']}?projectId={project_id}")
    check("删除不存在的节点返回 404", again.get("code") == ErrorCode.RESOURCE_NOT_FOUND,
          str(again)[:200])

    cascade_root = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "级联根", "nodeType": "module",
    })
    cascade_mid = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "级联子", "parentId": cascade_root["id"],
    })
    api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "级联孙", "parentId": cascade_mid["id"],
    })
    cascaded = api.data(
        "DELETE", f"/api/v1/modules/{cascade_root['id']}?projectId={project_id}")
    check("空子树级联删除", cascaded.get("deleted") is True and cascaded.get("nodes") == 3,
          str(cascaded)[:200])

    batch_one = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "批量A", "nodeType": "module",
    })
    batch_one_leaf = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "批量A子", "parentId": batch_one["id"],
    })
    batch_two = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "批量B", "nodeType": "module",
    })
    batch_result = api.data("POST", "/api/v1/modules/batch-delete", {
        "projectId": project_id,
        "ids": [batch_one["id"], batch_one_leaf["id"], batch_two["id"]],
    })
    check("批量删除空子树并按祖先去重",
          batch_result.get("roots") == 2 and batch_result.get("deleted") == 3,
          str(batch_result)[:200])
    api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "功能B", "parentId": mid["id"],
    })


def check_case_tree_contract(api: Api, project_id: int) -> None:
    """用例树与模块树同一出参契约（BUG-43 同类：/test-cases/tree 曾回 raw 行）。"""
    tree = api.data("GET", f"/api/v1/modules/tree?projectId={project_id}")["tree"]
    leaf = next(n for n, d in walk(tree) if d == 3)
    api.data("POST", "/api/v1/test-cases", {
        "projectId": project_id, "title": "树契约用例", "moduleId": leaf["id"],
        "caseType": "ui", "priority": "P2",
    })
    data = api.data("GET", f"/api/v1/test-cases/tree?projectId={project_id}")
    levels = list(walk(data["list"]))
    check("用例树任意深度带 camelCase 契约",
          all(isinstance(n.get("id"), int) and n.get("nodeType") in
              ("module", "submodule", "feature") for n, _ in levels),
          str([n.get("nodeType") for n, _ in levels])[:200])
    check("用例树节点带用例计数字段",
          all("caseCount" in n and "cases" in n for n, _ in levels),
          str([{k: n.get(k) for k in ("caseCount",)} for n, _ in levels])[:200])
    hit = next((n for n, _ in levels if n["id"] == leaf["id"]), {})
    check("用例挂到功能点节点", int(hit.get("caseCount") or 0) >= 1, str(hit)[:200])


def check_auto_create_from_requirements(api: Api, workdir: pathlib.Path, project_id: int) -> None:
    now = "2026-11-30T00:00:00+00:00"
    conn = sqlite3.connect(workdir / "check_module_tree.db")
    try:
        cur = conn.execute(
            "INSERT INTO biz_project_version (project_id, version_code, name, status, sort_order,"
            " created_at, updated_at) VALUES (?, 'V1.0', 'V1.0', 'active', 1, ?, ?)",
            (project_id, now, now),
        )
        version_one = int(cur.lastrowid or 0)
        cur = conn.execute(
            "INSERT INTO biz_project_version (project_id, version_code, name, status, sort_order,"
            " created_at, updated_at) VALUES (?, 'V2.0', 'V2.0', 'active', 2, ?, ?)",
            (project_id, now, now),
        )
        version_two = int(cur.lastrowid or 0)
        conn.commit()
    finally:
        conn.close()

    linked_module = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "已归属功能点", "nodeType": "feature",
    })
    single = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "versionId": version_one, "title": "手机号验证码登录",
        "status": "approved", "source": "手工录入", "tags": "自动创建标签",
    })
    multi = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "versionId": version_one, "title": "支付回归",
        "status": "approved", "source": "手工录入", "tags": "自动创建多级/支付",
    })
    empty = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "versionId": version_one, "title": "无标签需求",
        "status": "approved", "source": "手工录入", "tags": "   ",
    })
    linked = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "versionId": version_one, "title": "已有归属需求",
        "status": "approved", "source": "手工录入", "tags": "自动创建标签",
        "moduleId": linked_module["id"],
    })
    other_version = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "versionId": version_two, "title": "其他版本需求",
        "status": "approved", "source": "手工录入", "tags": "其他版本标签",
    })
    other_project = api.data("POST", "/api/v1/projects", {"name": "门禁其他项目", "code": "GATE-MT-2"})
    other_project_req = api.data("POST", "/api/v1/requirements", {
        "projectId": other_project["id"], "title": "其他项目需求",
        "status": "approved", "source": "手工录入", "tags": "其他项目标签",
    })

    result = api.data("POST", "/api/v1/modules/auto-create", {
        "projectId": project_id, "versionId": version_one,
    })
    check("单标签与空标签需求都建点关联",
          result.get("created") == 5 and result.get("linked") == 3
          and result.get("skipped") == 1 and result.get("total") == 4,
          str(result))

    tree = api.data("GET", f"/api/v1/modules/tree?projectId={project_id}")["tree"]
    by_path = {node.get("path", "").split("/", 1)[-1]: node for node, _ in walk(tree)}
    single_node = by_path.get("自动创建标签/手机号验证码登录", {})
    check("手工单标签需求按标签→标题建树并关联",
          single_node.get("nodeType") == "submodule"
          and api.data("GET", f"/api/v1/requirements/{single['id']}?projectId={project_id}").get("modulePath")
          == "自动创建标签/手机号验证码登录",
          str(single_node)[:200])
    check("多段标签路径保持原有行为",
          api.data("GET", f"/api/v1/requirements/{multi['id']}?projectId={project_id}").get("modulePath")
          == "自动创建多级/支付",
          str(api.data("GET", f"/api/v1/requirements/{multi['id']}?projectId={project_id}")))
    check("已有归属需求跳过，空标签需求用标题兜底建点",
          api.data("GET", f"/api/v1/requirements/{linked['id']}?projectId={project_id}").get("moduleId") == linked_module["id"]
          and api.data("GET", f"/api/v1/requirements/{empty['id']}?projectId={project_id}").get("modulePath")
          == "无标签需求",
          str(api.data("GET", f"/api/v1/requirements/{empty['id']}?projectId={project_id}")))
    check("版本与项目过滤不串数据",
          api.data("GET", f"/api/v1/requirements/{other_version['id']}?projectId={project_id}").get("moduleId") is None
          and api.data("GET", f"/api/v1/requirements/{other_project_req['id']}?projectId={other_project['id']}").get("moduleId") is None
          and "其他版本标签/其他版本需求" not in by_path,
          str(sorted(by_path)))

    again = api.data("POST", "/api/v1/modules/auto-create", {
        "projectId": project_id, "versionId": version_one,
    })
    check("自动创建重复执行不重复建点", again.get("created") == 0 and again.get("linked") == 0,
          str(again))


def check_backfill_migration(workdir: pathlib.Path, project_id: int) -> None:
    """059 回填：整棵错标 'module' 的树按深度归位，软删行不动。"""
    db_path = workdir / "check_module_tree.db"
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO biz_module (project_id, parent_id, node_type, name, sort_order, status,"
            " is_deleted, created_at, updated_at)"
            " VALUES (?, NULL, 'module', '回填根', 1, 'active', 0, '', '')",
            (project_id,),
        )
        root_id = int(cur.lastrowid or 0)
        cur = conn.execute(
            "INSERT INTO biz_module (project_id, parent_id, node_type, name, sort_order, status,"
            " is_deleted, created_at, updated_at)"
            " VALUES (?, ?, 'module', '回填中', 1, 'active', 0, '', '')",
            (project_id, root_id),
        )
        mid_id = int(cur.lastrowid or 0)
        conn.execute(
            "INSERT INTO biz_module (project_id, parent_id, node_type, name, sort_order, status,"
            " is_deleted, created_at, updated_at)"
            " VALUES (?, ?, 'module', '回填叶', 1, 'active', 0, '', '')",
            (project_id, mid_id),
        )
        conn.execute(
            "INSERT INTO biz_module (project_id, parent_id, node_type, name, sort_order, status,"
            " is_deleted, created_at, updated_at)"
            " VALUES (?, NULL, 'feature', '软删行', 1, 'active', 1, '', '')",
            (project_id,),
        )
        conn.commit()
        sql = (ROOT / "backend" / "aitp" / "db" / "migrations"
               / "059_module_role_by_depth.sql").read_text(encoding="utf-8")
        conn.executescript(sql)
        roles = dict(conn.execute(
            "SELECT name, node_type FROM biz_module WHERE project_id = ? AND is_deleted = 0",
            (project_id,),
        ).fetchall())
        check("059 按深度回填层级角色",
              roles.get("回填根") == "module" and roles.get("回填中") == "submodule"
              and roles.get("回填叶") == "feature",
              str(roles))
        deleted = conn.execute(
            "SELECT node_type FROM biz_module WHERE name = '软删行'",
        ).fetchone()
        check("059 不碰软删行", deleted is not None and deleted[0] == "feature",
              str(deleted))
    finally:
        conn.close()


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_module_tree_"))
    try:
        app = build_app(workdir)
        api = Api(app)
        project = api.data("POST", "/api/v1/projects", {"name": "门禁模块树", "code": "GATE-MT"})
        project_id = int(project["id"])

        check_tree_contract(api, project_id)
        check_create_defaults(api, project_id)
        check_case_tree_contract(api, project_id)
        check_auto_create_from_requirements(api, workdir, project_id)
        check_backfill_migration(workdir, project_id)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\nPASS={_passed} FAIL={_failed}")
    if _failures:
        print("失败项：")
        for item in _failures:
            print(f"  - {item}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())