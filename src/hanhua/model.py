"""核心数据模型：统一的 ``Unit`` / ``Catalog``，与格式无关的翻译单元。"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

TM_SCHEMA = "hanhua.tm/1"
WORKSHEET_SCHEMA = "hanhua.json-i18n-worksheet/1"
QA_SCHEMA = "hanhua.qa/1"
APPLY_SCHEMA = "hanhua.apply/1"
DOCTOR_SCHEMA = "hanhua.doctor/1"


@dataclass(slots=True)
class Unit:
    """一个翻译单元。

    * ``uid``：格式内稳定身份，用于把译文文件覆盖到模板（Qt：context+source+comment；
      Gettext：msgctxt+msgid+msgid_plural；JSON：点路径）。
    * ``key``：给人看的名称（JSON 点路径 / ``Context::source`` / ``msgctxt::msgid``）。
    * ``source``：源文（单数）；``plural_source``：gettext 的 ``msgid_plural``。
    * ``forms``：译文槽位。单数消息恒为 1 个元素；复数消息按目标语言的形式数量排列，
      未翻译时为空字符串。``extra`` 保存格式相关的元数据（注释、location、fuzzy 等）。
    """

    uid: str
    key: str
    source: str
    forms: list[str] = field(default_factory=list)
    plural: bool = False
    plural_source: str = ""
    context: str = ""
    comment: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def is_empty(self) -> bool:
        """所有槽位都是空白（或没有槽位）。"""
        return all(not form.strip() for form in self.forms)

    def has_translation(self) -> bool:
        return any(form.strip() for form in self.forms)

    def is_complete(self) -> bool:
        """存在槽位且全部非空。"""
        return bool(self.forms) and all(form.strip() for form in self.forms)

    def source_forms(self) -> list[str]:
        """用于占位符比较的源文形式（gettext 复数包含 msgid 与 msgid_plural）。"""
        forms = [self.source]
        if self.plural and self.plural_source:
            forms.append(self.plural_source)
        return forms

    def clone(self) -> Unit:
        return Unit(
            uid=self.uid,
            key=self.key,
            source=self.source,
            forms=list(self.forms),
            plural=self.plural,
            plural_source=self.plural_source,
            context=self.context,
            comment=self.comment,
            extra=copy.deepcopy(self.extra),
        )


@dataclass(slots=True)
class Catalog:
    """一个格式的完整目录（模板或已译文件）。"""

    format: str
    target_language: str = ""
    source_language: str = ""
    units: list[Unit] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    path: str = ""

    def clone(self) -> Catalog:
        return Catalog(
            format=self.format,
            target_language=self.target_language,
            source_language=self.source_language,
            units=[unit.clone() for unit in self.units],
            meta=copy.deepcopy(self.meta),
            warnings=list(self.warnings),
            path=self.path,
        )

    def unit_map(self) -> dict[str, Unit]:
        return {unit.uid: unit for unit in self.units}


@dataclass(slots=True)
class Overlay:
    """一份用于覆盖到模板上的已有译文（按 uid 匹配）。"""

    format: str
    path: str = ""
    units: dict[str, Unit] = field(default_factory=dict)
    fuzzy_uids: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ExtractResult:
    format: str
    input: str
    output: str
    target_language: str
    entries: int = 0
    plural_entries: int = 0
    skipped_obsolete: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CompileResult:
    format: str
    input: str
    output: str
    kind: str = ""
    compiled: int = 0
    skipped_empty: int = 0
    skipped_fuzzy: int = 0
    skipped_obsolete: int = 0
    fallback_source: int = 0
    omitted: int = 0
    warnings: list[str] = field(default_factory=list)
    bytes_written: int = 0


__all__ = [
    "APPLY_SCHEMA",
    "Catalog",
    "CompileResult",
    "DOCTOR_SCHEMA",
    "ExtractResult",
    "Overlay",
    "QA_SCHEMA",
    "TM_SCHEMA",
    "Unit",
    "WORKSHEET_SCHEMA",
]
