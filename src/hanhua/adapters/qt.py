"""Qt 适配器：Qt Linguist ``.ts``（XML）与 ``.qm``（二进制）。

* ``extract``：读取源 ``.ts`` / ``.qm``，输出目标语言的空 ``.ts`` 模板；
  保留 context、消歧 comment、extracomment、location、numerus（并按目标语言生成
  正确数量的 numerusform）。
* ``load`` / ``load_overlay`` / ``write``：TS/QM ↔ Catalog；译文文件按
  ``(context, source, comment)`` 精确匹配模板（Qt 运行时查找键也是这三者）。
* ``compile``：校验复数形式数量后，仅把“全部形式非空”的消息交给纯 Python
  ``qm_converter.messages_to_qm`` 生成 QM；空译文不会进入 QM（运行时回退源文）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import FormatError, UsageError
from ..io_utils import atomic_write_bytes, atomic_write_text, read_text
from ..languages import (
    DEFAULT_TARGET_LANGUAGE,
    guess_language_from_filename,
    normalize_language_tag,
    qt_plural_info,
    to_posix_locale,
)
from ..model import Catalog, CompileResult, ExtractResult, Overlay, Unit
from ..vendor import qm_converter as qmc
from .base import FormatAdapter

_UID_SEP = "\x1f"
_UID_DESC = "context(0x1F)source(0x1F)comment"


def _make_uid(context: str, source: str, comment: str) -> str:
    return _UID_SEP.join((context, source, comment))


def _make_key(context: str, source: str, comment: str) -> str:
    key = f"{context}::{source}" if context else source
    if comment:
        key += f" [{comment}]"
    return key


def _plural_is_implied_by_source(source: str) -> bool:
    """QM 不含 numerus 标记；源文含 ``%n``/``%Ln`` 时按 Qt 惯例视为复数消息。"""
    return "%n" in source or "%Ln" in source


class QtAdapter(FormatAdapter):
    name = "qt"
    label = "Qt TS/QM"
    source_suffixes = (".ts", ".qm")
    template_suffix = ".ts"
    compiled_suffix = ".qm"

    # ── helpers ────────────────────────────────────────────────────

    def _expected_forms(self, target_language: str) -> tuple[int, bytes | None, bool]:
        """返回 (槽位数, NumerusRules 字节码, 是否已知规则)。未知语言按 2 形式回退。"""
        info = qt_plural_info(target_language)
        if info is None:
            return 2, None, False
        return info[0], info[1], True

    def _read_ts(self, path: Path) -> tuple[list[qmc.Message], qmc.TsMetadata]:
        text = read_text(path, label="Qt TS 文件")
        try:
            messages, meta = qmc.parse_ts(text)
        except qmc.TsParseError as exc:
            raise FormatError(
                f"Qt TS 解析失败：{path}：{exc}。请确认它是 lupdate / Qt Linguist 生成的 <TS> XML，"
                "且文件为合法 UTF-8。"
            ) from exc
        return messages, meta

    def _read_qm(self, path: Path) -> list[qmc.Message]:
        data = path.read_bytes()
        try:
            return qmc.parse_qm(data)
        except qmc.QmParseError as exc:
            raise FormatError(
                f"Qt QM 解析失败：{path}：{exc}。请确认它是 lrelease / hanhua compile 生成的 .qm 文件。"
            ) from exc

    def _is_qm(self, path: Path) -> bool:
        return path.suffix.lower() == ".qm"

    # ── extract ────────────────────────────────────────────────────

    def extract(
        self,
        source_path: Path,
        output_path: Path,
        *,
        target_language: str,
        source_language: str = "",
    ) -> ExtractResult:
        source_path = Path(source_path)
        output_path = Path(output_path)
        suffix = source_path.suffix.lower()
        if suffix not in (".ts", ".qm"):
            raise UsageError(f"Qt 适配器只接受 .ts 或 .qm 输入，收到：{source_path}。")
        target = normalize_language_tag(target_language) or DEFAULT_TARGET_LANGUAGE
        forms_needed, _rules, known = self._expected_forms(target)
        warnings: list[str] = []
        if not known:
            warnings.append(
                f"未知目标语言 {target} 的 Qt 复数规则：复数模板暂按 {forms_needed} 个 numerusform 生成，"
                "且 QM 不会写入 NumerusRules；请用 `hanhua qa` 核对或改用已知语言代码。"
            )

        if self._is_qm(source_path):
            messages = self._read_qm(source_path)
            meta = qmc.TsMetadata()
            skipped_obsolete = 0
        else:
            messages, meta = self._read_ts(source_path)
            skipped_obsolete = sum(1 for msg in messages if msg.obsolete)

        src_lang = normalize_language_tag(source_language) or normalize_language_tag(meta.source_language) or normalize_language_tag(meta.language)

        template: list[qmc.Message] = []
        plural_entries = 0
        for msg in messages:
            if msg.obsolete:
                continue
            plural = msg.is_plural
            if self._is_qm(source_path) and not plural:
                plural = _plural_is_implied_by_source(msg.source)
            if plural:
                plural_entries += 1
            template.append(
                qmc.Message(
                    source=msg.source,
                    translations=[""] * (forms_needed if plural else 1),
                    context=msg.context,
                    comment=msg.comment,
                    numerus=plural,
                    unfinished=True,
                    obsolete=False,
                    extracomment=msg.extracomment,
                    translatorcomment=msg.translatorcomment,
                    locations=list(msg.locations),
                )
            )

        ts_xml = qmc.messages_to_ts(
            template,
            language=to_posix_locale(target),
            source_language=to_posix_locale(src_lang) if src_lang else "",
            ts_version=qmc.TS_VERSION,
        )
        atomic_write_text(output_path, ts_xml)
        return ExtractResult(
            format=self.name,
            input=str(source_path),
            output=str(output_path),
            target_language=target,
            entries=len(template),
            plural_entries=plural_entries,
            skipped_obsolete=skipped_obsolete,
            warnings=warnings,
        )

    # ── load ───────────────────────────────────────────────────────

    def load(self, path: Path) -> Catalog:
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix not in (".ts", ".qm"):
            raise UsageError(
                f"Qt 适配器只接受 .ts 或 .qm 文件，收到：{path}（扩展名 {suffix or '无'}）。"
            )
        if self._is_qm(path):
            return self._load_qm(path)
        return self._load_ts(path)

    def _load_qm(self, path: Path) -> Catalog:
        messages = self._read_qm(path)
        target = guess_language_from_filename(path)
        expected = self._expected_forms(target)[0] if target else 2
        units: list[Unit] = []
        for msg in messages:
            forms = list(msg.translations)
            plural = len(forms) > 1 or _plural_is_implied_by_source(msg.source)
            if plural and not forms:
                forms = [""] * expected
            elif not plural:
                forms = [forms[0] if forms else ""]
            units.append(
                Unit(
                    uid=_make_uid(msg.context, msg.source, msg.comment),
                    key=_make_key(msg.context, msg.source, msg.comment),
                    source=msg.source,
                    forms=forms,
                    plural=plural,
                    context=msg.context,
                    comment=msg.comment,
                    extra={
                        "unfinished": False,
                        "extracomment": "",
                        "translatorcomment": "",
                        "locations": [],
                        "from_qm": True,
                    },
                )
            )
        warnings = [
            "输入为 .qm：QM 不保存 numerus 标记与注释原文，单形式复数消息只能根据源文中的 %n 推断；"
            "如需可靠编辑请使用 .ts。"
        ]
        return Catalog(
            format=self.name,
            target_language=target,
            source_language="",
            units=units,
            meta={"skipped_obsolete": 0, "from_qm": True},
            warnings=warnings,
            path=str(path),
        )

    def _load_ts(self, path: Path) -> Catalog:
        messages, meta = self._read_ts(path)
        target_raw = normalize_language_tag(meta.language)
        target = target_raw or guess_language_from_filename(path)
        source_language = normalize_language_tag(meta.source_language)
        expected, _rules, _known = self._expected_forms(target)
        units: list[Unit] = []
        skipped_obsolete = 0
        for msg in messages:
            if msg.obsolete:
                skipped_obsolete += 1
                continue
            plural = msg.is_plural
            forms = list(msg.translations)
            if plural:
                if not forms:
                    forms = [""] * expected
            else:
                forms = [forms[0] if forms else ""]
            units.append(
                Unit(
                    uid=_make_uid(msg.context, msg.source, msg.comment),
                    key=_make_key(msg.context, msg.source, msg.comment),
                    source=msg.source,
                    forms=forms,
                    plural=plural,
                    context=msg.context,
                    comment=msg.comment,
                    extra={
                        "unfinished": msg.unfinished,
                        "extracomment": msg.extracomment,
                        "translatorcomment": msg.translatorcomment,
                        "locations": list(msg.locations),
                    },
                )
            )
        return Catalog(
            format=self.name,
            target_language=target,
            source_language=source_language,
            units=units,
            meta={
                "ts_version": meta.version,
                "language_raw": meta.language,
                "skipped_obsolete": skipped_obsolete,
            },
            path=str(path),
        )

    def load_overlay(self, path: Path) -> Overlay:
        path = Path(path)
        catalog = self.load(path)
        # 保留空条目：apply 会忽略空译文，QA/TM 配对则需要知道“键存在但为空”。
        units = {unit.uid: unit for unit in catalog.units}
        return Overlay(
            format=self.name,
            path=str(path),
            units=units,
            fuzzy_uids=set(),
            warnings=list(catalog.warnings),
        )

    # ── write ──────────────────────────────────────────────────────

    def write(self, catalog: Catalog, path: Path, **options: Any) -> None:
        messages: list[qmc.Message] = []
        for unit in catalog.units:
            forms = list(unit.forms)
            if unit.plural:
                plural = True
                translations = forms
            else:
                plural = False
                translations = [forms[0] if forms else ""]
            locations: list[tuple[str, int]] = []
            for loc in unit.extra.get("locations", []) or []:
                if isinstance(loc, (list, tuple)) and len(loc) >= 2:
                    try:
                        locations.append((str(loc[0]), int(loc[1])))
                    except (TypeError, ValueError):
                        locations.append((str(loc[0]), 0))
            messages.append(
                qmc.Message(
                    source=unit.source,
                    translations=translations,
                    context=unit.context,
                    comment=unit.comment,
                    numerus=plural,
                    unfinished=bool(unit.extra.get("unfinished", False)) or not unit.is_complete(),
                    obsolete=False,
                    extracomment=str(unit.extra.get("extracomment", "") or ""),
                    translatorcomment=str(unit.extra.get("translatorcomment", "") or ""),
                    locations=locations,
                )
            )
        target = catalog.target_language
        ts_xml = qmc.messages_to_ts(
            messages,
            language=to_posix_locale(target) if target else "",
            source_language=to_posix_locale(catalog.source_language) if catalog.source_language else "",
            ts_version=str(catalog.meta.get("ts_version") or qmc.TS_VERSION),
        )
        atomic_write_text(Path(path), ts_xml)

    # ── compile ────────────────────────────────────────────────────

    def compile(self, catalog: Catalog, output_path: Path, **options: Any) -> CompileResult:
        output_path = Path(output_path)
        target = catalog.target_language
        expected, numerus_rules, known = self._expected_forms(target)
        if not target:
            known = False
        warnings: list[str] = []
        invalid: list[str] = []
        output_messages: list[qmc.Message] = []
        skipped_empty = 0
        skipped_obsolete = int(catalog.meta.get("skipped_obsolete", 0) or 0)
        plural_compiled = 0

        for unit in catalog.units:
            if unit.plural:
                if known and len(unit.forms) != expected:
                    invalid.append(
                        f"{unit.key!r}: 有 {len(unit.forms)} 个 numerusform，目标语言 {target} 需要 {expected} 个"
                    )
                    continue
                if not unit.is_complete():
                    skipped_empty += 1
                    continue
                translations = list(unit.forms)
                plural_compiled += 1
            else:
                if len(unit.forms) > 1:
                    invalid.append(f"{unit.key!r}: 单数消息却有 {len(unit.forms)} 个译文形式")
                    continue
                if not unit.is_complete():
                    skipped_empty += 1
                    continue
                translations = [unit.forms[0]]
            output_messages.append(
                qmc.Message(
                    source=unit.source,
                    translations=translations,
                    context=unit.context,
                    comment=unit.comment,
                    numerus=unit.plural,
                    unfinished=False,
                    obsolete=False,
                )
            )

        if invalid:
            preview = "；".join(invalid[:5])
            more = f"（共 {len(invalid)} 条）" if len(invalid) > 5 else ""
            raise FormatError(
                f"无法编译 Qt 模板 {catalog.path or '(内存)'}：复数形式数量不合法：{preview}{more}。"
                "请运行 `hanhua qa` 定位，或重新 extract 生成符合目标语言的模板并重新应用译文。"
            )
        if not known:
            if plural_compiled:
                warnings.append(
                    f"目标语言 {target or '(未知)'} 的 Qt 复数规则未知：未写入 NumerusRules，"
                    "多形式语言的复数可能只会使用第 0 个形式；请确认目标语言代码或人工核对。"
                )
        elif numerus_rules:
            # 规则已知：多形式语言写入 0x88 段；单形式语言无需该段。
            pass
        if output_messages and not target:
            warnings.append("TS 未声明目标语言（language 属性为空），未校验复数形式数量，也未写入 NumerusRules。")
        if not output_messages:
            warnings.append("没有可编译的已翻译消息：生成的 QM 为空（空译文与未完成消息会被跳过）。")

        data = qmc.messages_to_qm(
            output_messages,
            numerus_rules=numerus_rules if known else None,
        )
        atomic_write_bytes(output_path, data)
        return CompileResult(
            format=self.name,
            input=catalog.path,
            output=str(output_path),
            kind="qm",
            compiled=len(output_messages),
            skipped_empty=skipped_empty,
            skipped_fuzzy=0,
            skipped_obsolete=skipped_obsolete,
            warnings=warnings,
            bytes_written=len(data),
        )


__all__ = ["QtAdapter"]
