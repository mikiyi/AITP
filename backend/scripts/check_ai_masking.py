"""GAP-11 AI 外发脱敏验收脚本。

验证云端调用前的统一脱敏层：
- 手机号 / 身份证 / 邮箱 / 银行卡 / API Key / 账号口令的识别、替换与计数
- 系统提示词与用户输入都经过同一层，图片原样保留，原始消息不被修改
- 云端默认脱敏、本地模型不脱敏、设置关闭后不脱敏
- 同步 / 流式调用都会把脱敏结果回传，并写入 AI 执行记录（只留类型与数量）
- 站内检查接口只回类型与数量，不回显原文
- 规则默认可用、可定制、可增删字段、可一键恢复内置
- 定制规则落 sys_config（value_type=json），改完立即生效，非法正则或替换串在保存期就报错
- 所有云端外发（含直调 AIClient / 探针 / 校验服务）都在 AIClient 内收口脱敏，本地档案原样发送

    python backend/scripts/check_ai_masking.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码为 1。
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.ai.client import ADAPTERS, chat_with_fallback, stream_with_fallback  # noqa: E402
from aitp.ai.masking import (  # noqa: E402
    MASK_CONFIG_KEY,
    MaskInfo,
    cloud_mask_enabled,
    mask_messages,
    prepare_messages,
    preview_mask,
)
from aitp.ai.types import (  # noqa: E402
    ChatResult,
    Message,
    ResolvedAIConfig,
    StreamEvent,
    Usage,
)
from aitp.app import create_app  # noqa: E402
from aitp.common import pii  # noqa: E402
from aitp.common.constants import EGRESS_THIRD_PARTY  # noqa: E402
from aitp.common.net import is_loopback_url  # noqa: E402
from aitp.common.pii import (  # noqa: E402
    TYPE_LABELS,
    detect_sensitive_counts,
    mask_sensitive,
    scan_sensitive,
)
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from flask import Flask  # noqa: E402
from werkzeug.test import TestResponse  # noqa: E402

JsonDict = dict[str, Any]

_passed = 0
_failed = 0
_failures: list[str] = []

PHONE = "13800138000"
PHONE2 = "13900139000"
ID_CARD = "110101199003071234"
EMAIL = "qa@example.com"
BANK_CARD = "6222021234567890123"
API_KEY = "sk-abcdefgh12345678"
PASSWORD = "password=Passw0rd!"

SAMPLE_TEXT = (
    f"联系手机 {PHONE}，备用 {PHONE2}，身份证 {ID_CARD}，邮箱 {EMAIL}，"
    f"卡号 {BANK_CARD}，密钥 {API_KEY}，口令 {PASSWORD}"
)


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


class SpyAdapter:
    """记录真正发给适配器的消息，用于确认脱敏发生在出站之前。"""

    protocol = "openai_compat"

    def __init__(self, reply: str = "已确认需求") -> None:
        self.sent: list[list[Message]] = []
        self.reply = reply

    def chat(self, config: ResolvedAIConfig, messages: list[Message], **opts: Any) -> ChatResult:
        self.sent.append(list(messages))
        return ChatResult(content=self.reply, model=config.model, latency_ms=1)

    def chat_stream(self, config: ResolvedAIConfig, messages: list[Message],
                    **opts: Any) -> Any:
        self.sent.append(list(messages))
        yield StreamEvent(type="delta", content=self.reply)
        yield StreamEvent(
            type="done",
            usage=Usage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            model=config.model,
        )

    def list_models(self, config: ResolvedAIConfig) -> list[Any]:
        return []


def cloud_config() -> ResolvedAIConfig:
    return ResolvedAIConfig(
        provider="custom",
        protocol="openai_compat",
        base_url="http://127.0.0.1:9/v1",
        model="cloud-mask-check",
        api_key="sk-test",
        is_local=False,
    )


def local_config() -> ResolvedAIConfig:
    return ResolvedAIConfig(
        provider="ollama",
        protocol="openai_compat",
        base_url="http://127.0.0.1:11434",
        model="local-mask-check",
        is_local=True,
    )


def message_texts(msgs: list[Message]) -> str:
    return "\n".join(item.content for item in msgs)


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "check_mask.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1",
        port=8760,
        debug=False,
        db_path=db_path,
        log_path=workdir / "check_mask.log",
        deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


# ---------------- 识别与替换 ----------------

def check_pii() -> None:
    masked, counts = scan_sensitive(SAMPLE_TEXT)
    check("识别手机号数量", counts.get("phone") == 2, str(counts))
    check("识别身份证数量", counts.get("id_card") == 1, str(counts))
    check("识别邮箱数量", counts.get("email") == 1, str(counts))
    check("识别银行卡数量", counts.get("bank_card") == 1, str(counts))
    check("识别 API Key 数量", counts.get("api_key") == 1, str(counts))
    check("识别账号口令数量", counts.get("password") == 1, str(counts))
    check("命中类型都有中文名",
          all(code in TYPE_LABELS for code in counts), str(list(counts)))
    for secret in (PHONE, PHONE2, ID_CARD, EMAIL, BANK_CARD, API_KEY):
        check(f"脱敏后不含原文 {secret[:6]}…", secret not in masked)
    check("脱敏后仍保留可读上下文", "联系手机" in masked and "口令" in masked)
    check("占位文本可辨认", "[手机号已脱敏]" in masked and "[邮箱已脱敏]" in masked)
    check("脱敏不影响原文（纯函数）", PHONE in SAMPLE_TEXT)
    check("mask_sensitive 与 scan_sensitive 结果一致", mask_sensitive(SAMPLE_TEXT) == masked)
    check("计数接口与扫描一致", detect_sensitive_counts(SAMPLE_TEXT) == counts)
    check("空文本不产生命中", scan_sensitive("") == ("", {}))
    check("普通文本不误伤", detect_sensitive_counts("登录接口返回 200") == {})



# ---------------- 调用链 ----------------

def check_client(workdir: pathlib.Path) -> None:
    original = ADAPTERS.get("openai_compat")
    spy = SpyAdapter()
    ADAPTERS["openai_compat"] = spy  # type: ignore[assignment]
    try:
        messages = [
            Message(role="system", content="你是测试助手"),
            Message(role="user", content=f"手机 {PHONE}，邮箱 {EMAIL}"),
        ]
        outcome = chat_with_fallback([cloud_config()], messages)
        sent = message_texts(spy.sent[-1])
        check("云同步调用出站内容已脱敏",
              PHONE not in sent and EMAIL not in sent and "[手机号已脱敏]" in sent, sent[:200])
        check("云同步调用回传脱敏结果",
              outcome.mask.applied and outcome.mask.count == 2
              and {item["code"] for item in outcome.mask.types} == {"phone", "email"},
              str(outcome.mask.as_dict()))
        check("调用链不改写调用方消息", PHONE in messages[1].content)

        spy.sent.clear()
        local_outcome = chat_with_fallback([local_config()], messages)
        sent = message_texts(spy.sent[-1])
        check("本地模型不脱敏", PHONE in sent and EMAIL in sent)
        check("本地模型脱敏结果标记未生效", local_outcome.mask.applied is False)

        spy.sent.clear()
        off = chat_with_fallback([cloud_config()], messages, mask_enabled=False)
        sent = message_texts(spy.sent[-1])
        check("关闭开关后云端也原样发送", PHONE in sent and off.mask.enabled is False and off.mask.applied is False)

        spy.sent.clear()
        events = list(stream_with_fallback([cloud_config()], messages))
        sent = message_texts(spy.sent[-1])
        types = [event.type for event in events]
        check("云流式调用出站内容已脱敏", PHONE not in sent and "[手机号已脱敏]" in sent, sent[:200])
        check("流式先发 mask 再出汗", types[:2] == ["mask", "delta"], str(types))
        mask_event = events[0].extra
        check("流式 mask 事件带类型与数量",
              bool(mask_event.get("applied")) and int(mask_event.get("count") or 0) == 2,
              str(mask_event))

        spy.sent.clear()
        local_events = list(stream_with_fallback([local_config()], messages))
        check("本地流式不发 mask 事件",
              "mask" not in [event.type for event in local_events]
              and PHONE in message_texts(spy.sent[-1]))

        # 加固：远程/局域网地址即使档案标了本地，也必须按云端脱敏
        spy.sent.clear()
        fake_local = ResolvedAIConfig(
            provider="custom", protocol="openai_compat",
            base_url="https://api.example.com/v1", model="remote-local",
            is_local=True,
        )
        chat_with_fallback([fake_local], messages)
        sent = message_texts(spy.sent[-1])
        check("远程地址标本地仍脱敏", PHONE not in sent and "[手机号已脱敏]" in sent, sent[:200])
        check("远程地址 egress 记为第三方", fake_local.egress == EGRESS_THIRD_PARTY,
              fake_local.egress)
        lan_local = ResolvedAIConfig(
            provider="custom", protocol="openai_compat",
            base_url="http://192.168.1.9:11434", model="lan-local", is_local=True,
        )
        spy.sent.clear()
        chat_with_fallback([lan_local], messages)
        check("局域网地址标本地仍脱敏", PHONE not in message_texts(spy.sent[-1]))
    finally:
        if original is not None:
            ADAPTERS["openai_compat"] = original


def check_embeddings() -> None:
    """嵌入通道也要走同一脱敏口径：云端脱敏、回环原样、局域网按云端。"""
    from aitp.ai import embeddings

    captured: list[dict[str, Any]] = []

    class _Resp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"data": [{"index": 0, "embedding": [0.1, 0.2]}]}

    class _Client:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_Client":
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, headers: Any = None, json: Any = None) -> _Resp:
            captured.append(json or {})
            return _Resp()

    import httpx

    original = httpx.Client
    setattr(httpx, "Client", _Client)
    try:
        cloud = {"enabled": True, "protocol": "openai_compat",
                 "baseUrl": "https://api.example.com/v1", "model": "m", "apiKey": "sk-x"}
        embeddings.embed_texts([f"手机 {PHONE}"], cloud)
        sent = json.dumps(captured[-1], ensure_ascii=False)
        check("云端嵌入出站已脱敏", PHONE not in sent and "[手机号已脱敏]" in sent, sent[:200])

        loopback = {"enabled": False, "protocol": "openai_compat",
                    "baseUrl": "http://127.0.0.1:11434", "model": "m", "apiKey": ""}
        embeddings.embed_texts([f"手机 {PHONE}"], loopback)
        check("回环嵌入原样发送", PHONE in json.dumps(captured[-1], ensure_ascii=False))

        lan = {"enabled": True, "protocol": "openai_compat",
               "baseUrl": "http://192.168.1.9:11434", "model": "m", "apiKey": ""}
        embeddings.embed_texts([f"手机 {PHONE}"], lan)
        sent = json.dumps(captured[-1], ensure_ascii=False)
        check("局域网嵌入按云端脱敏", PHONE not in sent and "[手机号已脱敏]" in sent, sent[:200])
    finally:
        setattr(httpx, "Client", original)


def check_loopback_boundary() -> None:
    """回环判断必须按真实 host，不能用 127. 前缀把公网域名当成本机。"""
    for url in (
        "http://127.0.0.1:11434/v1",
        "http://127.1.2.3:11434",
        "http://localhost:11434",
        "http://[::1]:11434",
    ):
        check(f"回环地址识别 {url}", is_loopback_url(url) is True)
    for url in (
        "http://127.evil.com",
        "http://127.0.0.1.evil.com",
        "https://localhost.example.com",
        "http://192.168.1.9:11434",
        "http://10.0.0.8:11434",
        "https://api.example.com/v1",
        "http://2130706433",  # 整数形式的 127.0.0.1 不做展开，按外发处理
        "",
    ):
        check(f"非回环地址按外发处理 {url or '<空>'}", is_loopback_url(url) is False)

    disguised = ResolvedAIConfig(
        provider="custom", protocol="openai_compat", base_url="http://127.evil.com/v1", model="m",
        is_local=True, api_key="",
    )
    messages = [Message(role="user", content=f"联系手机 {PHONE}")]
    prepared, info = prepare_messages(disguised, messages)
    check("127 前缀域名不能借本地标记跳过脱敏",
          info.applied is True and PHONE not in prepared[0].content,
          prepared[0].content[:160])
    check("伪装本地档案的 egress 仍为第三方", disguised.egress == EGRESS_THIRD_PARTY)


def check_local_guard(api: Api) -> None:
    """档案接口：远程/局域网地址不能借「本地」标记绕过脱敏。"""
    _, bad = api.call("POST", "/api/v1/settings/ai/profiles", {
        "name": "伪装本地", "provider": "custom", "protocol": "openai_compat",
        "baseUrl": "https://api.example.com/v1", "model": "remote-mask-check", "isLocal": True,
    })
    check("远程地址创建本地档案被拒", bad.get("code") == ErrorCode.PARAM_ERROR,
          str(bad.get("code")))
    _, bad_lan = api.call("POST", "/api/v1/settings/ai/profiles", {
        "name": "局域网伪装本地", "provider": "custom", "protocol": "openai_compat",
        "baseUrl": "http://192.168.1.9:11434", "model": "lan-mask-check", "isLocal": True,
    })
    check("局域网地址创建本地档案被拒", bad_lan.get("code") == ErrorCode.PARAM_ERROR,
          str(bad_lan.get("code")))
    _, bad_domain = api.call("POST", "/api/v1/settings/ai/profiles", {
        "name": "127 前缀域名伪装本地", "provider": "custom", "protocol": "openai_compat",
        "baseUrl": "http://127.evil.com/v1", "model": "domain-mask-check", "isLocal": True,
    })
    check("127 前缀域名创建本地档案被拒", bad_domain.get("code") == ErrorCode.PARAM_ERROR,
          str(bad_domain.get("code")))
    loopback = api.data("POST", "/api/v1/settings/ai/profiles", {
        "name": "回环本地", "provider": "custom", "protocol": "openai_compat",
        "baseUrl": "http://127.0.0.1:11434/v1", "model": "loopback-mask-check", "isLocal": True,
    })
    check("回环地址可标记本地", bool(loopback.get("id")), str(loopback)[:120])


def check_switch(api: Api, conn: sqlite3.Connection) -> None:
    configs = api.data("GET", "/api/v1/settings/config")
    item = next((row for row in configs if row.get("key") == MASK_CONFIG_KEY), None)
    check("设置里有外发脱敏开关", item is not None, str(configs)[:200])
    check("外发脱敏默认开启", str((item or {}).get("value")).lower() == "true", str(item))
    check("后端默认策略为开启", cloud_mask_enabled(conn) is True)

    api.data("PUT", "/api/v1/settings/config", {
        "items": [{"key": MASK_CONFIG_KEY, "value": "false", "valueType": "bool"}],
    })
    check("关闭后后端策略同步为关闭", cloud_mask_enabled(conn) is False)
    _, disabled = preview_mask(f"手机 {PHONE}", enabled=cloud_mask_enabled(conn))
    check("关闭后预览仍统计但标记未启用",
          disabled.count == 1 and disabled.enabled is False, str(disabled.as_dict()))

    api.data("PUT", "/api/v1/settings/config", {
        "items": [{"key": MASK_CONFIG_KEY, "value": "true", "valueType": "bool"}],
    })
    check("重新开启后策略恢复", cloud_mask_enabled(conn) is True)


def check_preview_api(api: Api) -> None:
    text = f"联系人 {PHONE}、{PHONE2}，邮箱 {EMAIL}"
    resp = api.client.post("/api/v1/ai/mask/preview", json={"text": text})
    check("脱敏预览接口返回 200", resp.status_code == 200, str(resp.status_code))
    raw = resp.get_data(as_text=True)
    data = cast(JsonDict, (resp.get_json() or {}).get("data") or {})
    check("预览接口统计命中数量", int(data.get("count") or 0) == 3, str(data))
    check("预览接口返回中文类型名",
          {item.get("label") for item in data.get("types") or []} >= {"手机号", "邮箱"},
          str(data.get("types")))
    check("预览接口不回显原文", PHONE not in raw and EMAIL not in raw)
    masked_text = str(data.get("maskedText") or "")
    check("预览接口返回脱敏后文本",
          "[手机号已脱敏]" in masked_text and "[邮箱已脱敏]" in masked_text, masked_text)
    check("脱敏后文本不再含原始号码",
          PHONE not in masked_text and PHONE2 not in masked_text and EMAIL not in masked_text,
          masked_text)

    multi_text = f"联系人 {PHONE}\n备用 {PHONE2}"
    multi_body = api.client.post("/api/v1/ai/mask/preview", json={"text": multi_text}).get_json() or {}
    multi_masked = str(cast(JsonDict, multi_body.get("data") or {}).get("maskedText") or "")
    check("多行文本试跑保留换行",
          "\n" in multi_masked and multi_masked.count("[手机号已脱敏]") == 2, multi_masked)


def check_run_api(api: Api, db_path: pathlib.Path, spy: SpyAdapter) -> None:
    spy.sent.clear()
    variables = {
        "requirement": f"手机号 {PHONE} 加验证码登录，异常时联系 {EMAIL}",
        "projectName": "脱敏门禁项目",
    }
    data = api.data("POST", "/api/v1/lab/requirement_confirm/run", {"variables": variables})
    sent = message_texts(spy.sent[-1])
    check("执行接口出站内容已脱敏",
          PHONE not in sent and EMAIL not in sent and "[手机号已脱敏]" in sent, sent[:200])
    mask = data.get("mask") or {}
    check("执行接口返回脱敏结果",
          bool(mask.get("applied")) and int(mask.get("count") or 0) == 2, str(mask))

    record_id = int(data.get("recordId") or 0)
    check("执行结果落库了记录 id", record_id > 0, str(data)[:200])
    detail = api.data("GET", f"/api/v1/ai-records/{record_id}")
    record_mask = detail.get("mask") or {}
    check("AI 记录展示脱敏是否生效",
          bool(record_mask.get("applied")) and int(record_mask.get("count") or 0) == 2,
          str(record_mask))
    check("AI 记录只存类型不存原文",
          PHONE not in json.dumps(record_mask, ensure_ascii=False)
          and EMAIL not in json.dumps(record_mask, ensure_ascii=False),
          str(record_mask))

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT mask_json FROM biz_ai_record WHERE id = ?", (record_id,)
        ).fetchone()
    finally:
        conn.close()
    mask_json = str(row["mask_json"] if row else "")
    check("mask_json 落库且不含原文", bool(mask_json) and PHONE not in mask_json and EMAIL not in mask_json,
          mask_json[:200])
    check("mask_json 记录手机号与邮箱类型",
          "phone" in mask_json and "email" in mask_json, mask_json[:200])

    # 流式：start → mask → delta → done，mask 帧与 done 帧都带脱敏结果。
    # C2 起 stream 接口先回 taskId，帧要从 /lab/stream/<id>/frames 短轮询取——
    # 长连接不再占 waitress worker，所以不能再从 POST 响应体里读 SSE。
    spy.sent.clear()
    submitted = api.data(
        "POST", "/api/v1/lab/requirement_confirm/stream", {"variables": variables}
    )
    task_id = int(submitted.get("taskId") or 0)
    check("流式接口先返回 taskId", task_id > 0, str(submitted)[:200])
    frames: list[JsonDict] = []
    after = 0
    finished = False
    for _ in range(60):
        payload = api.data("GET", f"/api/v1/lab/stream/{task_id}/frames?after={after}")
        frames.extend(cast("list[JsonDict]", payload.get("frames") or []))
        after = int(payload.get("lastSeq") or after)
        if payload.get("finished"):
            finished = True
            break
        time.sleep(0.2)
    check("流式任务能收尾", finished, str(frames)[-160:])
    types = [str(frame.get("type")) for frame in frames]
    check("流式帧包含 mask 类型", "mask" in types, str(types))
    if "mask" in types:
        check("mask 帧在 delta 之前", types.index("mask") < types.index("delta"), str(types))
        mask_frame = frames[types.index("mask")]
        check("mask 帧带类型与数量",
              bool(mask_frame.get("applied")) and int(mask_frame.get("count") or 0) == 2,
              str(mask_frame))
    done = next((item for item in frames if item.get("type") == "done"), {})
    check("done 帧带脱敏结果",
          isinstance(done.get("mask"), dict) and bool(cast(JsonDict, done["mask"]).get("applied")),
          str(done)[:200])
    sent = message_texts(spy.sent[-1])
    check("流式出站内容已脱敏",
          PHONE not in sent and EMAIL not in sent and "[手机号已脱敏]" in sent, sent[:200])


def check_off_local(api: Api, db_path: pathlib.Path) -> None:
    """本地模型不出本机：即使开关打开也不脱敏。"""
    original = ADAPTERS.get("openai_compat")
    spy = SpyAdapter(reply="本地模型回答")
    ADAPTERS["openai_compat"] = spy  # type: ignore[assignment]
    try:
        profile = api.data("POST", "/api/v1/settings/ai/profiles", {
            "name": "脱敏门禁本地模型",
            "provider": "ollama",
            "protocol": "openai_compat",
            "baseUrl": "http://127.0.0.1:11434",
            "model": "local-mask",
            "isLocal": True,
            "isDefault": True,
            "isActive": True,
            "priority": 200,
        })
        data = api.data("POST", "/api/v1/lab/requirement_confirm/run", {
            "variables": {"requirement": f"手机号 {PHONE} 登录", "projectName": "本地模型"},
            "profileId": profile["id"],
        })
        sent = message_texts(spy.sent[-1])
        check("本地模型收到的是原文", PHONE in sent, sent[:200])
        mask = data.get("mask") or {}
        check("本地模型脱敏结果未生效", mask.get("applied") is False, str(mask))
    finally:
        if original is not None:
            ADAPTERS["openai_compat"] = original


def check_rules(api: Api, spy: SpyAdapter) -> None:
    """规则可定制：内置默认值 + 手工改/停用/新增字段 + 一键恢复默认，保存即生效。"""
    from aitp.ai.client import AIClient

    payload = api.data("GET", "/api/v1/settings/mask-rules")
    listed = payload.get("list") or []
    codes = [str(item.get("code")) for item in listed]
    check("默认规则含六类内置字段",
          {"id_card", "phone", "email", "bank_card", "api_key", "password"} <= set(codes), str(codes))
    check("未定制时规则全部标记内置",
          all(item.get("builtin") for item in listed) and not payload.get("customized"),
          str(payload)[:160])
    check("规则接口给出处置说明", bool(payload.get("notes")), str(payload)[:120])
    check("规则接口同时回内置默认", len(payload.get("defaults") or []) == len(listed), str(codes))

    edited = [{**item} for item in listed]
    for item in edited:
        if item["code"] == "phone":
            item["replacement"] = "[PHONE_MASKED]"
        if item["code"] == "email":
            item["enabled"] = False
    edited.append({
        "code": "staff_no", "label": "工号", "pattern": r"EMP-\d{4}",
        "replacement": "[工号已脱敏]", "enabled": True, "builtin": False,
    })
    saved = api.data("PUT", "/api/v1/settings/mask-rules", {"rules": edited})
    check("保存后标记为已定制", bool(saved.get("customized")), str(saved)[:160])
    saved_codes = [str(item.get("code")) for item in saved.get("list") or []]
    check("自定义字段进入生效规则", "staff_no" in saved_codes, str(saved_codes))
    check("改过占位文本的内置规则标已定制",
          any(item.get("code") == "phone" and item.get("customized")
              for item in saved.get("list") or []), str(saved)[:200])

    rows = api.data("GET", "/api/v1/settings/config")
    rule_row = next((row for row in rows if row.get("key") == "ai.mask.rules"), None)
    check("规则定制落系统配置且类型为 json",
          rule_row is not None and rule_row.get("valueType") == "json", str(rule_row)[:160])

    text = f"手机 {PHONE}，邮箱 {EMAIL}，工号 EMP-0001"
    preview_body = api.client.post("/api/v1/ai/mask/preview", json={"text": text}).get_json() or {}
    preview = cast(JsonDict, preview_body.get("data") or {})
    hit_codes = {str(item.get("code")) for item in preview.get("types") or []}
    check("自定义字段参与站内预览", "staff_no" in hit_codes, str(preview))
    check("停用规则不再命中预览", "email" not in hit_codes, str(preview))
    check("自定义类型预览带中文名",
          any(item.get("label") == "工号" for item in preview.get("types") or []), str(preview))

    spy.sent.clear()
    chat_with_fallback([cloud_config()], [Message(role="user", content=text)])
    sent = message_texts(spy.sent[-1])
    check("定制占位文本生效", "[PHONE_MASKED]" in sent and PHONE not in sent, sent[:200])
    check("停用后邮箱原样外发", EMAIL in sent, sent[:200])
    check("自定义字段出站已脱敏", "EMP-0001" not in sent and "[工号已脱敏]" in sent, sent[:200])

    direct = AIClient(cloud_config())
    spy.sent.clear()
    direct.chat([Message(role="user", content=f"手机 {PHONE}")])
    direct_sent = message_texts(spy.sent[-1])
    check("绕开降级链直调也脱敏",
          PHONE not in direct_sent and "[PHONE_MASKED]" in direct_sent, direct_sent[:160])
    check("直调回传脱敏统计", direct.last_mask.applied and direct.last_mask.count == 1,
          str(direct.last_mask.as_dict()))
    spy.sent.clear()
    AIClient(local_config()).chat([Message(role="user", content=f"手机 {PHONE}")])
    check("本地档案直调不脱敏", PHONE in message_texts(spy.sent[-1]))

    rejected = [
        ("非法正则被拒", [{"code": "broken", "label": "坏正则", "pattern": "([", "replacement": "[x]"}]),
        ("类型码重复被拒", [
            {"code": "dup", "label": "甲", "pattern": "a", "replacement": "[甲]"},
            {"code": "dup", "label": "乙", "pattern": "b", "replacement": "[乙]"},
        ]),
        ("类型码格式非法被拒", [{"code": "手机号", "label": "中文码", "pattern": "a", "replacement": "[x]"}]),
        ("占位文本越界引用被拒", [{"code": "ghost", "label": "越界引用", "pattern": "abc", "replacement": r"\1"}]),
        ("缺少匹配正则被拒", [{"code": "nopattern", "label": "没正则", "pattern": "", "replacement": "[x]"}]),
    ]
    for name, rules in rejected:
        _, body = api.call("PUT", "/api/v1/settings/mask-rules", {"rules": rules})
        check(name, body.get("code") != ErrorCode.SUCCESS, str(body)[:160])
    kept = api.data("GET", "/api/v1/settings/mask-rules")
    check("非法保存不影响已生效规则",
          any(item.get("code") == "staff_no" for item in kept.get("list") or []),
          str(kept)[:160])

    named = api.call("PUT", "/api/v1/settings/mask-rules", {"rules": [
        {"code": "named", "label": "命名引用", "pattern": r"\d+", "replacement": r"\g<ghost>"},
    ]})
    check("未定义的命名分组被拒", named[1].get("code") != ErrorCode.SUCCESS, str(named[1])[:160])

    # 引用未参与匹配的分组只会替换成空串，真正会中途抛错的是非法转义：保存期必须拦住
    bad_repl = api.call("PUT", "/api/v1/settings/mask-rules", {"rules": [
        {"code": "esc", "label": "非法转义", "pattern": r"B\w*", "replacement": r"\x"},
    ]})
    check("占位文本非法转义在保存期被拒",
          bad_repl[1].get("code") != ErrorCode.SUCCESS, str(bad_repl[1])[:160])

    # 兜底：坏规则万一从别处进了注册表（手改库/旧数据），只能跳过这一条，不能拖垮整次外发
    spy.sent.clear()
    original_compiled = pii._compiled
    pii._compiled = (("boom", re.compile(r"B\w*"), r"\x"),) + original_compiled
    try:
        broken = chat_with_fallback([cloud_config()], [Message(role="user", content=f"手机 {PHONE} 选 Bob")])
    finally:
        pii._compiled = original_compiled
    broken_sent = message_texts(spy.sent[-1])
    check("运行期出错的正则只跳过不阻断调用",
          "选 Bob" in broken_sent and PHONE not in broken_sent and bool(broken.result.content),
          broken_sent[:160])

    restored = api.data("PUT", "/api/v1/settings/mask-rules", {"reset": True})
    restored_codes = [str(item.get("code")) for item in restored.get("list") or []]
    check("恢复默认回到内置六类",
          restored_codes == ["id_card", "phone", "email", "bank_card", "api_key", "password"],
          str(restored_codes))
    check("恢复默认清掉自定义字段", "staff_no" not in restored_codes, str(restored_codes))
    check("恢复默认后不再标记定制", not restored.get("customized"), str(restored)[:160])
    spy.sent.clear()
    chat_with_fallback([cloud_config()], [Message(role="user", content=text)])
    back = message_texts(spy.sent[-1])
    check("恢复默认后按内置规则脱敏",
          "[手机号已脱敏]" in back and "[邮箱已脱敏]" in back and "EMP-0001" in back, back[:200])


def check_chokepoint() -> None:
    """出站只能经 AIClient：绕过收口就等于绕过脱敏与脱敏留痕。"""
    offenders: list[str] = []
    for path in (ROOT / "backend" / "aitp").rglob("*.py"):
        if path.parent.name == "adapters" or path.name == "client.py":
            continue
        source = path.read_text(encoding="utf-8")
        if "get_adapter(" in source or ".adapter.chat" in source:
            offenders.append(path.name)
    check("模型出站只经 AIClient 收口", not offenders, str(offenders)[:200])


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_mask_"))
    original_key = os.environ.get("AITP_AI_API_KEY")
    os.environ["AITP_AI_API_KEY"] = "sk-test"
    try:
        check_pii()
        check_client(workdir)
        check_embeddings()
        check_loopback_boundary()

        app = build_app(workdir)
        api = Api(app)
        db_path = workdir / "check_mask.db"

        api.data("POST", "/api/v1/settings/ai/profiles", {
            "name": "脱敏门禁云模型",
            "provider": "custom",
            "protocol": "openai_compat",
            "baseUrl": "http://127.0.0.1:9/v1",
            "model": "cloud-mask-check",
            "isDefault": True,
            "isActive": True,
            "priority": 100,
        })

        spy = SpyAdapter()
        original_adapter = ADAPTERS.get("openai_compat")
        ADAPTERS["openai_compat"] = spy  # type: ignore[assignment]
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            check_local_guard(api)
            check_switch(api, conn)
            check_preview_api(api)
            check_run_api(api, db_path, spy)
            check_off_local(api, db_path)
            check_rules(api, spy)
            check_chokepoint()
        finally:
            conn.close()
            pii.reset_rules()
            if original_adapter is not None:
                ADAPTERS["openai_compat"] = original_adapter
    finally:
        if original_key is None:
            os.environ.pop("AITP_AI_API_KEY", None)
        else:
            os.environ["AITP_AI_API_KEY"] = original_key
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\nPASS={_passed} FAIL={_failed}")
    if _failures:
        print("失败项：")
        for item in _failures:
            print(f"  - {item}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
