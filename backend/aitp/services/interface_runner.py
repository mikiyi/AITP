"""接口用例执行引擎。

把「接口测试」用例的扩展字段（URL / 方法 / 请求头 / 请求参数 / 请求体 /
预期状态码 / 预期响应体 / 断言规则）组装成真实 HTTP 请求并执行断言。

安全边界：
  - 请求地址必须与所绑定测试环境的应用地址同源，重定向也不允许跨源，
    防止把本机工作台当成任意地址的请求代理；
  - 地址中不允许携带账号口令；
  - 响应体只保留片段，避免大响应把库撑爆。

执行结果会写入 biz_interface_execution；来自轮次时同时回写轮次用例与
用例全局状态，失败原因可直接转缺陷。
"""

from __future__ import annotations

import json
import re
import socket
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

from ..common.time_utils import utcnow_iso
from ..db.connection import get_standalone_conn
from ..errors import AppError, ErrorCode
from ..repositories.base import dumps, loads
from ..repositories.case_execution_repo import CaseExecutionRepository
from ..repositories.test_case_repo import TestCaseRepository
from ..repositories.test_env_repo import TestEnvRepository
from ..repositories.test_run_repo import (
    RUN_COMPLETED,
    RUN_FAILED,
    RUN_PASSED,
    TestRunCaseRepository,
    TestRunRepository,
)
from . import (
    assertion_schema,
    case_test_data,
    db_checkpoint_service,
    execution_protocol,
    test_run_service,
)

import urllib.error
import urllib.parse
import urllib.request

DEFAULT_TIMEOUT = 10
MAX_TIMEOUT = 60
MAX_BODY_CHARS = 20000
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_REQUEST_BODY_CHARS = 5000
SUPPORTED_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")
SENSITIVE_HEADERS = ("authorization", "cookie", "set-cookie", "x-api-key", "proxy-authorization")

Assertion = dict[str, Any]
Detail = dict[str, Any]
#: 单条断言的判定结果：是否通过 + 不通过时要贴给用户看的原因
AssertionPair = tuple[bool, str]


# ---------------------------------------------------------------- 文本与映射

def _text(extra: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = extra.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _unquote(text: str) -> str:
    value = text.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _parse_mapping(text: str) -> dict[str, str]:
    """请求头 / 参数：优先按 JSON 对象解析，否则按 Key: Value 或 a=1 行解析。"""
    value = text.strip()
    if not value:
        return {}
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        data = None
    if isinstance(data, dict):
        return {str(key): str(item) for key, item in data.items() if str(key).strip()}
    result: dict[str, str] = {}
    for chunk in re.split(r"[\n;]+", value):
        line = chunk.strip().strip(",")
        if not line:
            continue
        if ":" in line:
            key, item = line.split(":", 1)
        elif "=" in line:
            key, item = line.split("=", 1)
        else:
            continue
        key = _unquote(key)
        if key:
            result[key] = _unquote(item)
    return result


def _parse_query(text: str) -> dict[str, str]:
    value = text.strip()
    if not value:
        return {}
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        data = None
    if isinstance(data, dict):
        return {str(key): str(item) for key, item in data.items()}
    if "&" in value:
        return dict(urllib.parse.parse_qsl(value, keep_blank_values=True))
    return _parse_mapping(value)


def _substitute(text: str, variables: dict[str, str]) -> str:
    result = text
    for key, value in variables.items():
        result = result.replace("{{" + key + "}}", value)
        result = result.replace("{{ " + key + " }}", value)
    return result


def _auth_header(value: str) -> tuple[dict[str, str], str]:
    """把「鉴权方式」字段转成请求头，并把裸 token 暴露给 {{token}} 占位符。"""
    text = value.strip()
    if not text:
        return {}, ""
    lower = text.lower()
    if lower.startswith("bearer "):
        return {"Authorization": text}, text[7:].strip()
    if lower.startswith("basic "):
        return {"Authorization": text}, ""
    if lower.startswith("cookie:"):
        return {"Cookie": text.split(":", 1)[1].strip()}, ""
    if ":" in text and text.split(":", 1)[0].strip().lower() == "authorization":
        return {"Authorization": text.split(":", 1)[1].strip()}, ""
    if " " in text:
        return {"Authorization": text}, ""
    return {"Authorization": f"Bearer {text}"}, text


def _redact(headers: dict[str, str]) -> dict[str, str]:
    return {
        key: ("***" if key.lower() in SENSITIVE_HEADERS else value)
        for key, value in headers.items()
    }


# ---------------------------------------------------------------- 地址与请求

def _origin(url: str) -> tuple[str, str, int] | None:
    try:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            return None
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError:
        return None
    return (parsed.scheme.lower(), parsed.hostname.lower(), port)


def _host_label(origin: tuple[str, str, int] | None) -> str:
    if origin is None:
        return "非法地址"
    return f"{origin[1]}:{origin[2]}"


def _build_url(raw: str, base_url: str, env_name: str) -> tuple[str, tuple[str, str, int]]:
    base = base_url.strip().rstrip("/")
    if not base:
        raise AppError(
            ErrorCode.PARAM_ERROR,
            f"环境「{env_name or '未命名'}」未配置应用服务器地址，无法执行接口用例",
        )
    expected = _origin(base)
    if expected is None:
        raise AppError(ErrorCode.PARAM_ERROR, f"环境「{env_name or '未命名'}」的应用服务器地址不合法：{base}")

    target = raw.strip()
    if not target:
        raise AppError(ErrorCode.PARAM_ERROR, "接口用例缺少「接口URL」")
    target = target.replace("{{baseUrl}}", base).replace("{{base_url}}", base)
    if target.startswith("/"):
        target = base + target
    elif "://" not in target:
        target = f"{base}/{target.lstrip('/')}"

    parsed = urllib.parse.urlsplit(target)
    actual = _origin(target)
    if actual is None:
        raise AppError(ErrorCode.PARAM_ERROR, f"接口地址不合法：{target}")
    if parsed.username or parsed.password:
        raise AppError(
            ErrorCode.ILLEGAL_OPERATION, "接口地址不允许携带账号口令，请改用鉴权请求头"
        )
    if actual != expected:
        raise AppError(
            ErrorCode.ILLEGAL_OPERATION,
            f"接口地址 {_host_label(actual)} 与环境「{env_name or '未命名'}」的应用地址"
            f" {_host_label(expected)} 不同源，已拒绝执行",
        )
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, "")
    ), expected


def _append_query(url: str, query: dict[str, str]) -> str:
    if not query:
        return url
    parsed = urllib.parse.urlsplit(url)
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    pairs.extend(query.items())
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(pairs), "")
    )


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """重定向也必须留在环境应用地址内，避免借 302 绕过同源校验。"""

    def __init__(self, origin: tuple[str, str, int]) -> None:
        super().__init__()
        self._origin = origin

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if _origin(newurl) != self._origin:
            raise urllib.error.URLError("重定向目标与环境应用地址不同源，已拒绝执行")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _decode_body(raw: bytes, charset: str) -> str:
    try:
        text = raw.decode(charset, errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
    return text


def _send(
    url: str,
    method: str,
    headers: dict[str, str],
    data: bytes | None,
    timeout: int,
    origin: tuple[str, str, int],
) -> dict[str, Any]:
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(_SameOriginRedirectHandler(origin))
    started = time.monotonic()
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            charset = response.headers.get_content_charset() or "utf-8"
            elapsed = round((time.monotonic() - started) * 1000)
            return {
                "statusCode": int(response.status),
                "headers": dict(response.headers.items()),
                "body": _decode_body(raw, charset),
                "truncated": len(raw) > MAX_RESPONSE_BYTES,
                "durationMs": elapsed,
                "error": "",
            }
    except urllib.error.HTTPError as exc:
        raw = exc.read(MAX_RESPONSE_BYTES + 1)
        charset = (exc.headers.get_content_charset() if exc.headers else None) or "utf-8"
        elapsed = round((time.monotonic() - started) * 1000)
        return {
            "statusCode": int(exc.code),
            "headers": dict(exc.headers.items()) if exc.headers else {},
            "body": _decode_body(raw, charset),
            "truncated": len(raw) > MAX_RESPONSE_BYTES,
            "durationMs": elapsed,
            "error": "",
        }
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
        elapsed = round((time.monotonic() - started) * 1000)
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            message = f"请求超时（超过 {timeout} 秒）"
        else:
            message = f"请求失败：{reason}"
        return {
            "statusCode": None,
            "headers": {},
            "body": "",
            "truncated": False,
            "durationMs": elapsed,
            "error": message,
        }


# ---------------------------------------------------------------- 断言

def _json_path_get(data: Any, path: str) -> tuple[bool, Any]:
    text = path.strip()
    if text.startswith("$"):
        text = text[1:]
    if text.startswith("."):
        text = text[1:]
    if not text:
        return True, data
    current = data
    for key, index in re.findall(r"\.?([^.\[\]]+)|\[(\d+)\]", text):
        if key:
            if not isinstance(current, dict) or key not in current:
                return False, None
            current = current[key]
        else:
            if not isinstance(current, list) or int(index) >= len(current):
                return False, None
            current = current[int(index)]
    return True, current


def _equals(actual: Any, expected: Any) -> bool:
    if isinstance(expected, str):
        return str(actual) == expected
    return bool(actual == expected)


def _subset_match(actual: Any, expected: Any, path: str = "$") -> tuple[bool, str, Any]:
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False, path, actual
        for key, value in expected.items():
            if key not in actual:
                return False, f"{path}.{key}", None
            matched, failed_path, actual_value = _subset_match(
                actual[key], value, f"{path}.{key}"
            )
            if not matched:
                return False, failed_path, actual_value
        return True, "", actual
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return False, path, actual
        for index, value in enumerate(expected):
            matched, failed_path, actual_value = _subset_match(
                actual[index], value, f"{path}[{index}]"
            )
            if not matched:
                return False, failed_path, actual_value
        return True, "", actual
    return (_equals(actual, expected), path, actual)


def _format_value(value: Any) -> str:
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    return text if len(text) <= 200 else text[:200] + "…"


def _parse_status_expectation(text: str) -> tuple[list[int], list[int], list[tuple[int, int]], str]:
    codes: list[int] = []
    prefixes: list[int] = []
    ranges: list[tuple[int, int]] = []
    raw = text.strip()
    for part in re.split(r"[,，\s]+", raw):
        if not part:
            continue
        exact = re.fullmatch(r"\d{3}", part)
        band = re.fullmatch(r"([1-5])xx", part, re.I)
        span = re.fullmatch(r"(\d{3})-(\d{3})", part)
        if exact:
            codes.append(int(part))
        elif band:
            prefixes.append(int(band.group(1)))
        elif span:
            ranges.append((int(span.group(1)), int(span.group(2))))
    if not codes and not prefixes and not ranges:
        codes = [200]
        raw = "200"
    return codes, prefixes, ranges, raw or "200"


def _status_matches(
    status: int,
    codes: list[int],
    prefixes: list[int],
    ranges: list[tuple[int, int]],
) -> bool:
    if status in codes:
        return True
    if status // 100 in prefixes:
        return True
    return any(low <= status <= high for low, high in ranges)


_OP_ALIASES = {
    "==": "=",
    "等于": "=",
    "不等于": "!=",
    "包含": "contains",
    "不包含": "not_contains",
    "正则": "regex",
    "~": "regex",
    "~>": "regex",
    "存在": "exists",
    "不存在": "not_exists",
    "大于等于": ">=",
    "小于等于": "<=",
    "大于": ">",
    "小于": "<",
    "不为空": "not_empty",
    "为空": "is_empty",
    "类型": "type",
    "属于": "one_of",
}

#: db: 断言的比较符两侧必须留空格（SQL 自身可能含 = / > 等符号），
#: 目标部分贪婪匹配，取「最后一个」两侧带空格的比较符，避免吃掉 WHERE 条件。
_DB_OPS = (
    ">=|<=|==|!=|=|>|<|not_contains|contains|not_exists|exists|one_of|not_empty"
    "|is_empty|regex|type|等于|不等于|包含|不包含|正则|存在|不存在|大于等于|小于等于"
    "|大于|小于|不为空|为空|类型|属于"
)
_DB_RULE_RE = re.compile(rf"^db:(rows:|json:)?(.+)\s+({_DB_OPS})\s+(.+)$", re.I)
_DB_RULE_NOVAL_RE = re.compile(
    r"^db:(rows:|json:)?(.+?)\s+(exists|not_exists|not_empty|is_empty|存在|不存在|不为空|为空)$",
    re.I,
)


def _parse_rule(line: str) -> tuple[str, str, str]:
    """解析一行断言：目标 + 比较符 + 期望值。解析失败按「响应体包含」处理。

    GAP-34 扩了比较符（大小比较 / 空值 / 枚举 / 类型）与 ``schema:`` 目标；
    ``lib:`` 断言库引用在进入这里之前已被 ``assertion_schema.expand_rules`` 展开。
    """
    pattern = re.compile(
        r"^(json:[^\s]+|json\s+[^\s]+|header:[^\s:]+|header\s+[^\s:]+|body|status"
        r"|schema:[^\s]+|schema\s+[^\s]+|len:[^\s]+|len\s+[^\s]+|time)"
        r"\s*(>=|<=|==|!=|~>|>|<|=|not_contains|contains|not_exists|exists|one_of|not_empty"
        r"|is_empty|regex|type|~|等于|不等于|包含|不包含|正则|存在|不存在|大于等于|小于等于"
        r"|大于|小于|不为空|为空|类型|属于)\s*(.*)$",
        re.I,
    )
    matched = pattern.match(line.strip())
    if not matched:
        return "body", "contains", line.strip()
    target = matched.group(1).strip()
    op = matched.group(2).strip().lower()
    expected = _unquote(matched.group(3).strip())
    return target, _OP_ALIASES.get(op, op), expected


def _make_assertion(
    name: str,
    passed: bool,
    expected: str,
    actual: Any,
    message: str = "",
) -> Assertion:
    return {
        "name": name,
        "passed": passed,
        "expected": expected,
        "actual": _format_value(actual),
        "message": "" if passed else message,
    }


def _numeric(actual: Any) -> float | None:
    if isinstance(actual, bool) or actual is None:
        return None
    if isinstance(actual, (int, float)):
        return float(actual)
    text = str(actual).strip()
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _compare(actual: Any, expected_text: str, op: str) -> AssertionPair:
    """大小比较：两边都得是数值，比不了就直接说明为什么比不了。"""
    left = _numeric(actual)
    right = _numeric(_scalar(expected_text))
    name = {">": "大于", ">=": "大于等于", "<": "小于", "<=": "小于等于"}[op]
    if left is None or right is None:
        return False, f"{name}比较要求两边都是数值：实际 {_format_value(actual)}，" \
                      f"期望 {expected_text}；请把期望写成数字"
    return (left >= right if op == ">=" else left > right if op == ">"
            else left <= right if op == "<=" else left < right), f"期望 {name} {expected_text}，实际 {_format_value(actual)}"


def _one_of(actual: Any, expected_text: str) -> AssertionPair:
    options = _option_list(expected_text)
    if not options:
        return False, f"期望值清单为空：请写成 {' / '.join(['A', 'B'])} 或 JSON 数组"
    hit = any(_equals(actual, option) for option in options)
    return hit, f"实际 {_format_value(actual)} 不在允许清单 {' / '.join(_format_value(item) for item in options)} 里"


def _option_list(text: str) -> list[Any]:
    raw = text.strip()
    if raw.startswith("["):
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            data = None
        if isinstance(data, list):
            return list(data)
    return [_scalar(part) for part in re.split(r"[,/，|]+", raw) if part.strip()]


def _eval_schema_rule(
    line: str,
    status: int,
    headers: dict[str, str],
    body: str,
    parsed_json: Any,
    json_ok: bool,
) -> Assertion:
    """GAP-34：JSON Schema 断言，失败给出逐路径差异而不是「不匹配」。"""
    head, schema_text = assertion_schema.split_schema_rule(line)
    path = assertion_schema.schema_target(head)
    name = f"Schema 校验 {path}"
    try:
        schema = assertion_schema.parse_schema(schema_text, field=f"schema 断言 {path}")
    except AppError:
        raise
    if path.lower() in ("$", "$.", "body", "响应体"):
        if not json_ok:
            return _make_assertion(name, False, schema_text, "非 JSON 响应", "响应体不是合法 JSON")
        value = parsed_json
    elif path.lower().startswith("header:"):
        header_name = path.split(":", 1)[1].strip()
        value = {key.lower(): item for key, item in headers.items()}.get(header_name.lower())
        name = f"Schema 校验 响应头 {header_name}"
    elif path.lower() in ("status", "状态码"):
        value = status
        name = "Schema 校验 状态码"
    else:
        if not json_ok:
            return _make_assertion(name, False, schema_text, "非 JSON 响应", "响应体不是合法 JSON")
        exists, value = _json_path_get(parsed_json, path)
        if not exists:
            return _make_assertion(name, False, schema_text, "字段不存在", f"{path} 在响应里不存在")
    errors = assertion_schema.validate_schema(value, schema)
    first = errors[0] if errors else {}
    return _make_assertion(
        name, not errors, schema_text,
        first.get("path") if errors else _format_value(value),
        assertion_schema.format_schema_errors(errors),
    )


def _eval_rule(
    line: str,
    status: int,
    headers: dict[str, str],
    body: str,
    parsed_json: Any,
    json_ok: bool,
    duration_ms: int = 0,
    *,
    conn: sqlite3.Connection | None = None,
    env: dict[str, Any] | None = None,
    variables: dict[str, str] | None = None,
    db_queries: list[dict[str, Any]] | None = None,
) -> Assertion:
    if line.strip().lower().startswith("db:"):
        return _eval_db_rule(line, conn, env, variables, db_queries)
    if line.strip().lower().startswith(("schema:", "schema ")):
        return _eval_schema_rule(line, status, headers, body, parsed_json, json_ok)
    if line.strip().lower().startswith(assertion_schema.LIBRARY_PREFIX):
        return _make_assertion(
            f"断言库引用 {line.strip()}", False, line.strip(), "未展开",
            "断言库引用没被展开：请确认用例已绑定项目且编号存在于断言库，"
            "或在断言规则里直接写具体规则",
        )
    target, op, expected = _parse_rule(line)
    lower = target.lower()
    actual: Any = None
    exists = True
    name = f"断言：{line}"

    if lower == "status":
        actual = status
        name = "状态码"
    elif lower == "body":
        actual = body
        name = "响应体"
    elif lower.startswith("header:"):
        header_name = target.split(":", 1)[1].strip()
        header_map = {key.lower(): value for key, value in headers.items()}
        actual = header_map.get(header_name.lower())
        exists = actual is not None
        name = f"响应头 {header_name}"
    elif lower == "time":
        actual = duration_ms
        name = "响应时间(ms)"
    elif lower.startswith("len:"):
        path = target[4:].strip()
        name = f"长度 {path}"
        if not json_ok:
            return _make_assertion(name, False, expected, "非 JSON 响应", "响应体不是合法 JSON")
        exists, val = _json_path_get(parsed_json, path)
        actual = len(val) if isinstance(val, (list, str, dict)) else None
    else:
        path = target[5:].strip() if lower.startswith("json:") else target[4:].strip()
        name = f"JSONPath {path}"
        if not json_ok:
            return _make_assertion(name, False, expected, "非 JSON 响应", "响应体不是合法 JSON")
        exists, actual = _json_path_get(parsed_json, path)

    return _apply_op(name, op, expected, actual, exists)


def _eval_db_rule(
    line: str,
    conn: sqlite3.Connection | None,
    env: dict[str, Any] | None,
    variables: dict[str, str] | None,
    db_queries: list[dict[str, Any]] | None,
) -> Assertion:
    """方案 A：``db:`` 数据库查询检查点。

    ``db:<查询> = 期望`` 比首行首列；``db:rows:<查询>`` 比行数；
    ``db:json:<查询>`` 把结果行转 JSON 后做包含/正则等比较。
    比较符两侧必须留空格；查询里的 {{var}} 用执行变量替换。
    """
    text = line.strip()
    mode = "scalar"
    # 先匹配无值形式（exists/not_empty 等）：否则带值正则会把 not_exists
    # 当成比较符、把前面的 WHERE 条件当成期望值
    noval = _DB_RULE_NOVAL_RE.match(text)
    matched = _DB_RULE_RE.match(text) if not noval else None
    if matched:
        prefix, statement, op, expected = matched.groups()
        expected = _unquote(expected.strip())
    elif noval:
        prefix, statement, op = noval.groups()
        expected = ""
    else:
        return _make_assertion(
            f"数据库检查点：{text[:120]}", False, text, None,
            "db 断言格式：db:<只读查询> <比较符> <期望值>，比较符两侧要留空格，"
            "如 db:SELECT count(*) FROM orders = 1",
        )
    mode = {"rows:": "rows", "json:": "json"}.get((prefix or "").lower(), "scalar")
    op = _OP_ALIASES.get(op.strip().lower(), op.strip().lower())
    statement = statement.strip()
    name = f"数据库检查点：{statement[:120]}"

    if conn is None or not env or not env.get("id"):
        return _make_assertion(
            name, False, expected or op, None,
            "db 断言需要绑定执行环境，且环境里已配置数据库连接",
        )
    statement = _substitute(statement, variables or {})
    record: dict[str, Any] = {
        "statement": statement[:2000], "envId": int(env["id"]),
        "envName": str(env.get("name") or ""), "mode": mode,
    }
    try:
        result = db_checkpoint_service.run_query(conn, env, statement)
    except AppError as exc:
        record.update({"error": str(exc), "rowCount": 0, "rowsPreview": []})
        if db_queries is not None:
            db_queries.append(record)
        return _make_assertion(name, False, expected or op, None, str(exc))
    record.update({
        "dbType": result["dbType"], "rowCount": result["rowCount"],
        "truncated": result["truncated"], "durationMs": result["durationMs"],
        "rowsPreview": result["rows"][:5], "error": "",
    })
    if db_queries is not None:
        db_queries.append(record)

    if mode == "rows":
        actual: Any = result["rowCount"]
        exists = True
        name = f"数据库行数：{statement[:120]}"
    elif mode == "json":
        actual = json.dumps(result["rows"], ensure_ascii=False)
        exists = True
        name = f"数据库结果JSON：{statement[:120]}"
    else:
        actual = result["scalar"]
        exists = result["rowCount"] > 0
    return _apply_op(name, op, expected, actual, exists)


def _apply_op(name: str, op: str, expected: str, actual: Any, exists: bool) -> Assertion:
    """比较符判定：响应侧断言与 db 检查点共用同一套算子口径。"""
    if op in ("exists", "not_exists"):
        passed = exists if op == "exists" else not exists
        message = "字段不存在" if op == "exists" and not exists else ""
        if op == "not_exists" and exists:
            message = f"字段存在，实际值 {_format_value(actual)}"
        return _make_assertion(name, passed, "存在" if op == "exists" else "不存在", actual, message)

    if op in ("not_empty", "is_empty"):
        empty = assertion_schema.is_empty_value(actual) if exists else True
        passed = (not empty) if op == "not_empty" else empty
        want = "不为空" if op == "not_empty" else "为空"
        message = "" if passed else (
            "字段为空，不满足「不为空」" if op == "not_empty"
            else f"字段不为空，实际 {_format_value(actual)}"
        )
        return _make_assertion(name, passed, want, actual, message)

    if op == "type":
        if not exists:
            return _make_assertion(name, False, expected, "字段不存在", "字段不存在")
        actual_type = assertion_schema.type_name(actual)
        return _make_assertion(
            name, actual_type == expected.lower(), expected, actual_type,
            f"类型应为 {expected}，实际是 {actual_type}",
        )

    if not exists:
        return _make_assertion(name, False, expected, "字段不存在", "查询无结果行" if name.startswith("数据库") else "字段不存在")

    if op in (">", ">=", "<", "<="):
        passed, message = _compare(actual, expected, op)
        return _make_assertion(name, passed, expected, actual, message)

    if op == "one_of":
        passed, message = _one_of(actual, expected)
        return _make_assertion(name, passed, expected, actual, message)

    if op == "contains":
        passed = expected in str(actual)
        message = f"未包含「{expected}」"
    elif op == "not_contains":
        passed = expected not in str(actual)
        message = f"不应包含「{expected}」"
    elif op == "regex":
        try:
            passed = re.search(expected, str(actual)) is not None
        except re.error as exc:
            return _make_assertion(name, False, expected, actual, f"正则表达式非法：{exc}")
        message = f"未匹配正则 {expected}"
    elif op == "!=":
        passed = not _equals(actual, _scalar(expected))
        message = f"不应等于 {expected}"
    else:
        passed = _equals(actual, _scalar(expected))
        message = f"期望 {expected}，实际 {_format_value(actual)}"
    return _make_assertion(name, passed, expected, actual, message)


def _scalar(text: str) -> Any:
    value = text.strip()
    if not value:
        return ""
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def _evaluate(
    extra: dict[str, Any],
    status: int,
    headers: dict[str, str],
    body: str,
    *,
    conn: sqlite3.Connection | None = None,
    project_id: int | None = None,
    module_id: int | None = None,
    duration_ms: int = 0,
    env: dict[str, Any] | None = None,
    variables: dict[str, str] | None = None,
    db_queries: list[dict[str, Any]] | None = None,
) -> list[Assertion]:
    parsed_json: Any = None
    json_ok = False
    if body.strip():
        try:
            parsed_json = json.loads(body)
            json_ok = True
        except (TypeError, ValueError):
            json_ok = False

    assertions: list[Assertion] = []
    codes, prefixes, ranges, expected_status = _parse_status_expectation(
        _text(extra, "预期状态码")
    )
    status_ok = _status_matches(status, codes, prefixes, ranges)
    assertions.append(
        _make_assertion(
            "状态码",
            status_ok,
            expected_status,
            status,
            f"期望 {expected_status}，实际 {status}",
        )
    )

    expected_body = _text(extra, "预期响应体")
    if expected_body:
        try:
            expected_json = json.loads(expected_body)
        except (TypeError, ValueError):
            contains = expected_body in body
            assertions.append(
                _make_assertion(
                    "预期响应体",
                    contains,
                    expected_body,
                    body[:200],
                    "响应体未包含预期内容",
                )
            )
        else:
            if not json_ok:
                assertions.append(
                    _make_assertion("预期响应体", False, expected_body, body[:200], "响应体不是合法 JSON")
                )
            else:
                matched, path, actual_value = _subset_match(parsed_json, expected_json)
                assertions.append(
                    _make_assertion(
                        "预期响应体",
                        matched,
                        expected_body,
                        actual_value,
                        f"字段 {path} 与预期不一致",
                    )
                )

    rules = _text(extra, "断言规则")
    if rules:
        if conn is not None:
            # GAP-34：``lib:<规则编号>`` 在这里展开成断言库里的真实规则；
            # 没有 conn（纯离线算断言）时保持一期的逐行文本口径。
            lines = assertion_schema.expand_rules(conn, project_id, module_id, rules)
        else:
            lines = [item.strip() for item in re.split(r"[\n;]+", rules) if item.strip()]
        for rule in lines:
            assertions.append(_eval_rule(
                rule, status, headers, body, parsed_json, json_ok, duration_ms,
                conn=conn, env=env, variables=variables, db_queries=db_queries,
            ))
    return assertions


# ---------------------------------------------------------------- 执行主流程

MAX_DATA_RECORDS = 20


def _base_variables(extra: dict[str, Any], env: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    base_url = str(env.get("app_base_url") or "")
    auth_headers, token = _auth_header(_text(extra, "token/鉴权方式", "鉴权方式", "token"))
    variables = {"baseUrl": base_url.rstrip("/"), "base_url": base_url.rstrip("/"), "token": token}
    variables.update({str(k): str(v) for k, v in (env.get("variables") or {}).items()})
    return auth_headers, variables


def _execute_once(
    extra: dict[str, Any],
    env: dict[str, Any],
    variables: dict[str, str],
    auth_headers: dict[str, str],
    *,
    timeout: int,
    conn: sqlite3.Connection | None,
    project_id: int | None,
    module_id: int | None,
) -> Detail:
    method = (_text(extra, "请求方式", "请求方法", "method") or "GET").upper()
    if method not in SUPPORTED_METHODS:
        raise AppError(ErrorCode.PARAM_ERROR, f"不支持的请求方式：{method}")

    base_url = str(env.get("app_base_url") or "")
    raw_url = _text(extra, "接口URL", "接口url", "URL", "url")
    url, origin = _build_url(raw_url, base_url, str(env.get("name") or ""))

    headers = _parse_mapping(_text(extra, "请求头"))
    headers = {key: _substitute(value, variables) for key, value in headers.items()}
    for key, value in auth_headers.items():
        headers.setdefault(key, _substitute(value, variables))
    url = _substitute(url, variables)

    query = _parse_query(_text(extra, "请求参数"))
    query = {key: _substitute(value, variables) for key, value in query.items()}
    url = _append_query(url, query)

    raw_body = _substitute(_text(extra, "请求体"), variables)
    data = raw_body.encode("utf-8") if raw_body else None
    if data is not None and not any(key.lower() == "content-type" for key in headers):
        try:
            json.loads(raw_body)
            headers["Content-Type"] = "application/json"
        except (TypeError, ValueError):
            headers["Content-Type"] = "application/x-www-form-urlencoded"

    response = _send(url, method, headers, data, timeout, origin)
    body_text = response["body"]
    truncated = bool(response["truncated"]) or len(body_text) > MAX_BODY_CHARS
    body_text = body_text[:MAX_BODY_CHARS]
    status_code = response["statusCode"]

    assertions: list[Assertion] = []
    db_queries: list[dict[str, Any]] = []
    if status_code is not None:
        assertions = _evaluate(
            extra, status_code, response["headers"], body_text,
            conn=conn, project_id=project_id, module_id=module_id,
            duration_ms=int(response["durationMs"] or 0),
            env=env, variables=variables, db_queries=db_queries,
        )
    failed = [item for item in assertions if not item["passed"]]
    passed = not response["error"] and bool(assertions) and not failed

    request_body = raw_body[:MAX_REQUEST_BODY_CHARS]
    detail: Detail = {
        "result": RUN_PASSED if passed else RUN_FAILED,
        "passed": passed,
        "statusCode": status_code,
        "durationMs": response["durationMs"],
        "message": response["error"] or (
            f"{len(assertions)} 项断言全部通过" if passed
            else f"{len(failed)} 项断言失败"
        ),
        "request": {
            "method": method,
            "url": url,
            "headers": _redact(headers),
            "body": request_body,
            "bodyTruncated": len(raw_body) > MAX_REQUEST_BODY_CHARS,
        },
        "response": {
            "status": status_code,
            "headers": _redact(response["headers"]),
            "body": body_text,
            "bodyTruncated": truncated,
        },
        "assertions": assertions,
    }
    if db_queries:
        detail["dbQueries"] = db_queries
    return detail


def execute(
    extra: dict[str, Any],
    env: dict[str, Any],
    *,
    timeout: int = DEFAULT_TIMEOUT,
    conn: sqlite3.Connection | None = None,
    project_id: int | None = None,
    module_id: int | None = None,
    test_data: dict[str, Any] | None = None,
    extra_variables: dict[str, str] | None = None,
) -> Detail:
    """按接口用例扩展字段发真实请求，返回请求、响应与断言明细。

    ``conn`` + ``project_id`` / ``module_id`` 只在需要展开 ``lib:`` 断言库引用时传；
    不传则断言规则按原文逐行执行（一期口径不变）。
    ``test_data`` 为解析后的用例测试数据：带记录集时逐条参数化（{{字段}}）执行并汇总，
    只有文本时注入 {{测试数据}} 变量；无数据时与单请求口径完全一致。
    """
    timeout = max(1, min(MAX_TIMEOUT, int(timeout or DEFAULT_TIMEOUT)))
    auth_headers, base_vars = _base_variables(extra, env)
    records = list((test_data or {}).get("records") or [])[:MAX_DATA_RECORDS]
    if not records:
        variables = dict(base_vars)
        text = str((test_data or {}).get("text") or "")
        if text:
            variables["测试数据"] = text
        variables.update(extra_variables or {})
        return _execute_once(
            extra, env, variables, auth_headers,
            timeout=timeout, conn=conn, project_id=project_id, module_id=module_id,
        )

    details: list[Detail] = []
    for index, record in enumerate(records, start=1):
        variables = {
            **base_vars,
            **{str(key): str(value) for key, value in record.items()},
            "测试数据": json.dumps(record, ensure_ascii=False),
        }
        variables.update(extra_variables or {})
        detail = _execute_once(
            extra, env, variables, auth_headers,
            timeout=timeout, conn=conn, project_id=project_id, module_id=module_id,
        )
        detail["assertions"] = [
            {**item, "name": f"记录{index}·{item.get('name') or ''}"}
            for item in detail["assertions"]
        ]
        details.append(detail)

    passed = all(item["passed"] for item in details)
    assertions = [a for item in details for a in item["assertions"]]
    failed = [a for a in assertions if not a["passed"]]
    db_queries = [q for item in details for q in item.get("dbQueries") or []]
    last = details[-1]
    return {
        "result": RUN_PASSED if passed else RUN_FAILED,
        "passed": passed,
        "statusCode": last["statusCode"],
        "durationMs": sum(int(item.get("durationMs") or 0) for item in details),
        "message": (
            f"{len(records)} 条测试数据记录全部通过（{len(assertions)} 项断言）" if passed
            else f"{len(records)} 条测试数据记录：{len(failed)}/{len(assertions)} 项断言失败"
        ),
        "request": last["request"],
        "response": last["response"],
        "assertions": assertions,
        "testDataRecordCount": len(records),
        **({"dbQueries": db_queries} if db_queries else {}),
    }


def _actual_text(detail: Detail) -> str:
    """回写到轮次用例的实际结果：一眼能看出 HTTP 状态、耗时与失败断言。"""
    status_code = detail.get("statusCode")
    lines: list[str] = []
    if status_code is None:
        lines.append(str(detail.get("message") or "请求失败"))
    else:
        lines.append(f"HTTP {status_code}（{detail.get('durationMs') or 0}ms）")
    assertions = detail.get("assertions") or []
    failed = [item for item in assertions if not item.get("passed")]
    if failed:
        lines.append("断言失败：")
        for item in failed:
            lines.append(f"- {item.get('name')}：{item.get('message')}")
    elif assertions:
        lines.append(f"断言：{len(assertions)} 项全部通过")
    response = detail.get("response") or {}
    snippet = str(response.get("body") or "")
    if failed and snippet:
        lines.append("响应片段：" + snippet[:1000])
    return "\n".join(lines)[:10000]


def record_detail(
    conn: sqlite3.Connection,
    *,
    case_id: int,
    run_id: int | None,
    run_case_id: int | None,
    env_id: int | None,
    detail: Detail,
    executed_by: str = "",
    retry_count: int = 0,
    flaky: bool = False,
) -> int:
    request = detail.get("request") or {}
    response = detail.get("response") or {}
    cursor = conn.execute(
        """
        INSERT INTO biz_interface_execution
            (case_id, run_id, run_case_id, env_id, method, url, status_code,
             duration_ms, result, request_json, response_json, assertions_json,
             error_message, executed_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            case_id,
            run_id,
            run_case_id,
            env_id,
            str(request.get("method") or ""),
            str(request.get("url") or ""),
            detail.get("statusCode"),
            int(detail.get("durationMs") or 0),
            str(detail.get("result") or RUN_FAILED),
            dumps(request),
            dumps(response),
            dumps(detail.get("assertions") or []),
            str(detail.get("message") or "")[:2000],
            executed_by[:64],
            utcnow_iso(),
        ),
    )
    execution_id = int(cursor.lastrowid or 0)
    # V2.6.0：失败归因与 flaky 标记随执行落库，报告/修复建议共用同一份结论
    from . import failure_attribution_service

    detail["attribution"] = failure_attribution_service.attribute_detail(
        conn, execution_id, detail, retry_count=retry_count, flaky=flaky,
    )
    detail["retryCount"] = int(retry_count)
    detail["flaky"] = bool(flaky)
    # GAP-32：在同一条收口链路上补一份统一证据快照（同一次执行 = 同一份证据 id）
    detail["executionId"] = execution_id
    detail["evidenceId"] = execution_protocol.capture_interface_execution(
        conn,
        execution_id=execution_id,
        case_id=case_id,
        run_id=run_id,
        run_case_id=run_case_id,
        env_id=env_id,
        detail=detail,
        executed_by=executed_by,
    )
    return execution_id


def _load_env(conn: sqlite3.Connection, env_id: int | None) -> dict[str, Any]:
    if env_id is None:
        raise AppError(ErrorCode.PARAM_ERROR, "请先选择执行环境")
    env = TestEnvRepository(conn).get_by_id(int(env_id))
    if env is None:
        raise AppError(ErrorCode.PARAM_ERROR, "执行环境不存在或已删除")
    # P1：项目全局变量（sys_config）+ 环境级变量，环境级覆盖全局，注入 {{var}}
    from ..repositories.sys_config_repo import SysConfigRepository

    variables: dict[str, str] = {}
    raw = SysConfigRepository(conn).get_value(f"api.global_vars.{env.get('project_id')}", "")
    if raw:
        try:
            variables.update({str(k): str(v) for k, v in json.loads(raw).items()})
        except (TypeError, ValueError, AttributeError):
            pass
    try:
        variables.update({str(k): str(v) for k, v in loads(env.get("variables_json"), {}).items()})
    except (TypeError, ValueError, AttributeError):
        pass
    return {**env, "variables": variables}


def load_env(conn: sqlite3.Connection, env_id: int | None) -> dict[str, Any]:
    """给回归真跑（GAP-33）等外部链路取环境用：口径与内部执行完全一致。"""
    return _load_env(conn, env_id)


def run_case(
    conn: sqlite3.Connection,
    case_id: int,
    env_id: int | None,
    *,
    timeout: int = DEFAULT_TIMEOUT,
    executed_by: str = "local",
) -> Detail:
    """从用例库直接执行一条接口用例，并回写用例全局状态与执行流水。"""
    case = TestCaseRepository(conn).get_detail(case_id)
    if case is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "测试用例不存在")
    if str(case.get("case_type") or "") != "interface":
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有「接口测试」类型的用例可以自动执行")
    env = _load_env(conn, env_id)
    detail = execute(
        case.get("extra") or {}, env, timeout=timeout,
        conn=conn, project_id=case.get("project_id"), module_id=case.get("module_id"),
        test_data=case_test_data.for_case(conn, case_id),
    )

    execution_id = record_detail(
        conn,
        case_id=case_id,
        run_id=None,
        run_case_id=None,
        env_id=int(env["id"]),
        detail=detail,
        executed_by=executed_by,
    )
    status = "pass" if detail["result"] == RUN_PASSED else "fail"
    TestCaseRepository(conn).update(case_id, {"status": status})
    CaseExecutionRepository(conn).record(
        case_id,
        status,
        duration_ms=detail.get("durationMs"),
        environment=str(env.get("name") or ""),
        executed_by=executed_by,
        remark=str(detail.get("message") or "")[:2000],
    )
    detail["executionId"] = execution_id
    detail["envId"] = int(env["id"])
    detail["envName"] = str(env.get("name") or "")
    return detail


def _case_extra(conn: sqlite3.Connection, case_id: int) -> dict[str, Any]:
    """轮次快照不存扩展字段，执行时回查用例当前定义（URL/请求方式/断言）。"""
    row = conn.execute(
        "SELECT extra_json FROM biz_test_case WHERE id = ?", (int(case_id),),
    ).fetchone()
    if row is None:
        return {}
    data = loads(row["extra_json"], {}) or {}
    return data if isinstance(data, dict) else {}


def _run_run_case(
    conn: sqlite3.Connection,
    run: dict[str, Any],
    row: dict[str, Any],
    env: dict[str, Any],
    timeout: int,
    executed_by: str,
    *,
    writeback: bool = True,
    retry: int = 0,
) -> Detail:
    extra = row.get("extra")
    if not isinstance(extra, dict):
        extra = loads(row.get("extra_json"), {}) or {}
    if not extra:
        extra = _case_extra(conn, int(row["case_id"]))
    test_data = case_test_data.for_case(conn, int(row["case_id"]))
    attempts = max(0, int(retry)) + 1
    detail: Detail = {}
    retried = 0
    flaky = False
    for attempt in range(attempts):
        detail = execute(
            extra, env, timeout=timeout,
            conn=conn, project_id=run.get("project_id"), module_id=row.get("module_id"),
            test_data=test_data,
        )
        passed = detail["result"] == RUN_PASSED
        if passed and attempt > 0:
            flaky = True
        record_detail(
            conn,
            case_id=int(row["case_id"]),
            run_id=int(run["id"]),
            run_case_id=int(row["id"]),
            env_id=int(env["id"]),
            detail=detail,
            executed_by=executed_by,
            retry_count=attempt,
            flaky=flaky and passed,
        )
        retried = attempt
        if passed:
            break
    # 历史结果翻转也算 flaky：本轮首次通过但近期不稳定，同样标出来供人判断
    from . import case_stability_service

    observed = case_stability_service.observe(conn, int(row["case_id"]), str(detail.get("result") or ""))
    if observed.get("flaky"):
        flaky = True
    if flaky:
        detail["flaky"] = True
        detail["retryCount"] = retried
        execution_id = int(detail.get("executionId") or 0)
        if execution_id:
            conn.execute(
                "UPDATE biz_interface_execution SET flaky = 1 WHERE id = ?", (execution_id,),
            )
    if writeback:
        remark = f"重试 {retried} 次后通过（flaky）" if flaky and retried else ""
        result = test_run_service.record_result(
            conn,
            int(run["id"]),
            int(row["id"]),
            result=RUN_PASSED if detail["result"] == RUN_PASSED else RUN_FAILED,
            actual_result=_actual_text(detail),
            remark=remark,
            executed_by=executed_by,
        )
        conn.execute(
            "UPDATE biz_test_run_case SET retry_count = ?, flaky = ? WHERE id = ?",
            (retried, int(flaky), int(row["id"])),
        )
        detail["runCase"] = result["runCase"]
        detail["run"] = result["run"]
    detail["envId"] = int(env["id"])
    detail["envName"] = str(env.get("name") or "")
    return detail


def run_run_case(
    conn: sqlite3.Connection,
    run_id: int,
    run_case_id: int,
    *,
    env_id: int | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    executed_by: str = "local",
) -> Detail:
    """执行轮次里的一条接口用例：用快照定义，结果回写轮次与用例状态。"""
    run = TestRunRepository(conn).get(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "测试轮次不存在")
    if str(run.get("status") or "") == RUN_COMPLETED:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "轮次已完成，结果已冻结，不能再执行接口用例")
    row = TestRunCaseRepository(conn).get_of_run(run_id, run_case_id)
    if row is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "轮次用例不存在")
    if str(row.get("case_type") or "") != "interface":
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有「接口测试」类型的用例可以自动执行")
    env = _load_env(conn, env_id if env_id is not None else run.get("env_id"))
    return _run_run_case(conn, run, row, env, timeout, executed_by)


def _parallel_execute_one(
    row: dict[str, Any],
    run: dict[str, Any],
    env: dict[str, Any],
    timeout: int,
    retry: int,
    db_path: str,
) -> tuple[Detail, int]:
    """并发分支：只发请求与算断言，不写库，返回明细与重试次数。"""
    extra = loads(row.get("extra_json"), {}) or {}
    if not isinstance(extra, dict):
        extra = {}
    thread_conn = get_standalone_conn(Path(db_path))
    if not extra:
        extra = _case_extra(thread_conn, int(row["case_id"]))
    detail: Detail = {}
    retried = 0
    try:
        test_data = case_test_data.for_case(thread_conn, int(row["case_id"]))
        for attempt in range(max(0, int(retry)) + 1):
            retried = attempt
            try:
                detail = execute(
                    extra, env, timeout=timeout,
                    conn=thread_conn, project_id=run.get("project_id"),
                    module_id=row.get("module_id"), test_data=test_data,
                )
            except AppError as exc:
                detail = {
                    "result": RUN_FAILED, "statusCode": None, "durationMs": 0,
                    "message": str(exc), "assertions": [],
                }
            if str(detail.get("result") or "") == RUN_PASSED:
                break
    finally:
        thread_conn.close()
    return detail, retried


def run_batch(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    env_id: int | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    executed_by: str = "local",
    on_progress: Callable[[int, int], None] | None = None,
    base_url: str | None = None,
    writeback: bool = True,
    retry: int = 0,
    workers: int = 1,
) -> dict[str, Any]:
    """执行轮次内全部接口用例；单条配置错误只失败该条，不中断整批。

    ``base_url`` 只给执行矩阵用：同一环境下按不同应用服务器（端）逐个跑，
    环境档案本身不改，回写仍记真实 env_id。
    ``writeback=False`` 同样只给执行矩阵用：旁路执行不回写轮次结论，
    否则第一格跑完整轮就被判完成，其余格子全被冻结拒绝；执行流水与证据照留。
    ``retry``：失败后最多重试几次，重试后通过标记 flaky。
    ``workers``：并发请求数；写回仍在主线程串行，避免 SQLite 写竞争。
    """
    run = TestRunRepository(conn).get(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "测试轮次不存在")
    # 执行矩阵用 writeback=False 旁路执行已完成轮次，不受此限；普通轮次执行必须拦住
    if writeback and str(run.get("status") or "") == RUN_COMPLETED:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "轮次已完成，结果已冻结，不能再执行接口用例")
    env = _load_env(conn, env_id if env_id is not None else run.get("env_id"))
    if base_url is not None:
        env = {**env, "app_base_url": str(base_url)}
    rows = [
        row for row in TestRunCaseRepository(conn).list_by_run(run_id)
        if str(row.get("case_type") or "") == "interface"
    ]
    if not rows:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "轮次里没有「接口测试」类型的用例")

    workers = max(1, min(8, int(workers or 1)))
    if workers > 1 and len(rows) > 1:
        db_row = conn.execute("PRAGMA database_list").fetchone()
        db_path = str(db_row[2] or "") if db_row is not None else ""
        if db_path:
            from . import case_stability_service

            total = len(rows)
            passed = 0
            failed = 0
            parallel_details: list[dict[str, Any]] = []
            with ThreadPoolExecutor(max_workers=min(workers, len(rows))) as pool:
                futures = {
                    pool.submit(
                        _parallel_execute_one, row, run, env, timeout, retry, db_path,
                    ): row
                    for row in rows
                }
                for done, future in enumerate(as_completed(futures), start=1):
                    row = futures[future]
                    try:
                        detail, retried = future.result()
                    except Exception as exc:  # noqa: BLE001 - 单条异常不能中断整批
                        detail = {
                            "result": RUN_FAILED, "statusCode": None, "durationMs": 0,
                            "message": str(exc), "assertions": [],
                        }
                        retried = 0
                    result = str(detail.get("result") or RUN_FAILED)
                    history = case_stability_service.evaluate(
                        case_stability_service.recent_results(conn, int(row["case_id"]))
                    )
                    flaky = result == RUN_PASSED and (
                        retried > 0 or bool(history.get("flaky"))
                    )
                    record_detail(
                        conn,
                        case_id=int(row["case_id"]),
                        run_id=int(run["id"]),
                        run_case_id=int(row["id"]),
                        env_id=int(env["id"]),
                        detail=detail,
                        executed_by=executed_by,
                        retry_count=retried,
                        flaky=flaky,
                    )
                    if writeback:
                        result_payload = test_run_service.record_result(
                            conn, run_id, int(row["id"]),
                            result=RUN_PASSED if result == RUN_PASSED else RUN_FAILED,
                            actual_result=_actual_text(detail),
                            remark=f"重试 {retried} 次后通过（flaky）" if flaky and retried else "",
                            executed_by=executed_by,
                        )
                        conn.execute(
                            "UPDATE biz_test_run_case SET retry_count = ?, flaky = ? WHERE id = ?",
                            (retried, int(flaky), int(row["id"])),
                        )
                        detail["runCase"] = result_payload["runCase"]
                    if result == RUN_PASSED:
                        passed += 1
                    else:
                        failed += 1
                    parallel_details.append({
                        "runCaseId": int(row["id"]),
                        "caseId": int(row["case_id"]),
                        "caseNo": row.get("case_no"),
                        "title": row.get("title"),
                        "result": result,
                        "statusCode": detail.get("statusCode"),
                        "durationMs": detail.get("durationMs"),
                        "message": str(detail.get("message") or ""),
                        "assertions": detail.get("assertions") or [],
                        "flaky": flaky,
                        "retryCount": retried,
                        "attribution": detail.get("attribution") or {},
                    })
                    if on_progress is not None:
                        on_progress(done, total)
                    conn.commit()
            parallel_details.sort(key=lambda item: item["runCaseId"])
            return {
                "runId": run_id,
                "envId": int(env["id"]),
                "envName": str(env.get("name") or ""),
                "total": total,
                "passed": passed,
                "failed": failed,
                "workers": workers,
                "details": parallel_details,
            }

    total = len(rows)
    passed = 0
    failed = 0
    details: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        duration_ms: int | None = None
        detail = {}
        try:
            detail = _run_run_case(
                conn, run, row, env, timeout, executed_by,
                writeback=writeback, retry=retry,
            )
            result = str(detail.get("result") or RUN_FAILED)
            status_code = detail.get("statusCode")
            duration_ms = detail.get("durationMs")
            message = str(detail.get("message") or "")
        except AppError as exc:
            result = RUN_FAILED
            status_code = None
            message = str(exc)
            if writeback:
                test_run_service.record_result(
                    conn,
                    run_id,
                    int(row["id"]),
                    result=RUN_FAILED,
                    actual_result=message,
                    executed_by=executed_by,
                )
        if result == RUN_PASSED:
            passed += 1
        else:
            failed += 1
        details.append({
            "runCaseId": int(row["id"]),
            "caseId": int(row["case_id"]),
            "caseNo": row.get("case_no"),
            "title": row.get("title"),
            "result": result,
            "statusCode": status_code,
            "durationMs": duration_ms,
            "message": message,
            "assertions": detail.get("assertions") or [],
            "flaky": bool(detail.get("flaky")),
            "retryCount": int(detail.get("retryCount") or 0),
            "attribution": detail.get("attribution") or {},
        })
        if on_progress is not None:
            on_progress(index, total)
        conn.commit()
    return {
        "runId": run_id,
        "envId": int(env["id"]),
        "envName": str(env.get("name") or ""),
        "total": total,
        "passed": passed,
        "failed": failed,
        "details": details,
    }


def failure_attribution_summary(row: dict[str, Any]) -> dict[str, Any]:
    from . import failure_attribution_service

    return failure_attribution_service.attribution_of(row)


def execution_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "caseId": row.get("case_id"),
        "runId": row.get("run_id"),
        "runCaseId": row.get("run_case_id"),
        "envId": row.get("env_id"),
        "method": row.get("method"),
        "url": row.get("url"),
        "statusCode": row.get("status_code"),
        "durationMs": row.get("duration_ms"),
        "result": row.get("result"),
        "request": loads(row.get("request_json"), {}) or {},
        "response": loads(row.get("response_json"), {}) or {},
        "assertions": loads(row.get("assertions_json"), []) or [],
        "message": row.get("error_message") or "",
        "executedBy": row.get("executed_by"),
        "createdAt": row.get("created_at"),
        "flaky": bool(row.get("flaky")),
        "retryCount": int(row.get("retry_count") or 0),
        "attribution": failure_attribution_summary(row),
    }


