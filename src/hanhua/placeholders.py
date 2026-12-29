"""占位符与富文本标签抽取（按多重集合比较）。

支持族：

* ``qt``     —— Qt ``%1``、``%L1``、``%n``、``%Ln``；
* ``printf`` —— printf 风格 ``%s`` / ``%d`` / ``%02d`` / ``%1$s`` / ``%(name)s`` / ``%ld`` 等；
* ``brace``  —— ``{name}``、``{0}``、``{}``、``{{name}}``（忽略格式说明符，只比较参数名）；
* ``dollar`` —— ``${name}``、``$1``；
* ``html``   —— HTML 开/闭标签（忽略属性与属性值，比较标签名及出现次数）。

比较规则：**多重集合**。``%1 和 %2`` → ``%2 和 %1`` 合法；数量不同、缺失或新增均报错。
printf 的宽度/精度/标志不参与比较（``%02d`` 与 ``%d`` 视为同一占位符），位置/命名参数与
转换类型参与比较（``%s`` 与 ``%d``、``%1$s`` 与 ``%s`` 不同）。
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterable

from .errors import UsageError

FAMILIES: tuple[str, ...] = ("qt", "printf", "brace", "dollar", "html")

# 每种格式默认启用的族。Qt 不默认启用 printf：``%1s`` 在 Qt 中应读作 ``%1`` + 字面量 ``s``，
# 而 printf 会把它读成宽度 1 的 ``%s``，两者存在歧义。需要时可手动加入 printf。
DEFAULT_FAMILIES: dict[str, tuple[str, ...]] = {
    "qt": ("qt", "brace", "dollar", "html"),
    "json": ("printf", "brace", "dollar", "html"),
    "gettext": ("printf", "brace", "dollar", "html"),
}

_QT_RE = re.compile(r"%((?:L?[1-9]\d?)|(?:L?n))")
_PRINTF_RE = re.compile(
    r"%(?:%|(?:(\d+)\$)?(?:\(([^)]+)\))?([-+0#]*)(\d+)?(?:\.(\d+))?((?:hh|h|ll|l|L|z|j|t|q)?)([diuoxXfFeEgGaAcspn]))"
)
_BRACE_RE = re.compile(
    r"(?<!\$)\{\{\s*([A-Za-z_][\w.\-]*|\d+)?\s*\}\}"
    r"|(?<!\$)\{\s*(?:([A-Za-z_][\w.\-]*|\d+))?\s*(?:![rsa])?(?::[^{}]*)?\}"
)
_DOLLAR_RE = re.compile(r"\$\{\s*([A-Za-z_][\w.\-]*)\s*\}|\$(\d{1,2})(?![\d.])")
_MARKUP_RE = re.compile(r"</?([A-Za-z][A-Za-z0-9:_-]*)(?:\s+[^<>]*?)?\s*/?>")


def parse_families(spec: str | None, fmt: str) -> tuple[str, ...]:
    """解析 ``--placeholder-families``：``auto`` / ``none`` / ``all`` / 逗号分隔的族名。"""
    if spec is None:
        spec = "auto"
    spec = spec.strip().lower()
    if spec in ("", "auto"):
        return DEFAULT_FAMILIES.get(fmt, ("printf", "brace", "dollar", "html"))
    if spec == "none":
        return ()
    if spec == "all":
        return FAMILIES
    requested = [part.strip() for part in spec.split(",") if part.strip()]
    unknown = [part for part in requested if part not in FAMILIES]
    if unknown:
        raise UsageError(
            f"未知的占位符族：{', '.join(unknown)}。可用值：{', '.join(FAMILIES)}，或 auto / none / all。"
        )
    seen: list[str] = []
    for part in requested:
        if part not in seen:
            seen.append(part)
    return tuple(seen)


def _collect(text: str, regex: re.Pattern[str], token_fn, consumed: list[bool], counter: Counter[str]) -> None:
    for match in regex.finditer(text):
        start, end = match.span()
        if any(consumed[start:end]):
            continue
        token = token_fn(match)
        if token is None:
            continue
        for index in range(start, end):
            consumed[index] = True
        counter[token] += 1


def _printf_token(match: re.Match[str]) -> str | None:
    whole = match.group(0)
    if whole == "%%":
        return None
    positional, named, _flags, _width, _precision, length, conversion = match.groups()
    token = "%"
    if positional:
        token += positional + "$"
    if named:
        token += f"({named})"
    token += (length or "") + conversion
    return token


def _brace_token(match: re.Match[str]) -> str:
    double_name, single_name = match.group(1), match.group(2)
    if match.group(0).startswith("{{"):
        return "{{" + (double_name or "") + "}}"
    return "{" + (single_name or "") + "}"


def _dollar_token(match: re.Match[str]) -> str:
    named, positional = match.group(1), match.group(2)
    return "${" + named + "}" if named else "$" + positional


def placeholder_multiset(text: str, fmt: str, families: Iterable[str] | None = None) -> Counter[str]:
    """抽取占位符多重集合。``families`` 为 None 时使用该格式的默认族。"""
    active = set(DEFAULT_FAMILIES.get(fmt, FAMILIES) if families is None else families)
    counter: Counter[str] = Counter()
    if not text or not active:
        return counter
    consumed = [False] * len(text)
    # 顺序有意义：先消费 ${...} 与 {{...}}，再消费 printf（避免 %1$s 被 Qt 规则拆开），最后 Qt。
    if "dollar" in active:
        _collect(text, _DOLLAR_RE, _dollar_token, consumed, counter)
    if "brace" in active:
        _collect(text, _BRACE_RE, _brace_token, consumed, counter)
    if "printf" in active:
        _collect(text, _PRINTF_RE, _printf_token, consumed, counter)
    if "qt" in active:
        _collect(text, _QT_RE, lambda m: "%" + m.group(1), consumed, counter)
    return counter


def find_placeholders(text: str, fmt: str, families: Iterable[str] | None = None) -> list[str]:
    """返回排序后的占位符列表（重复项按次数展开），便于展示与测试。"""
    counter = placeholder_multiset(text, fmt, families)
    return sorted(counter.elements())


def markup_multiset(text: str) -> Counter[str]:
    """抽取 HTML 开/闭标签多重集合（标签名小写；自闭合视为开标签；忽略属性）。"""
    counter: Counter[str] = Counter()
    if not text:
        return counter
    for match in _MARKUP_RE.finditer(text):
        whole = match.group(0)
        name = match.group(1).lower()
        counter[("</" + name + ">") if whole.startswith("</") else ("<" + name + ">")] += 1
    return counter


def _mark_spans(text: str, regex: re.Pattern[str], removed: list[bool], token_fn=None) -> None:
    for match in regex.finditer(text):
        start, end = match.span()
        if any(removed[start:end]):
            continue
        if token_fn is not None and token_fn(match) is None:
            continue
        for index in range(start, end):
            removed[index] = True


def readable_text(text: str, fmt: str, families: Iterable[str] | None = None) -> str:
    """去掉占位符与 HTML 标签后的“可翻译文本”，用于 CJK 比例统计。

    这样 ``{name}``、``%(count)d``、``<a href="...">`` 里的拉丁字母不会被误算成
    “未翻译的英文”。被关闭的族（如 ``--placeholder-families`` 不含 html）不会去除。
    """
    active = set(DEFAULT_FAMILIES.get(fmt, FAMILIES) if families is None else families)
    if not text or not active:
        return text
    removed = [False] * len(text)
    if "dollar" in active:
        _mark_spans(text, _DOLLAR_RE, removed)
    if "brace" in active:
        _mark_spans(text, _BRACE_RE, removed)
    if "printf" in active:
        _mark_spans(text, _PRINTF_RE, removed, _printf_token)
    if "qt" in active:
        _mark_spans(text, _QT_RE, removed)
    if "html" in active:
        _mark_spans(text, _MARKUP_RE, removed)
    return "".join(" " if removed[index] else ch for index, ch in enumerate(text))


def max_merge(counters: Iterable[Counter[str]]) -> Counter[str]:
    """逐 token 取最大出现次数：用于复数消息多个形式之间的占位符比较。"""
    merged: Counter[str] = Counter()
    for counter in counters:
        for token, count in counter.items():
            if count > merged[token]:
                merged[token] = count
    return merged


def diff_counters(required: Counter[str], actual: Counter[str]) -> tuple[list[str], list[str]]:
    """返回 ``(缺失项展开列表, 多余项展开列表)``，均排序。"""
    missing = sorted((required - actual).elements())
    extra = sorted((actual - required).elements())
    return missing, extra


__all__ = [
    "DEFAULT_FAMILIES",
    "FAMILIES",
    "diff_counters",
    "find_placeholders",
    "markup_multiset",
    "max_merge",
    "parse_families",
    "placeholder_multiset",
    "readable_text",
]
