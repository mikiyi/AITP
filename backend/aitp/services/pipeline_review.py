"""流水线评审产物的本地结构化（不烧模型额度）。

评审段落库的是一整篇 Markdown（``requirement_review`` 产物），审核页要逐条
判定、勾选澄清与验收标准，就得把它切成条目。这里只做确定性解析：

- 标题行决定条目所属维度，正文行/列表项/表格行决定条目本身；
- 表格按「行」切条目：一行是一条意见，表头只用来给单元格加语义前缀，
  不能把每个单元格都拆成独立条目，否则问题清单会碎成一堆「序号」「维度」；
- 「待确认问题」「验收标准」两类维度单独抽出来，供澄清回写与勾选；
- 解析结果不落库为「模型结论」，只是给人工判定的载体，因此模型换了措辞
  最多少一个条目，不会把没写的问题编出来。
"""

from __future__ import annotations

import re
from typing import Any

# 评审里追问用的维度（歧义、待确认、澄清）——这些条目会进「待确认问题」清单
QUESTION_HEADING_RE = re.compile(
    r"(待确认|待澄清|疑问|歧义|不明确|open\s*question|clarif)", re.IGNORECASE
)
# 验收标准维度——这些条目会进「建议验收标准」清单
CRITERION_HEADING_RE = re.compile(
    r"(验收标准|验收条件|成功标准|acceptance|definition\s*of\s*done)", re.IGNORECASE
)

_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*(.+?)\s*#*\s*$")
_BULLET_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)、]|\(\d+\))\s*(.+)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_SERIAL_HEADER_RE = re.compile(r"^(?:序号|编号|#|no\.?|id)$", re.IGNORECASE)
_PRIMARY_HEADER_RE = re.compile(r"(维度|类别|模块方向|模块|分类)")
_DESCRIPTION_HEADER_RE = re.compile(r"(问题描述|描述|问题|内容|说明)")
_CHECKBOX_PREFIX_RE = re.compile(r"^(?:\[[ xX]\]|☐|☑)\s*")

MAX_ITEMS = 200
MAX_TEXT = 600


def _clean(text: str) -> str:
    body = re.sub(r"\s+", " ", str(text or "")).strip()
    body = re.sub(r"^[|]\s*", "", body)
    body = re.sub(r"\s*[|]$", "", body)
    return body.strip(" |").strip()


def _table_cells(line: str) -> list[str]:
    return [_clean(cell) for cell in line.strip().strip("|").split("|")]


def _header_label(header: str) -> str:
    """压缩表头文案，避免每行都出现「建议优先级：P0」这类啰嗦前缀。"""
    text = _clean(header)
    if "优先级" in text:
        return "优先级"
    if "条数" in text or "用例数" in text or "数量" in text:
        return "条数"
    return text


def _table_row_text(headers: list[str], cells: list[str]) -> str:
    """把一行表格还原成一条可读意见：主维度加粗，描述直出，其余带表头前缀。"""
    pairs: list[tuple[str, str]] = []
    for index, cell in enumerate(cells):
        if not cell:
            continue
        header = headers[index] if index < len(headers) else ""
        if header and _SERIAL_HEADER_RE.match(header):
            continue
        pairs.append((header, cell))
    if not pairs:
        return ""
    primary = next(
        (pos for pos, (header, _) in enumerate(pairs)
         if header and _PRIMARY_HEADER_RE.search(header)),
        0,
    )
    segments: list[str] = []
    for pos, (header, cell) in enumerate(pairs):
        if pos == primary:
            segments.append(f"**{cell}**")
        elif header and _DESCRIPTION_HEADER_RE.search(header):
            segments.append(cell)
        elif header:
            segments.append(f"{_header_label(header)}：{cell}")
        else:
            segments.append(cell)
    return " ｜ ".join(segments)


def parse_review_items(markdown: str) -> list[dict[str, Any]]:
    """把评审 Markdown 切成 ``{id, dimension, text, kind, decision, note}`` 条目。

    ``kind`` 决定条目进哪个面板：``item`` 普通评审项、``question`` 待确认问题、
    ``criterion`` 建议验收标准。表格按整行合成一条，表头只作为语义前缀。
    """
    items: list[dict[str, Any]] = []
    dimension = "评审结论"
    section_no = 0
    item_no = 0
    in_fence = False
    lines = str(markdown or "").splitlines()
    index = 0

    def add_item(text: str) -> None:
        nonlocal item_no
        body = str(text or "").strip()
        if not body or len(items) >= MAX_ITEMS:
            return
        item_no += 1
        kind = "item"
        if CRITERION_HEADING_RE.search(dimension):
            kind = "criterion"
        elif QUESTION_HEADING_RE.search(dimension):
            kind = "question"
        items.append({
            "id": f"{max(section_no, 1)}.{item_no}",
            "dimension": dimension[:120],
            "text": body[:MAX_TEXT],
            "kind": kind,
            "decision": "pending",
            "note": "",
        })

    while index < len(lines) and len(items) < MAX_ITEMS:
        raw_line = lines[index]
        if _FENCE_RE.match(raw_line):
            in_fence = not in_fence
            index += 1
            continue
        if in_fence:
            index += 1
            continue
        heading = _HEADING_RE.match(raw_line)
        if heading:
            dimension = _clean(heading.group(1)) or dimension
            section_no += 1
            item_no = 0
            index += 1
            continue

        line = raw_line.strip()
        if not line or _TABLE_SEP_RE.match(line):
            index += 1
            continue

        if line.startswith("|"):
            headers = _table_cells(line)
            look = index + 1
            while look < len(lines) and not lines[look].strip():
                look += 1
            if look < len(lines) and _TABLE_SEP_RE.match(lines[look].strip()):
                # 标准表格：跳过分隔行，每个数据行合成一条意见
                index = look + 1
                while index < len(lines) and lines[index].strip().startswith("|"):
                    row = lines[index].strip()
                    if not _TABLE_SEP_RE.match(row):
                        add_item(_table_row_text(headers, _table_cells(row)))
                    index += 1
                continue
            add_item(_table_row_text([], _table_cells(line)))
            index += 1
            continue

        if line.startswith(">"):
            line = line.lstrip(">").strip()
        bullet = _BULLET_RE.match(line)
        if bullet:
            add_item(_clean(bullet.group(1)))
        elif len(line) >= 4:
            add_item(_clean(line))
        index += 1
    return items


def split_by_kind(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """按 kind 分流，供三个面板各自渲染。"""
    buckets: dict[str, list[dict[str, Any]]] = {"items": [], "questions": [], "criteria": []}
    for item in items:
        kind = str(item.get("kind") or "item")
        buckets["criteria" if kind == "criterion" else
                "questions" if kind == "question" else "items"].append(item)
    return buckets


def question_rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """待确认问题行：带答复与回写标记，初始一律未处理。"""
    return [{
        "id": str(item.get("id") or ""),
        "dimension": str(item.get("dimension") or ""),
        "question": str(item.get("text") or ""),
        "status": "pending",
        "answer": "",
        "synced": False,
    } for item in items if str(item.get("kind")) == "question"]


def criterion_rows(
    items: list[dict[str, Any]],
    requirement_content: str = "",
) -> list[dict[str, Any]]:
    """建议验收标准行；需求正文里已经写过的标 ``alreadyCovered``，默认不再勾选回写。"""
    covered = _normalize(requirement_content)
    rows: list[dict[str, Any]] = []
    for item in items:
        if str(item.get("kind")) != "criterion":
            continue
        # 模型常输出 Markdown 任务列表 `- [ ] ...`，勾选框由面板自己渲染，正文要去掉
        text = _CHECKBOX_PREFIX_RE.sub("", str(item.get("text") or "")).strip()
        rows.append({
            "id": str(item.get("id") or ""),
            "text": text,
            "source": "ai",
            "checked": bool(text) and _normalize(text) not in covered,
            "alreadyCovered": _normalize(text) in covered,
            "synced": False,
        })
    return rows


def _normalize(text: str) -> str:
    return re.sub(r"[\s，,。.、：:；;（）()【】\[\]「」『』\-—_*#>|]+", "", str(text or "")).lower()


def draft_origin_counts(drafts: list[dict[str, Any]]) -> dict[str, int]:
    """按来源统计草稿，供采纳确认框与修订率指标使用。"""
    counts = {"ai": 0, "aiEdited": 0, "manual": 0}
    for draft in drafts:
        origin = str(draft.get("origin") or "ai")
        key = {"ai_edited": "aiEdited"}.get(origin, origin)
        if key in counts:
            counts[key] += 1
        else:
            counts["ai"] += 1
    return counts


def revision_summary(drafts: list[dict[str, Any]]) -> dict[str, Any]:
    """人工介入程度：AI 原样 / 人工改过 / 纯人工补，以及修订率。"""
    counts = draft_origin_counts(drafts)
    total = sum(counts.values())
    touched = counts["aiEdited"] + counts["manual"]
    return {
        **counts,
        "total": total,
        "manualTouched": touched,
        "revisionRate": round(touched / total, 4) if total else 0.0,
    }


def diff_draft_lists(
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
) -> dict[str, Any]:
    """两轮用例草稿差异：按标题归一化配对，剩下的就是新增/删除，配得上但字段变了算修改。"""
    before_map = {_normalize(str(item.get("title") or "")): item for item in before}
    after_map = {_normalize(str(item.get("title") or "")): item for item in after}
    added = [item for key, item in after_map.items() if key and key not in before_map]
    removed = [item for key, item in before_map.items() if key and key not in after_map]
    changed: list[dict[str, Any]] = []
    unchanged = 0
    for key, item in after_map.items():
        if not key or key not in before_map:
            continue
        old = before_map[key]
        fields = [
            name for name in ("caseType", "priority", "preconditions", "expectedResult")
            if _normalize(str(old.get(name) or "")) != _normalize(str(item.get(name) or ""))
        ]
        if _steps_signature(old) != _steps_signature(item):
            fields.append("steps")
        if fields:
            changed.append({"title": item.get("title"), "fields": fields})
        else:
            unchanged += 1
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged": unchanged,
        "beforeTotal": len(before),
        "afterTotal": len(after),
    }


def _steps_signature(draft: dict[str, Any]) -> str:
    steps = draft.get("steps")
    if not isinstance(steps, list):
        return _normalize(str(steps or ""))
    parts = []
    for step in steps:
        if isinstance(step, dict):
            parts.append(f"{step.get('action') or step.get('step') or ''}"
                         f">{step.get('expected') or step.get('expectedResult') or ''}")
        else:
            parts.append(str(step))
    return _normalize("||".join(parts))


_DRAFT_FIELDS = ("caseType", "priority", "preconditions", "expectedResult", "tags")


def draft_signature(draft: dict[str, Any]) -> str:
    """整条草稿的内容指纹，用于与 AI 原始快照比对判定是否被人工改过。"""
    fields = "|".join(_normalize(str(draft.get(name) or "")) for name in _DRAFT_FIELDS)
    return f"{_normalize(str(draft.get('title') or ''))}#{fields}#{_steps_signature(draft)}"


def annotate_origins(
    baseline: list[dict[str, Any]],
    drafts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """给草稿打来源标签：快照里找不到对应项算人工新增，找到但内容变了算改过。

    编辑过标题的条目靠 ``_baselineTitle`` 认亲，避免二次保存时被误判成「纯人工」；
    认不了亲的一律按人工新增计，对修订率是保守口径。
    """
    baseline_map: dict[str, dict[str, str]] = {}
    for item in baseline:
        title = str(item.get("_baselineTitle") or item.get("title") or "")
        key = _normalize(title)
        if key and key not in baseline_map:
            baseline_map[key] = {"title": title, "signature": draft_signature(item)}
    annotated: list[dict[str, Any]] = []
    for draft in drafts:
        item = dict(draft)
        anchor = str(item.get("_baselineTitle") or item.get("title") or "")
        matched = baseline_map.get(_normalize(anchor))
        if item.get("origin") == "manual" or matched is None:
            item["origin"] = "manual"
            item.pop("_baselineTitle", None)
        else:
            item["_baselineTitle"] = matched["title"]
            item["origin"] = "ai" if matched["signature"] == draft_signature(item) else "ai_edited"
        annotated.append(item)
    return annotated


# ---------------- 测试点树勾选 ----------------

def leaf_paths(tree: Any, prefix: str = "") -> list[str]:
    """列出测试点树的叶子路径，分隔符与 ``_materialize_modules`` 的 leaf_map 一致。"""
    if not isinstance(tree, dict):
        return []
    name = str(tree.get("name") or "").strip()
    if not name:
        return []
    path = f"{prefix}/{name}" if prefix else name
    children = [child for child in (tree.get("children") or []) if isinstance(child, dict)]
    if not children:
        return [path]
    result: list[str] = []
    for child in children:
        result.extend(leaf_paths(child, path))
    return result


def prune_tree(tree: Any, keep: set[str], prefix: str = "") -> dict[str, Any]:
    """按叶子路径裁剪测试点树：保留勾选的叶子及其祖先，未勾选的整枝丢掉。

    路径口径必须与 :func:`leaf_paths` 一致（父/子/叶），递归时要带上祖先前缀，
    否则叶子永远匹配不上勾选集合。
    """
    if not isinstance(tree, dict) or not keep:
        return {}
    name = str(tree.get("name") or "").strip()
    if not name:
        return {}
    children = [child for child in (tree.get("children") or []) if isinstance(child, dict)]
    path = f"{prefix}/{name}" if prefix else name
    if not children:
        return dict(tree) if path in keep else {}
    kept_children = [pruned for child in children
                     if (pruned := prune_tree(child, keep, path)) and pruned.get("name")]
    if not kept_children:
        return {}
    item = dict(tree)
    item["children"] = kept_children
    return item



def clarification_block(
    run_id: int,
    questions: list[dict[str, Any]],
    criteria: list[dict[str, Any]],
) -> str:
    """拼出要追加到需求正文的澄清小节；只含已确认与已勾选的条目。"""
    lines = [f"\n\n## 流水线澄清与验收标准（运行 #{run_id}）"]
    answered = [
        q for q in questions
        if str(q.get("status")) == "clarified" and _clean(str(q.get("answer") or ""))
    ]
    if answered:
        lines.append("\n### 需求澄清")
        for question in answered:
            lines.append(
                f"- [{question.get('id')}] {question.get('question')}"
                f" → {question.get('answer')}"
            )
    picked = [c for c in criteria
              if c.get("checked") and _clean(str(c.get("text") or ""))]
    if picked:
        lines.append("\n### 验收标准")
        for criterion in picked:
            lines.append(f"- [{criterion.get('id')}] {criterion.get('text')}")
    if not answered and not picked:
        return ""
    return "\n".join(lines) + "\n"


def strip_previous_block(content: str, run_id: int) -> str:
    """回写前先摘掉同一运行上一次写的小节，保证改答复后再同步不会重复堆叠。"""
    marker = f"## 流水线澄清与验收标准（运行 #{run_id}）"
    text = str(content or "")
    start = text.find(marker)
    if start < 0:
        return text
    rest = text[start + len(marker):]
    following = re.search(r"\n#{1,3}\s", rest)
    end = start + len(marker) + (following.start() if following else len(rest))
    return (text[:start].rstrip() + "\n" + text[end:].lstrip()).strip()
