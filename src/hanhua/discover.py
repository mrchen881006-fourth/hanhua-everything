"""软件目录本地化资源发现（``hanhua discover``）。

目标：面向任意软件目录，只读、安全、有限深度地找出「可能可以汉化/复用」的资源，
并给出下一步该用哪条命令的提示。它不是翻译器，也不修改任何文件。

内置识别：

* Qt：``.ts``（XML 源文/模板或已有译文）、``.qm``（已编译产物，需 Qt 魔数）
* Gettext：``.po``、``.pot``（表头 ``Language:`` 与是否有译文）、``.mo``（需 GNU MO 魔数）
* JSON i18n：语言包形状的 ``.json``（语言文件名 / locales 等目录 / 名称含 i18n 等），
  以及本工具生成的双语工作表（按 ``schema`` 识别）；``package.json`` 等不会误报

扩展：``register_detector(suffix, format, detect)`` 可为新格式注册候选探测器，
接口见函数文档。公共入口是 :func:`discover_resources` 与 :func:`format_discovery`。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .errors import UsageError
from .languages import guess_language_from_filename, normalize_language_tag

DISCOVER_SCHEMA = "hanhua.discover/1"

DEFAULT_MAX_DEPTH = 6
DEFAULT_MAX_FILES = 20000
#: 只读取前 256 KiB 做文本嗅探（.ts/.po 等），避免大文件拖慢扫描。
SNIFF_BYTES = 256 * 1024
#: JSON 候选最多读取 2 MiB；更大的文件不解析（语言包通常远小于此）。
MAX_JSON_BYTES = 2 * 1024 * 1024

#: 不进入的目录名（小写）。隐藏目录（以 ``.`` 开头）也会跳过。
SKIP_DIRS = frozenset(
    {
        "node_modules",
        "__pycache__",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "site-packages",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".idea",
        ".vscode",
        ".gradle",
        ".next",
        ".nuxt",
        ".cache",
        "hanhua-out",
    }
)

_QM_MAGIC = bytes.fromhex("3cb86418caef9c95cd211cbf60a1bddd")
_MO_MAGICS = (bytes.fromhex("de120495"), bytes.fromhex("950412de"))

_TS_ROOT_RE = re.compile(r"<TS(?:\s|>)", re.IGNORECASE)
_TS_LANG_RE = re.compile(r"""<TS\b[^>]*\blanguage\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
# 注意排除自闭合的 <translation ... />（空译文/未完成模板），否则会一路匹配到
# 后续条目的 </translation>，把 <source> 文本误判成已有译文。
_TS_TRANSLATION_RE = re.compile(
    r"<translation\b(?![^>]*/>)[^>]*>(.*?)</translation>", re.IGNORECASE | re.DOTALL
)
_PO_MSGID_RE = re.compile(r"(?m)^msgid\s+\"")
_PO_LANG_RE = re.compile(r'"(?:Language|X-Source-Language):\s*([^\\"\r\n]+)')
_PO_TRANSLATION_RE = re.compile(r'msgstr(?:\[\d+\])?\s+"((?:[^"\\]|\\.)+)"')

_JSON_SKIP_NAMES = frozenset(
    {
        "package.json",
        "package-lock.json",
        "npm-shrinkwrap.json",
        "tsconfig.json",
        "jsconfig.json",
        "composer.json",
        "bower.json",
        "manifest.json",
        "launch.json",
        "tasks.json",
        "extensions.json",
        "settings.json",
        "config.json",
    }
)
_JSON_NAME_HINTS = (
    "i18n",
    "translation",
    "translations",
    "locale",
    "locales",
    "lang",
    "language",
    "languages",
    "strings",
    "messages",
)
_LOCALE_DIR_NAMES = frozenset(
    {
        "locale",
        "locales",
        "i18n",
        "l10n",
        "lang",
        "langs",
        "language",
        "languages",
        "translation",
        "translations",
        "messages",
    }
)

_ROLE_LABELS = {
    "source": "疑似源文",
    "translation": "疑似译文",
    "template": "源文/模板",
    "compiled": "已编译产物",
    "worksheet": "hanhua 双语工作表",
    "candidate": "待确认",
}


# ---------------------------------------------------------------------------
# Detector registry
# ---------------------------------------------------------------------------

#: ``detect(path, relative_path) -> dict | None``。返回的 dict 可含
#: ``kind`` / ``language`` / ``role`` / ``hint``；返回 ``None`` 表示不是候选；
#: 对「看起来像候选但内容损坏」的文件可抛 ``ValueError``，由扫描器记入 warnings。
Detector = Callable[[Path, str], dict[str, Any] | None]


@dataclass(frozen=True, slots=True)
class _DetectorSpec:
    suffix: str
    format: str
    detect: Detector


_DETECTORS: dict[str, _DetectorSpec] = {}


def register_detector(suffix: str, format: str, detect: Detector) -> None:
    """为 ``hanhua discover`` 注册一个扩展名探测器（也可覆盖内置探测器）。

    ``suffix`` 形如 ``".xlf"``；``format`` 是候选报告里的格式名（与适配器名一致最佳）；
    ``detect(path, relative_path)`` 返回含 ``kind``/``language``/``role``/``hint`` 的
    字典，或 ``None`` 表示不是候选。示例见 ``docs/ADAPTERS.md``。
    """
    key = (suffix or "").strip().lower()
    if not key.startswith(".") or len(key) < 2:
        raise ValueError(f"探测器扩展名必须形如 '.xlf'，收到 {suffix!r}")
    if not format:
        raise ValueError("format 不能为空")
    if not callable(detect):
        raise ValueError("detect 必须是可调用对象")
    _DETECTORS[key] = _DetectorSpec(suffix=key, format=format, detect=detect)


def unregister_detector(suffix: str) -> bool:
    """移除一个探测器，返回是否确实存在（内置探测器也可移除，供测试/扩展使用）。"""
    return _DETECTORS.pop((suffix or "").strip().lower(), None) is not None


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------


def _sniff_text(path: Path, *, limit: int = SNIFF_BYTES) -> str | None:
    """读取文件前缀并按 UTF-8（容忍 BOM/坏字节）解码；读取失败返回 None。"""
    try:
        with path.open("rb") as handle:
            data = handle.read(limit)
    except OSError:
        return None
    return data.decode("utf-8-sig", errors="replace")


def _first_language(*candidates: str) -> str:
    for candidate in candidates:
        normalized = normalize_language_tag(candidate)
        if normalized:
            return normalized
    return ""


def _hint_for_qt_source(language: str) -> str:
    return (
        "疑似 Qt 源文/空模板：先确认它是源语言（lupdate 生成），再运行 "
        "`hanhua extract --format qt --input <此文件> --output out/template.ts` 生成目标语言模板。"
    )


def _hint_for_qt_translation(language: str) -> str:
    return (
        f"疑似已有 Qt 译文（{language or '语言未标注'}）：可先 "
        "`hanhua tm build --input <此文件> --output out/tm.json` 复用译文，"
        "或在 `hanhua apply --translation <此文件>` 中补齐模板。"
    )


def _hint_for_gettext_source() -> str:
    return (
        "疑似 Gettext 源模板：运行 "
        "`hanhua extract --format gettext --input <此文件> --output out/template.po --target-language zh_CN`，"
        "再应用 TM/已有 PO 并编译 MO。"
    )


def _hint_for_gettext_translation(language: str) -> str:
    return (
        f"疑似已有 Gettext 译文（{language or '语言未标注'}）：可 "
        "`hanhua tm build --input <此文件> --output out/tm.json`，"
        "或在 `hanhua apply --translation <此文件>` 中复用；fuzzy 条目不会被自动采用。"
    )


def _hint_for_compiled(format_label: str, tm_command: str) -> str:
    return (
        f"已编译的 {format_label} 产物：可作为已有译文用于 `{tm_command}` / `hanhua apply --translation` 复用；"
        "运行时产物请从源模板重新 extract → apply → compile，不要直接改二进制。"
    )


def _hint_for_json(role: str, string_leaves: int, non_string_leaves: int) -> str:
    if role == "worksheet":
        base = (
            "hanhua 双语工作表：可直接 `hanhua tm apply`/`hanhua apply --template <此文件>`，"
            "或 `hanhua qa --format json --input <此文件>`；"
            "`hanhua compile --format json --input <此文件> --output <目标>.json` 才生成运行时 JSON。"
        )
    elif role == "source":
        base = (
            "疑似英文源文 JSON：运行 `hanhua extract --format json --input <此文件> "
            "--output out/template.worksheet.json --target-language zh-CN` 生成双语工作表。"
        )
    elif role == "translation":
        base = (
            "疑似已有译文 JSON：提取模板后可用 `hanhua apply --format json --template out/template.worksheet.json "
            "--translation <此文件> --output out/zh-CN.worksheet.json`；"
            "建 TM 时可用 `hanhua tm build --input <此文件> --source <源文 JSON> --output out/tm.json`（或反过来）。"
        )
    else:
        base = (
            "疑似 JSON 语言包：先确认是源文还是译文，再 `hanhua extract --format json` 生成双语工作表；"
            "原生 JSON 不能单独做 QA，需要源文配对或工作表。"
        )
    if non_string_leaves:
        base += f" 注意：含 {non_string_leaves} 个非字符串叶子；JSON 适配器只接受字符串与嵌套对象，需先清理或改用适配器。"
    return base


# ---------------------------------------------------------------------------
# Built-in detectors
# ---------------------------------------------------------------------------


def _detect_qt_ts(path: Path, relative_path: str) -> dict[str, Any] | None:
    prefix = _sniff_text(path)
    if not prefix or not _TS_ROOT_RE.search(prefix):
        return None
    match = _TS_LANG_RE.search(prefix)
    header_language = normalize_language_tag(match.group(1)) if match else ""
    language = _first_language(header_language, guess_language_from_filename(path))
    translated = False
    for body in _TS_TRANSLATION_RE.findall(prefix):
        text = re.sub(r"<[^>]+>", "", body).strip()
        if text:
            translated = True
            break
    if translated:
        return {
            "kind": "qt-ts",
            "language": language,
            "role": "translation",
            "hint": _hint_for_qt_translation(language),
        }
    return {
        "kind": "qt-ts",
        "language": language,
        "role": "source",
        "hint": _hint_for_qt_source(language),
    }


def _detect_qt_qm(path: Path, relative_path: str) -> dict[str, Any] | None:
    try:
        with path.open("rb") as handle:
            head = handle.read(len(_QM_MAGIC))
    except OSError:
        return None
    if head != _QM_MAGIC:
        return None
    return {
        "kind": "qt-qm",
        "language": guess_language_from_filename(path),
        "role": "compiled",
        "hint": _hint_for_compiled("Qt QM", "hanhua tm build --input <此文件>"),
    }


def _detect_gettext(path: Path, relative_path: str) -> dict[str, Any] | None:
    prefix = _sniff_text(path)
    if not prefix or not _PO_MSGID_RE.search(prefix):
        return None
    match = _PO_LANG_RE.search(prefix)
    header_language = normalize_language_tag(match.group(1)) if match else ""
    language = _first_language(header_language, guess_language_from_filename(path))
    suffix = path.suffix.lower()
    is_pot = suffix == ".pot"
    translated = bool(_PO_TRANSLATION_RE.search(prefix))
    if is_pot or not translated:
        return {
            "kind": "gettext-pot" if is_pot else "gettext-po",
            "language": language,
            "role": "template",
            "hint": _hint_for_gettext_source(),
        }
    return {
        "kind": "gettext-po",
        "language": language,
        "role": "translation",
        "hint": _hint_for_gettext_translation(language),
    }


def _detect_mo(path: Path, relative_path: str) -> dict[str, Any] | None:
    try:
        with path.open("rb") as handle:
            head = handle.read(4)
    except OSError:
        return None
    if head not in _MO_MAGICS:
        return None
    return {
        "kind": "gettext-mo",
        "language": guess_language_from_filename(path),
        "role": "compiled",
        # 注意：GettextAdapter 不读取 .mo（只接受 .po/.pot 输入）。这里只把它当作
        # “存在已编译译文”的线索，提示用户去找对应的 .po 源文件，不引导把 .mo 传给输入参数。
        "hint": (
            "已编译的 Gettext MO 产物：本工具不能直接读取 .mo 作为输入；"
            "请找到对应的 .po 源文件再用于 `hanhua tm build --input <此 .po>` / `--translation` 复用，"
            "运行时产物由 `hanhua compile --format gettext` 从 .po 生成。"
        ),
    }


def _json_is_plausible(path: Path, relative_path: str) -> bool:
    name = path.name.lower()
    if name in _JSON_SKIP_NAMES:
        return False
    if guess_language_from_filename(path):
        return True
    if any(token in name for token in _JSON_NAME_HINTS):
        return True
    parent_parts = [part.lower() for part in Path(relative_path).parent.parts]
    for part in reversed(parent_parts):
        if part in _LOCALE_DIR_NAMES:
            return True
        # locales/en/messages.json、zh-CN/app.json 之类的语言目录
        if guess_language_from_filename(f"{part}.json"):
            return True
    return False


def _json_leaf_stats(node: Any, counter: list[int]) -> None:
    """递归统计字符串叶子数与非字符串叶子数（counter = [strings, non_strings]）。"""
    if isinstance(node, dict):
        for value in node.values():
            _json_leaf_stats(value, counter)
    elif isinstance(node, str):
        counter[0] += 1
    else:
        counter[1] += 1


def _detect_json(path: Path, relative_path: str) -> dict[str, Any] | None:
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size > MAX_JSON_BYTES:
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    text = raw.decode("utf-8-sig", errors="replace")
    plausible = _json_is_plausible(path, relative_path)

    # 工作表按 schema 识别，文件名无关；先看前缀，避免为无关 JSON 全量解析。
    worksheet_preview = '"schema"' in text[:4096] and "hanhua.json-i18n-worksheet" in text[:4096]
    if not plausible and not worksheet_preview:
        return None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        if plausible:
            raise ValueError(f"疑似 JSON 语言包但解析失败：{exc}") from exc
        return None
    if not isinstance(data, dict):
        if plausible:
            raise ValueError("疑似 JSON 语言包但顶层不是对象，JSON 适配器无法处理。")
        return None
    schema = data.get("schema")
    if schema == "hanhua.tm/1":
        return None
    if schema == "hanhua.json-i18n-worksheet/1":
        language = _first_language(str(data.get("target_language") or ""), guess_language_from_filename(path))
        entries = data.get("entries")
        filled = 0
        if isinstance(entries, list):
            filled = sum(1 for item in entries if isinstance(item, dict) and str(item.get("translation") or "").strip())
        return {
            "kind": "json-worksheet",
            "language": language,
            "role": "worksheet",
            "hint": _hint_for_json("worksheet", 0, 0) + (f"（工作表 {len(entries)} 条，已译 {filled} 条）" if isinstance(entries, list) else ""),
        }
    if schema is not None:
        # 带其他 schema 的 JSON 多为配置/清单（如应用清单），不当作语言包。
        return None

    counter = [0, 0]
    _json_leaf_stats(data, counter)
    string_leaves, non_string_leaves = counter
    if string_leaves == 0 or string_leaves < non_string_leaves:
        return None

    language = guess_language_from_filename(path)
    if language in ("en", "en-US", "en-GB"):
        role = "source"
    elif language:
        role = "translation"
    else:
        role = "candidate"
    return {
        "kind": "json-i18n",
        "language": language,
        "role": role,
        "hint": _hint_for_json(role, string_leaves, non_string_leaves)
        + f"（{string_leaves} 个字符串叶子）",
    }


def _register_builtins() -> None:
    register_detector(".ts", "qt", _detect_qt_ts)
    register_detector(".qm", "qt", _detect_qt_qm)
    register_detector(".po", "gettext", _detect_gettext)
    register_detector(".pot", "gettext", _detect_gettext)
    register_detector(".mo", "gettext", _detect_mo)
    register_detector(".json", "json", _detect_json)


_register_builtins()


# ---------------------------------------------------------------------------
# Public scanning API
# ---------------------------------------------------------------------------


def _display_path(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix() or "."
    except ValueError:
        return str(path)


def discover_resources(
    directory: str | Path,
    *,
    max_depth: int = DEFAULT_MAX_DEPTH,
    max_files: int = DEFAULT_MAX_FILES,
    include_json: bool = True,
) -> dict[str, Any]:
    """只读扫描 ``directory``，返回 ``hanhua.discover/1`` 报告。

    * ``max_depth``：向下进入的子目录层数；0 表示只扫描根目录本身。
    * ``max_files``：最多检查的普通文件数（含被忽略的文件），达到后停止并标记 truncated。
    * 不跟随符号链接；隐藏目录与 :data:`SKIP_DIRS` 中的目录不进入。
    * 权限/读取失败不会中断扫描，而是写入 ``warnings``。
    """
    raw_root = Path(directory).expanduser()
    if not raw_root.exists():
        raise UsageError(f"discover 目录不存在：{raw_root}")
    if not raw_root.is_dir():
        raise UsageError(f"discover 需要一个目录，但 {raw_root} 不是目录；单个文件请直接用 extract / tm build。")
    if max_depth < 0:
        raise UsageError("--max-depth 不能为负数（0 表示只扫描根目录）。")
    if max_files < 1:
        raise UsageError("--max-files 必须 ≥ 1。")
    root = raw_root.resolve()

    scanned = {
        "directories": 0,
        "files": 0,
        "skipped_dirs": 0,
        "ignored_files": 0,
        "symlinks_skipped": 0,
        "truncated": False,
    }
    candidates: list[dict[str, Any]] = []
    warnings: list[str] = []
    stack: list[tuple[Path, int]] = [(root, 0)]
    stop = False

    while stack and not stop:
        current, depth = stack.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda entry: entry.name.lower())
        except OSError as exc:
            warnings.append(f"无法读取目录 {_display_path(root, current) or '.'}：{exc}")
            scanned["skipped_dirs"] += 1
            continue
        scanned["directories"] += 1
        subdirs: list[Path] = []
        for entry in entries:
            if stop:
                break
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
                is_link = entry.is_symlink()
            except OSError:
                scanned["ignored_files"] += 1
                continue
            if is_link:
                # 不跟随符号链接/目录联接，避免越界读取或循环。
                scanned["symlinks_skipped"] += 1
                scanned["ignored_files"] += 1
                continue
            if is_dir:
                lowered = entry.name.lower()
                if lowered in SKIP_DIRS or entry.name.startswith("."):
                    scanned["skipped_dirs"] += 1
                    continue
                if depth >= max_depth:
                    scanned["skipped_dirs"] += 1
                    scanned["truncated"] = True
                    continue
                subdirs.append(Path(entry.path))
                continue
            if not is_file:
                scanned["ignored_files"] += 1
                continue
            if scanned["files"] >= max_files:
                scanned["truncated"] = True
                stop = True
                break
            scanned["files"] += 1
            path = Path(entry.path)
            spec = _DETECTORS.get(path.suffix.lower())
            if spec is None or (spec.format == "json" and not include_json):
                scanned["ignored_files"] += 1
                continue
            relative_path = path.relative_to(root).as_posix()
            try:
                info = spec.detect(path, relative_path)
            except ValueError as exc:
                warnings.append(f"{relative_path}：{exc}")
                scanned["ignored_files"] += 1
                continue
            except OSError as exc:
                warnings.append(f"{relative_path}：读取失败（{exc}）")
                scanned["ignored_files"] += 1
                continue
            if not info:
                scanned["ignored_files"] += 1
                continue
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            candidates.append(
                {
                    "path": str(path),
                    "relative_path": relative_path,
                    "name": path.name,
                    "format": spec.format,
                    "kind": info.get("kind", ""),
                    "language": normalize_language_tag(info.get("language", "")),
                    "role": info.get("role", "candidate"),
                    "size": size,
                    "hint": info.get("hint", ""),
                }
            )
        for subdir in reversed(subdirs):
            stack.append((subdir, depth + 1))

    candidates.sort(key=lambda item: (item["relative_path"].lower(), item["relative_path"]))
    by_kind: dict[str, int] = {}
    by_format: dict[str, int] = {}
    for candidate in candidates:
        by_kind[candidate["kind"]] = by_kind.get(candidate["kind"], 0) + 1
        by_format[candidate["format"]] = by_format.get(candidate["format"], 0) + 1
    counts = {
        "qt": by_format.get("qt", 0),
        "json": by_format.get("json", 0),
        "gettext": by_format.get("gettext", 0),
        "total": len(candidates),
    }
    return {
        "schema": DISCOVER_SCHEMA,
        "root": str(root),
        "options": {"max_depth": max_depth, "max_files": max_files, "include_json": include_json},
        "scanned": scanned,
        "counts": counts,
        "by_kind": dict(sorted(by_kind.items())),
        "candidates": candidates,
        "warnings": warnings,
    }


def format_discovery(report: dict[str, Any]) -> str:
    """把 :func:`discover_resources` 的报告格式化为中文人类可读文本。"""
    scanned = report["scanned"]
    counts = report["counts"]
    lines: list[str] = [
        f"扫描目录: {report['root']}",
        (
            f"已检查 {scanned['directories']} 个目录、{scanned['files']} 个文件；"
            f"跳过 {scanned['skipped_dirs']} 个目录、忽略 {scanned['ignored_files']} 个文件"
            + (f"（其中符号链接 {scanned['symlinks_skipped']} 个）" if scanned["symlinks_skipped"] else "")
        ),
    ]
    if scanned["truncated"]:
        lines.append("提示: 已达到深度或文件数上限，结果可能不完整；可调大 --max-depth / --max-files 或分目录扫描。")
    for warning in report.get("warnings", []):
        lines.append(f"警告: {warning}")
    lines.append("")
    candidates = report["candidates"]
    if not candidates:
        lines.append("未发现 Qt / Gettext / JSON i18n 候选资源。")
        lines.append(
            "提示: 若目标软件使用其他格式（如 .xlf、.resx、自定义二进制），需要先写适配器；"
            "参见过滤规则与 docs/ADAPTERS.md。"
        )
        return "\n".join(lines)
    lines.append(
        f"发现 {counts['total']} 个候选资源（Qt {counts['qt']} / JSON {counts['json']} / Gettext {counts['gettext']}）："
    )
    for index, candidate in enumerate(candidates, 1):
        language = candidate["language"] or "未识别"
        role = _ROLE_LABELS.get(candidate["role"], candidate["role"])
        lines.append(
            f"{index}. [{candidate['format']}] {candidate['kind']} · {candidate['relative_path']}"
            f"（{role}，语言: {language}，{candidate['size']} 字节）"
        )
        if candidate.get("hint"):
            lines.append(f"   提示: {candidate['hint']}")
    lines.append("")
    lines.append(
        "以上仅为只读发现结果，未修改任何文件。请先备份原始资源，再按提示在独立输出目录中构建；"
        "完整流程见 README.md。"
    )
    return "\n".join(lines)


__all__ = [
    "DEFAULT_MAX_DEPTH",
    "DEFAULT_MAX_FILES",
    "DISCOVER_SCHEMA",
    "MAX_JSON_BYTES",
    "SKIP_DIRS",
    "discover_resources",
    "format_discovery",
    "register_detector",
    "unregister_detector",
]
