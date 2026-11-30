"""错误码注册表与应用级异常。"""

from __future__ import annotations

from typing import Any

from flask import Flask, Response
from werkzeug.exceptions import HTTPException

from .envelope import fail


class ErrorCode:
    SUCCESS = 200000

    PARAM_ERROR = 100100
    NOT_FOUND_ENDPOINT = 100103
    METHOD_NOT_ALLOWED = 100104
    PAGE_PARAM_INVALID = 100108
    BODY_TOO_LARGE = 100109
    CROSS_SITE_BLOCKED = 100110

    AI_CREDENTIAL_MISSING = 110102
    AI_AUTH_FAILED = 110103
    AI_UNREACHABLE = 110105
    AI_MODEL_NOT_FOUND = 110108
    AI_TIMEOUT = 110110
    AI_EMPTY_RESPONSE = 110111
    AI_KEY_DECRYPT_FAILED = 110113

    PROMPT_NOT_FOUND = 120101
    PROMPT_VAR_MISSING = 120102
    PROMPT_PARSE_FAILED = 120103
    AI_OUTPUT_INVALID_JSON = 120104

    IMPORT_PARSE_FAILED = 130101
    EXPORT_FAILED = 130102

    # ---- Eval 评测子包（设计 §四，1601xx；1201xx 已被 prompt 模块占用）----
    EVAL_SUITE_HAS_RUNS = 160101
    EVAL_CONFIG_REFERENCED = 160102
    EVAL_RUN_NOT_FINISHED = 160103
    EVAL_INSUFFICIENT_SAMPLE = 160104
    EVAL_JUDGE_NOT_CALIBRATED = 160105
    EVAL_BUDGET_EXCEEDED = 160106
    EVAL_HOLDOUT_EXPORT_DENIED = 160107
    EVAL_RUN_KEY_EXISTS = 160108
    EVAL_STALE_RUN = 160109
    EVAL_CASE_FROZEN = 160110

    RESOURCE_NOT_FOUND = 140100
    ILLEGAL_TRANSITION = 140102
    UNIQUE_CONFLICT = 140103
    RESOURCE_REFERENCED = 140104
    ILLEGAL_OPERATION = 140105

    AUTH_REQUIRED = 150101
    AUTH_FAILED = 150102
    AUTH_LOCKED = 150103

    INTERNAL_ERROR = 199000


class AppError(Exception):
    """业务异常。抛出后由 errorhandler 转成包封响应。"""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(AppError)
    def _handle_app_error(exc: AppError) -> Response:
        return fail(exc.code, exc.message, exc.data)

    @app.errorhandler(404)
    def _handle_404(exc: HTTPException) -> Response:
        return fail(ErrorCode.NOT_FOUND_ENDPOINT, "接口不存在")

    @app.errorhandler(405)
    def _handle_405(exc: HTTPException) -> Response:
        return fail(ErrorCode.METHOD_NOT_ALLOWED, "请求方法不支持")

    @app.errorhandler(Exception)
    def _handle_unexpected(exc: Exception) -> Response:
        app.logger.exception("unhandled error: %s", exc)
        # 不把异常原文回吐给前端：内部栈/字段名只进服务端日志，响应只给通用提示
        return fail(ErrorCode.INTERNAL_ERROR, "服务器内部错误")
