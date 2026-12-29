"""翻译记忆（TM）：构建、精确保留/规范化匹配、上下文消歧、冲突记录。

TM 文件格式（``schema = hanhua.tm/1``）::

    {
      "schema": "hanhua.tm/1",
      "tool": "hanhua-everything 2.0.0",
      "target_language": "zh-CN",
      "created_at": "2026-...Z",
      "stats": {"entries": 10, "occurrences": 12, "conflicts": 1},
      "entries": [
        {
          "source": "Open",
          "plural_source": "",
          "plural": false,
          "forms": [["打开"], ["开放"]],
          "variants": [
            {"context": "FileMenu", "forms": ["打开"], "count": 1},
            {"context": "Account", "forms": ["开放"], "count": 1}
          ],
          "conflict": true,
          "count": 2
        }
      ],
      "conflicts": [
        {"source": "Open", "plural_source": "", "plural": false,
         "variants": [{"context": "FileMenu", "forms": ["打开"]}, ...],
         "reason": "same source has multiple target forms"}
      ]
    }

匹配规则
--------
* **exact**：源文（及复数形态）原样相等；**normalized**：Unicode NFKC、统一换行、
  折叠空白并去除首尾空白（可选 ``--ignore-case`` 再做 casefold）。``auto`` 先精确后规范化。
* 有上下文时优先取同上下文变体；同上下文仍不唯一 → 冲突跳过。无同上下文变体时，
  只有全局译文唯一才回退采用；有多个译法 → 冲突跳过，**绝不猜测**。
* 仅当模板槽位数与 TM 中译文形式数量一致时才可填充（由 apply 服务检查）。
* 复数形态（``plural`` / ``plural_source``）必须一致，单数不会误配到复数。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import __version__
from .errors import FormatError, UsageError
from .io_utils import atomic_write_text, dump_json, read_json
from .languages import language_matches, normalize_language_tag
from .model import TM_SCHEMA, Catalog, WORKSHEET_SCHEMA

_WS_RE = re.compile(r"\s+")
_INVISIBLE = str.maketrans("", "", "\u200b\u200c\u200d\ufeff")
_MATCH_MODES = ("auto", "exact", "normalized")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_text(text: str, *, ignore_case: bool = False) -> str:
    """TM 规范化：NFKC、去零宽字符、统一换行、折叠空白、去首尾空白；可选 casefold。"""
    value = unicodedata.normalize("NFKC", text).translate(_INVISIBLE)
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _WS_RE.sub(" ", value).strip()
    if ignore_case:
        value = value.casefold()
    return value


@dataclass(slots=True)
class TMRow:
    """TM 的一条出现记录（同一源文+上下文可有多条）。"""

    source: str
    forms: tuple[str, ...]
    plural: bool = False
    plural_source: str = ""
    context: str = ""
    count: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.forms, tuple):
            self.forms = tuple(self.forms)
        self.plural = bool(self.plural)
        if not self.plural:
            self.plural_source = ""
        self.context = self.context or ""
        self.count = max(1, int(self.count))


@dataclass(slots=True)
class TMLookup:
    status: str  # "match" | "conflict" | "none"
    forms: tuple[str, ...] | None = None
    match_type: str | None = None  # "exact" | "normalized"
    context_matched: bool = False
    variants: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""


def rows_from_catalog(catalog: Catalog) -> tuple[list[TMRow], dict[str, int]]:
    """从已译目录提取 TM 行；空译文/部分复数/fuzzy/空源文会被跳过并计数。"""
    rows: list[TMRow] = []
    skipped_empty = 0
    skipped_fuzzy = 0
    skipped_empty_source = 0
    for unit in catalog.units:
        if unit.extra.get("fuzzy"):
            skipped_fuzzy += 1
            continue
        if not unit.is_complete():
            skipped_empty += 1
            continue
        if not unit.source:
            skipped_empty_source += 1
            continue
        rows.append(
            TMRow(
                source=unit.source,
                forms=tuple(unit.forms),
                plural=unit.plural,
                plural_source=unit.plural_source if unit.plural else "",
                context=unit.context,
            )
        )
    return rows, {
        "skipped_empty": skipped_empty,
        "skipped_fuzzy": skipped_fuzzy,
        "skipped_empty_source": skipped_empty_source,
    }


class TranslationMemory:
    """可查询、可合并的翻译记忆。"""

    def __init__(self, target_language: str = "", *, rows: Iterable[TMRow] = ()) -> None:
        self.target_language = normalize_language_tag(target_language)
        self._entries: dict[tuple[str, str, bool], dict[tuple[str, tuple[str, ...]], int]] = {}
        self._normalized_cache: dict[bool, dict[tuple[str, str, bool], list[tuple[str, str, bool]]]] = {}
        for row in rows:
            self._add_row(row)

    # ── construction ───────────────────────────────────────────────

    @classmethod
    def from_rows(cls, rows: Iterable[TMRow], target_language: str = "") -> TranslationMemory:
        return cls(target_language, rows=rows)

    def _add_row(self, row: TMRow) -> None:
        if not row.source:
            raise UsageError("无法把 source 为空的条目加入 TM。")
        forms = tuple(row.forms)
        if not forms or all(not form.strip() for form in forms):
            return
        key = self._make_key(row.source, row.plural_source, row.plural)
        variant_key = (row.context or "", forms)
        bucket = self._entries.setdefault(key, {})
        bucket[variant_key] = bucket.get(variant_key, 0) + max(1, int(row.count))
        self._normalized_cache.clear()

    @staticmethod
    def _make_key(source: str, plural_source: str, plural: bool) -> tuple[str, str, bool]:
        return (source, (plural_source or "") if plural else "", bool(plural))

    def _normalized_index(self, ignore_case: bool) -> dict[tuple[str, str, bool], list[tuple[str, str, bool]]]:
        cache = self._normalized_cache.get(ignore_case)
        if cache is not None:
            return cache
        index: dict[tuple[str, str, bool], list[tuple[str, str, bool]]] = {}
        for key in sorted(self._entries):
            source, plural_source, plural = key
            normalized = (
                normalize_text(source, ignore_case=ignore_case),
                normalize_text(plural_source, ignore_case=ignore_case) if plural_source else "",
                plural,
            )
            index.setdefault(normalized, []).append(key)
        self._normalized_cache[ignore_case] = index
        return index

    def to_rows(self) -> list[TMRow]:
        rows: list[TMRow] = []
        for key in sorted(self._entries, key=lambda item: (item[0], item[2], item[1])):
            source, plural_source, plural = key
            for (context, forms), count in sorted(self._entries[key].items(), key=lambda kv: (kv[0][0], kv[0][1])):
                rows.append(
                    TMRow(
                        source=source,
                        forms=forms,
                        plural=plural,
                        plural_source=plural_source,
                        context=context,
                        count=count,
                    )
                )
        return rows

    def _aggregate(self) -> list[dict[str, Any]]:
        aggregated: list[dict[str, Any]] = []
        for key in sorted(self._entries, key=lambda item: (item[0], item[2], item[1])):
            source, plural_source, plural = key
            variants = sorted(self._entries[key].items(), key=lambda kv: (kv[0][0], kv[0][1]))
            distinct: list[tuple[str, ...]] = []
            for (_context, forms), _count in variants:
                if forms not in distinct:
                    distinct.append(forms)
            aggregated.append(
                {
                    "source": source,
                    "plural_source": plural_source,
                    "plural": plural,
                    "forms": [list(forms) for forms in distinct],
                    "variants": [
                        {"context": context, "forms": list(forms), "count": count}
                        for (context, forms), count in variants
                    ],
                    "conflict": len(distinct) > 1,
                    "count": sum(count for (_context, _forms), count in variants),
                }
            )
        return aggregated

    @property
    def stats(self) -> dict[str, int]:
        entries = self._aggregate()
        return {
            "entries": len(entries),
            "occurrences": sum(entry["count"] for entry in entries),
            "conflicts": sum(1 for entry in entries if entry["conflict"]),
        }

    def __len__(self) -> int:
        return len(self._entries)

    def to_dict(self) -> dict[str, Any]:
        entries = self._aggregate()
        conflicts = []
        for entry in entries:
            if not entry["conflict"]:
                continue
            conflicts.append(
                {
                    "source": entry["source"],
                    "plural_source": entry["plural_source"],
                    "plural": entry["plural"],
                    "variants": [
                        {"context": variant["context"], "forms": variant["forms"]}
                        for variant in entry["variants"]
                    ],
                    "reason": "same source has multiple target forms",
                }
            )
        return {
            "schema": TM_SCHEMA,
        "tool": f"hanhua-everything {__version__}",
            "target_language": self.target_language,
            "created_at": _now(),
            "stats": {
                "entries": len(entries),
                "occurrences": sum(entry["count"] for entry in entries),
                "conflicts": len(conflicts),
            },
            "entries": entries,
            "conflicts": conflicts,
        }

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        atomic_write_text(target, dump_json(self.to_dict()))
        return target

    # ── loading / merging ──────────────────────────────────────────

    @classmethod
    def load(cls, path: str | Path) -> TranslationMemory:
        p = Path(path)
        data = read_json(p, label="TM 文件")
        origin = str(p)
        if not isinstance(data, dict):
            raise FormatError(f"{origin}：TM 文件顶层必须是 JSON 对象。")
        schema = data.get("schema")
        if schema != TM_SCHEMA:
            if schema == WORKSHEET_SCHEMA:
                hint = "这是 JSON 双语工作表，不是 TM；请把它作为 --template/--translation，或用 `--input` 建 TM。"
            elif schema is None:
                hint = f"缺少 schema 字段（应为 {TM_SCHEMA!r}）；请用 `hanhua tm build` 生成 TM 文件。"
            else:
                hint = f"期望 schema={TM_SCHEMA!r}。请用 `hanhua tm build` 重新生成。"
            raise FormatError(f"{origin}：不是 hanhua TM 文件（schema={schema!r}）。{hint}")
        raw_entries = data.get("entries")
        if not isinstance(raw_entries, list):
            raise FormatError(f"{origin}：TM 缺少 entries 数组。请用 `hanhua tm build` 重新生成。")
        rows: list[TMRow] = []
        for index, item in enumerate(raw_entries):
            where = f"entries[{index}]"
            if not isinstance(item, dict):
                raise FormatError(f"{origin}：{where} 必须是对象。")
            source = item.get("source")
            if not isinstance(source, str) or not source:
                raise FormatError(f"{origin}：{where} 缺少非空字符串 source。")
            plural_source = item.get("plural_source", "") or ""
            plural = bool(item.get("plural", bool(plural_source)))
            if not isinstance(plural_source, str):
                raise FormatError(f"{origin}：{where} 的 plural_source 必须是字符串。")
            variants = item.get("variants")
            if not isinstance(variants, list) or not variants:
                raise FormatError(
                    f"{origin}：{where} 缺少非空 variants 数组（每项含 context/forms/count）。请用 `hanhua tm build` 重新生成。"
                )
            for v_index, variant in enumerate(variants):
                if not isinstance(variant, dict):
                    raise FormatError(f"{origin}：{where}.variants[{v_index}] 必须是对象。")
                context = variant.get("context", "") or ""
                forms = variant.get("forms")
                count = variant.get("count", 1)
                if not isinstance(context, str):
                    raise FormatError(f"{origin}：{where}.variants[{v_index}].context 必须是字符串。")
                if not isinstance(forms, list) or not forms or not all(isinstance(form, str) for form in forms):
                    raise FormatError(f"{origin}：{where}.variants[{v_index}].forms 必须是非空字符串数组。")
                if not isinstance(count, int) or isinstance(count, bool) or count < 1:
                    raise FormatError(f"{origin}：{where}.variants[{v_index}].count 必须是正整数。")
                rows.append(
                    TMRow(
                        source=source,
                        forms=tuple(forms),
                        plural=plural,
                        plural_source=plural_source,
                        context=context,
                        count=count,
                    )
                )
        return cls(target_language=str(data.get("target_language", "") or ""), rows=rows)

    @classmethod
    def merge(cls, memories: Sequence[TranslationMemory]) -> TranslationMemory:
        """合并多个 TM；目标语言不兼容时报错，冲突变体保留（由 lookup 按上下文消歧）。"""
        rows: list[TMRow] = []
        target = ""
        for memory in memories:
            if memory.target_language:
                if not target:
                    target = memory.target_language
                elif not language_matches(target, memory.target_language):
                    raise UsageError(
                        f"多个 TM 的目标语言不一致：{target} 与 {memory.target_language}。"
                        "请只合并同一目标语言的翻译记忆，或分别 apply 后再人工合并。"
                    )
            rows.extend(memory.to_rows())
        return cls(target, rows=rows)

    # ── lookup ─────────────────────────────────────────────────────

    def lookup(
        self,
        *,
        source: str,
        plural_source: str = "",
        plural: bool = False,
        context: str = "",
        mode: str = "auto",
        ignore_case: bool = False,
    ) -> TMLookup:
        if mode not in _MATCH_MODES:
            raise UsageError(f"未知匹配模式 {mode!r}；可用值：{' / '.join(_MATCH_MODES)}。")
        context = context or ""
        key = self._make_key(source, plural_source, plural)
        exact_keys = [key] if key in self._entries else []
        normalized_key = (
            normalize_text(source, ignore_case=ignore_case),
            normalize_text(plural_source, ignore_case=ignore_case) if (plural and plural_source) else "",
            bool(plural),
        )
        normalized_keys = self._normalized_index(ignore_case).get(normalized_key, [])
        if mode == "exact":
            candidates, match_type = exact_keys, "exact"
        elif mode == "normalized":
            candidates, match_type = normalized_keys, "normalized"
        elif exact_keys:
            candidates, match_type = exact_keys, "exact"
        else:
            candidates, match_type = normalized_keys, "normalized"
        if not candidates:
            return TMLookup(status="none", match_type=match_type)

        variants: list[dict[str, Any]] = []
        for candidate in candidates:
            for (variant_context, forms), count in self._entries[candidate].items():
                variants.append({"context": variant_context, "forms": list(forms), "count": count})
        variants.sort(key=lambda variant: (variant["context"], tuple(variant["forms"])))

        distinct: list[tuple[str, ...]] = []
        for variant in variants:
            forms_tuple = tuple(variant["forms"])
            if forms_tuple not in distinct:
                distinct.append(forms_tuple)

        def conflict(relevant: list[dict[str, Any]], message: str) -> TMLookup:
            return TMLookup(
                status="conflict",
                match_type=match_type,
                variants=relevant,
                message=message,
            )

        if context:
            contextual = [variant for variant in variants if variant["context"] == context]
            if contextual:
                contextual_forms: list[tuple[str, ...]] = []
                for variant in contextual:
                    forms_tuple = tuple(variant["forms"])
                    if forms_tuple not in contextual_forms:
                        contextual_forms.append(forms_tuple)
                if len(contextual_forms) == 1:
                    return TMLookup(
                        status="match",
                        forms=contextual_forms[0],
                        match_type=match_type,
                        context_matched=True,
                    )
                return conflict(
                    contextual,
                    f"TM 中同一上下文 {context!r} 下该源文有 {len(contextual_forms)} 种译文，无法唯一确定。",
                )
            if len(distinct) == 1:
                return TMLookup(
                    status="match",
                    forms=distinct[0],
                    match_type=match_type,
                    context_matched=False,
                )
            return conflict(
                variants,
                f"TM 中没有上下文 {context!r} 的变体，且该源文有 {len(distinct)} 种译文，无法唯一确定。",
            )

        if len(distinct) == 1:
            return TMLookup(status="match", forms=distinct[0], match_type=match_type, context_matched=False)
        return conflict(
            variants,
            f"TM 中该源文有 {len(distinct)} 种译文且模板没有上下文，无法唯一确定。",
        )


__all__ = [
    "TMLookup",
    "TMRow",
    "TranslationMemory",
    "normalize_text",
    "rows_from_catalog",
]
