"""Gettext 适配器：PO 读写 + 纯 Python MO 编译。

* PO 解析：支持多行字符串、C 风格转义（含八进制/十六进制字节）、``msgctxt``、
  ``msgid_plural`` / ``msgstr[N]``、``#.`` 提取注释、``#:`` 引用、``#,`` flags（含
  ``fuzzy``）；``#~`` 过期条目会被忽略并计数。
* PO 写出：UTF-8、标准表头、多行排版；保留上下文、复数、注释、引用与非 fuzzy flags。
* MO 编译：纯 Python 生成小端 GNU MO（无哈希表，依赖标准二分查找）；不含空译文与
  fuzzy 条目；表头强制 UTF-8，复数形式数量必须等于 ``Plural-Forms`` 的 ``nplurals``。
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import __version__
from ..errors import FormatError, UsageError
from ..io_utils import atomic_write_bytes, atomic_write_text, read_text
from ..languages import (
    DEFAULT_TARGET_LANGUAGE,
    gettext_plural_info,
    gettext_plural_or_fallback,
    guess_language_from_filename,
    normalize_language_tag,
    to_posix_locale,
)
from ..model import Catalog, CompileResult, ExtractResult, Overlay, Unit
from .base import FormatAdapter

_UID_SEP = "\x1f"
_FIELD_RE = re.compile(r'^(msgctxt|msgid_plural|msgid|msgstr)(?:\[(\d+)\])?\s+("(?:[^"\\]|\\.)*")\s*$')
_CONTINUATION_RE = re.compile(r'^"(?:[^"\\]|\\.)*"\s*$')
_PLURAL_FORMS_RE = re.compile(r"nplurals\s*=\s*(\d+)")
_CHARSET_RE = re.compile(r"charset\s*=\s*([^;\s]+)", re.IGNORECASE)
_SUPPORTED_CHARSETS = {"utf-8", "utf8", "charset"}

_HEADER_ORDER = (
    "Project-Id-Version",
    "Report-Msgid-Bugs-To",
    "POT-Creation-Date",
    "PO-Revision-Date",
    "Last-Translator",
    "Language-Team",
    "Language",
    "MIME-Version",
    "Content-Type",
    "Content-Transfer-Encoding",
    "Plural-Forms",
    "X-Generator",
    "X-Source-Language",
)

_SIMPLE_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "\\": "\\",
    '"': '"',
    "'": "'",
    "?": "?",
}
_WRITE_ESCAPES = {
    "\\": "\\\\",
    '"': '\\"',
    "\n": "\\n",
    "\t": "\\t",
    "\r": "\\r",
    "\a": "\\a",
    "\b": "\\b",
    "\f": "\\f",
    "\v": "\\v",
}


# ---------------------------------------------------------------------------
# PO data model
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class PoEntry:
    msgid: str
    forms: list[str] = field(default_factory=list)
    msgctxt: str = ""
    msgid_plural: str | None = None
    extracted_comments: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    line: int = 0

    @property
    def is_plural(self) -> bool:
        return self.msgid_plural is not None

    @property
    def fuzzy(self) -> bool:
        return "fuzzy" in self.flags


@dataclass(slots=True)
class PoDocument:
    header: dict[str, str] = field(default_factory=dict)
    entries: list[PoEntry] = field(default_factory=list)
    obsolete_count: int = 0


def _uid(msgctxt: str, msgid: str, msgid_plural: str | None) -> str:
    return _UID_SEP.join((msgctxt, msgid, msgid_plural or ""))


def _key(msgctxt: str, msgid: str, msgid_plural: str | None) -> str:
    key = f"{msgctxt}::{msgid}" if msgctxt else msgid
    if msgid_plural is not None:
        key += f" [plural: {msgid_plural}]" if msgid_plural else " [plural]"
    return key


# ---------------------------------------------------------------------------
# PO parsing
# ---------------------------------------------------------------------------


def _parse_literal_bytes(literal: str, origin: str, lineno: int) -> bytes:
    """把一个带引号的 PO 字符串字面量转成原始字节（不在此处解码，便于跨续行拼字节）。"""
    if len(literal) < 2 or literal[0] != '"' or literal[-1] != '"':
        raise FormatError(f"{origin}：第 {lineno} 行的字符串缺少双引号。")
    inner = literal[1:-1]
    out = bytearray()
    index = 0
    length = len(inner)
    while index < length:
        ch = inner[index]
        if ch != "\\":
            out.extend(ch.encode("utf-8"))
            index += 1
            continue
        index += 1
        if index >= length:
            raise FormatError(f"{origin}：第 {lineno} 行字符串以孤立的反斜杠结尾。")
        esc = inner[index]
        index += 1
        if esc in _SIMPLE_ESCAPES:
            out.extend(_SIMPLE_ESCAPES[esc].encode("utf-8"))
        elif esc in "01234567":
            digits = esc
            while index < length and len(digits) < 3 and inner[index] in "01234567":
                digits += inner[index]
                index += 1
            out.append(int(digits, 8) & 0xFF)
        elif esc == "x":
            digits = ""
            while index < length and len(digits) < 2 and inner[index] in "0123456789abcdefABCDEF":
                digits += inner[index]
                index += 1
            if not digits:
                raise FormatError(f"{origin}：第 {lineno} 行的 \\x 转义缺少十六进制数字。")
            out.append(int(digits, 16) & 0xFF)
        elif esc in ("u", "U"):
            width = 4 if esc == "u" else 8
            digits = inner[index : index + width]
            if len(digits) != width or any(c not in "0123456789abcdefABCDEF" for c in digits):
                raise FormatError(f"{origin}：第 {lineno} 行的 \\{esc} 转义需要 {width} 位十六进制数字。")
            index += width
            try:
                out.extend(chr(int(digits, 16)).encode("utf-8"))
            except (ValueError, UnicodeEncodeError) as exc:
                raise FormatError(f"{origin}：第 {lineno} 行的 \\{esc}{digits} 不是合法 Unicode 码点。") from exc
        else:
            raise FormatError(
                f"{origin}：第 {lineno} 行有未知转义 \\{esc}。PO 字符串只支持 C 风格转义"
                "（\\n \\t \\r \\\" \\\\ \\ooo \\xHH 等）。"
            )
    return bytes(out)


def _decode_field(raw: bytes, origin: str, lineno: int, keyword: str) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FormatError(
            f"{origin}：第 {lineno} 行附近的 {keyword} 字段不是有效的 UTF-8 字节序列（偏移 {exc.start}）。"
            "hanhua 仅支持 UTF-8 的 PO；请先用 `msgcat --to-code=UTF-8` 转换。"
        ) from exc


def parse_header_text(text: str) -> dict[str, str]:
    """解析 msgstr 中的 ``Key: Value`` 表头；忽略无冒号的行。"""
    header: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        if key:
            header[key] = value.strip()
    return header


def format_header_text(header: dict[str, str]) -> str:
    """把表头按稳定顺序排成 PO 表头文本（每行以换行结尾）。"""
    lines: list[str] = []
    for key in _HEADER_ORDER:
        if key in header and header[key] is not None:
            value = str(header[key]).replace("\r", " ").replace("\n", " ").strip()
            lines.append(f"{key}: {value}\n")
    for key in sorted(k for k in header if k not in _HEADER_ORDER):
        value = str(header[key]).replace("\r", " ").replace("\n", " ").strip()
        lines.append(f"{key}: {value}\n")
    return "".join(lines)


def parse_plural_forms(header: dict[str, str]) -> int | None:
    """从表头 ``Plural-Forms`` 提取 nplurals；缺失或非法返回 None。"""
    value = header.get("Plural-Forms", "")
    match = _PLURAL_FORMS_RE.search(value)
    if not match:
        return None
    try:
        count = int(match.group(1))
    except ValueError:
        return None
    return count if count > 0 else None


def _validate_po_header(header: dict[str, str], origin: str) -> None:
    content_type = header.get("Content-Type", "")
    match = _CHARSET_RE.search(content_type)
    if match and match.group(1).lower() not in _SUPPORTED_CHARSETS:
        raise FormatError(
            f"{origin}：PO 表头声明的编码是 charset={match.group(1)}，hanhua 只支持 UTF-8。"
            "请先用 `msgcat --to-code=UTF-8` 转成 UTF-8 再使用。"
        )


class _PoParser:
    def __init__(self, text: str, origin: str) -> None:
        self.text = text
        self.origin = origin
        self.header: dict[str, str] | None = None
        self.entries: list[PoEntry] = []
        self.obsolete_count = 0
        self.fields: list[list[Any]] = []  # [key, index, bytearray, line]
        self.entry_line = 0
        self.pending_extracted: list[str] = []
        self.pending_references: list[str] = []
        self.pending_flags: list[str] = []
        self.seen: dict[str, int] = {}

    def error(self, message: str, line: int | None = None) -> FormatError:
        where = f"第 {line} 行" if line else (f"第 {self.entry_line} 行附近" if self.entry_line else "条目")
        return FormatError(f"{self.origin}：{where}：{message}")

    def _reset_comments(self) -> None:
        self.pending_extracted = []
        self.pending_references = []
        self.pending_flags = []

    def _reset(self) -> None:
        self.fields = []
        self.entry_line = 0
        self._reset_comments()

    def parse(self) -> PoDocument:
        for lineno, raw_line in enumerate(self.text.splitlines(), 1):
            self._line(lineno, raw_line)
        self._flush()
        return PoDocument(
            header=self.header or {},
            entries=self.entries,
            obsolete_count=self.obsolete_count,
        )

    def _line(self, lineno: int, raw_line: str) -> None:
        line = raw_line.rstrip("\r\n")
        stripped = line.strip()
        if not stripped:
            self._flush()
            return
        if line.lstrip().startswith("#~"):
            # 过期条目（obsolete）：忽略内容，只统计以 #~ msgid 开头的条目数。
            if stripped.startswith("#~ msgid"):
                self.obsolete_count += 1
            return
        if stripped.startswith("#"):
            # 注释出现在字段之后说明下一条目开始了（容错：缺少空行）。
            if self.fields:
                self._flush()
            self._comment(stripped)
            return
        if stripped.startswith('"'):
            if not self.fields:
                raise self.error("出现字符串续行，但前面没有 msgid/msgstr 字段。", lineno)
            if not _CONTINUATION_RE.match(stripped):
                raise self.error("字符串续行格式不合法（引号未闭合或含未转义引号）。", lineno)
            self.fields[-1][2].extend(_parse_literal_bytes(stripped, self.origin, lineno))
            return
        match = _FIELD_RE.match(stripped)
        if not match:
            raise self.error(
                f"无法解析的内容 {stripped[:60]!r}。PO 行应为 msgctxt/msgid/msgid_plural/msgstr[N] \"...\"、"
                "注释（# …）、续行（\"…\"）或空行。",
                lineno,
            )
        keyword, index_raw, literal = match.group(1), match.group(2), match.group(3)
        if keyword != "msgstr" and index_raw is not None:
            raise self.error(f"{keyword} 不能带 [N] 下标。", lineno)
        # 容错：没有空行分隔的下一条目（新的 msgid/msgctxt 开始）。
        if self.fields:
            existing = {field[0] for field in self.fields}
            if keyword in ("msgid", "msgctxt") and "msgid" in existing:
                self._flush()
        raw = bytearray(_parse_literal_bytes(literal, self.origin, lineno))
        self.fields.append([keyword, int(index_raw) if index_raw is not None else None, raw, lineno])
        if not self.entry_line:
            self.entry_line = lineno

    def _comment(self, stripped: str) -> None:
        if stripped.startswith("#."):
            self.pending_extracted.append(stripped[2:].strip())
        elif stripped.startswith("#:"):
            self.pending_references.append(stripped[2:].strip())
        elif stripped.startswith("#,"):
            for flag in stripped[2:].split(","):
                flag = flag.strip()
                if flag:
                    self.pending_flags.append(flag)
        # 其余注释（译者注释 #、旧 msgid #|）不参与流水线，忽略。

    def _flush(self) -> None:
        if not self.fields:
            self._reset_comments()
            return
        fields = self.fields
        entry_line = self.entry_line or fields[0][3]

        msgctxt: str | None = None
        msgid: str | None = None
        msgid_plural: str | None = None
        plain_forms: list[tuple[str, int]] = []
        indexed_forms: dict[int, tuple[str, int]] = {}
        for keyword, index, raw, lineno in fields:
            text = _decode_field(bytes(raw), self.origin, lineno, keyword)
            if keyword == "msgctxt":
                if msgctxt is not None:
                    raise self.error("同一入口内出现多个 msgctxt。", lineno)
                msgctxt = text
            elif keyword == "msgid":
                if msgid is not None:
                    raise self.error("同一入口内出现多个 msgid（两条消息之间缺少空行？）。", lineno)
                msgid = text
            elif keyword == "msgid_plural":
                if msgid_plural is not None:
                    raise self.error("同一入口内出现多个 msgid_plural。", lineno)
                msgid_plural = text
            elif keyword == "msgstr":
                if index is None:
                    plain_forms.append((text, lineno))
                else:
                    if index in indexed_forms:
                        raise self.error(f"msgstr[{index}] 重复出现。", lineno)
                    indexed_forms[index] = (text, lineno)

        if msgid is None:
            raise self.error("条目缺少 msgid。", entry_line)
        context = msgctxt or ""

        if msgid_plural is not None:
            if plain_forms:
                raise self.error("复数条目应使用 msgstr[0]、msgstr[1]…，不能使用无下标的 msgstr。", plain_forms[0][1])
            if not indexed_forms:
                raise self.error("复数条目缺少 msgstr[0]…；请补全所有复数形式。", entry_line)
            indexes = sorted(indexed_forms)
            if indexes != list(range(len(indexes))):
                missing = sorted(set(range(max(indexes) + 1)) - set(indexes))
                raise self.error(
                    f"msgstr 下标不连续，缺少 {', '.join(f'msgstr[{i}]' for i in missing)}。",
                    entry_line,
                )
            forms = [indexed_forms[i][0] for i in indexes]
        else:
            if plain_forms and indexed_forms:
                raise self.error("单数条目同时使用了 msgstr 与 msgstr[N]。", entry_line)
            if plain_forms:
                if len(plain_forms) > 1:
                    raise self.error("单数条目出现多个 msgstr。", plain_forms[1][1])
                forms = [plain_forms[0][0]]
            elif indexed_forms:
                indexes = sorted(indexed_forms)
                forms = [indexed_forms[i][0] for i in indexes]
            else:
                raise self.error("条目缺少 msgstr（未翻译的模板条目应写 msgstr \"\"）。", entry_line)

        pending_extracted = list(self.pending_extracted)
        pending_references = list(self.pending_references)
        pending_flags = list(self.pending_flags)
        self._reset()

        if msgid == "" and context == "" and msgid_plural is None:
            if self.header is not None:
                raise self.error("PO 中出现多个表头条目（msgid \"\"）。", entry_line)
            self.header = parse_header_text(forms[0])
            return

        uid = _uid(context, msgid, msgid_plural)
        if uid in self.seen:
            raise self.error(
                f"重复的消息：msgctxt={context!r} msgid={msgid[:60]!r}（首次出现于第 {self.seen[uid]} 行）。"
                "请合并重复条目（msgfmt 也会拒绝重复 msgid）。",
                entry_line,
            )
        self.seen[uid] = entry_line
        self.entries.append(
            PoEntry(
                msgid=msgid,
                forms=forms,
                msgctxt=context,
                msgid_plural=msgid_plural,
                extracted_comments=pending_extracted,
                references=pending_references,
                flags=pending_flags,
                line=entry_line,
            )
        )


def parse_po(text: str, origin: str = "<po>") -> PoDocument:
    """解析 PO 文本。格式错误时抛出带行号与修复提示的 :class:`FormatError`。"""
    parser = _PoParser(text, origin)
    document = parser.parse()
    _validate_po_header(document.header, origin)
    return document


# ---------------------------------------------------------------------------
# PO writing
# ---------------------------------------------------------------------------


def escape_po(value: str) -> str:
    out: list[str] = []
    for ch in value:
        if ch in _WRITE_ESCAPES:
            out.append(_WRITE_ESCAPES[ch])
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append("\\%03o" % ord(ch))
        else:
            out.append(ch)
    return "".join(out)


def _split_chunks(value: str, width: int = 68) -> list[str]:
    chunks: list[str] = []
    buffer = ""
    for ch in value:
        buffer += ch
        if ch == "\n" or len(buffer) >= width:
            chunks.append(buffer)
            buffer = ""
    if buffer or not chunks:
        chunks.append(buffer)
    return chunks


def _field_lines(keyword: str, value: str) -> list[str]:
    if value == "":
        return [f'{keyword} ""']
    if "\n" not in value and len(value) <= 72:
        return [f'{keyword} "{escape_po(value)}"']
    lines = [f'{keyword} ""']
    for chunk in _split_chunks(value):
        lines.append(f'"{escape_po(chunk)}"')
    return lines


def format_po(header: dict[str, str], entries: list[PoEntry]) -> str:
    """把表头与条目写成标准 PO 文本（UTF-8、LF）。"""
    blocks: list[str] = []
    header_lines = _field_lines("msgid", "")
    header_lines += _field_lines("msgstr", format_header_text(header))
    blocks.append("\n".join(header_lines))

    for entry in entries:
        lines: list[str] = []
        for comment in entry.extracted_comments:
            for part in comment.splitlines() or [""]:
                lines.append(f"#. {part}".rstrip())
        for ref in entry.references:
            lines.append(f"#: {ref}".rstrip())
        flags = [flag for flag in entry.flags if flag != "obsolete"]
        if flags:
            lines.append("#, " + ", ".join(flags))
        if entry.msgctxt:
            lines.extend(_field_lines("msgctxt", entry.msgctxt))
        lines.extend(_field_lines("msgid", entry.msgid))
        if entry.msgid_plural is not None:
            lines.extend(_field_lines("msgid_plural", entry.msgid_plural))
            forms = entry.forms if entry.forms else [""]
            for index, form in enumerate(forms):
                lines.extend(_field_lines(f"msgstr[{index}]", form))
        else:
            lines.extend(_field_lines("msgstr", entry.forms[0] if entry.forms else ""))
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks) + "\n"


# ---------------------------------------------------------------------------
# MO writing
# ---------------------------------------------------------------------------


def _utf8_content_type(value: str | None) -> str:
    if not value:
        return "text/plain; charset=UTF-8"
    if _CHARSET_RE.search(value):
        return _CHARSET_RE.sub("charset=UTF-8", value, count=1)
    return value.rstrip("; ") + "; charset=UTF-8"


def build_mo(header: dict[str, str], entries: list[PoEntry]) -> bytes:
    """构建 GNU MO 字节串（小端、无哈希表、按原文字节排序）。"""
    mo_header = dict(header)
    mo_header["MIME-Version"] = mo_header.get("MIME-Version") or "1.0"
    mo_header["Content-Type"] = _utf8_content_type(mo_header.get("Content-Type"))
    mo_header["Content-Transfer-Encoding"] = "8bit"
    header_text = format_header_text(mo_header)

    items: list[tuple[bytes, bytes]] = [(b"", header_text.encode("utf-8"))]
    for entry in entries:
        context = entry.msgctxt
        msgid = entry.msgid
        if "\x04" in context or "\x04" in msgid or "\x00" in context or "\x00" in msgid:
            raise FormatError(f"无法编译 MO：msgid/msgctxt 含有 NUL 或 0x04 控制字符：{msgid[:40]!r}。")
        original = ((context + "\x04") if context else "") + msgid
        if entry.msgid_plural is not None:
            plural = entry.msgid_plural
            if "\x00" in plural or "\x04" in plural:
                raise FormatError(f"无法编译 MO：msgid_plural 含有 NUL 或 0x04：{plural[:40]!r}。")
            original = original + "\x00" + plural
        forms = entry.forms if entry.forms else [""]
        for form in forms:
            if "\x00" in form:
                raise FormatError(f"无法编译 MO：译文含有 NUL 字符：{form[:40]!r}。")
        translation = "\x00".join(forms)
        items.append((original.encode("utf-8"), translation.encode("utf-8")))

    items.sort(key=lambda item: item[0])
    count = len(items)
    original_table_offset = 28
    translation_table_offset = original_table_offset + 8 * count
    data_offset = translation_table_offset + 8 * count

    originals_blob = b"".join(original + b"\x00" for original, _ in items)
    translations_blob = b"".join(translation + b"\x00" for _, translation in items)

    original_table = bytearray()
    translation_table = bytearray()
    original_cursor = data_offset
    translation_cursor = data_offset + len(originals_blob)
    for original, translation in items:
        original_table += struct.pack("<II", len(original), original_cursor)
        translation_table += struct.pack("<II", len(translation), translation_cursor)
        original_cursor += len(original) + 1
        translation_cursor += len(translation) + 1

    header_bytes = struct.pack(
        "<7I",
        0x950412DE,  # magic (little-endian)
        0,           # revision
        count,
        original_table_offset,
        translation_table_offset,
        0,           # hash table size (absent)
        0,           # hash table offset (absent)
    )
    return header_bytes + bytes(original_table) + bytes(translation_table) + originals_blob + translations_blob


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------


def _header_for_output(catalog: Catalog) -> tuple[dict[str, str], list[str]]:
    """生成写出/编译用表头：保留原字段，补全 UTF-8、Language、Plural-Forms 等。"""
    warnings: list[str] = []
    header = {k: v for k, v in (catalog.meta.get("po_header") or {}).items()}
    target = catalog.target_language
    if target:
        if not header.get("Language"):
            header["Language"] = to_posix_locale(target)
        if not header.get("X-Source-Language") and catalog.source_language:
            header["X-Source-Language"] = to_posix_locale(catalog.source_language)
    header["MIME-Version"] = header.get("MIME-Version") or "1.0"
    header["Content-Type"] = _utf8_content_type(header.get("Content-Type"))
    header["Content-Transfer-Encoding"] = "8bit"
    header["X-Generator"] = header.get("X-Generator") or f"hanhua-everything {__version__}"
    if not header.get("Plural-Forms", "").strip():
        count, expr, fellback = gettext_plural_or_fallback(target)
        header["Plural-Forms"] = expr
        if not catalog.meta.get("po_header"):
            # 新建表头（extract 或内存构造的目录）：无需额外提示。
            pass
        elif fellback:
            warnings.append(
                f"PO 原表头缺少 Plural-Forms，且目标语言 {target or '(未知)'} 的 gettext 复数规则未知："
                f"已按英文规则补全为 {expr!r}，请人工核对。"
            )
        else:
            warnings.append(
                f"PO 原表头缺少 Plural-Forms；已按目标语言 {target or '(未知)'} 补全为 {count} 个形式（{expr}），请核对。"
            )
    return header, warnings


def _target_header(
    source_header: dict[str, str],
    *,
    target_language: str,
    plural_expr: str,
    source_language: str = "",
) -> dict[str, str]:
    header: dict[str, str] = {}
    if source_header.get("Project-Id-Version"):
        header["Project-Id-Version"] = source_header["Project-Id-Version"]
    if source_header.get("Report-Msgid-Bugs-To"):
        header["Report-Msgid-Bugs-To"] = source_header["Report-Msgid-Bugs-To"]
    header["PO-Revision-Date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M+0000")
    header["Last-Translator"] = "hanhua-everything"
    header["Language-Team"] = source_header.get("Language-Team") or "hanhua-everything"
    header["Language"] = to_posix_locale(target_language)
    header["MIME-Version"] = "1.0"
    header["Content-Type"] = "text/plain; charset=UTF-8"
    header["Content-Transfer-Encoding"] = "8bit"
    header["Plural-Forms"] = plural_expr
    header["X-Generator"] = f"hanhua-everything {__version__}"
    if source_language:
        header["X-Source-Language"] = to_posix_locale(source_language)
    return header


class GettextAdapter(FormatAdapter):
    name = "gettext"
    label = "Gettext PO/MO"
    source_suffixes = (".po", ".pot", ".mo")
    template_suffix = ".po"
    compiled_suffix = ".mo"

    def _read_doc(self, path: Path) -> PoDocument:
        path = Path(path)
        if path.suffix.lower() == ".mo":
            raise UsageError(
                f"Gettext 适配器不能直接读取 .mo（{path}）：MO 是编译产物，不含注释且复数形式受语言规则约束。"
                "请使用对应的 .po 文件。"
            )
        text = read_text(path, label="Gettext PO 文件")
        return parse_po(text, origin=str(path))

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
        document = self._read_doc(source_path)
        target = normalize_language_tag(target_language) or DEFAULT_TARGET_LANGUAGE
        nplurals, plural_expr, fellback = gettext_plural_or_fallback(target)
        warnings: list[str] = []
        if fellback:
            warnings.append(
                f"未知目标语言 {target} 的 gettext 复数规则：模板表头暂按 nplurals=2 生成，"
                "请人工填写正确的 Plural-Forms 后再翻译/QA。"
            )
        source_header = document.header
        src_lang = (
            normalize_language_tag(source_language)
            or normalize_language_tag(source_header.get("X-Source-Language", ""))
            or normalize_language_tag(source_header.get("Language", ""))
        )
        header = _target_header(
            source_header,
            target_language=target,
            plural_expr=plural_expr,
            source_language=src_lang,
        )

        entries: list[PoEntry] = []
        units: list[Unit] = []
        plural_entries = 0
        for entry in document.entries:
            plural = entry.is_plural
            if plural:
                plural_entries += 1
            forms = [""] * (nplurals if plural else 1)
            entries.append(
                PoEntry(
                    msgid=entry.msgid,
                    forms=forms,
                    msgctxt=entry.msgctxt,
                    msgid_plural=entry.msgid_plural,
                    extracted_comments=list(entry.extracted_comments),
                    references=list(entry.references),
                    flags=[flag for flag in entry.flags if flag not in ("fuzzy", "obsolete")],
                    line=entry.line,
                )
            )
            units.append(
                Unit(
                    uid=_uid(entry.msgctxt, entry.msgid, entry.msgid_plural),
                    key=_key(entry.msgctxt, entry.msgid, entry.msgid_plural),
                    source=entry.msgid,
                    forms=list(forms),
                    plural=plural,
                    plural_source=(entry.msgid_plural or "") if plural else "",
                    context=entry.msgctxt,
                    comment="\n".join(entry.extracted_comments),
                    extra={
                        "fuzzy": False,
                        "references": list(entry.references),
                        "extracted_comments": list(entry.extracted_comments),
                        "flags": [flag for flag in entry.flags if flag not in ("fuzzy", "obsolete")],
                        "line": entry.line,
                    },
                )
            )

        text = format_po(header, entries)
        atomic_write_text(output_path, text)
        return ExtractResult(
            format=self.name,
            input=str(source_path),
            output=str(output_path),
            target_language=target,
            entries=len(units),
            plural_entries=plural_entries,
            skipped_obsolete=document.obsolete_count,
            warnings=warnings,
        )

    # ── load ───────────────────────────────────────────────────────

    def load(self, path: Path) -> Catalog:
        path = Path(path)
        document = self._read_doc(path)
        header = document.header
        target = normalize_language_tag(header.get("Language", "")) or guess_language_from_filename(path)
        nplurals = parse_plural_forms(header)
        units: list[Unit] = []
        warnings: list[str] = []
        has_plural = False
        for entry in document.entries:
            plural = entry.is_plural
            has_plural = has_plural or plural
            forms = list(entry.forms)
            if plural:
                if not forms:
                    forms = [""] * (nplurals or 2)
            else:
                forms = [forms[0] if forms else ""]
            extra = {
                "fuzzy": entry.fuzzy,
                "references": list(entry.references),
                "extracted_comments": list(entry.extracted_comments),
                "flags": [flag for flag in entry.flags if flag != "fuzzy"],
                "line": entry.line,
            }
            units.append(
                Unit(
                    uid=_uid(entry.msgctxt, entry.msgid, entry.msgid_plural),
                    key=_key(entry.msgctxt, entry.msgid, entry.msgid_plural),
                    source=entry.msgid,
                    forms=forms,
                    plural=plural,
                    plural_source=(entry.msgid_plural or "") if plural else "",
                    context=entry.msgctxt,
                    comment="\n".join(entry.extracted_comments),
                    extra=extra,
                )
            )
        if has_plural and nplurals is None:
            warnings.append(
                "PO 含有复数条目，但表头缺少可解析的 `Plural-Forms: nplurals=N; ...`："
                "QA 无法校验复数形式数量，compile 会按目标语言规则补全表头，请核对。"
            )
        return Catalog(
            format=self.name,
            target_language=target,
            source_language=normalize_language_tag(header.get("X-Source-Language", "")),
            units=units,
            meta={
                "po_header": dict(header),
                "nplurals": nplurals,
                "skipped_obsolete": document.obsolete_count,
            },
            warnings=warnings,
            path=str(path),
        )

    def load_overlay(self, path: Path) -> Overlay:
        catalog = self.load(path)
        units = {unit.uid: unit for unit in catalog.units}
        fuzzy_uids = {unit.uid for unit in catalog.units if unit.extra.get("fuzzy")}
        return Overlay(
            format=self.name,
            path=str(path),
            units=units,
            fuzzy_uids=fuzzy_uids,
            warnings=list(catalog.warnings),
        )

    # ── write ──────────────────────────────────────────────────────

    def write(self, catalog: Catalog, path: Path, **options: Any) -> None:
        header, _warnings = _header_for_output(catalog)
        entries: list[PoEntry] = []
        for unit in catalog.units:
            flags = [flag for flag in (unit.extra.get("flags") or []) if flag not in ("fuzzy", "obsolete")]
            if unit.extra.get("fuzzy"):
                flags.insert(0, "fuzzy")
            forms = list(unit.forms)
            if unit.plural:
                if not forms:
                    forms = [""]
            else:
                forms = [forms[0] if forms else ""]
            entries.append(
                PoEntry(
                    msgid=unit.source,
                    forms=forms,
                    msgctxt=unit.context,
                    msgid_plural=(unit.plural_source or "") if unit.plural else None,
                    extracted_comments=list(unit.extra.get("extracted_comments") or ([unit.comment] if unit.comment else [])),
                    references=list(unit.extra.get("references") or []),
                    flags=flags,
                    line=int(unit.extra.get("line") or 0),
                )
            )
        atomic_write_text(Path(path), format_po(header, entries))

    # ── compile ────────────────────────────────────────────────────

    def compile(self, catalog: Catalog, output_path: Path, **options: Any) -> CompileResult:
        output_path = Path(output_path)
        header, warnings = _header_for_output(catalog)
        nplurals = parse_plural_forms(header)
        target = catalog.target_language
        if nplurals is None:
            # 理论上 _header_for_output 已补全；保留防御。
            nplurals, plural_expr, _ = gettext_plural_or_fallback(target)
            header["Plural-Forms"] = plural_expr
            warnings.append("PO 表头缺少 Plural-Forms：已按回退规则补全为 nplurals=2。")

        invalid: list[str] = []
        compiled_entries: list[PoEntry] = []
        skipped_empty = 0
        skipped_fuzzy = 0
        for unit in catalog.units:
            if unit.plural:
                if len(unit.forms) != nplurals:
                    invalid.append(
                        f"{unit.key!r}: 有 {len(unit.forms)} 个 msgstr 形式，表头 nplurals={nplurals} 需要 {nplurals} 个"
                    )
                    continue
            elif len(unit.forms) > 1:
                invalid.append(f"{unit.key!r}: 单数消息却有 {len(unit.forms)} 个译文形式")
                continue
            if not unit.is_complete():
                skipped_empty += 1
                continue
            if unit.extra.get("fuzzy"):
                skipped_fuzzy += 1
                continue
            compiled_entries.append(
                PoEntry(
                    msgid=unit.source,
                    forms=list(unit.forms),
                    msgctxt=unit.context,
                    msgid_plural=(unit.plural_source or "") if unit.plural else None,
                    line=int(unit.extra.get("line") or 0),
                )
            )

        if invalid:
            preview = "；".join(invalid[:5])
            more = f"（共 {len(invalid)} 条）" if len(invalid) > 5 else ""
            raise FormatError(
                f"无法编译 Gettext 目录 {catalog.path or '(内存)'}：复数形式数量与表头不一致：{preview}{more}。"
                "请运行 `hanhua qa` 定位，或重新 extract 生成与 nplurals 匹配的模板并重新应用译文。"
            )

        if output_path.suffix.lower() in (".po", ".pot"):
            # 规范化 PO 输出：保留全部条目（含空译文），不做 MO 的跳过逻辑。
            header_out, header_warnings = _header_for_output(catalog)
            all_entries: list[PoEntry] = []
            for unit in catalog.units:
                flags = [flag for flag in (unit.extra.get("flags") or []) if flag not in ("fuzzy", "obsolete")]
                if unit.extra.get("fuzzy"):
                    flags.insert(0, "fuzzy")
                forms = list(unit.forms) if unit.plural else [unit.forms[0] if unit.forms else ""]
                if unit.plural and not forms:
                    forms = [""]
                all_entries.append(
                    PoEntry(
                        msgid=unit.source,
                        forms=forms,
                        msgctxt=unit.context,
                        msgid_plural=(unit.plural_source or "") if unit.plural else None,
                        extracted_comments=list(unit.extra.get("extracted_comments") or ([unit.comment] if unit.comment else [])),
                        references=list(unit.extra.get("references") or []),
                        flags=flags,
                        line=int(unit.extra.get("line") or 0),
                    )
                )
            text = format_po(header_out, all_entries)
            atomic_write_text(output_path, text)
            return CompileResult(
                format=self.name,
                input=catalog.path,
                output=str(output_path),
                kind="po",
                compiled=len(all_entries),
                skipped_empty=0,
                skipped_fuzzy=0,
                skipped_obsolete=int(catalog.meta.get("skipped_obsolete", 0) or 0),
                warnings=warnings + [w for w in header_warnings if w not in warnings],
                bytes_written=len(text.encode("utf-8")),
            )

        if "Plural-Forms" not in header:
            raise FormatError("PO 表头缺少 Plural-Forms，无法编译 MO。请运行 hanhua extract 重新生成模板。")
        data = build_mo(header, compiled_entries)
        atomic_write_bytes(output_path, data)
        if not compiled_entries:
            warnings.append("没有可编译的已翻译消息：生成的 MO 仅含表头（空译文与 fuzzy 条目会被跳过）。")
        return CompileResult(
            format=self.name,
            input=catalog.path,
            output=str(output_path),
            kind="mo",
            compiled=len(compiled_entries),
            skipped_empty=skipped_empty,
            skipped_fuzzy=skipped_fuzzy,
            skipped_obsolete=int(catalog.meta.get("skipped_obsolete", 0) or 0),
            warnings=warnings,
            bytes_written=len(data),
        )


__all__ = [
    "GettextAdapter",
    "PoDocument",
    "PoEntry",
    "build_mo",
    "escape_po",
    "format_header_text",
    "format_po",
    "parse_header_text",
    "parse_plural_forms",
    "parse_po",
]
