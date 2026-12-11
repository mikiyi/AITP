"""真实浏览器 MCP 服务器（Web 探索性测试默认驱动）。

与 mock_mcp_server.py 同一套 stdio JSON-RPC 协议与钉住工具口径，但背后是
真实 Chromium（Playwright）：会真的拉起浏览器窗口、真的点击/输入/截图/抓控制台与网络。
mock 仅用于门禁与演示（确定性注入异常），真实探索请用本脚本。

    python backend/scripts/browser_mcp_server.py

环境变量：
    AITP_MCP_HEADLESS=1   无头模式（默认有头，便于人工观察探索过程）

依赖：pip install playwright && python -m playwright install chromium
"""

from __future__ import annotations

import base64
import json
import os
import sys
from typing import Any

PINNED = [
    "browser_navigate", "browser_click", "browser_type", "browser_snapshot",
    "browser_screenshot", "browser_console_messages", "browser_network_requests",
    "browser_find", "browser_probe",
]

MAX_SNAPSHOT_CHARS = 4000
MAX_EVENTS = 200
MAX_CANDIDATES = 60

#: 找候选元素时在页面上扫哪些节点：可交互 + 有身份标识的
_FIND_SCOPE = (
    'a,button,input,select,textarea,[role="button"],[role="link"],[role="textbox"],'
    '[onclick],[contenteditable="true"],[data-testid],[id],[name]'
)

_FIND_JS = """(args) => {
  const norm = (v) => String(v === null || v === undefined ? '' : v).replace(/\\s+/g, ' ').trim();
  const cssEscape = (v) => (window.CSS && CSS.escape)
    ? CSS.escape(String(v)) : String(v).replace(/([^\\w-])/g, '\\\\$1');
  const cssPath = (node) => {
    const parts = [];
    let cur = node;
    while (cur && cur.nodeType === 1 && parts.length < 6) {
      if (cur.id) return '#' + cssEscape(cur.id);
      let part = cur.tagName.toLowerCase();
      const parent = cur.parentElement;
      if (parent) {
        const same = Array.from(parent.children).filter((c) => c.tagName === cur.tagName);
        if (same.length > 1) part += ':nth-child(' + (Array.from(parent.children).indexOf(cur) + 1) + ')';
      }
      parts.unshift(part);
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  };
  let nodes = [];
  let error = '';
  if (args.selector) {
    try { nodes = Array.from(document.querySelectorAll(args.selector)); }
    catch (e) { error = norm(e && e.message ? e.message : e); }
  } else {
    nodes = Array.from(document.querySelectorAll('%s'));
  }
  if (args.text) {
    const t = norm(args.text).toLowerCase();
    nodes = nodes.filter((n) => [norm(n.innerText), norm(n.value), norm(n.getAttribute('aria-label')),
      norm(n.getAttribute('placeholder')), norm(n.getAttribute('title')), norm(n.getAttribute('name'))]
      .join(' ').toLowerCase().includes(t));
  }
  const out = [];
  for (const n of nodes.slice(0, %d)) {
    const rect = n.getBoundingClientRect();
    const style = window.getComputedStyle(n);
    out.push({
      tag: n.tagName.toLowerCase(),
      id: norm(n.id),
      name: norm(n.getAttribute('name')),
      type: norm(n.getAttribute('type')),
      testid: norm(n.getAttribute('data-testid')),
      aria: norm(n.getAttribute('aria-label')),
      placeholder: norm(n.getAttribute('placeholder')),
      title: norm(n.getAttribute('title')),
      text: norm(n.innerText || n.value).slice(0, 120),
      visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none',
      disabled: !!n.disabled,
      cssPath: cssPath(n),
    });
  }
  return { elements: out, total: nodes.length, error, url: location.href };
}""" % (_FIND_SCOPE, MAX_CANDIDATES)


def _attr(value: str) -> str:
    """CSS 属性选择器取值：JSON 引号转义与 CSS 字符串字面量兼容。"""
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _candidates(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把 DOM 描述转成 Playwright 定位器候选，按可信度从高到低排。

    id / data-testid 最稳，其次 name、aria-label、placeholder，再次可见文本，
    最后才是位置路径——位置路径改版即失效，只当兜底。
    """
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(selector: str, kind: str, element: dict[str, Any], score: float) -> None:
        if not selector or selector in seen:
            return
        seen.add(selector)
        out.append({"selector": selector, "kind": kind, "score": score,
                    "text": element.get("text") or "", "visible": bool(element.get("visible"))})

    for el in elements:
        tag = str(el.get("tag") or "")
        if el.get("id"):
            add("#" + str(el["id"]), "id", el, 0.95)
        if el.get("testid"):
            add(f"[data-testid={_attr(el['testid'])}]", "testid", el, 0.9)
        if el.get("name"):
            add(f"{tag}[name={_attr(el['name'])}]" if tag else f"[name={_attr(el['name'])}]",
                "name", el, 0.8)
        if el.get("aria"):
            add(f"[aria-label={_attr(el['aria'])}]", "aria", el, 0.7)
        if el.get("placeholder"):
            add(f"[placeholder={_attr(el['placeholder'])}]", "placeholder", el, 0.65)
        if el.get("text") and tag in ("a", "button", "label", "span", "div", "li", "td"):
            # 松散文本匹配：不引号包裹，取前 60 字符，避免长文本被截断后永远匹配不上
            add(f'text={str(el["text"])[:60].replace(chr(34), "").strip()}', "text", el, 0.55)
        if el.get("cssPath"):
            add(str(el["cssPath"]), "path", el, 0.3)
    return out


class RealBrowser:
    def __init__(self) -> None:
        self._pw: Any = None
        self._browser: Any = None
        self._page: Any = None
        self._console: list[dict[str, Any]] = []
        self._requests: list[dict[str, Any]] = []
        self._snap = 0
        self._shot = 0

    def _ensure(self) -> Any:
        if self._page is not None:
            return self._page
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        headless = os.environ.get("AITP_MCP_HEADLESS", "").strip().lower() in ("1", "true", "yes")
        self._browser = self._pw.chromium.launch(headless=headless)
        self._page = self._browser.new_page()
        self._page.on("console", self._on_console)
        self._page.on("response", self._on_response)
        return self._page

    def _on_console(self, message: Any) -> None:
        self._console.append({"level": str(message.type), "text": str(message.text)})
        del self._console[:-MAX_EVENTS]

    def _on_response(self, response: Any) -> None:
        self._requests.append({
            "url": str(response.url),
            "method": str(response.request.method),
            "status": int(response.status),
            "traceId": f"trace-{len(self._requests) + 1:03d}",
        })
        del self._requests[:-MAX_EVENTS]

    def handle(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "aitp-real-browser-mcp", "version": "1.0"},
            }
        if method == "tools/list":
            return {"tools": [
                {"name": name, "description": f"real browser {name}", "inputSchema": {"type": "object"}}
                for name in PINNED
            ]}
        if method == "tools/call":
            return self.call_tool(str(params.get("name") or ""), params.get("arguments") or {})
        raise ValueError(f"未知方法：{method}")

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        page = self._ensure()
        payload: dict[str, Any]
        if name == "browser_navigate":
            url = str(args.get("url") or "")
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            payload = {"url": str(page.url), "title": str(page.title())}
        elif name == "browser_click":
            page.click(str(args.get("selector") or ""), timeout=10000)
            payload = {"ok": True}
        elif name == "browser_type":
            page.fill(str(args.get("selector") or ""), str(args.get("value") or ""), timeout=10000)
            payload = {"ok": True}
        elif name == "browser_snapshot":
            self._snap += 1
            text = str(page.evaluate("() => (document.body ? document.body.innerText : '')"))
            payload = {
                "snapshot": text[:MAX_SNAPSHOT_CHARS],
                "url": str(page.url),
                "traceId": f"trace-{self._snap:03d}",
            }
        elif name == "browser_screenshot":
            self._shot += 1
            data = page.screenshot(timeout=15000)
            payload = {
                "fileName": f"shot-{self._shot:03d}.png",
                "content": base64.b64encode(data).decode("ascii"),
            }
        elif name == "browser_console_messages":
            payload = {"messages": self._console}
            self._console = []
        elif name == "browser_network_requests":
            payload = {"requests": self._requests}
            self._requests = []
        elif name == "browser_find":
            # 只读：扫一遍 DOM 给出候选定位器，不点击、不改页面
            found = page.evaluate(_FIND_JS, {
                "selector": str(args.get("selector") or ""),
                "text": str(args.get("text") or ""),
            })
            elements = found.get("elements") if isinstance(found, dict) else []
            payload = {
                "candidates": _candidates(list(elements or [])),
                "elements": list(elements or []),
                "total": int(found.get("total") or 0) if isinstance(found, dict) else 0,
                "error": str(found.get("error") or "") if isinstance(found, dict) else "",
                "url": str(page.url),
            }
        elif name == "browser_probe":
            # 只读：验证一个定位器是否唯一命中且可见，作为重试前的判据
            selector = str(args.get("selector") or "")
            payload = self._probe(page, selector)
        else:
            raise ValueError(f"未知工具：{name}")
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "isError": False}

    @staticmethod
    def _probe(page: Any, selector: str) -> dict[str, Any]:
        import contextlib

        if not selector:
            return {"ok": False, "matched": 0, "visible": False, "error": "定位器为空"}
        try:
            locator = page.locator(selector)
            matched = int(locator.count())
            visible = bool(matched and locator.first.is_visible())
            text = ""
            if matched:
                with contextlib.suppress(Exception):
                    text = str(locator.first.inner_text(timeout=2000))[:200]
            return {"ok": matched == 1 and visible, "matched": matched, "visible": visible,
                    "ambiguous": matched > 1, "text": text, "url": str(page.url)}
        except Exception as exc:  # noqa: BLE001 - 定位器非法是自愈的常态，不作为调用失败
            return {"ok": False, "matched": 0, "visible": False,
                    "error": str(exc).splitlines()[0][:200]}

    def close(self) -> None:
        import contextlib

        with contextlib.suppress(Exception):
            if self._browser is not None:
                self._browser.close()
        with contextlib.suppress(Exception):
            if self._pw is not None:
                self._pw.stop()


def main() -> int:
    browser = RealBrowser()
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except ValueError:
                continue
            if "id" not in request:
                continue  # JSON-RPC 通知不回复
            request_id = request.get("id")
            try:
                result = browser.handle(str(request.get("method") or ""), request.get("params") or {})
                response = {"jsonrpc": "2.0", "id": request_id, "result": result}
            except Exception as exc:  # noqa: BLE001 - 工具异常作为 JSON-RPC error 返回
                response = {"jsonrpc": "2.0", "id": request_id,
                            "error": {"code": -32000, "message": str(exc)}}
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    finally:
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())