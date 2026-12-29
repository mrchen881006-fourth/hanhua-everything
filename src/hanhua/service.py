"""跨格式高层服务：QA 文件对齐、TM 构建（含 JSON 源/译配对）。

CLI 只做参数解析与输出；这里的函数也可被其他 Python 代码直接调用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from .adapters import FormatAdapter, adapter_for_path, get_adapter
from .corpus import load_corpus
from .errors import FormatError, UsageError
from .languages import (
    DEFAULT_TARGET_LANGUAGE,
    base_language,
    guess_language_from_filename,
    language_matches,
    normalize_language_tag,
)
from .model import Catalog, Unit
from .placeholders import parse_families
from .qa import make_issue, run_qa
from .tm import TMRow, TranslationMemory, rows_from_catalog


# ---------------------------------------------------------------------------
# QA
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class PreparedQA:
    catalog: Catalog
    target_language: str = ""
    pre_issues: list[dict[str, Any]] = field(default_factory=list)
    post_issues: list[dict[str, Any]] = field(default_factory=list)
    source_path: str | None = None


def _missing_issue(unit: Unit, target_desc: str) -> dict[str, Any]:
    return make_issue(
        severity="error",
        code="MISSING_IN_TARGET",
        message=(
            f"源文条目在目标{target_desc}中缺失（可能尚未提取/翻译，或键名、上下文、源文已变化）。"
            "请重新 extract 后应用译文，或在目标文件中补上该条目。"
        ),
        entry=unit.key,
        context=unit.context,
        source=unit.source,
        forms=[],
        uid=unit.uid,
    )


def _extra_issue(unit: Unit, source_desc: str) -> dict[str, Any]:
    return make_issue(
        severity="warning",
        code="EXTRA_TARGET_ENTRY",
        message=(
            f"目标文件包含{source_desc}中没有的条目（可能是过期键、已删除消息，或源文/键名已变化）。"
            "它不会被自动应用，也不计入缺失；请确认是否清理。"
        ),
        entry=unit.key,
        context=unit.context,
        source=unit.source,
        forms=list(unit.forms),
        uid=unit.uid,
    )


def prepare_qa_catalog(
    adapter: FormatAdapter,
    target_path: str | Path,
    *,
    source_path: str | Path | None = None,
    target_language: str | None = None,
) -> PreparedQA:
    """读取目标文件（以及与 ``--source`` 的对齐关系），返回可交给 QA 引擎的目录。"""
    target_path = Path(target_path)
    source = Path(source_path) if source_path is not None else None
    explicit = normalize_language_tag(target_language)
    pre: list[dict[str, Any]] = []
    post: list[dict[str, Any]] = []

    if adapter.name == "json":
        target_is_worksheet = adapter.is_worksheet(target_path)
        target_cat = adapter.load(target_path) if target_is_worksheet else None
        target_lang = (
            explicit
            or (target_cat.target_language if target_cat else "")
            or guess_language_from_filename(target_path)
        )
        if source is None:
            if target_cat is None:
                raise UsageError(
                    f"JSON 原生译文 {target_path} 不含源文，无法单独做 QA。"
                    "请加 --source <源文 JSON> 提供源文，或把目标换成 `hanhua extract` 生成的双语工作表。"
                )
            return PreparedQA(catalog=target_cat, target_language=target_lang)
        src_cat = adapter.load_source(source)
        overlay = adapter.load_overlay(target_path)
        units: list[Unit] = []
        for src_unit in src_cat.units:
            target_unit = overlay.units.get(src_unit.uid)
            if target_unit is None:
                pre.append(_missing_issue(src_unit, " JSON"))
                continue
            units.append(
                Unit(
                    uid=src_unit.uid,
                    key=src_unit.key,
                    source=src_unit.source,
                    forms=list(target_unit.forms),
                )
            )
        source_uids = {unit.uid for unit in src_cat.units}
        for key in sorted(set(overlay.units) - source_uids):
            extra_unit = overlay.units[key]
            if extra_unit.has_translation():
                post.append(_extra_issue(extra_unit, "源 JSON"))
        catalog = Catalog(
            format="json",
            target_language=target_lang,
            source_language=src_cat.source_language,
            units=units,
            meta={"style": (target_cat.meta.get("style") if target_cat else None) or src_cat.meta.get("style", "nested")},
            path=str(target_path),
        )
        return PreparedQA(
            catalog=catalog,
            target_language=target_lang,
            pre_issues=pre,
            post_issues=post,
            source_path=str(source),
        )

    target_cat = adapter.load(target_path)
    target_lang = explicit or target_cat.target_language or guess_language_from_filename(target_path)
    if source is None:
        return PreparedQA(catalog=target_cat, target_language=target_lang)
    src_cat = adapter.load_source(source)
    target_map = target_cat.unit_map()
    source_uids: set[str] = set()
    units: list[Unit] = []
    for src_unit in src_cat.units:
        source_uids.add(src_unit.uid)
        target_unit = target_map.get(src_unit.uid)
        if target_unit is None:
            pre.append(_missing_issue(src_unit, "文件"))
            continue
        units.append(
            Unit(
                uid=target_unit.uid,
                key=target_unit.key,
                source=src_unit.source,
                forms=list(target_unit.forms),
                plural=target_unit.plural,
                plural_source=target_unit.plural_source,
                context=target_unit.context,
                comment=target_unit.comment,
                extra=dict(target_unit.extra),
            )
        )
    for target_unit in target_cat.units:
        if target_unit.uid not in source_uids and target_unit.has_translation():
            post.append(_extra_issue(target_unit, "源文件"))
    catalog = Catalog(
        format=target_cat.format,
        target_language=target_lang,
        source_language=target_cat.source_language or src_cat.source_language,
        units=units,
        meta=dict(target_cat.meta),
        path=str(target_path),
    )
    return PreparedQA(
        catalog=catalog,
        target_language=target_lang,
        pre_issues=pre,
        post_issues=post,
        source_path=str(source),
    )


def run_qa_files(
    adapter: FormatAdapter,
    target_path: str | Path,
    *,
    source_path: str | Path | None = None,
    target_language: str | None = None,
    min_cjk_ratio: float = 0.3,
    allow_empty: bool = False,
    fail_on: str = "error",
    families_spec: str | None = "auto",
) -> dict[str, Any]:
    """对齐源/目标文件并运行 QA，返回 JSON 报告。"""
    families = parse_families(families_spec, adapter.name)
    prepared = prepare_qa_catalog(
        adapter,
        target_path,
        source_path=source_path,
        target_language=target_language,
    )
    return run_qa(
        prepared.catalog,
        fmt=adapter.name,
        target_language=prepared.target_language,
        min_cjk_ratio=min_cjk_ratio,
        allow_empty=allow_empty,
        fail_on=fail_on,
        families=families,
        pre_issues=prepared.pre_issues,
        post_issues=prepared.post_issues,
        input_path=str(target_path),
        source_path=prepared.source_path,
    )


# ---------------------------------------------------------------------------
# TM building
# ---------------------------------------------------------------------------


def _is_target_guess(guess: str, candidate: str) -> bool:
    """用于判断 JSON 源/译配对方向：文件名语言是否指向目标语言。"""
    g, c = normalize_language_tag(guess), normalize_language_tag(candidate)
    if not g or not c:
        return False
    if g == c:
        return True
    if base_language(g) != base_language(c):
        return False
    if "-" not in g or "-" not in c:
        return True
    return False


def pair_json_source_and_target(
    adapter: FormatAdapter,
    source_path: str | Path,
    target_path: str | Path,
    *,
    target_language: str = "",
) -> Catalog:
    """把原生 JSON 源文与原生 JSON 译文按点路径配对成 Catalog（译文为空的键跳过）。"""
    source_path, target_path = Path(source_path), Path(target_path)
    src_cat = adapter.load_source(source_path)
    overlay = adapter.load_overlay(target_path)
    target_lang = normalize_language_tag(target_language) or guess_language_from_filename(target_path)
    units: list[Unit] = []
    for src_unit in src_cat.units:
        target_unit = overlay.units.get(src_unit.uid)
        forms = list(target_unit.forms) if target_unit is not None else [""]
        units.append(
            Unit(
                uid=src_unit.uid,
                key=src_unit.key,
                source=src_unit.source,
                forms=forms,
            )
        )
    return Catalog(
        format="json",
        target_language=target_lang,
        source_language=src_cat.source_language,
        units=units,
        meta={"style": src_cat.meta.get("style", "nested"), "source_path": str(source_path), "target_path": str(target_path)},
        path=str(target_path),
    )


def _json_catalog_for_tm(
    adapter: FormatAdapter,
    path: Path,
    *,
    source_path: Path | None,
    target_language: str,
) -> Catalog:
    """JSON 输入用于 TM 构建：工作表直接读取；原生译文需要与源文配对（自动识别方向）。"""
    if adapter.is_worksheet(path):
        catalog = adapter.load(path)
        if target_language and catalog.target_language and not language_matches(target_language, catalog.target_language):
            raise UsageError(
                f"输入文件 {path} 的目标语言是 {catalog.target_language}，与 --target-language {target_language} 不一致。"
            )
        if not catalog.target_language:
            catalog.target_language = normalize_language_tag(target_language) or guess_language_from_filename(path)
        return catalog
    if source_path is None:
        raise UsageError(
            f"tm build：{path} 是原生 JSON 译文，不含源文，无法单独建 TM。"
            "请加 `--source <源文 JSON>`，或直接输入 `hanhua extract --format json` 生成的 JSON 工作表。"
        )
    source_path = Path(source_path)
    if adapter.is_worksheet(source_path):
        src_lang = adapter.load_source(source_path)
        src_guess = src_lang.source_language
        # 源文件是工作表时，取其中 source；译文文件是原生 JSON。
        catalog = pair_json_source_and_target(adapter, source_path, path, target_language=target_language)
        if target_language and catalog.target_language and not language_matches(target_language, catalog.target_language):
            raise UsageError(f"目标文件 {path} 的目标语言 {catalog.target_language} 与 --target-language {target_language} 不一致。")
        return catalog

    candidate = normalize_language_tag(target_language) or DEFAULT_TARGET_LANGUAGE
    input_guess = guess_language_from_filename(path)
    other_guess = guess_language_from_filename(source_path)
    input_is_target = _is_target_guess(input_guess, candidate)
    other_is_target = _is_target_guess(other_guess, candidate)

    if input_is_target and not other_is_target:
        src_file, tgt_file = source_path, path
    elif other_is_target and not input_is_target:
        # 兼容 `tm build --input en.json --source existing_zh.json` 的写法：按文件名语言识别。
        src_file, tgt_file = path, source_path
    else:
        # 无法判断时按约定：--input 为已有译文、--source 为源文。
        src_file, tgt_file = source_path, path

    catalog = pair_json_source_and_target(adapter, src_file, tgt_file, target_language=target_language)
    if not catalog.target_language:
        catalog.target_language = normalize_language_tag(target_language) or guess_language_from_filename(tgt_file) or guess_language_from_filename(path)
    if target_language and catalog.target_language and not language_matches(target_language, catalog.target_language):
        raise UsageError(f"目标文件 {tgt_file} 的目标语言 {catalog.target_language} 与 --target-language {target_language} 不一致。")
    return catalog


def build_tm_from_inputs(
    inputs: Sequence[str | Path] = (),
    corpora: Sequence[str | Path] = (),
    *,
    fmt_override: str | None = None,
    source_path: str | Path | None = None,
    target_language: str | None = None,
) -> tuple[TranslationMemory, dict[str, Any]]:
    """从已译文件（TS/QM/PO/JSON 工作表/原生 JSON 配对）与平行语料构建 TM。"""
    if not inputs and not corpora:
        raise UsageError("tm build 需要至少一个 `--input`（已译文件）或 `--corpus`（平行语料）。")
    explicit = normalize_language_tag(target_language)
    rows: list[TMRow] = []
    stats: dict[str, Any] = {
        "input_files": [],
        "corpus_files": [],
        "skipped_empty": 0,
        "skipped_fuzzy": 0,
        "skipped_empty_source": 0,
        "corpus_rows": 0,
        "corpus_skipped_empty": 0,
        "target_languages": [],
    }
    derived_targets: list[str] = []
    explicit_adapter = get_adapter(fmt_override) if fmt_override else None

    for raw_path in inputs:
        path = Path(raw_path)
        adapter = explicit_adapter or adapter_for_path(path)
        if adapter.name == "json":
            catalog = _json_catalog_for_tm(
                adapter,
                path,
                source_path=Path(source_path) if source_path is not None else None,
                target_language=explicit,
            )
        else:
            catalog = adapter.load(path)
            if not catalog.target_language:
                catalog.target_language = guess_language_from_filename(path)
        file_target = normalize_language_tag(catalog.target_language)
        if file_target:
            if explicit and not language_matches(explicit, file_target):
                raise UsageError(
                    f"--target-language {explicit} 与输入文件 {path} 的目标语言 {file_target} 不一致；"
                    "TM 只能针对单一目标语言。请更正参数，或分别构建 TM。"
                )
            derived_targets.append(file_target)
            stats["target_languages"].append(file_target)
        file_rows, file_stats = rows_from_catalog(catalog)
        rows.extend(file_rows)
        stats["skipped_empty"] += file_stats["skipped_empty"]
        stats["skipped_fuzzy"] += file_stats["skipped_fuzzy"]
        stats["skipped_empty_source"] += file_stats["skipped_empty_source"]
        stats["input_files"].append({"path": str(path), "format": adapter.name, "rows": len(file_rows), "target_language": file_target})

    for raw_corpus in corpora:
        corpus_rows, corpus_stats = load_corpus(raw_corpus)
        rows.extend(corpus_rows)
        stats["corpus_rows"] += corpus_stats["total_rows"]
        stats["corpus_skipped_empty"] += corpus_stats["skipped_empty"]
        stats["corpus_files"].append({"path": str(raw_corpus), "rows": len(corpus_rows)})

    resolved_target = explicit
    if not resolved_target and derived_targets:
        resolved_target = derived_targets[0]
        for other in derived_targets[1:]:
            if not language_matches(resolved_target, other):
                raise UsageError(
                    f"输入文件的目标语言不一致：{resolved_target} 与 {other}。"
                    "一个 TM 只能对应一种目标语言；请分别运行 `hanhua tm build`，或只保留同一语言的输入。"
                )
    memory = TranslationMemory.from_rows(rows, resolved_target)
    stats.update({"target_language": resolved_target, **memory.stats})
    return memory, stats


__all__ = [
    "PreparedQA",
    "build_tm_from_inputs",
    "pair_json_source_and_target",
    "prepare_qa_catalog",
    "run_qa_files",
]
