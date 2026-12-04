"""四级模块树仓储：项目 → 模块 → 子模块 → 功能。

层级用邻接表 + 派生 depth 实现；node_type 只标记语义角色，
深度按 MAX_MODULE_LEVELS 限制在三层，保证功能点是叶子节点。
"""

from __future__ import annotations

import json
from typing import Any, cast

from ..common.pagination import RowDict, RowList
from ..common.time_utils import utcnow_iso
from ..errors import AppError, ErrorCode
from .base import BaseRepository, dumps, loads
from .sys_config_repo import SysConfigRepository

NODE_TYPE_MODULE = "module"
NODE_TYPE_SUBMODULE = "submodule"
NODE_TYPE_FEATURE = "feature"

#: 历史内置角色；角色名配置可以改称呼或增减层级，这三个值始终允许旧数据使用
NODE_TYPES = (NODE_TYPE_MODULE, NODE_TYPE_SUBMODULE, NODE_TYPE_FEATURE)
DEFAULT_ROLE_NAMES = NODE_TYPES
LEGACY_ROLE_LABELS = {
    NODE_TYPE_MODULE: "模块",
    NODE_TYPE_SUBMODULE: "子模块",
    NODE_TYPE_FEATURE: "功能",
}

#: 层级角色名配置键与能力全局配置键
ROLE_NAMES_KEY = "module.default_types"
ROLE_CAPABILITIES_KEY = "module.role_capabilities"

#: 动态层级硬上限（项目层不算）
MAX_MODULE_LEVELS = 6


def module_role_names(conn: Any) -> tuple[str, ...]:
    """当前层级角色名，顺序即层级；1–6 个，空配置回退三级默认值。"""
    raw = str(SysConfigRepository(conn).get_value(ROLE_NAMES_KEY, "") or "")
    names: list[str] = []
    for segment in raw.split(","):
        name = segment.strip()
        if name and name not in names:
            names.append(name)
    if not names:
        return DEFAULT_ROLE_NAMES
    return tuple(names[:MAX_MODULE_LEVELS])


def module_role_label(role: str) -> str:
    return LEGACY_ROLE_LABELS.get(role, role)


def module_role_capabilities(conn: Any) -> dict[str, list[str]]:
    """角色级全局能力：{角色名: [capability]}；坏配置按空处理。"""
    raw = str(SysConfigRepository(conn).get_value(ROLE_CAPABILITIES_KEY, "") or "{}")
    try:
        parsed = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    result: dict[str, list[str]] = {}
    for role, values in parsed.items():
        if isinstance(values, list):
            result[str(role)] = [str(item) for item in values if str(item)]
    return result


def role_capability_defaults() -> list[str]:
    """角色没有显式配置时的默认能力：全部可绑定能力。

    历史配置 `{}` 表示「从未配置」，不能等同于「全部关闭」；
    用户显式保存过的角色（哪怕保存成空数组）才按保存值覆盖默认。
    """
    from ..ai.capability_codes import BINDABLE_CAPABILITIES

    return list(BINDABLE_CAPABILITIES)


def effective_capability(conn: Any, node: dict[str, Any], capability: str) -> tuple[bool, str]:
    """节点能力是否生效及来源：节点单独配置优先，否则看角色级全局配置。"""
    record = ModuleCapabilityRepository(conn).get_binding(int(node["id"]), capability)
    if record is not None:
        return bool(record.get("enabled")), "node"
    roles = module_role_names(conn)
    role = str(node.get("node_type") or "")
    if role not in roles:
        # 角色名改过称呼时，老节点按深度映射到当前角色，避免回退失效
        role = roles[min(ModuleRepository(conn).depth_of(int(node["id"])), len(roles) - 1)]
    configured = module_role_capabilities(conn)
    if role in configured:
        return capability in configured[role], "role"
    return capability in role_capability_defaults(), "role"


class ModuleRepository(BaseRepository):
    table = "biz_module"
    default_order = "sort_order"
    default_order_dir = "asc"
    order_whitelist = {"id", "name", "code", "node_type", "sort_order", "created_at", "updated_at"}
    searchable = ["name", "code", "description"]

    # ---- 读 ----
    def get_node(self, pk: int) -> RowDict | None:
        row = self.conn.execute(
            "SELECT * FROM biz_module WHERE id = ? AND is_deleted = 0", (pk,)
        ).fetchone()
        return dict(row) if row else None

    def active_id(self, pk: Any, project_id: int | None = None) -> int | None:
        """可用节点 id：存在、未软删，且（给了项目时）属于该项目；否则 None。

        历史数据里可能留下指向已删节点的悬挂引用（v2.8.1 之前删节点不解绑需求），
        调用方拿它当绑定会直接报「功能点不存在」，这里统一收敛成「无绑定」。
        """
        if pk in (None, ""):
            return None
        try:
            module_id = int(pk)
        except (TypeError, ValueError):
            return None
        row = self.conn.execute(
            "SELECT project_id FROM biz_module WHERE id = ? AND is_deleted = 0", (module_id,)
        ).fetchone()
        if row is None:
            return None
        if project_id is not None and int(row["project_id"]) != int(project_id):
            return None
        return module_id

    def list_children(self, project_id: int, parent_id: int | None = None) -> RowList:
        if parent_id is None:
            rows = self.conn.execute(
                "SELECT * FROM biz_module WHERE project_id = ? AND parent_id IS NULL"
                " AND is_deleted = 0 ORDER BY sort_order ASC, id ASC",
                (project_id,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM biz_module WHERE project_id = ? AND parent_id = ?"
                " AND is_deleted = 0 ORDER BY sort_order ASC, id ASC",
                (project_id, parent_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_all(self, project_id: int) -> RowList:  # type: ignore[override]  # 形参与基类不同：模块树按项目取全量
        rows = self.conn.execute(
            "SELECT * FROM biz_module WHERE project_id = ? AND is_deleted = 0"
            " ORDER BY sort_order ASC, id ASC",
            (project_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def path_of(self, pk: int) -> RowList:
        """从根到该节点的祖先链。"""
        chain: RowList = []
        seen: set[int] = set()
        current = self.get_node(pk)
        while current:
            if current["id"] in seen:
                break
            seen.add(current["id"])
            chain.append(current)
            parent_id = current.get("parent_id")
            if not parent_id:
                break
            current = self.get_node(parent_id)
        chain.reverse()
        return chain

    def path_text(self, pk: int, project_name: str = "") -> str:
        chain = self.path_of(pk)
        names = [c["name"] for c in chain]
        if project_name:
            names.insert(0, project_name)
        return "/".join(names)

    def depth_of(self, pk: int) -> int:
        """根节点 depth=0（项目层算第 1 级，所以模块是第 2 级）。"""
        return max(0, len(self.path_of(pk)) - 1)

    def child_count(self, pk: int) -> int:
        return int(
            self.conn.execute(
                "SELECT COUNT(*) FROM biz_module WHERE parent_id = ? AND is_deleted = 0", (pk,)
            ).fetchone()[0]
        )

    def is_descendant(self, candidate_id: int, ancestor_id: int) -> bool:
        """candidate 是否是 ancestor 的后代（含自身）。"""
        seen: set[int] = set()
        current_id: int | None = candidate_id
        while current_id:
            if current_id == ancestor_id:
                return True
            if current_id in seen:
                return False
            seen.add(current_id)
            row = self.conn.execute(
                "SELECT parent_id FROM biz_module WHERE id = ? AND is_deleted = 0", (current_id,)
            ).fetchone()
            current_id = row["parent_id"] if row else None
        return False

    def reference_counts(self, pk: int) -> dict[str, int]:
        counts = {
            "cases": int(self.conn.execute(
                "SELECT COUNT(*) FROM biz_test_case WHERE module_id = ? AND is_deleted = 0", (pk,)
            ).fetchone()[0]),
            "bugs": int(self.conn.execute(
                "SELECT COUNT(*) FROM biz_bug WHERE module_id = ? AND is_deleted = 0", (pk,)
            ).fetchone()[0]),
            "knowledge": int(self.conn.execute(
                "SELECT COUNT(*) FROM biz_knowledge_article WHERE module_id = ? AND is_deleted = 0", (pk,)
            ).fetchone()[0]),
            "drafts": int(self.conn.execute(
                "SELECT COUNT(*) FROM biz_knowledge_draft WHERE module_id = ? AND is_deleted = 0", (pk,)
            ).fetchone()[0]),
        }
        return counts

    # ---- 写 ----
    def create_node(self, project_id: int, name: str, node_type: str = NODE_TYPE_MODULE,
                    parent_id: int | None = None, description: str = "",
                    code: str = "") -> int:
        roles = module_role_names(self.conn)
        if node_type and node_type not in roles and node_type not in NODE_TYPES:
            raise AppError(ErrorCode.PARAM_ERROR, f"节点角色非法：{node_type}")
        if parent_id is not None:
            parent = self.get_node(parent_id)
            if not parent:
                raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "父节点不存在")
            if parent["project_id"] != project_id:
                raise AppError(ErrorCode.PARAM_ERROR, "父节点不属于该项目")
            self._check_depth(parent_id, 1)
        max_order = int(self.conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM biz_module"
            " WHERE project_id = ? AND parent_id IS ?",
            (project_id, parent_id),
        ).fetchone()[0])
        return self.insert({
            "project_id": project_id,
            "parent_id": parent_id,
            "node_type": node_type,
            "name": name,
            "code": code,
            "description": description,
            "sort_order": max_order + 1,
            "status": "active",
        })

    def _subtree_height(self, pk: int) -> int:
        """子树高度：自身算 1，每往下一层加 1；visited 防脏数据成环。"""
        visited: set[int] = set()

        def walk(node_id: int) -> int:
            visited.add(node_id)
            rows = self.conn.execute(
                "SELECT id FROM biz_module WHERE parent_id = ? AND is_deleted = 0", (node_id,)
            ).fetchall()
            heights = [walk(int(r["id"])) for r in rows if int(r["id"]) not in visited]
            return 1 + max(heights) if heights else 1

        return walk(pk)

    def _check_depth(self, parent_id: int, subtree_height: int) -> None:
        """层级上限来自「层级角色名」配置：项目 → 角色1 → 角色2 → …"""
        levels = len(module_role_names(self.conn))
        parent_level = len(self.path_of(parent_id))
        if parent_level + subtree_height > levels:
            labels = " → ".join(module_role_label(name) for name in module_role_names(self.conn))
            raise AppError(
                ErrorCode.ILLEGAL_OPERATION,
                f"模块树最多 {levels} 级（项目 → {labels}），最末级下面不能再挂子节点",
            )

    def move_node(self, pk: int, new_parent_id: int | None) -> None:
        if new_parent_id is not None:
            if new_parent_id == pk:
                raise AppError(ErrorCode.ILLEGAL_OPERATION, "不能把节点挂到自己下面")
            if self.is_descendant(new_parent_id, pk):
                raise AppError(ErrorCode.ILLEGAL_OPERATION, "不能把节点挂到自己的子孙节点下面")
            parent = self.get_node(new_parent_id)
            if not parent:
                raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "目标父节点不存在")
            current = cast("RowDict", self.get_node(pk))
            if parent["project_id"] != current["project_id"]:
                raise AppError(ErrorCode.PARAM_ERROR, "不能跨项目移动节点")
            self._check_depth(new_parent_id, self._subtree_height(pk))
        self.update(pk, {"parent_id": new_parent_id})

    def subtree_ids(self, pk: int) -> list[int]:
        """该节点及全部下级（不含软删行，脏数据成环也不重复）。"""
        result: list[int] = []
        seen: set[int] = set()
        stack = [pk]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            row = self.conn.execute(
                "SELECT is_deleted FROM biz_module WHERE id = ?", (current,)
            ).fetchone()
            if not row or int(row["is_deleted"]):
                continue
            seen.add(current)
            result.append(current)
            children = self.conn.execute(
                "SELECT id FROM biz_module WHERE parent_id = ? AND is_deleted = 0", (current,)
            ).fetchall()
            stack.extend(int(r["id"]) for r in children)
        return result

    def subtree_reference_counts(self, ids: list[int]) -> dict[str, int]:
        """子树范围内仍被引用的业务数据（用例 / 缺陷 / 知识）。"""
        counts = {"cases": 0, "bugs": 0, "knowledge": 0, "drafts": 0}
        if not ids:
            return counts
        tables = {
            "cases": "biz_test_case",
            "bugs": "biz_bug",
            "knowledge": "biz_knowledge_article",
            "drafts": "biz_knowledge_draft",
        }
        for key, table in tables.items():
            total = 0
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                placeholders = ",".join("?" * len(chunk))
                total += int(self.conn.execute(
                    f"SELECT COUNT(*) FROM {table}"
                    f" WHERE module_id IN ({placeholders}) AND is_deleted = 0",
                    chunk,
                ).fetchone()[0])
            counts[key] = total
        return counts

    #: 删除节点时要一并解绑的 module_id 引用表（活绑定 + 历史记录，统一置空）
    _MODULE_REF_TABLES = (
        "biz_requirement",
        "biz_ai_task",
        "biz_automation_script",
        "biz_test_data_batch",
        "biz_todo",
        "biz_sql_analysis",
        "biz_knowledge_article",
        "biz_knowledge_draft",
        "biz_test_run_case",
    )

    def purge_subtrees(self, ids: list[int]) -> None:
        """软删整棵子树：所有 module_id 引用解绑、节点级配置清理。"""
        unique = sorted(set(ids))
        now = utcnow_iso()
        for start in range(0, len(unique), 500):
            chunk = unique[start:start + 500]
            placeholders = ",".join("?" * len(chunk))
            self.conn.execute(
                f"UPDATE {self.table} SET is_deleted = 1, updated_at = ?"
                f" WHERE id IN ({placeholders}) AND is_deleted = 0",
                [now, *chunk],
            )
            for table in self._MODULE_REF_TABLES:
                self.conn.execute(
                    f"UPDATE {table} SET module_id = NULL"  # noqa: S608 - 表名来自内部常量
                    f" WHERE module_id IN ({placeholders}) AND is_deleted = 0",
                    chunk,
                )
            # 节点级断言规则离了节点就没有生效范围，随节点软删
            self.conn.execute(
                f"UPDATE biz_assertion_rule SET is_deleted = 1, updated_at = ?"
                f" WHERE module_id IN ({placeholders}) AND is_deleted = 0",
                [now, *chunk],
            )
            self.conn.execute(
                f"DELETE FROM biz_module_ai_capability WHERE module_id IN ({placeholders})",
                chunk,
            )

    def delete_node(self, pk: int) -> int:
        """删除节点及其空下级；子树内仍挂用例/缺陷/知识时整棵拒绝。"""
        ids = self.subtree_ids(pk)
        counts = self.subtree_reference_counts(ids)
        parts = []
        if counts["cases"]:
            parts.append(f"用例 {counts['cases']} 条")
        if counts["bugs"]:
            parts.append(f"缺陷 {counts['bugs']} 条")
        knowledge = counts["knowledge"] + counts["drafts"]
        if knowledge:
            parts.append(f"知识 {knowledge} 条")
        if parts:
            raise AppError(
                ErrorCode.RESOURCE_REFERENCED,
                f"该测试点及其下级共 {len(ids)} 个节点，仍挂有 {'、'.join(parts)}，无法删除",
                {"references": counts, "nodes": len(ids)},
            )
        self.purge_subtrees(ids)
        return len(ids)

    # ---- 树 ----
    def tree(self, project_id: int, project_name: str = "") -> RowList:
        """返回嵌套树，每个节点带 depth、路径、引用计数。"""
        nodes = self.list_all(project_id)
        children_map: dict[int | None, RowList] = {}
        for node in nodes:
            children_map.setdefault(node["parent_id"], []).append(node)

        def build(parent_id: int | None, depth: int, prefix: str) -> RowList:
            result: RowList = []
            for node in children_map.get(parent_id, []):
                path = f"{prefix}/{node['name']}" if prefix else node["name"]
                item = dict(node)
                item["depth"] = depth
                item["path"] = path
                item["references"] = self.reference_counts(node["id"])
                item["children"] = build(node["id"], depth + 1, path)
                result.append(item)
            return result

        root_prefix = project_name
        return build(None, 1, root_prefix)

    def flat_tree(self, project_id: int) -> RowList:
        """按树的先序遍历返回扁平节点列表（父节点紧跟其子树）。"""
        nodes = self.list_all(project_id)
        children_map: dict[int | None, RowList] = {}
        for node in nodes:
            children_map.setdefault(node["parent_id"], []).append(node)

        result: RowList = []
        stack: list[RowDict] = list(reversed(children_map.get(None, [])))
        while stack:
            node = stack.pop()
            result.append(node)
            children = children_map.get(node["id"], [])
            stack.extend(reversed(children))
        return result

    def feature_options(self, project_id: int, leaf_only: bool = True) -> RowList:
        """扁平的节点列表，供前端下拉。

        leaf_only=True 时只返回叶子（功能）节点；False 时返回全部节点，
        供「展示节点名称」这类需要解析任意层级的场景使用。
        """
        nodes = self.flat_tree(project_id)
        if leaf_only:
            leaf_ids = {
                n["parent_id"] for n in nodes if n["parent_id"] is not None
            }
            leaves = [n for n in nodes if n["id"] not in leaf_ids]
        else:
            leaves = nodes
        options: RowList = []
        for node in leaves:
            options.append({
                "id": node["id"],
                "name": node["name"],
                "nodeType": node["node_type"],
                "projectId": node["project_id"],
                "path": self.path_text(node["id"], project_name=""),
            })
        return options


class ModuleCapabilityRepository(BaseRepository):
    table = "biz_module_ai_capability"
    soft_delete_enabled = False
    default_order = "capability"
    default_order_dir = "asc"
    order_whitelist = {"id", "capability", "enabled", "created_at"}

    def list_by_module(self, module_id: int, only_enabled: bool = False) -> RowList:
        sql = "SELECT * FROM biz_module_ai_capability WHERE module_id = ?"
        if only_enabled:
            sql += " AND enabled = 1"
        sql += " ORDER BY capability ASC"
        rows = self.conn.execute(sql, (module_id,)).fetchall()
        result: RowList = []
        for row in rows:
            item = dict(row)
            item["config"] = loads(item.get("config_json"), {}) or {}
            item.pop("config_json", None)
            result.append(item)
        return result

    def get_binding(self, module_id: int, capability: str) -> RowDict | None:
        row = self.conn.execute(
            "SELECT * FROM biz_module_ai_capability WHERE module_id = ? AND capability = ?",
            (module_id, capability),
        ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["config"] = loads(item.get("config_json"), {}) or {}
        item.pop("config_json", None)
        return item

    def set_binding(self, module_id: int, capability: str, enabled: bool = True,
                    prompt_code: str | None = None, config: dict[str, Any] | None = None) -> None:
        existing = self.get_binding(module_id, capability)
        if existing:
            self.update(existing["id"], {
                "enabled": 1 if enabled else 0,
                "prompt_code": prompt_code,
                "config_json": dumps(config) if config is not None else existing.get("config_json"),
            })
            return
        self.insert({
            "module_id": module_id,
            "capability": capability,
            "prompt_code": prompt_code,
            "enabled": 1 if enabled else 0,
            "config_json": dumps(config) if config else None,
        })

