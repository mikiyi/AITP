"""需求测试流水线的覆盖门禁（V2.9.0，纯本地确定性计算）。

不调用模型、不读库：输入测试点树与用例草稿，输出覆盖指标与阻断/警告结论。
匹配用「中文 bigram + ASCII 词」的 token 交集，避免同义词模型带来的非确定性，
门禁与 E2E 才能在离线工装里反复得到同一个数。

阻断口径（critical，block 模式下不让进人工审核）：
- 没有测试点叶子或没有用例草稿；
- 叶子覆盖率 < MIN_LEAF_COVERAGE；
- 用例步骤/预期完整度 < MIN_CASE_COMPLETENESS；
- 标题重复率 > MAX_DUPLICATE_RATE。
异常/边界缺失、P0 未全覆盖、优先级缺口只记警告，不阻断。
"""

from __future__ import annotations

import re
from typing import Any

#: 单个测试点被判「覆盖」的 token 交集比例阈值
LEAF_MATCH_THRESHOLD = 0.5
#: 进入审核的整体门槛
MIN_LEAF_COVERAGE = 0.6
MIN_CASE_COMPLETENESS = 0.8
MAX_DUPLICATE_RATE = 0.3

PRIORITIES = ("P0", "P1", "P2", "P3")
_EXCEPTION_TYPES = {"exception", "boundary"}
_EXCEPTION_WORDS = ("异常", "边界", "失败", "超时", "越权", "非法", "错误", "为空", "空值")
_ASCII_RE = re.compile(r"[a-z0-9]+")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]+")
_PUNCT_RE = re.compile(r"[\s\-_/\\.,，。；;:：!！?？()（）\[\]【】]+")


def normalize_text(text: Any) -> str:
    return _PUNCT_RE.sub(" ", str(text or "").lower()).strip()


def tokenize(text: Any) -> set[str]:
    """切成 ASCII 词 + 中文相邻字 bigram；单字中文退化成单字 token。"""
    lowered = str(text or "").lower()
    tokens: set[str] = set(_ASCII_RE.findall(lowered))
    for run in _HAN_RE.findall(lowered):
        if len(run) == 1:
            tokens.add(run)
            continue
        tokens.update(run[index:index + 2] for index in range(len(run) - 1))
    return tokens


def collect_leaves(tree: dict[str, Any] | None) -> list[dict[str, str]]:
    """递归取叶子：children 为空的节点是叶子；根本身没孩子时根就是叶子。"""
    if not isinstance(tree, dict) or not str(tree.get("name") or "").strip():
        return []
    leaves: list[dict[str, str]] = []

    def walk(node: dict[str, Any], path: list[str]) -> None:
        name = str(node.get("name") or "").strip()
        children = [child for child in (node.get("children") or []) if isinstance(child, dict)]
        current = path + [name]
        if not children:
            leaves.append({
                "name": name,
                "path": "/".join(part for part in current if part),
                "priority": str(node.get("priority") or "").strip().upper(),
            })
            return
        for child in children:
            walk(child, current)

    walk(tree, [])
    return leaves


def _case_text(case: dict[str, Any]) -> str:
    parts = [
        case.get("title"), case.get("tags"), case.get("preconditions"),
        case.get("expectedResult"), case.get("expected"),
    ]
    for step in case.get("steps") or []:
        if isinstance(step, dict):
            parts.append(step.get("action"))
            parts.append(step.get("expected"))
    return normalize_text(" ".join(str(part or "") for part in parts))


def _case_complete(case: dict[str, Any]) -> bool:
    steps = case.get("steps")
    has_step = isinstance(steps, list) and any(
        isinstance(step, dict) and str(step.get("action") or step.get("expected") or "").strip()
        for step in steps
    )
    has_expectation = bool(str(case.get("expectedResult") or case.get("expected") or "").strip())
    return has_step and has_expectation


def _match_leaf(leaf_tokens: set[str], leaf_name: str, case_text: str,
                case_tokens: set[str]) -> bool:
    if leaf_name and leaf_name in case_text:
        return True
    if not leaf_tokens:
        return False
    overlap = len(leaf_tokens & case_tokens) / len(leaf_tokens)
    return overlap >= LEAF_MATCH_THRESHOLD


def audit_coverage(tree: dict[str, Any] | None, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """计算覆盖审计结论；mode 由调用方按配置回填，这里只给指标与 findings。"""
    leaves = collect_leaves(tree)
    cases = [case for case in (cases or []) if isinstance(case, dict)]
    total_cases = len(cases)

    case_domains = [
        (normalize_text(_case_text(case)), tokenize(_case_text(case))) for case in cases
    ]

    leaf_details: list[dict[str, Any]] = []
    covered_count = 0
    p0_total = 0
    p0_covered = 0
    for leaf in leaves:
        leaf_name = normalize_text(leaf["name"])
        leaf_tokens = tokenize(leaf["name"])
        matched_case = ""
        covered = False
        for case, (case_text, case_tokens) in zip(cases, case_domains):
            if _match_leaf(leaf_tokens, leaf_name, case_text, case_tokens):
                covered = True
                matched_case = str(case.get("title") or "")
                break
        if covered:
            covered_count += 1
        if leaf["priority"] == "P0":
            p0_total += 1
            if covered:
                p0_covered += 1
        leaf_details.append({
            "name": leaf["name"],
            "path": leaf["path"],
            "priority": leaf["priority"],
            "covered": covered,
            "matchedCase": matched_case,
        })

    total_leaves = len(leaves)
    leaf_coverage = round(covered_count / total_leaves, 4) if total_leaves else 0.0
    requirement_coverage = (
        round(p0_covered / p0_total, 4) if p0_total else (1.0 if total_cases else 0.0)
    )

    complete_cases = sum(1 for case in cases if _case_complete(case))
    case_completeness = round(complete_cases / total_cases, 4) if total_cases else 0.0

    priority_known = sum(1 for leaf in leaves if leaf["priority"] in PRIORITIES)
    priority_coverage = round(priority_known / total_leaves, 4) if total_leaves else 0.0

    exception_boundary = any(
        str(case.get("caseType") or case.get("type") or "").lower() in _EXCEPTION_TYPES
        or any(word in _case_text(case) for word in _EXCEPTION_WORDS)
        for case in cases
    )

    title_buckets: dict[str, int] = {}
    for case in cases:
        key = normalize_text(case.get("title"))
        if key:
            title_buckets[key] = title_buckets.get(key, 0) + 1
    duplicate_titles = [title for title, count in title_buckets.items() if count > 1]
    duplicate_extra = sum(count - 1 for count in title_buckets.values() if count > 1)
    duplicate_rate = round(duplicate_extra / total_cases, 4) if total_cases else 0.0

    critical: list[str] = []
    warnings: list[str] = []
    if total_leaves == 0:
        critical.append("没有可用的测试点叶子，无法评估需求覆盖")
    if total_cases == 0:
        critical.append("没有生成任何用例草稿")
    if total_leaves and leaf_coverage < MIN_LEAF_COVERAGE:
        critical.append(
            f"测试点叶子覆盖率 {leaf_coverage:.0%} 低于门槛 {MIN_LEAF_COVERAGE:.0%}"
        )
    if total_cases and case_completeness < MIN_CASE_COMPLETENESS:
        critical.append(
            f"用例步骤/预期完整度 {case_completeness:.0%} 低于门槛 {MIN_CASE_COMPLETENESS:.0%}"
        )
    if duplicate_rate > MAX_DUPLICATE_RATE:
        critical.append(f"用例标题重复率 {duplicate_rate:.0%} 超过上限 {MAX_DUPLICATE_RATE:.0%}")

    if p0_total and requirement_coverage < 1.0:
        warnings.append(f"P0 测试点未全部覆盖（{p0_covered}/{p0_total}）")
    if total_cases and not exception_boundary:
        warnings.append("缺少异常/边界类用例")
    if total_leaves and priority_coverage < 1.0:
        warnings.append("部分测试点缺少 P0-P3 优先级标记")
    if duplicate_titles:
        warnings.append(f"存在 {len(duplicate_titles)} 组重复标题用例")

    return {
        "passed": not critical,
        "critical": critical,
        "warnings": warnings,
        "thresholds": {
            "leafMatch": LEAF_MATCH_THRESHOLD,
            "minLeafCoverage": MIN_LEAF_COVERAGE,
            "minCaseCompleteness": MIN_CASE_COMPLETENESS,
            "maxDuplicateRate": MAX_DUPLICATE_RATE,
        },
        "metrics": {
            "totalLeaves": total_leaves,
            "coveredLeaves": covered_count,
            "leafCoverage": leaf_coverage,
            "p0Leaves": p0_total,
            "p0Covered": p0_covered,
            "requirementCoverage": requirement_coverage,
            "totalCases": total_cases,
            "completeCases": complete_cases,
            "caseCompleteness": case_completeness,
            "priorityCoverage": priority_coverage,
            "exceptionBoundaryCovered": exception_boundary,
            "duplicateRate": duplicate_rate,
        },
        "leafDetails": leaf_details,
    }
