"""Pure-Python Qt .qm <-> .ts bidirectional converter.

来源（vendored，已修改）
------------------------
复制自“汉化一切”仓库的 ``tools/qm_converter.py``（纯 Python TS↔QM 双向转换器，
无第三方依赖），并按 Qt 官方源码修正/增强了编码与复数规则。原始文件与本文件
同属 GPL-3.0-only；本文件随 ``hanhua-everything`` 以 GPL-3.0-only 分发。

相对上游的修改（2026-12，hanhua-everything 2.0.0）
------------------------------------
1. **编码修正**：Qt ``qttools/src/linguist/shared/qm.cpp`` 中 source/context/comment
   使用 ``QString::toUtf8()``，读取端用 UTF-8 解码。上游按 ISO-8859-1 处理，只对
   纯英文源文正确；本文件改为 UTF-8，因此中文等非 ASCII 源文也可正确往返。
2. **NumerusRules**：上游不写 0x88 段（注释称 QTranslator 会回退 CLDR）。实测 Qt 6
   的 ``numerusHelper`` 在规则为空时恒返回 0，多复数形式语言会永远取第 0 个形式。
   本文件接受 ``numerus_rules`` 参数把字节码写入 0x88 段（规则由 hanhua.languages 提供）。
3. **保留 TS 元数据**：``Message`` 增加 numerus/unfinished/obsolete/extracomment/
   translatorcomment/locations；TS 读写会保留 ``numerus="yes"``、``type`` 与注释，
   因此目标语言只有 1 个复数形式（如中文）时也不会被误判为单数消息。
4. **更严格的解析错误**：QM 长度越界、UTF-8 解码失败、TS 根节点错误都会抛出带说明的
   异常；空译文/未完成状态会由 TS 写出端标成 ``type="unfinished"``。

用法::

    python qm_converter.py input.qm [-o output.ts]     # decompile
    python qm_converter.py input.ts [-o output.qm]     # compile

参考：
* Qt source ``qttools/src/linguist/shared/qm.cpp``（Tag 常量、哈希表、UTF-8 编码）
* Qt source ``qttools/src/linguist/shared/numerus.cpp`` 与
  ``qtbase/src/corelib/kernel/qtranslator.cpp``（NumerusRules 字节码）
* 原实现：汉化一切 ``tools/qm_converter.py``

格式标签：Tag_End(0x01), Tag_Translation(0x03), Tag_Obsolete1(0x05),
Tag_SourceText(0x06), Tag_Context(0x07), Tag_Comment(0x08)。
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

# ── QM binary constants ─────────────────────────────────────────────

QM_MAGIC = (0x3CB86418, 0xCAEF9C95, 0xCD211CBF, 0x60A1BDDD)
QM_MAGIC_BYTES = struct.pack(">4L", *QM_MAGIC)

SECTION_HASHES = 0x42
SECTION_MESSAGES = 0x69
SECTION_CONTEXTS = 0x2F
SECTION_NUMERUS = 0x88

TAG_END = 0x01
TAG_TRANSLATION = 0x03
TAG_OBSOLETE1 = 0x05
TAG_SOURCE_TEXT = 0x06
TAG_CONTEXT = 0x07
TAG_COMMENT = 0x08

# ── TS output defaults ──────────────────────────────────────────────

TS_VERSION = "2.1"


# ── Exceptions ──────────────────────────────────────────────────────


class QmParseError(Exception):
    """Raised when the .qm binary cannot be parsed."""


class TsParseError(Exception):
    """Raised when a .ts document is not valid Qt Linguist XML."""


# ── Data model ───────────────────────────────────────────────────────


@dataclass(slots=True)
class Message:
    """A single translation unit extracted from a .qm or .ts file."""

    source: str = ""
    translations: list[str] = field(default_factory=list)
    context: str = ""
    comment: str = ""
    numerus: bool = False
    unfinished: bool = False
    obsolete: bool = False
    extracomment: str = ""
    translatorcomment: str = ""
    locations: list[tuple[str, int]] = field(default_factory=list)

    @property
    def is_plural(self) -> bool:
        return self.numerus or len(self.translations) > 1


# ── ELF hash (Qt variant) ───────────────────────────────────────────

def _elf_hash(*parts: bytes) -> int:
    """Compute the ELF hash used by Qt for .qm lookup tables.

    The hash is computed over the concatenation of all *parts* with no
    separator bytes. Qt hashes ``source + comment`` (UTF-8 bytes).
    Returns 1 instead of 0 (Qt convention).
    """
    h: int = 0
    for part in parts:
        for byte in part:
            h = ((h << 4) + byte) & 0xFFFFFFFF
            g = h & 0xF0000000
            if g:
                h ^= g >> 24
            h &= ~g & 0xFFFFFFFF
    return h if h else 1


# ── QM parser ────────────────────────────────────────────────────────

def _read_sections(data: bytes) -> dict[int, bytes]:
    """Split a .qm file into its top-level sections."""
    if len(data) < 16:
        raise QmParseError("File too small to be a valid .qm (less than 16 bytes)")

    magic = struct.unpack_from(">4L", data)
    if magic != QM_MAGIC:
        raise QmParseError("Invalid QM magic marker; this is not a Qt .qm file")

    sections: dict[int, bytes] = {}
    pos = 16
    while pos + 5 <= len(data):
        section_type, length = struct.unpack_from(">BL", data, pos)
        pos += 5
        if pos + length > len(data):
            raise QmParseError(
                f"Section 0x{section_type:02X} at offset {pos - 5} "
                f"extends beyond file end"
            )
        sections[section_type] = data[pos : pos + length]
        pos += length
    return sections


def _decode_utf8(payload: bytes, what: str) -> str:
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise QmParseError(
            f"{what} in QM is not valid UTF-8 (byte offset {exc.start} in field): {exc.reason}"
        ) from exc


def _parse_messages(blob: bytes) -> list[Message]:
    """Parse the Messages section (0x69) into a list of Message objects."""
    messages: list[Message] = []
    pos = 0
    current = Message()

    while pos < len(blob):
        tag = blob[pos]
        pos += 1

        if tag == TAG_END:
            if current.source or current.translations or current.context or current.comment:
                messages.append(current)
            current = Message()
            continue

        # TAG_OBSOLETE1: 4-byte hash, no length prefix
        if tag == TAG_OBSOLETE1:
            if pos + 4 > len(blob):
                raise QmParseError(f"Truncated obsolete tag at offset {pos - 1}")
            pos += 4
            continue

        # All other tags: 4-byte signed length then payload
        if pos + 4 > len(blob):
            raise QmParseError(f"Truncated field length for tag 0x{tag:02X} at offset {pos - 1}")
        (length,) = struct.unpack_from(">l", blob, pos)
        pos += 4
        if length < 0:
            # -1 is used by Qt for a null/empty string; no payload bytes follow.
            payload = b""
        else:
            if pos + length > len(blob):
                raise QmParseError(
                    f"Field payload for tag 0x{tag:02X} at offset {pos - 4} "
                    f"extends beyond messages section"
                )
            payload = blob[pos : pos + length]
            pos += length

        if tag == TAG_TRANSLATION:
            if length > 0 and length % 2:
                raise QmParseError(f"Translation payload has odd UTF-16 length {length}")
            try:
                text = payload.decode("utf-16-be") if length > 0 else ""
            except UnicodeDecodeError as exc:
                raise QmParseError(f"Translation is not valid UTF-16BE: {exc.reason}") from exc
            current.translations.append(text)
        elif tag == TAG_SOURCE_TEXT:
            current.source = _decode_utf8(payload, "Source text")
        elif tag == TAG_CONTEXT:
            current.context = _decode_utf8(payload, "Context")
        elif tag == TAG_COMMENT:
            current.comment = _decode_utf8(payload, "Comment")

    return messages


def parse_qm(data: bytes) -> list[Message]:
    """Parse a .qm byte buffer and return all translation messages."""
    sections = _read_sections(data)

    if SECTION_MESSAGES not in sections:
        raise QmParseError("No messages section (0x69) found")

    return _parse_messages(sections[SECTION_MESSAGES])


# ── TS XML parser ────────────────────────────────────────────────────


@dataclass(slots=True)
class TsMetadata:
    """Metadata extracted from the <TS> root element."""

    version: str = TS_VERSION
    language: str = ""
    source_language: str = ""


def _parse_locations(msg_el: ET.Element) -> list[tuple[str, int]]:
    locations: list[tuple[str, int]] = []
    for loc_el in msg_el.findall("location"):
        filename = loc_el.get("filename", "")
        raw_line = loc_el.get("line", "0")
        try:
            line = int(raw_line)
        except ValueError:
            line = 0
        locations.append((filename, line))
    return locations


def parse_ts(xml_text: str) -> tuple[list[Message], TsMetadata]:
    """Parse a Qt Linguist .ts XML string into Messages and metadata."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise TsParseError(f"XML parse error: {exc}") from exc

    root_tag = root.tag.rsplit("}", 1)[-1]
    if root_tag != "TS":
        raise TsParseError(f"Expected <TS> root element, got <{root_tag}>")

    meta = TsMetadata(
        version=root.get("version", TS_VERSION),
        language=root.get("language", ""),
        source_language=root.get("sourcelanguage", ""),
    )

    messages: list[Message] = []
    for ctx_el in root.findall("context"):
        ctx_name = ctx_el.findtext("name", default="")

        for msg_el in ctx_el.findall("message"):
            source = msg_el.findtext("source", default="")
            comment = msg_el.findtext("comment", default="")
            extracomment = msg_el.findtext("extracomment", default="")
            translatorcomment = msg_el.findtext("translatorcomment", default="")
            locations = _parse_locations(msg_el)

            trans_el = msg_el.find("translation")
            has_numerus_forms = trans_el is not None and trans_el.find("numerusform") is not None
            numerus = msg_el.get("numerus", "").lower() == "yes" or has_numerus_forms

            translations: list[str] = []
            type_attr = ""
            if trans_el is not None:
                type_attr = (trans_el.get("type") or "").strip().lower()
                if numerus:
                    translations = [nf.text or "" for nf in trans_el.findall("numerusform")]
                else:
                    translations = [trans_el.text or ""]

            obsolete = type_attr in ("obsolete", "vanished")
            unfinished = type_attr == "unfinished" or not any(t.strip() for t in translations)

            messages.append(
                Message(
                    source=source,
                    translations=translations,
                    context=ctx_name,
                    comment=comment,
                    numerus=numerus,
                    unfinished=unfinished,
                    obsolete=obsolete,
                    extracomment=extracomment,
                    translatorcomment=translatorcomment,
                    locations=locations,
                )
            )

    return messages, meta


# ── TS XML emitter ───────────────────────────────────────────────────


def _group_by_context(messages: list[Message]) -> dict[str, list[Message]]:
    """Group messages by context, preserving insertion order."""
    groups: dict[str, list[Message]] = {}
    for msg in messages:
        groups.setdefault(msg.context, []).append(msg)
    return groups


def messages_to_ts(
    messages: list[Message],
    *,
    language: str = "",
    source_language: str = "",
    ts_version: str = TS_VERSION,
) -> str:
    """Convert a list of Messages into a Qt Linguist .ts XML string."""
    root = ET.Element("TS", version=ts_version)
    if language:
        root.set("language", language)
    if source_language:
        root.set("sourcelanguage", source_language)

    for ctx_name, ctx_messages in _group_by_context(messages).items():
        ctx_el = ET.SubElement(root, "context")
        ET.SubElement(ctx_el, "name").text = ctx_name

        for msg in ctx_messages:
            msg_el = ET.SubElement(ctx_el, "message")
            if msg.is_plural:
                msg_el.set("numerus", "yes")

            for filename, line in msg.locations:
                loc_el = ET.SubElement(msg_el, "location", filename=filename)
                if line:
                    loc_el.set("line", str(line))

            ET.SubElement(msg_el, "source").text = msg.source

            if msg.comment:
                ET.SubElement(msg_el, "comment").text = msg.comment
            if msg.extracomment:
                ET.SubElement(msg_el, "extracomment").text = msg.extracomment
            if msg.translatorcomment:
                ET.SubElement(msg_el, "translatorcomment").text = msg.translatorcomment

            unfinished = msg.unfinished or not any(t.strip() for t in msg.translations)
            if unfinished and not msg.obsolete:
                translation_el = ET.SubElement(msg_el, "translation", type="unfinished")
            elif msg.obsolete:
                translation_el = ET.SubElement(msg_el, "translation", type="obsolete")
            else:
                translation_el = ET.SubElement(msg_el, "translation")

            if msg.is_plural:
                forms = msg.translations if msg.translations else []
                for form in forms:
                    ET.SubElement(translation_el, "numerusform").text = form
            else:
                translation_el.text = msg.translations[0] if msg.translations else ""

    ET.indent(root)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE TS>\n"
        + ET.tostring(root, encoding="unicode")
        + "\n"
    )


# ── QM binary writer ────────────────────────────────────────────────


def _write_tag(tag: int, payload: bytes) -> bytes:
    """Encode a single tagged field: tag(1) + length(4) + payload."""
    return struct.pack(">Bl", tag, len(payload)) + payload


def _write_section(section_type: int, payload: bytes) -> bytes:
    """Encode a top-level section: type(1) + length(4) + payload."""
    return struct.pack(">BL", section_type, len(payload)) + payload


def messages_to_qm(messages: list[Message], *, numerus_rules: bytes | None = None) -> bytes:
    """Compile a list of Messages into a .qm binary byte string.

    ``numerus_rules`` is the raw Qt NumerusRules bytecode (section 0x88). For
    one-form languages it can be omitted; for multi-form languages pass the
    bytes from :func:`hanhua.languages.qt_numerus_rules`.
    """
    # 1. Build the messages blob and track offsets for the hash table
    msg_chunks: list[bytes] = []
    hash_entries: list[tuple[int, int]] = []  # (hash, offset)
    current_offset = 0

    for msg in messages:
        entry = bytearray()

        # Translations (UTF-16 BE) — one per form, plurals get multiple
        for trans in msg.translations:
            encoded = trans.encode("utf-16-be")
            entry += _write_tag(TAG_TRANSLATION, encoded)

        # Source text (UTF-8, as written by Qt's Releaser::originalBytes)
        src_bytes = msg.source.encode("utf-8")
        entry += _write_tag(TAG_SOURCE_TEXT, src_bytes)

        # Context (UTF-8)
        ctx_bytes = msg.context.encode("utf-8")
        entry += _write_tag(TAG_CONTEXT, ctx_bytes)

        # Comment (UTF-8) — only if non-empty
        cmt_bytes = msg.comment.encode("utf-8")
        if cmt_bytes:
            entry += _write_tag(TAG_COMMENT, cmt_bytes)

        # End marker
        entry += struct.pack(">B", TAG_END)

        # Compute hash: elf_hash(source + comment), both UTF-8
        h = _elf_hash(src_bytes, cmt_bytes)
        hash_entries.append((h, current_offset))

        msg_chunks.append(bytes(entry))
        current_offset += len(entry)

    messages_blob = b"".join(msg_chunks)

    # 2. Build the sorted hash table
    hash_entries.sort()  # sort by (hash, offset)
    hashes_blob = b"".join(struct.pack(">LL", h, off) for h, off in hash_entries)

    # 3. Assemble: magic + hashes + messages (+ optional numerus rules)
    out = (
        QM_MAGIC_BYTES
        + _write_section(SECTION_HASHES, hashes_blob)
        + _write_section(SECTION_MESSAGES, messages_blob)
    )
    if numerus_rules:
        out += _write_section(SECTION_NUMERUS, numerus_rules)
    return out


# ── High-level API ──────────────────────────────────────────────────


def _guess_language(filename: str) -> str:
    """Try to extract a language code from the filename (e.g. 'app_fr.qm' -> 'fr')."""
    stem = Path(filename).stem
    parts = stem.rsplit("_", maxsplit=1)
    if len(parts) == 2 and 2 <= len(parts[1]) <= 5:
        return parts[1]
    return ""


def decompile(
    input_path: str | Path,
    output_path: str | Path | None = None,
    *,
    language: str | None = None,
    source_language: str = "",
    ts_version: str = TS_VERSION,
) -> Path:
    """Decompile a .qm file to .ts and return the output path."""
    input_path = Path(input_path)
    data = input_path.read_bytes()
    messages = parse_qm(data)

    if language is None:
        language = _guess_language(input_path.name)

    ts_xml = messages_to_ts(
        messages,
        language=language,
        source_language=source_language,
        ts_version=ts_version,
    )

    if output_path is None:
        output_path = input_path.with_suffix(".ts")
    else:
        output_path = Path(output_path)

    output_path.write_text(ts_xml, encoding="utf-8")
    return output_path


def compile_ts(
    input_path: str | Path,
    output_path: str | Path | None = None,
    *,
    numerus_rules: bytes | None = None,
) -> Path:
    """Compile a .ts file to .qm and return the output path."""
    input_path = Path(input_path)
    xml_text = input_path.read_text(encoding="utf-8-sig")
    messages, _meta = parse_ts(xml_text)

    qm_data = messages_to_qm(messages, numerus_rules=numerus_rules)

    if output_path is None:
        output_path = input_path.with_suffix(".qm")
    else:
        output_path = Path(output_path)

    output_path.write_bytes(qm_data)
    return output_path


# Keep backward compat
convert = decompile


# ── CLI ──────────────────────────────────────────────────────────────


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Bidirectional Qt .qm <-> .ts converter (pure Python).",
    )
    parser.add_argument("input", help="Path to .qm or .ts file (auto-detected by extension)")
    parser.add_argument("-o", "--output", help="Output file path (default: same name, swapped extension)")
    parser.add_argument("--language", help="Target language code (default: guessed from filename)")
    parser.add_argument("--source-language", default="", help="Source language code")
    parser.add_argument("--ts-version", default=TS_VERSION, help=f"TS format version (default: {TS_VERSION})")

    args = parser.parse_args()
    input_path = Path(args.input)
    suffix = input_path.suffix.lower()

    if suffix == ".qm":
        out = decompile(
            input_path,
            args.output,
            language=args.language,
            source_language=args.source_language,
            ts_version=args.ts_version,
        )
        count = len(parse_qm(input_path.read_bytes()))
        print(f"Decompiled {args.input} -> {out}  ({count} messages)")

    elif suffix == ".ts":
        out = compile_ts(input_path, args.output)
        messages, _ = parse_ts(input_path.read_text(encoding="utf-8-sig"))
        print(f"Compiled {args.input} -> {out}  ({len(messages)} messages)")

    else:
        parser.error(f"Unsupported file extension: {suffix} (expected .qm or .ts)")


if __name__ == "__main__":
    main()
