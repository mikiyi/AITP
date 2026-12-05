"""需求测试流水线仓储（迁移 096）。"""

from __future__ import annotations

from typing import Any, cast

from ..common.time_utils import utcnow_iso
from .base import BaseRepository, dumps, loads

PIPELINE_RUNNING = "running"
PIPELINE_AWAITING_REVIEW = "awaiting_review"
#: 人工评审结论同时推进主状态：通过＝可采纳，驳回＝终态（可带修订重跑）
PIPELINE_APPROVED = "approved"
PIPELINE_REJECTED = "rejected"
PIPELINE_ADOPTED = "adopted"
PIPELINE_FAILED = "failed"
PIPELINE_CANCELLED = "cancelled"

REVIEW_PENDING = "pending"
REVIEW_APPROVED = "approved"
REVIEW_REJECTED = "rejected"

ARTIFACT_REQUIREMENT_REVIEW = "requirement_review"
ARTIFACT_TESTPOINTS = "testpoints"
ARTIFACT_CASE_DRAFTS = "case_drafts"
ARTIFACT_DEDUP_REPORT = "dedup_report"
ARTIFACT_COVERAGE_AUDIT = "coverage_audit"
ARTIFACT_REVIEW_RESULT = "review_result"
# 审阅工作台（迁移 099）：评审 Markdown 拆成可逐条判定的条目、待确认问题与验收标准
ARTIFACT_REVIEW_ITEMS = "review_items"
ARTIFACT_OPEN_QUESTIONS = "open_questions"
ARTIFACT_ACCEPTANCE_CRITERIA = "acceptance_criteria"
ARTIFACT_CLARIFICATION_SYNC = "clarification_sync"
# 首次行内编辑时对 AI 原始草稿做快照，用于判定「原样 / 改过 / 纯人工补」
ARTIFACT_CASE_DRAFTS_BASELINE = "case_drafts_baseline"

JSON_FIELDS = ("input_json", "steps_json", "gate_json", "review_json", "adopted_json")


def run_detail(row: dict[str, Any]) -> dict[str, Any]:
    payload = dict(row)
    for field in JSON_FIELDS:
        fallback: Any = [] if field == "steps_json" else {}
        payload[field.removesuffix("_json")] = loads(row.get(field), fallback) or fallback
        payload.pop(field, None)
    return {
        "id": payload.get("id"),
        "projectId": payload.get("project_id"),
        "requirementId": payload.get("requirement_id"),
        "versionId": payload.get("version_id"),
        "sessionId": payload.get("session_id"),
        "parentTaskId": payload.get("parent_task_id"),
        "parentRunId": payload.get("parent_run_id"),
        "templateCode": payload.get("template_code"),
        "title": payload.get("title"),
        "requirementTitle": payload.get("requirement_title"),
        "status": payload.get("status"),
        "reviewStatus": payload.get("review_status"),
        "input": payload.get("input"),
        "steps": payload.get("steps"),
        "gate": payload.get("gate"),
        "review": payload.get("review"),
        "adopted": payload.get("adopted"),
        "errorMessage": payload.get("error_message"),
        "createdAt": payload.get("created_at"),
        "updatedAt": payload.get("updated_at"),
    }


class PipelineRunRepository(BaseRepository):
    table = "biz_ai_pipeline_run"
    soft_delete_enabled = False
    default_order = "created_at"
    default_order_dir = "desc"
    order_whitelist = {"id", "status", "review_status", "created_at", "updated_at"}
    searchable = ["title", "requirement_title"]

    def create_run(
        self,
        *,
        project_id: int,
        title: str,
        requirement_title: str,
        input_payload: dict[str, Any],
        steps: list[dict[str, Any]],
        requirement_id: int | None = None,
        version_id: int | None = None,
        session_id: int | None = None,
        template_code: str = "requirement_to_cases",
        parent_run_id: int | None = None,
    ) -> int:
        now = utcnow_iso()
        cursor = self.conn.execute(
            "INSERT INTO biz_ai_pipeline_run"
            " (project_id, requirement_id, version_id, session_id, parent_task_id,"
            " parent_run_id, template_code, title, requirement_title, status, review_status,"
            " input_json, steps_json, gate_json, review_json, adopted_json,"
            " error_message, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, '{}', '{}', '{}', '', ?, ?)",
            (
                int(project_id), requirement_id, version_id, session_id,
                int(parent_run_id) if parent_run_id else None,
                template_code, title, requirement_title,
                PIPELINE_RUNNING, REVIEW_PENDING,
                dumps(input_payload), dumps(steps), now, now,
            ),
        )
        return int(cast(int, cursor.lastrowid))

    def attach_task(self, run_id: int, parent_task_id: int, session_id: int) -> None:
        self.conn.execute(
            "UPDATE biz_ai_pipeline_run SET parent_task_id = ?, session_id = ?,"
            " updated_at = ? WHERE id = ?",
            (int(parent_task_id), int(session_id), utcnow_iso(), int(run_id)),
        )

    def save_gate(self, run_id: int, gate: dict[str, Any]) -> None:
        self.conn.execute(
            "UPDATE biz_ai_pipeline_run SET gate_json = ?, updated_at = ? WHERE id = ?",
            (dumps(gate), utcnow_iso(), int(run_id)),
        )

    def transition(
        self,
        run_id: int,
        status: str,
        *,
        error_message: str = "",
        review_status: str | None = None,
    ) -> None:
        sets = ["status = ?", "error_message = ?", "updated_at = ?"]
        params: list[Any] = [status, error_message, utcnow_iso()]
        if review_status is not None:
            sets.append("review_status = ?")
            params.append(review_status)
        params.append(int(run_id))
        self.conn.execute(
            f"UPDATE biz_ai_pipeline_run SET {', '.join(sets)} WHERE id = ?", params
        )

    def save_review(
        self,
        run_id: int,
        review_status: str,
        review: dict[str, Any],
        *,
        status: str | None = None,
    ) -> None:
        now = utcnow_iso()
        if status is None:
            self.conn.execute(
                "UPDATE biz_ai_pipeline_run SET review_status = ?, review_json = ?,"
                " updated_at = ? WHERE id = ?",
                (review_status, dumps(review), now, int(run_id)),
            )
            return
        self.conn.execute(
            "UPDATE biz_ai_pipeline_run SET status = ?, review_status = ?, review_json = ?,"
            " updated_at = ? WHERE id = ?",
            (status, review_status, dumps(review), now, int(run_id)),
        )

    def save_review_checked(
        self,
        run_id: int,
        review_status: str,
        review: dict[str, Any],
        *,
        expected_status: str,
        expected_review_status: str,
        status: str,
    ) -> int:
        """带源状态条件的评审写入：返回 0 表示已被其他操作抢先处理。"""
        now = utcnow_iso()
        cursor = self.conn.execute(
            "UPDATE biz_ai_pipeline_run SET status = ?, review_status = ?, review_json = ?,"
            " updated_at = ? WHERE id = ? AND status = ? AND review_status = ?",
            (
                status, review_status, dumps(review), now, int(run_id),
                expected_status, expected_review_status,
            ),
        )
        return int(cursor.rowcount or 0)

    def save_adopted(self, run_id: int, adopted: dict[str, Any]) -> None:
        self.conn.execute(
            "UPDATE biz_ai_pipeline_run SET status = ?, adopted_json = ?,"
            " updated_at = ? WHERE id = ?",
            (PIPELINE_ADOPTED, dumps(adopted), utcnow_iso(), int(run_id)),
        )

    def save_adopted_checked(
        self,
        run_id: int,
        adopted: dict[str, Any],
        *,
        expected_status: str = PIPELINE_APPROVED,
    ) -> int:
        cursor = self.conn.execute(
            "UPDATE biz_ai_pipeline_run SET status = ?, adopted_json = ?,"
            " updated_at = ? WHERE id = ? AND status = ?",
            (
                PIPELINE_ADOPTED, dumps(adopted), utcnow_iso(), int(run_id), expected_status,
            ),
        )
        return int(cursor.rowcount or 0)

    def transition_checked(
        self,
        run_id: int,
        status: str,
        *,
        expected_status: str,
        error_message: str = "",
        review_status: str | None = None,
    ) -> int:
        sets = ["status = ?", "error_message = ?", "updated_at = ?"]
        params: list[Any] = [status, error_message, utcnow_iso()]
        if review_status is not None:
            sets.append("review_status = ?")
            params.append(review_status)
        params.extend([int(run_id), expected_status])
        cursor = self.conn.execute(
            f"UPDATE biz_ai_pipeline_run SET {', '.join(sets)}"
            " WHERE id = ? AND status = ?",
            params,
        )
        return int(cursor.rowcount or 0)

    def get_detail(self, pk: int) -> dict[str, Any] | None:
        row = self.get(pk)
        return run_detail(row) if row else None

    def list_scoped(
        self,
        project_id: int,
        *,
        status: str = "",
        requirement_id: int | None = None,
        clarification_synced: bool = False,
        page_num: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        where = ["project_id = ?"]
        params: list[Any] = [int(project_id)]
        if status:
            where.append("status = ?")
            params.append(status)
        if requirement_id:
            where.append("requirement_id = ?")
            params.append(int(requirement_id))
        if clarification_synced:
            # 只认真正写过 syncedAt 的回写产物；空壳产物与损坏 JSON 不算已回写。
            where.append(
                "EXISTS (SELECT 1 FROM biz_ai_pipeline_artifact a"
                " WHERE a.run_id = biz_ai_pipeline_run.id AND a.artifact_type = ?"
                " AND CASE WHEN json_valid(a.payload_json)"
                " THEN COALESCE(json_extract(a.payload_json, '$.syncedAt'), '') ELSE '' END <> '')"
            )
            params.append(ARTIFACT_CLARIFICATION_SYNC)
        clause = " AND ".join(where)
        total = int(self.conn.execute(
            f"SELECT COUNT(*) FROM {self.table} WHERE {clause}", params
        ).fetchone()[0])
        limit = max(1, min(int(page_size or 20), 100))
        offset = (max(1, int(page_num or 1)) - 1) * limit
        rows = self.conn.execute(
            f"SELECT * FROM {self.table} WHERE {clause}"
            " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return [run_detail(dict(row)) for row in rows], total

    def list_revisions(self, run_id: int) -> list[dict[str, Any]]:
        """同一谱系的后续轮次（按时间正序），供「第 N 轮」标记与两轮差异对比。"""
        rows = self.conn.execute(
            "SELECT * FROM biz_ai_pipeline_run WHERE parent_run_id = ?"
            " ORDER BY created_at, id",
            (int(run_id),),
        ).fetchall()
        return [run_detail(dict(row)) for row in rows]

    def revision_round(self, run_id: int) -> int:
        """沿 parent_run_id 回溯到首轮得出轮次；断链或超深按已有层数收敛，不递归爆栈。"""
        current: int | None = int(run_id)
        seen: set[int] = set()
        depth = 0
        while current and current not in seen and depth < 50:
            seen.add(current)
            row = self.conn.execute(
                "SELECT parent_run_id FROM biz_ai_pipeline_run WHERE id = ?", (current,)
            ).fetchone()
            if row is None:
                break
            depth += 1
            parent = row[0]
            current = int(parent) if parent else None
        return max(1, depth)


class PipelineArtifactRepository(BaseRepository):
    table = "biz_ai_pipeline_artifact"
    soft_delete_enabled = False
    default_order = "step_order"
    default_order_dir = "asc"
    order_whitelist = {"id", "step_order", "created_at", "updated_at"}

    def upsert(
        self,
        run_id: int,
        artifact_type: str,
        payload: Any,
        *,
        step_order: int = 0,
        step_name: str = "",
        status: str = "ready",
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.conn.execute(
            "INSERT INTO biz_ai_pipeline_artifact"
            " (run_id, artifact_type, step_order, step_name, payload_json, status,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(run_id, artifact_type) DO UPDATE SET"
            " step_order = excluded.step_order, step_name = excluded.step_name,"
            " payload_json = excluded.payload_json, status = excluded.status,"
            " updated_at = excluded.updated_at",
            (int(run_id), artifact_type, int(step_order), step_name,
             dumps(payload), status, now, now),
        )
        return self.get_by_type(run_id, artifact_type) or {}

    def get_by_type(self, run_id: int, artifact_type: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM biz_ai_pipeline_artifact WHERE run_id = ? AND artifact_type = ?",
            (int(run_id), artifact_type),
        ).fetchone()
        return self._decode(dict(row)) if row else None

    def list_by_run(self, run_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM biz_ai_pipeline_artifact WHERE run_id = ? ORDER BY step_order, id",
            (int(run_id),),
        ).fetchall()
        return [self._decode(dict(row)) for row in rows]

    def clarification_sync_map(self, run_ids: list[int]) -> dict[int, dict[str, Any]]:
        """批量取多次运行的「澄清已回写」元数据，避免列表逐条查详情。"""
        ids = sorted({int(run_id) for run_id in run_ids if run_id})
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        rows = self.conn.execute(
            "SELECT run_id, payload_json FROM biz_ai_pipeline_artifact"
            f" WHERE artifact_type = ? AND run_id IN ({placeholders})",
            (ARTIFACT_CLARIFICATION_SYNC, *ids),
        ).fetchall()
        result: dict[int, dict[str, Any]] = {}
        for row in rows:
            payload = loads(row["payload_json"], {})
            if isinstance(payload, dict):
                result[int(row["run_id"])] = payload
        return result

    def set_status(self, run_id: int, status: str) -> None:
        """产物状态跟随评审/采纳：ready → approved / rejected / adopted。"""
        self.conn.execute(
            "UPDATE biz_ai_pipeline_artifact SET status = ?, updated_at = ? WHERE run_id = ?",
            (status, utcnow_iso(), int(run_id)),
        )

    @staticmethod
    def _decode(row: dict[str, Any]) -> dict[str, Any]:
        payload = loads(row.pop("payload_json", ""), {})
        row["payload"] = payload if payload is not None else {}
        return row
