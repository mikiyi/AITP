"""离线 mock AI 服务，用于在没有真实 API Key 时验证 AI 连接层。

  --port 8790            OpenAI 兼容协议（SSE 流式 + 非流式 + /v1/models）
  --ollama-port 8791     Ollama 原生协议（NDJSON 流式 + /api/tags）

用法：
    python backend/scripts/mock_openai_server.py --port 8790 --ollama-port 8791
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

STREAM_CHUNKS = ["pong", " from", " AITP", " mock", " server", " ok"]
CHUNK_DELAY = 0.2

#: JSON 能力（用例数组）返回值
MOCK_CASES: list[dict[str, Any]] = [
    {
        "title": "验证码登录-正常场景-输入有效验证码",
        "caseType": "functional",
        "priority": "P0",
        "preconditions": "手机号已注册",
        "steps": [{"action": "输入手机号与有效验证码", "expected": "登录成功并跳转首页"}],
        "expectedResult": "登录成功并跳转首页",
        "tags": "登录,验证码",
    },
    {
        "title": "验证码登录-异常场景-验证码已过期",
        "caseType": "exception",
        "priority": "P1",
        "preconditions": "无",
        "steps": [{"action": "输入手机号与过期验证码", "expected": "提示验证码已过期"}],
        "expectedResult": "提示验证码已过期",
        "tags": "登录,验证码,异常",
    },
    {
        "title": "验证码登录-正常场景-Token 正确返回",
        "caseType": "functional",
        "priority": "P0",
        "preconditions": "手机号已注册且验证码有效",
        "steps": [{"action": "登录成功后抓取响应体", "expected": "返回 accessToken 与过期时间"}],
        "expectedResult": "响应体含 accessToken、expiresIn 字段",
        "tags": "登录,Token",
    },
    {
        "title": "验证码登录-接口-发送验证码",
        "caseType": "interface",
        "priority": "P0",
        "preconditions": "手机号已注册",
        "steps": [{"action": "POST /api/auth/sms/send 传入手机号", "expected": "返回 code=0 并下发验证码"}],
        "expectedResult": "HTTP 200 且 code=0",
        "tags": "登录,接口",
    },
    {
        "title": "验证码登录-边界-验证码 60 秒临界",
        "caseType": "boundary",
        "priority": "P1",
        "preconditions": "验证码下发后第 59 秒",
        "steps": [{"action": "第 59 秒提交验证码", "expected": "校验通过并登录成功"}],
        "expectedResult": "59 秒可通过，61 秒被拒",
        "tags": "登录,验证码,边界",
    },
    {
        "title": "验证码登录-安全-连续错误锁定",
        "caseType": "security",
        "priority": "P0",
        "preconditions": "账号未锁定",
        "steps": [{"action": "连续 5 次输入错误验证码", "expected": "账号锁定 15 分钟且提示剩余时间"}],
        "expectedResult": "第 5 次失败后账号被锁定",
        "tags": "登录,安全,锁定",
    },
    {
        "title": "验证码登录-UI-登录页展示",
        "caseType": "ui",
        "priority": "P3",
        "preconditions": "已打开登录页",
        "steps": [{"action": "检查登录页文案与输入框", "expected": "手机号、验证码输入框与倒计时展示正确"}],
        "expectedResult": "页面元素与设计稿一致",
        "tags": "登录,UI",
    },
    {
        "title": "验证码登录-异常-网络超时",
        "caseType": "exception",
        "priority": "P2",
        "preconditions": "模拟弱网",
        "steps": [{"action": "断网后提交登录", "expected": "提示网络异常且可重试"}],
        "expectedResult": "提示「网络异常，请稍后重试」",
        "tags": "登录,异常,网络",
    },
]

#: 需求确认（六维评审）的 Markdown 返回值：包含表格、待确认问题与可勾选验收标准，
#: 供审阅工作台验证「表格整行成条 + 行内 Markdown 渲染」而不只回一句 pong。
MOCK_REQUIREMENT_REVIEW = """## 确认结论

需求主流程清晰，但 **验证码有效期、重发间隔、连续错误锁定** 三项规则尚未量化，
异常分支也缺少明确预期。综合判断：**需澄清后再设计**，不建议直接进入用例编写。

## 问题清单

| 序号 | 维度 | 问题描述 | 影响 | 建议 |
|---|---|---|---|---|
| 1 | 完整性 | 未说明验证码有效期与重发间隔 | 无法设计过期与重发类用例 | 补充有效期和重发规则 |
| 2 | 可测性 | 「登录成功」缺少可验证的返回结果 | 验收标准不明确 | 明确 token 字段与跳转结果 |

## 待确认问题

1. 验证码的有效期是多少秒？过期后如何提示？（对应问题 1）
2. 登录成功后返回哪些字段，页面跳转到哪里？（对应问题 2）

## 建议补充的验收标准

- [ ] 验证码 60 秒内有效，过期提交提示「验证码已过期」
- [ ] 连续输错 5 次后账号锁定 15 分钟

## 测试设计建议

| 模块方向 | 建议优先级 | 建议用例条数 |
|---|---|---|
| 验证码登录主流程 | P0 | 5-8 |

> 说明：共 **2 项** 待确认问题，建议澄清后再进入用例评审。
"""

#: 脑图能力（测试点树）返回值，结构与 testpoint-generation 提示词约定一致
MOCK_TESTPOINTS: dict[str, Any] = {
    "name": "登录测试点",
    "children": [
        {
            "name": "正常流程",
            "children": [
                {"name": "有效验证码登录成功", "priority": "P0", "desc": "验证码有效时登录成功并跳转首页", "children": []}
            ],
        },
        {
            "name": "异常分支",
            "children": [
                {"name": "验证码超时", "priority": "P1", "desc": "验证码过期后提示并可重新获取", "children": []},
                {"name": "验证码错误", "priority": "P1", "desc": "验证码不匹配时提示错误", "children": []},
            ],
        },
    ],
}

_capability_re = re.compile(r"^- ([a-z_]+)（.*?关键词：(.*)$", re.MULTILINE)
_module_re = re.compile(r"^- id=(\d+)｜(.*?)｜", re.MULTILINE)


#: 修复建议能力（接口断言失败诊断）返回值
MOCK_FIX_SUGGESTION: dict[str, Any] = {
    "analysis": "JSONPath $.code 期望 0，实际返回 1001，接口真实行为已变化，判定为资产过期。",
    "target": "assertion",
    "suggestion": "把断言 json:$.code = 0 改为 json:$.code = 1001",
    "newAssertion": "status = 200\njson:$.code = 1001",
    "newExpectedBody": "",
    "newExpectedStatus": "",
    "reason": "响应体 code 稳定返回 1001，与历史版本一致",
}


#: 需求批量拆分能力（四期专项 D）返回值
MOCK_REQUIREMENT_SPLIT: list[dict[str, Any]] = [
    {
        "title": "手机号验证码登录",
        "description": "用户输入已注册手机号并获取短信验证码，校验通过后登录成功并返回 token。",
        "acceptance": "1. 有效验证码 5 分钟内可登录成功\n2. 过期验证码提示已失效\n3. 未注册手机号提示先注册",
        "modulePath": "登录/验证码",
        "priority": "P0",
    },
    {
        "title": "验证码发送频率限制",
        "description": "同一手机号 60 秒内只能发送一次验证码，避免短信轰炸。",
        "acceptance": "1. 60 秒内重复发送被拒\n2. 第 61 秒可再次发送",
        "modulePath": "登录/验证码",
        "priority": "P1",
    },
    {
        "title": "登录失败次数锁定",
        "description": "同一手机号连续 5 次验证码错误后锁定 15 分钟。",
        "acceptance": "1. 第 5 次失败后锁定\n2. 锁定期内提示剩余时间",
        "modulePath": "登录/账号安全",
        "priority": "P1",
    },
]

#: 回归清单能力（两段式草稿）返回值，结构与 regression-generation 提示词约定一致。
#: 只回数组里的两条有标题的回归点，另留一条空标题行，用来验「无标题行会被丢弃」。
MOCK_REGRESSION_ITEMS: list[dict[str, Any]] = [
    {
        "module": "支付/回调",
        "title": "支付回调重复通知只入账一次",
        "priority": "P0",
        "reason": "本次改了回调重试策略，幂等最容易被打破",
        "verifyTarget": "同一笔订单连续两次回调，账单只增加一条",
    },
    {
        "module": "支付/退款",
        "title": "回调超时后退款状态仍可查询",
        "priority": "P1",
        "reason": "重试期间退款单处于中间态",
        "verifyTarget": "第 1 次超时、第 2 次成功后，退款状态为成功",
    },
    {"module": "支付/对账", "title": "", "priority": "P2", "reason": "占位，应被丢弃", "verifyTarget": ""},
]


def _reply_for(prompt: str) -> str:
    """按提示词内容返回对应的 mock 产出，尽量贴近真实模型行为。"""
    if "逐条检查下面这些维度" in prompt:
        return MOCK_REQUIREMENT_REVIEW
    if "需求批量拆分清单" in prompt:
        return json.dumps(MOCK_REQUIREMENT_SPLIT, ensure_ascii=False)
    if "功能点清单" in prompt:
        match = _module_re.search(prompt)
        module_id = int(match.group(1)) if match else 1
        path = match.group(2) if match else ""
        return json.dumps(
            {"routes": [{"moduleId": module_id, "path": path, "score": 0.88,
                         "reason": f"文本指向「{path}」"}]},
            ensure_ascii=False,
        )
    if "能力目录" in prompt:
        return json.dumps(_route_capabilities(prompt), ensure_ascii=False)
    if "资产修改建议" in prompt:
        return json.dumps(MOCK_FIX_SUGGESTION, ensure_ascii=False)
    # 「影响面判定」只在回归清单提示词里出现；这条必须排在「JSON 数组」前面，
    # 否则回归草稿会被用例分支抢走。
    if "影响面判定" in prompt:
        return json.dumps(MOCK_REGRESSION_ITEMS, ensure_ascii=False)
    if "JSON 数组" in prompt:
        return json.dumps(MOCK_CASES, ensure_ascii=False)
    if "JSON 树" in prompt or "负责把需求拆成" in prompt:
        return json.dumps(MOCK_TESTPOINTS, ensure_ascii=False)
    return "pong from AITP mock server ok"


#: 语义概念向量表（四期专项 B 的 mock 嵌入）：同一概念下的不同说法给同一方向，
#: 让「语义问句召回不用关键词原词」在离线工装里可验证。
EMBEDDING_CONCEPTS: list[tuple[tuple[str, ...], list[float]]] = [
    (("幂等", "重复扣款", "重复入账", "重复通知", "重复提交"), [1.0, 0.0, 0.0, 0.0]),
    (("登录", "验证码", "认证", "鉴权", "登录失败"), [0.0, 1.0, 0.0, 0.0]),
    (("性能", "压测", "并发", "响应时间", "吞吐"), [0.0, 0.0, 1.0, 0.0]),
]
EMBEDDING_DEFAULT = [0.0, 0.0, 0.0, 1.0]


def _embedding_for(text: str) -> list[float]:
    """按概念词命中累加向量；都不命中给默认方向（保证任意文本都有向量）。"""
    low = str(text or "").lower()
    vector = [0.0, 0.0, 0.0, 0.0]
    hit = False
    for words, direction in EMBEDDING_CONCEPTS:
        if any(word.lower() in low for word in words):
            hit = True
            for index, value in enumerate(direction):
                vector[index] += value
    if not hit:
        return list(EMBEDDING_DEFAULT)
    return vector


def _split_reply(reply: str, size: int = 80) -> list[str]:
    """把整段回复切成流式分片；所有分片拼接后与原文完全一致。"""
    if not reply:
        return [""]
    if reply == "".join(STREAM_CHUNKS):
        return list(STREAM_CHUNKS)
    return [reply[index:index + size] for index in range(0, len(reply), size)]


def _route_capabilities(prompt: str) -> dict[str, Any]:
    """按能力目录里的关键词给输入文本打分，返回最匹配的能力。"""
    raw_text = prompt
    routes: list[dict[str, Any]] = []
    for match in _capability_re.finditer(prompt):
        code = match.group(1)
        keywords = [k.strip() for k in match.group(2).split("、") if k.strip()]
        hits = [k for k in keywords if k and k in raw_text]
        if not hits:
            continue
        routes.append({
            "capability": code,
            "score": round(min(0.95, 0.5 + 0.15 * len(hits)), 3),
            "reason": f"文本包含关键词：{'、'.join(hits[:3])}",
        })
    if not routes:
        fallback = _capability_re.search(prompt)
        routes = [{
            "capability": fallback.group(1) if fallback else "requirement_confirm",
            "score": 0.4,
            "reason": "默认候选",
        }]
    routes.sort(key=lambda item: item["score"], reverse=True)
    return {"routes": routes[:3]}


def _prompt_of(body: dict[str, Any]) -> str:
    """取出请求里的全部提示词文本。"""
    parts: list[str] = []
    for message in body.get("messages") or []:
        if isinstance(message, dict):
            parts.append(str(message.get("content") or ""))
    return "\n".join(parts)


_lock = threading.Lock()


def _log(port: int, message: str) -> None:
    with _lock:
        print(f"[{time.strftime('%H:%M:%S')}] mock:{port} {message}", flush=True)


class _BaseHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    port: int

    def log_message(self, fmt: str, *args: object) -> None:  # noqa: D102 - 屏蔽默认 stderr 日志
        pass

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            return cast("dict[str, Any]", json.loads(raw.decode("utf-8")))
        except Exception:
            return {}

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self) -> bool:
        auth = self.headers.get("Authorization") or ""
        return auth == "Bearer sk-test" or auth == "Bearer sk-good"


class OpenAIHandler(_BaseHandler):
    port = 8790

    def do_GET(self) -> None:
        if self.path.rstrip("/") in ("/v1/models", "/models"):
            _log(self.port, f"GET {self.path}")
            self._send_json({"data": [{"id": "mock-gpt-4o-mini"}, {"id": "mock-gpt-4o"}]})
            return
        self._send_json({"error": {"message": "not found"}}, status=404)

    def do_POST(self) -> None:
        body = self._read_json()
        path = self.path.rstrip("/")
        if path.endswith("/embeddings"):
            if not self._auth_ok():
                self._send_json({"error": {"message": "Incorrect API key provided"}}, status=401)
                return
            raw = body.get("input")
            texts = raw if isinstance(raw, list) else [str(raw or "")]
            data = [
                {"index": index, "object": "embedding", "embedding": _embedding_for(str(text))}
                for index, text in enumerate(texts)
            ]
            _log(self.port, f"POST {self.path} -> embeddings x{len(data)}")
            self._send_json({
                "object": "list",
                "data": data,
                "model": body.get("model") or "mock-embedding",
                "usage": {"prompt_tokens": len(texts), "total_tokens": len(texts)},
            })
            return
        if not path.endswith("/chat/completions"):
            self._send_json({"error": {"message": "not found"}}, status=404)
            return
        if not self._auth_ok():
            _log(self.port, f"POST {self.path} -> 401 (bad key)")
            self._send_json({"error": {"message": "Incorrect API key provided"}}, status=401)
            return

        model = body.get("model") or "mock-gpt-4o-mini"
        stream = bool(body.get("stream"))
        reply = _reply_for(_prompt_of(body))

        if not stream:
            _log(self.port, f"POST {self.path} model={model} 非流式")
            self._send_json(
                {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": reply},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 9, "total_tokens": 21},
                }
            )
            return

        _log(self.port, f"POST {self.path} model={model} 流式")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        try:
            for index, chunk in enumerate(_split_reply(reply)):
                payload = {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": {"content": chunk}, "finish_reason": None}],
                }
                self._write_chunk(f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8"))
                time.sleep(CHUNK_DELAY)
            final = {
                "id": "chatcmpl-mock",
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 9, "total_tokens": 21},
            }
            self._write_chunk(f"data: {json.dumps(final, ensure_ascii=False)}\n\n".encode("utf-8"))
            self._write_chunk(b"data: [DONE]\n\n")
        except (BrokenPipeError, ConnectionResetError):
            _log(self.port, "客户端中断流式响应")
        finally:
            self._write_chunk(b"")

    def _write_chunk(self, data: bytes) -> None:
        if not data:
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
            return
        self.wfile.write(f"{len(data):X}\r\n".encode("ascii"))
        self.wfile.write(data)
        self.wfile.write(b"\r\n")
        self.wfile.flush()


class OllamaHandler(_BaseHandler):
    port = 8791

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/api/tags":
            _log(self.port, f"GET {self.path}")
            self._send_json(
                {
                    "models": [
                        {
                            "name": "mock-qwen2.5:7b",
                            "model": "mock-qwen2.5:7b",
                            "size": 1234567890,
                            "details": {
                                "family": "qwen2",
                                "parameter_size": "7.6B",
                                "quantization_level": "Q4_K_M",
                            },
                        },
                        {
                            "name": "mock-qwen3:1.7b",
                            "model": "mock-qwen3:1.7b",
                            "size": 987654321,
                            "details": {
                                "family": "qwen3",
                                "parameter_size": "1.7B",
                                "quantization_level": "Q4_K_M",
                            },
                        },
                    ]
                }
            )
            return
        if self.path.rstrip("/") == "/api/version":
            self._send_json({"version": "0.5.4-mock"})
            return
        self._send_json({"error": "not found"}, status=404)

    def do_POST(self) -> None:
        body = self._read_json()
        path = self.path.rstrip("/")
        if path.endswith("/api/embeddings"):
            _log(self.port, f"POST {self.path}")
            self._send_json({"embedding": _embedding_for(str(body.get("prompt") or ""))})
            return
        if not path.endswith("/api/chat"):
            self._send_json({"error": "not found"}, status=404)
            return

        model = body.get("model") or "mock-qwen2.5:7b"
        stream = bool(body.get("stream"))
        reply = _reply_for(_prompt_of(body))

        if not stream:
            _log(self.port, f"POST {self.path} model={model} 非流式")
            self._send_json(
                {
                    "model": model,
                    "created_at": "2026-01-01T00:00:00Z",
                    "message": {"role": "assistant", "content": reply},
                    "done": True,
                    "done_reason": "stop",
                    "total_duration": 878123456,
                    "prompt_eval_count": 12,
                    "eval_count": 9,
                }
            )
            return

        _log(self.port, f"POST {self.path} model={model} 流式")
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        try:
            for chunk in _split_reply(reply):
                payload = {
                    "model": model,
                    "created_at": "2026-01-01T00:00:00Z",
                    "message": {"role": "assistant", "content": chunk},
                    "done": False,
                }
                line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
                self._write_chunk(line)
                time.sleep(CHUNK_DELAY)
            final = {
                "model": model,
                "created_at": "2026-01-01T00:00:00Z",
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "done_reason": "stop",
                "total_duration": 878123456,
                "prompt_eval_count": 12,
                "eval_count": 9,
            }
            self._write_chunk((json.dumps(final, ensure_ascii=False) + "\n").encode("utf-8"))
        except (BrokenPipeError, ConnectionResetError):
            _log(self.port, "客户端中断流式响应")
        finally:
            self._write_chunk(b"")

    def _write_chunk(self, data: bytes) -> None:
        if not data:
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
            return
        self.wfile.write(f"{len(data):X}\r\n".encode("ascii"))
        self.wfile.write(data)
        self.wfile.write(b"\r\n")
        self.wfile.flush()


def serve(port: int, handler_cls: type[_BaseHandler]) -> None:
    handler_cls.port = port
    server = ThreadingHTTPServer(("127.0.0.1", port), handler_cls)
    server.daemon_threads = True
    _log(port, f"mock server 监听 http://127.0.0.1:{port}")
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="AITP 离线 mock AI 服务")
    parser.add_argument("--port", type=int, default=8790, help="OpenAI 兼容协议端口")
    parser.add_argument("--ollama-port", type=int, default=8791, help="Ollama 原生协议端口")
    args = parser.parse_args()

    threads = []
    if args.ollama_port:
        threads.append(threading.Thread(target=serve, args=(args.ollama_port, OllamaHandler), daemon=True))
    threads.append(threading.Thread(target=serve, args=(args.port, OpenAIHandler), daemon=True))
    for t in threads:
        t.start()
    print("[mock] 全部就绪，Ctrl+C 退出。", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[mock] 已退出。", flush=True)


if __name__ == "__main__":
    main()
