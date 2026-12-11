"""敏感信息识别与脱敏。

云端模型会离开本机，输入里可能带手机号、身份证、账号、生产日志、内部 SQL。
内置规则是兜底默认值；设置页可在默认值基础上改占位文本、停用，或新增自定义字段，
定制结果落 sys_config，「恢复默认」清掉定制回到内置集。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

CODE_MAX = 32
LABEL_MAX = 40
PATTERN_MAX = 500
REPLACEMENT_MAX = 60

#: 类型码会写进 AI 记录的 mask_json，限制为小写字母数字下划线，避免前端展示与统计口径分裂
CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
#: 占位文本里的反向引用（\1 或 \g<1> / \g<name>），需要正则真的有对应分组
_BACKREF_RE = re.compile(r"\\g<(\w+)>|\\(\d+)")


class RuleError(ValueError):
    """规则校验失败，API 层转成参数错误。"""


@dataclass(frozen=True, slots=True)
class MaskRule:
    """一条脱敏规则。`replacement` 支持 `\\1` 反向引用，用于保留键名只抹掉值。"""

    code: str
    label: str
    pattern: str
    replacement: str
    enabled: bool = True
    builtin: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "label": self.label,
            "pattern": self.pattern,
            "replacement": self.replacement,
            "enabled": self.enabled,
            "builtin": self.builtin,
        }


#: 内置默认规则，顺序即生效顺序（身份证先于银行卡，避免 18 位号码被当成卡号吞掉）
DEFAULT_RULES: tuple[MaskRule, ...] = (
    MaskRule("id_card", "身份证号", r"\b\d{17}[\dXx]\b", "[身份证已脱敏]", builtin=True),
    MaskRule("phone", "手机号", r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号已脱敏]", builtin=True),
    MaskRule("email", "邮箱", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[邮箱已脱敏]", builtin=True),
    MaskRule("bank_card", "银行卡号", r"(?<!\d)\d{16,19}(?!\d)", "[卡号已脱敏]", builtin=True),
    MaskRule("api_key", "API Key", r"sk-[A-Za-z0-9_\-]{8,}", "[API Key 已脱敏]", builtin=True),
    MaskRule(
        "password", "账号口令",
        r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\b\s*[:=]\s*\S+",
        r"\1=[凭证已脱敏]", builtin=True,
    ),
)

#: 兼容旧引用：内置规则的类型码 → 中文名
TYPE_LABELS: dict[str, str] = {rule.code: rule.label for rule in DEFAULT_RULES}
DEFAULT_BY_CODE: dict[str, MaskRule] = {rule.code: rule for rule in DEFAULT_RULES}

_active: tuple[MaskRule, ...] = DEFAULT_RULES
_compiled: tuple[tuple[str, re.Pattern[str], str], ...] = tuple(
    (rule.code, re.compile(rule.pattern), rule.replacement)
    for rule in DEFAULT_RULES if rule.enabled
)


def _text(value: Any, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _check_backrefs(pattern: re.Pattern[str], template: str, label: str) -> None:
    for match in _BACKREF_RE.finditer(template):
        ref = match.group(1) or match.group(2)
        if ref is None:
            continue
        if ref.isdigit():
            if int(ref) > pattern.groups:
                raise RuleError(
                    f"规则「{label}」的占位文本引用了第 {ref} 组，"
                    f"但正则只有 {pattern.groups} 个捕获组"
                )
        elif ref not in pattern.groupindex:
            raise RuleError(f"规则「{label}」的占位文本引用了未定义的命名分组「{ref}」")


def compile_rule(rule: MaskRule) -> tuple[str, re.Pattern[str], str]:
    try:
        pattern = re.compile(rule.pattern)
    except re.error as exc:
        raise RuleError(f"规则「{rule.label}」的匹配正则无法编译：{exc}") from exc
    _check_backrefs(pattern, rule.replacement, rule.label)
    try:
        # 替换串是延迟到首个匹配才解析的（非法转义会在外发中途炸），这里用空文本强制解析一次
        pattern.sub(rule.replacement, "")
    except re.error as exc:
        raise RuleError(f"规则「{rule.label}」的占位文本不是合法的替换串：{exc}") from exc
    return rule.code, pattern, rule.replacement


def normalize_rule(spec: Any, *, index: int = 0) -> MaskRule:
    """把前端/配置里的一条规则洗成 MaskRule，非法输入直接抛 RuleError。"""
    if not isinstance(spec, dict):
        raise RuleError(f"第 {index + 1} 条脱敏规则必须是对象")
    code = _text(spec.get("code"), CODE_MAX)
    if not code:
        code = f"custom_{index + 1}"
    if not CODE_RE.match(code):
        raise RuleError(
            f"规则「{code}」的类型码只能用小写字母开头、字母数字下划线，长度 2~{CODE_MAX}"
        )
    default = DEFAULT_BY_CODE.get(code)
    label = _text(spec.get("label"), LABEL_MAX) or (default.label if default else code)
    pattern = str(spec.get("pattern") if spec.get("pattern") is not None else "").strip()
    if not pattern:
        pattern = default.pattern if default else ""
    if len(pattern) > PATTERN_MAX:
        raise RuleError(f"规则「{label}」的匹配正则不能超过 {PATTERN_MAX} 个字符")
    if not pattern:
        raise RuleError(f"规则「{label}」必须填写匹配正则")
    replacement = _text(spec.get("replacement"), REPLACEMENT_MAX) or (
        default.replacement if default else f"[{label}已脱敏]"
    )
    rule = MaskRule(
        code=code,
        label=label,
        pattern=pattern,
        replacement=replacement,
        enabled=bool(spec.get("enabled", True)),
        builtin=bool(spec.get("builtin", default is not None)),
    )
    compile_rule(rule)
    return rule


def normalize_rules(specs: Iterable[Any] | None) -> tuple[MaskRule, ...]:
    rules: list[MaskRule] = []
    seen: set[str] = set()
    items = list(specs or [])
    if len(items) > 50:
        raise RuleError("脱敏规则最多 50 条")
    for index, spec in enumerate(items):
        rule = normalize_rule(spec, index=index)
        if rule.code in seen:
            raise RuleError(f"类型码「{rule.code}」重复")
        seen.add(rule.code)
        rules.append(rule)
    return tuple(rules)


def set_rules(specs: Sequence[Any] | None) -> tuple[MaskRule, ...]:
    """装载定制规则；空配置等价于「用内置默认」。"""
    global _active, _compiled
    if not specs:
        return reset_rules()
    rules = normalize_rules(specs)
    _active = rules
    _compiled = tuple(compile_rule(rule) for rule in rules if rule.enabled)
    return _active


def reset_rules() -> tuple[MaskRule, ...]:
    global _active, _compiled
    _active = DEFAULT_RULES
    _compiled = tuple(compile_rule(rule) for rule in DEFAULT_RULES if rule.enabled)
    return _active


def active_rules() -> tuple[MaskRule, ...]:
    return _active


def is_customized() -> bool:
    return _active != DEFAULT_RULES


def label_of(type_code: str) -> str:
    for rule in _active:
        if rule.code == type_code:
            return rule.label
    return TYPE_LABELS.get(type_code, type_code)


def detect_sensitive(text: str) -> list[str]:
    """返回文本中命中的敏感类型列表（去重，保持出现顺序）。"""
    if not text:
        return []
    found: list[str] = []
    for name, pattern, _ in _compiled:
        if pattern.search(text) and name not in found:
            found.append(name)
    return found


def scan_sensitive(text: str) -> tuple[str, dict[str, int]]:
    """脱敏并统计每类命中数量。

    逐条规则替换并计数，返回 (脱敏后文本, {类型码: 数量})；
    计数只保留命中过的类型，顺序与当前生效规则一致。
    """
    if not text:
        return text, {}
    counts: dict[str, int] = {}
    masked = text
    for name, pattern, replacement in _compiled:
        try:
            hits = len(pattern.findall(masked))
            if hits:
                counts[name] = hits
                masked = pattern.sub(replacement, masked)
        except (re.error, IndexError):
            # 定制规则在运行期炸掉（如引用未参与匹配的分组）只跳过这一条，不能拖垮整次外发
            continue
    return masked, counts


def detect_sensitive_counts(text: str) -> dict[str, int]:
    """返回每个敏感类型的命中次数；只用于统计，不返回原文。"""
    return scan_sensitive(text)[1]


def mask_sensitive(text: str) -> str:
    """把识别到的敏感信息替换成占位文本。"""
    return scan_sensitive(text)[0]


def contains_sensitive(text: str) -> bool:
    return bool(detect_sensitive(text))
