"""回归清单仓储。

回归清单是一份「改了什么、要回归什么」的清单：主表是清单本身，
明细表是逐条待验证项。清单可以由 AI 生成，也可以手工维护；
执行时逐条回写结果，整单状态随之推进。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from ..common.pagination import Page, RowDict, RowList
from .base import BaseRepository
from .numbering import begin_claim

#: 清单状态
REGRESSION_DRAFT = "draft"
REGRESSION_READY = "ready"
REGRESSION_EXECUTING = "executing"
REGRESSION_DONE = "done"

REGRESSION_STATUSES = (REGRESSION_DRAFT, REGRESSION_READY, REGRESSION_EXECUTING, REGRESSION_DONE)

#: 明细执行结果
ITEM_NOT_EXECUTED = "not_executed"
ITEM_PASSED = "passed"
ITEM_FAILED = "failed"
ITEM_BLOCKED = "blocked"
ITEM_SKIPPED = "skipped"

ITEM_RESULTS = (ITEM_NOT_EXECUTED, ITEM_PASSED, ITEM_FAILED, ITEM_BLOCKED, ITEM_SKIPPED)

#: 风险等级
RISK_LOW = "low"
RISK_MEDIUM = "medium"
RISK_HIGH = "high"

RISK_LEVELS = (RISK_LOW, RISK_MEDIUM, RISK_HIGH)


class RegressionRepository(BaseRepository):
    table = "biz_regression"
    default_order = "created_at"
    default_order_dir = "desc"
    order_whitelist = {
        "id", "title", "status", "risk_level", "version", "created_at", "updated_at",
    }
    searchable = ["title", "change_scope", "affected_modules", "content"]

    def get_detail(self, pk: int) -> RowDict | None:
        row = self.get(pk)
        if row is None:
            return None
        row["items"] = RegressionItemRepository(self.conn).list_by_regression(pk)
        attach_evidence_summaries(self.conn, row["items"])
        return row

    def stats_of(self, pk: int) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT result, COUNT(*) AS c FROM biz_regression_item"
            " WHERE regression_id = ? AND is_deleted = 0 GROUP BY result",
            (pk,),
        ).fetchall()
        counts = {result: 0 for result in ITEM_RESULTS}
        for row in rows:
            counts[str(row["result"])] = int(row["c"])
        # GAP-33：自动执行占比要能统计——分子是「已真跑的自动条目」，分母是全部条目
        auto = self.conn.execute(
            "SELECT COUNT(*) AS total,"
            " SUM(CASE WHEN result <> 'not_executed' THEN 1 ELSE 0 END) AS ran,"
            " SUM(CASE WHEN evidence_id IS NOT NULL THEN 1 ELSE 0 END) AS evidenced"
            " FROM biz_regression_item"
            " WHERE regression_id = ? AND is_deleted = 0 AND exec_mode = 'auto'",
            (pk,),
        ).fetchone()
        counts["total"] = sum(counts[key] for key in ITEM_RESULTS)
        counts["autoTotal"] = int(auto["total"] or 0)
        counts["autoExecuted"] = int(auto["ran"] or 0)
        counts["autoEvidenced"] = int(auto["evidenced"] or 0)
        counts["manualTotal"] = counts["total"] - counts["autoTotal"]
        counts["executed"] = counts[ITEM_PASSED] + counts[ITEM_FAILED] + counts[ITEM_BLOCKED]
        counts["evidenced"] = int(self.conn.execute(
            "SELECT COUNT(*) FROM biz_regression_item"
            " WHERE regression_id = ? AND is_deleted = 0 AND evidence_id IS NOT NULL",
            (pk,),
        ).fetchone()[0])
        return counts

    def sync_status(self, pk: int) -> str:
        """按明细结果回推整单状态。

        四态都必须能被界面真实走到，否则筛选下拉里会出现永远查不到的选项：
        没有回归点 = draft（待补充），有点但一条没跑 = ready（待执行），
        跑了一部分 = executing，全部有结论 = done。
        """
        counts = self.stats_of(pk)
        total = sum(counts[result] for result in ITEM_RESULTS)
        pending = counts[ITEM_NOT_EXECUTED]
        if total == 0:
            status = REGRESSION_DRAFT
        elif pending == total:
            status = REGRESSION_READY
        elif pending > 0:
            status = REGRESSION_EXECUTING
        else:
            status = REGRESSION_DONE
        self.update(pk, {"status": status})
        return status

    def stats_bulk(self, pks: list[int]) -> dict[int, dict[str, int]]:
        """一次查出多条清单的明细计数，供列表页显示进度，避免逐行 N+1。"""
        if not pks:
            return {}
        placeholders = ",".join("?" for _ in pks)
        rows = self.conn.execute(
            "SELECT regression_id, result, COUNT(*) AS c FROM biz_regression_item"
            f" WHERE is_deleted = 0 AND regression_id IN ({placeholders})"
            " GROUP BY regression_id, result",
            [int(pk) for pk in pks],
        ).fetchall()
        stats: dict[int, dict[str, int]] = {
            int(pk): {result: 0 for result in ITEM_RESULTS} for pk in pks
        }
        for row in rows:
            stats[int(row["regression_id"])][str(row["result"])] = int(row["c"])
        return stats


class RegressionItemRepository(BaseRepository):
    table = "biz_regression_item"
    default_order = "seq"
    default_order_dir = "asc"
    order_whitelist = {"id", "regression_id", "seq", "priority", "result", "created_at"}
    searchable = ["title", "module", "reason", "verify_target"]

    def list_by_regression(self, regression_id: int) -> RowList:
        rows = self.conn.execute(
            "SELECT * FROM biz_regression_item WHERE regression_id = ? AND is_deleted = 0"
            " ORDER BY seq ASC, id ASC",
            (regression_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def next_seq(self, regression_id: int) -> int:
        """明细序号取号：读放进写事务，避免并发追加拿到同一个 seq（同 GAP-26 编号口径）。

        seq 本身没有唯一索引，撞号不会报错，但会让两条回归点排在同一位、
        前端按 seq 定位时丢一条——所以按「不重复、不丢号」同标准处理。
        """
        begin_claim(self.conn)
        row = self.conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM biz_regression_item"
            " WHERE regression_id = ? AND is_deleted = 0",
            (regression_id,),
        ).fetchone()
        return int(row[0]) + 1

    def replace_all(self, regression_id: int, items: list[dict[str, Any]]) -> int:
        """用新清单覆盖旧明细（AI 重新生成时用）。"""
        self.conn.execute(
            "UPDATE biz_regression_item SET is_deleted = 1 WHERE regression_id = ?", (regression_id,)
        )
        created = 0
        for index, item in enumerate(items, start=1):
            self.insert({
                "regression_id": regression_id,
                "seq": int(item.get("seq") or index),
                "title": str(item.get("title") or ""),
                "module": str(item.get("module") or ""),
                "priority": str(item.get("priority") or "P1"),
                "reason": str(item.get("reason") or ""),
                "verify_target": str(item.get("verifyTarget") or item.get("verify_target") or ""),
                "result": ITEM_NOT_EXECUTED,
                "remark": "",
            })
            created += 1
        return created

    def list_detail(self, filters: dict[str, Any] | None = None,
                    keyword: str | None = None,
                    page_num: int = 1, page_size: int = 20) -> Page:
        return self.list(filters, keyword, page_num=page_num, page_size=page_size)


def attach_evidence_summaries(
    conn: sqlite3.Connection, rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """把回归点绑定的证据摘要并回明细行。

    摘要落在 `biz_execution_evidence`，明细表只有 `evidence_id`；不在读的时候带出来，
    界面的「已填证据」就只能是本地假状态——刷新即丢，用户以为填了其实没填。
    """
    ids = sorted({int(row["evidence_id"]) for row in rows if row.get("evidence_id")})
    if not ids:
        return rows
    placeholders = ",".join("?" for _ in ids)
    found = {
        int(row["id"]): row for row in conn.execute(
            "SELECT id, log_summary, request_summary, response_summary"
            f" FROM biz_execution_evidence WHERE id IN ({placeholders})", ids,
        ).fetchall()
    }
    for row in rows:
        evidence = found.get(int(row.get("evidence_id") or 0))
        if evidence is None:
            continue
        row["log_summary"] = str(evidence["log_summary"] or "")
        row["request_summary"] = str(evidence["request_summary"] or "")
        row["response_summary"] = str(evidence["response_summary"] or "")
    return rows


def progress_of(counts: dict[str, int] | None) -> dict[str, int]:
    """列表页要用的进度数字：不点进明细也能看出哪张清单还没做完。"""
    stats = counts or {}
    return {
        "itemTotal": sum(int(stats.get(result) or 0) for result in ITEM_RESULTS),
        "itemPending": int(stats.get(ITEM_NOT_EXECUTED) or 0),
        "itemPassed": int(stats.get(ITEM_PASSED) or 0),
        "itemFailed": int(stats.get(ITEM_FAILED) or 0),
        "itemBlocked": int(stats.get(ITEM_BLOCKED) or 0),
        "itemSkipped": int(stats.get(ITEM_SKIPPED) or 0),
    }


def regression_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "projectId": row.get("project_id"),
        "title": row.get("title"),
        "changeScope": row.get("change_scope"),
        "affectedModules": row.get("affected_modules"),
        "version": row.get("version"),
        "versionId": row.get("version_id"),
        "riskLevel": row.get("risk_level"),
        "status": row.get("status"),
        "source": row.get("source"),
        "aiTaskId": row.get("ai_task_id"),
        "content": row.get("content"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


def item_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "regressionId": row.get("regression_id"),
        "seq": row.get("seq"),
        "title": row.get("title"),
        "module": row.get("module"),
        "priority": row.get("priority"),
        "reason": row.get("reason"),
        "verifyTarget": row.get("verify_target"),
        "result": row.get("result"),
        "remark": row.get("remark"),
        "executedBy": row.get("executed_by"),
        "executedAt": row.get("executed_at"),
        "createdAt": row.get("created_at"),
        # GAP-33：执行方式与真跑定位字段（execMode=auto 的条目由服务端真跑回写）
        "execMode": row.get("exec_mode") or "manual",
        "caseId": row.get("case_id"),
        "envId": row.get("env_id"),
        "evidenceId": row.get("evidence_id"),
        # 证据摘要由 attach_evidence_summaries 并回行上；没带证据时是空串
        "logSummary": row.get("log_summary") or "",
        "requestSummary": row.get("request_summary") or "",
        "responseSummary": row.get("response_summary") or "",
    }
