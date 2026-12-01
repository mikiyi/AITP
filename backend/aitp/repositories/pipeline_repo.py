"""需求测试流水线仓储（迁移 096）。"""

from __future__ import annotations

from typing import Any, cast

from ..common.time_utils import utcnow_iso
from .base import BaseRepository, dumps, loads

PIPELINE_RUNNING = "running"
PIPELINE_AWAITING_REVIEW = "awaiting_review"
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
    ) -> int:
        now = utcnow_iso()
        cursor = self.conn.execute(
            "INSERT INTO biz_ai_pipeline_run"
            " (project_id, requirement_id, version_id, session_id, parent_task_id,"
            " template_code, title, requirement_title, status, review_status,"
            " input_json, steps_json, gate_json, review_json, adopted_json,"
            " error_message, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, '{}', '{}', '{}', '', ?, ?)",
            (
                int(project_id), requirement_id, version_id, session_id,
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

    def save_review(self, run_id: int, review_status: str, review: dict[str, Any]) -> None:
        self.conn.execute(
            "UPDATE biz_ai_pipeline_run SET review_status = ?, review_json = ?,"
            " updated_at = ? WHERE id = ?",
            (review_status, dumps(review), utcnow_iso(), int(run_id)),
        )

    def save_adopted(self, run_id: int, adopted: dict[str, Any]) -> None:
        self.conn.execute(
            "UPDATE biz_ai_pipeline_run SET status = ?, adopted_json = ?,"
            " updated_at = ? WHERE id = ?",
            (PIPELINE_ADOPTED, dumps(adopted), utcnow_iso(), int(run_id)),
        )

    def get_detail(self, pk: int) -> dict[str, Any] | None:
        row = self.get(pk)
        return run_detail(row) if row else None

    def list_scoped(
        self,
        project_id: int,
        *,
        status: str = "",
        page_num: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        where = ["project_id = ?"]
        params: list[Any] = [int(project_id)]
        if status:
            where.append("status = ?")
            params.append(status)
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

    @staticmethod
    def _decode(row: dict[str, Any]) -> dict[str, Any]:
        payload = loads(row.pop("payload_json", ""), {})
        row["payload"] = payload if payload is not None else {}
        return row
