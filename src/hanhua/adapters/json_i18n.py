"""JSON i18n 适配器：嵌套键 ↔ 点路径；扁平 JSON 也受支持。

JSON 语言包本身只有“键 → 译文”，无法同时保存源文与空槽。为了与 Qt/Gettext
保持同一条流水线，``extract`` 产出的是一份**双语工作表**（JSON 文件，
``schema = hanhua.json-i18n-worksheet/1``）::

    {
      "schema": "hanhua.json-i18n-worksheet/1",
      "format": "json",
      "source_language": "en",
      "target_language": "zh-CN",
      "style": "nested",
      "entries": [
        {"key": "app.title", "source": "Hanhua Demo", "translation": ""}
      ]
    }

工作表就是 JSON 适配器的“模板”：``apply`` / ``tm apply`` 读写它，``compile``
把它编译成运行时使用的嵌套（或扁平）目标 locale JSON，并按 ``--missing``
决定缺失译文回退源文、写空字符串还是省略键。文件扩展名没有强制要求，按内容
``schema`` 识别；推荐 ``*.worksheet.json``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..errors import FormatError, UsageError
from ..io_utils import atomic_write_text, dump_json, read_json
from ..languages import (
    DEFAULT_TARGET_LANGUAGE,
    guess_language_from_filename,
    normalize_language_tag,
)
from ..model import (
    WORKSHEET_SCHEMA,
    Catalog,
    CompileResult,
    ExtractResult,
    Overlay,
    Unit,
)
from .base import FormatAdapter

_STYLES = ("nested", "flat")
_MISSING_MODES = ("source", "empty", "omit")


def _kind(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "布尔值"
    if isinstance(value, (int, float)):
        return "数字"
    if isinstance(value, list):
        return "数组"
    if isinstance(value, dict):
        return "对象"
    return type(value).__name__


class JsonAdapter(FormatAdapter):
    name = "json"
    label = "JSON i18n（嵌套/扁平，点路径）"
    source_suffixes = (".json",)
    template_suffix = ".worksheet.json"
    compiled_suffix = ".json"

    # ── low-level helpers ──────────────────────────────────────────

    def _read(self, path: Path) -> Any:
        return read_json(path, label="JSON 文件")

    def _kind_of_document(self, data: Any, origin: str) -> str:
        if isinstance(data, dict) and "schema" in data and data.get("schema") != WORKSHEET_SCHEMA:
            schema = data.get("schema")
            if schema == "hanhua.tm/1":
                raise FormatError(
                    f"{origin} 是翻译记忆文件（schema=hanhua.tm/1），不是 JSON 译文/工作表。请把它传给 --tm。"
                )
            raise FormatError(
                f"{origin} 的 schema 为 {schema!r}，不是 JSON 工作表（{WORKSHEET_SCHEMA}）。"
            )
        if isinstance(data, dict) and data.get("schema") == WORKSHEET_SCHEMA:
            return "worksheet"
        return "native"

    def _validate_key(self, key: Any, style: str, origin: str, where: str) -> str:
        if not isinstance(key, str) or key == "":
            raise FormatError(f"{origin}：{where} 的键必须是非空字符串，实际为 {key!r}。")
        if style == "nested":
            segments = key.split(".")
            if any(seg == "" for seg in segments):
                raise FormatError(
                    f"{origin}：{where} 的键 {key!r} 含空路径段（如开头/结尾/连续点号），无法映射为点路径。"
                )
        return key

    def _flatten_nested(self, obj: dict[str, Any], prefix: str, out: list[tuple[str, str]], origin: str) -> None:
        for raw_key, value in obj.items():
            if not isinstance(raw_key, str) or raw_key == "":
                raise FormatError(f"{origin}：JSON 对象的键必须是非空字符串，发现 {raw_key!r}。")
            if "." in raw_key:
                where = f"{prefix}.{raw_key}" if prefix else raw_key
                raise FormatError(
                    f"{origin}：嵌套 JSON 的键 {raw_key!r}（位置 {where!r}）含点号，与点路径分隔符冲突。"
                    "请改用扁平 JSON（顶层键即点路径），或重命名该键。"
                )
            key = f"{prefix}.{raw_key}" if prefix else raw_key
            if isinstance(value, str):
                out.append((key, value))
            elif isinstance(value, dict):
                self._flatten_nested(value, key, out, origin)
            elif isinstance(value, list):
                raise FormatError(
                    f"{origin}：位置 {key!r} 的值是数组。JSON 适配器只支持字符串叶子与嵌套对象；"
                    "请把数组拆成独立键（如 key.0、key.1）或扩展适配器。"
                )
            else:
                raise FormatError(
                    f"{origin}：位置 {key!r} 的值是 {_kind(value)}，不是字符串。"
                    "JSON i18n 语言包的叶子必须是字符串；布尔/数字/null 不应进入翻译目录。"
                )

    def _native_entries(self, data: Any, origin: str) -> tuple[str, list[tuple[str, str]]]:
        if not isinstance(data, dict):
            raise FormatError(
                f"{origin}：JSON 源文件顶层必须是对象（键值映射），实际为 {_kind(data)}。"
                "数组、字符串等顶层结构不受支持。"
            )
        keys = list(data.keys())
        has_dotted = any(isinstance(key, str) and "." in key for key in keys)
        if has_dotted and all(isinstance(value, str) for value in data.values()):
            style = "flat"
            entries: list[tuple[str, str]] = []
            for key, value in data.items():
                if not isinstance(key, str) or key == "":
                    raise FormatError(f"{origin}：扁平 JSON 的键必须是非空字符串，发现 {key!r}。")
                if not isinstance(value, str):
                    raise FormatError(
                        f"{origin}：扁平 JSON 顶层全是字符串键值；但 {key!r} 的值是 {_kind(value)}。"
                    )
                entries.append((key, value))
            return style, entries
        entries = []
        self._flatten_nested(data, "", entries, origin)
        return "nested", entries

    def _worksheet_entries(self, data: dict[str, Any], origin: str) -> tuple[str, str, str, list[tuple[str, str, str]]]:
        style = data.get("style", "nested")
        if style not in _STYLES:
            raise FormatError(
                f"{origin}：工作表 style={style!r} 不合法，只能是 {' / '.join(_STYLES)}。"
            )
        target = normalize_language_tag(data.get("target_language", ""))
        source_language = normalize_language_tag(data.get("source_language", ""))
        raw_entries = data.get("entries")
        if not isinstance(raw_entries, list):
            raise FormatError(
                f"{origin}：工作表缺少 entries 数组（schema={WORKSHEET_SCHEMA}）。请用 hanhua extract 重新生成。"
            )
        entries: list[tuple[str, str, str]] = []
        seen: set[str] = set()
        for index, item in enumerate(raw_entries):
            where = f"entries[{index}]"
            if not isinstance(item, dict):
                raise FormatError(f"{origin}：{where} 必须是对象，实际为 {_kind(item)}。")
            key = self._validate_key(item.get("key"), style, origin, where)
            source = item.get("source")
            if not isinstance(source, str):
                raise FormatError(f"{origin}：{where}（键 {key!r}）缺少字符串 source。")
            translation = item.get("translation", "")
            if not isinstance(translation, str):
                raise FormatError(
                    f"{origin}：{where}（键 {key!r}）的 translation 必须是字符串，实际为 {_kind(translation)}。"
                )
            if key in seen:
                raise FormatError(f"{origin}：工作表存在重复键 {key!r}（{where}）。")
            seen.add(key)
            entries.append((key, source, translation))
        return style, target, source_language, entries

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
        origin = str(source_path)
        data = self._read(source_path)
        kind = self._kind_of_document(data, origin)
        if kind == "worksheet":
            style, ws_target, ws_source, ws_entries = self._worksheet_entries(data, origin)
            entries = [(key, source) for key, source, _translation in ws_entries]
            src_lang = normalize_language_tag(source_language) or ws_source
        else:
            style, entries = self._native_entries(data, origin)
            src_lang = normalize_language_tag(source_language) or guess_language_from_filename(source_path)
        target = normalize_language_tag(target_language) or DEFAULT_TARGET_LANGUAGE
        worksheet = {
            "schema": WORKSHEET_SCHEMA,
            "format": "json",
            "source_language": src_lang,
            "target_language": target,
            "style": style,
            "entries": [{"key": key, "source": source, "translation": ""} for key, source in entries],
        }
        atomic_write_text(output_path, dump_json(worksheet))
        return ExtractResult(
            format=self.name,
            input=str(source_path),
            output=str(output_path),
            target_language=target,
            entries=len(entries),
            plural_entries=0,
            skipped_obsolete=0,
            warnings=[],
        )

    # ── load ───────────────────────────────────────────────────────

    def is_worksheet(self, path: Path) -> bool:
        """按内容判断是否为双语工作表；原生 JSON 返回 False。"""
        path = Path(path)
        data = self._read(path)
        return self._kind_of_document(data, str(path)) == "worksheet"

    def load(self, path: Path) -> Catalog:
        path = Path(path)
        origin = str(path)
        data = self._read(path)
        kind = self._kind_of_document(data, origin)
        if kind != "worksheet":
            raise FormatError(
                f"{origin} 是原生 JSON 语言包，不含源文，不能直接作为 JSON 模板。"
                "JSON 的模板是 `hanhua extract --format json` 生成的双语工作表"
                f"（schema={WORKSHEET_SCHEMA}）；已有译文请通过 `--translation` 或 `--tm` 提供，"
                "或运行 `hanhua extract` 重新生成模板。"
            )
        style, target, source_language, entries = self._worksheet_entries(data, origin)
        units = [
            Unit(uid=key, key=key, source=source, forms=[translation])
            for key, source, translation in entries
        ]
        return Catalog(
            format=self.name,
            target_language=target,
            source_language=source_language,
            units=units,
            meta={"style": style, "schema": WORKSHEET_SCHEMA},
            path=origin,
        )

    def load_source(self, path: Path) -> Catalog:
        """读取源文：原生 JSON 或工作表均可；返回的 units 只带 source（forms 为空串）。"""
        path = Path(path)
        origin = str(path)
        data = self._read(path)
        kind = self._kind_of_document(data, origin)
        if kind == "worksheet":
            style, _target, source_language, entries = self._worksheet_entries(data, origin)
            units = [Unit(uid=key, key=key, source=source, forms=[""]) for key, source, _ in entries]
        else:
            style, entries = self._native_entries(data, origin)
            source_language = guess_language_from_filename(path)
            units = [Unit(uid=key, key=key, source=source, forms=[""]) for key, source in entries]
        return Catalog(
            format=self.name,
            target_language="",
            source_language=source_language,
            units=units,
            meta={"style": style},
            path=origin,
        )

    def load_overlay(self, path: Path) -> Overlay:
        """读取已有译文（工作表或原生 JSON）；保留空值条目，由调用方决定是否采用。"""
        path = Path(path)
        origin = str(path)
        data = self._read(path)
        kind = self._kind_of_document(data, origin)
        units: dict[str, Unit] = {}
        if kind == "worksheet":
            _style, _target, _source_lang, entries = self._worksheet_entries(data, origin)
            for key, source, translation in entries:
                units[key] = Unit(uid=key, key=key, source=source, forms=[translation])
        else:
            _style, entries = self._native_entries(data, origin)
            for key, value in entries:
                units[key] = Unit(uid=key, key=key, source="", forms=[value])
        return Overlay(format=self.name, path=origin, units=units, fuzzy_uids=set(), warnings=[])

    # ── write ──────────────────────────────────────────────────────

    def write(self, catalog: Catalog, path: Path, **options: Any) -> None:
        style = options.get("style") or catalog.meta.get("style", "nested")
        if style not in _STYLES:
            raise UsageError(f"JSON 工作表 style={style!r} 不合法，只能是 {' / '.join(_STYLES)}。")
        worksheet = {
            "schema": WORKSHEET_SCHEMA,
            "format": "json",
            "source_language": catalog.source_language,
            "target_language": catalog.target_language,
            "style": style,
            "entries": [
                {
                    "key": unit.key,
                    "source": unit.source,
                    "translation": unit.forms[0] if unit.forms else "",
                }
                for unit in catalog.units
            ],
        }
        atomic_write_text(Path(path), dump_json(worksheet))

    # ── compile ────────────────────────────────────────────────────

    def compile(
        self,
        catalog: Catalog,
        output_path: Path,
        *,
        style: str = "auto",
        missing: str = "source",
        **options: Any,
    ) -> CompileResult:
        output_path = Path(output_path)
        resolved_style = catalog.meta.get("style", "nested") if style in ("auto", "", None) else style
        if resolved_style not in _STYLES:
            raise UsageError(f"--style 只能是 auto / {' / '.join(_STYLES)}，收到 {style!r}。")
        if missing not in _MISSING_MODES:
            raise UsageError(f"--missing 只能是 {' / '.join(_MISSING_MODES)}，收到 {missing!r}。")

        fallback_source = 0
        omitted = 0
        pairs: list[tuple[str, str]] = []
        for unit in catalog.units:
            key = self._validate_key(unit.key, resolved_style, catalog.path or "工作表", "entries")
            if unit.is_complete():
                value = unit.forms[0]
            elif missing == "source":
                value = unit.source
                fallback_source += 1
            elif missing == "empty":
                value = ""
            else:
                omitted += 1
                continue
            pairs.append((key, value))

        if resolved_style == "flat":
            result: dict[str, Any] = {}
            for key, value in pairs:
                result[key] = value
        else:
            result = {}
            for key, value in pairs:
                segments = key.split(".")
                node: dict[str, Any] = result
                for depth, segment in enumerate(segments[:-1]):
                    child = node.get(segment)
                    if child is None:
                        child = {}
                        node[segment] = child
                    elif not isinstance(child, dict):
                        prefix = ".".join(segments[: depth + 1])
                        raise FormatError(
                            f"JSON 键冲突：键 {key!r} 的前缀 {prefix!r} 已是字符串叶子，无法同时输出嵌套结构。"
                            "请重命名冲突键，或使用 `hanhua compile --format json --style flat`。"
                        )
                    node = child
                last = segments[-1]
                existing = node.get(last)
                if isinstance(existing, dict):
                    raise FormatError(
                        f"JSON 键冲突：键 {key!r} 与以它为前缀的其他键（如 {key}.xxx）不能同时输出为嵌套结构。"
                        "请重命名冲突键，或使用 `hanhua compile --format json --style flat`。"
                    )
                node[last] = value

        text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        atomic_write_text(output_path, text)
        return CompileResult(
            format=self.name,
            input=catalog.path,
            output=str(output_path),
            kind="json",
            compiled=len(pairs),
            skipped_empty=0,
            skipped_fuzzy=0,
            skipped_obsolete=0,
            fallback_source=fallback_source,
            omitted=omitted,
            warnings=[],
            bytes_written=len(text.encode("utf-8")),
        )


__all__ = ["JsonAdapter"]
