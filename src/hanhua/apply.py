"""应用译文：把已有译文文件（overlay）与/或翻译记忆（TM）填充到模板。

安全默认：**只填空译文**；模板里已有的非空译文（包括部分翻译的复数）不会被覆盖，
除非显式 ``--overwrite``。TM 冲突、形式数量不符、fuzzy overlay 都不会被强行套用，
而是记录到 apply 报告里。输入模板不会被原地修改（由调用方写出到新路径）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from .errors import UsageError
from .languages import language_matches
from .model import APPLY_SCHEMA, Catalog, Overlay
from .tm import TranslationMemory


@dataclass(slots=True)
class ApplyOutcome:
    catalog: Catalog
    report: dict[str, Any]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def apply_translations(
    template: Catalog,
    *,
    tms: Sequence[TranslationMemory] = (),
    overlays: Sequence[Overlay] = (),
    match_mode: str = "auto",
    ignore_case: bool = False,
    overwrite: bool = False,
    tm_paths: Sequence[str] = (),
    output_path: str = "",
) -> ApplyOutcome:
    """返回填充后的目录副本与可序列化的 apply 报告。"""
    if match_mode not in ("auto", "exact", "normalized"):
        raise UsageError(f"未知匹配模式 {match_mode!r}；可用值：auto / exact / normalized。")

    catalog = template.clone()
    template_uids = {unit.uid for unit in catalog.units}
    warnings: list[str] = []

    tm: TranslationMemory | None = None
    if tms:
        tm = TranslationMemory.merge(list(tms)) if len(tms) > 1 else tms[0]
        if catalog.target_language and tm.target_language and not language_matches(catalog.target_language, tm.target_language):
            raise UsageError(
                f"TM 的目标语言是 {tm.target_language}，但模板目标语言是 {catalog.target_language}，"
                "两者不兼容。请使用对应目标语言的 TM，或重新 extract 模板。"
            )

    # 预先统计 overlay 的 fuzzy / 未匹配项。
    skipped_fuzzy = 0
    overlay_unmatched: list[dict[str, str]] = []
    for overlay in overlays:
        fuzzy_candidates = [
            uid
            for uid in overlay.fuzzy_uids
            if uid in template_uids and overlay.units.get(uid) is not None and overlay.units[uid].has_translation()
        ]
        if fuzzy_candidates:
            skipped_fuzzy += len(fuzzy_candidates)
            warnings.append(
                f"译文文件 {overlay.path or '(内存)'} 中有 {len(fuzzy_candidates)} 条 fuzzy 译文被跳过；"
                "请复核并移除 fuzzy 标记后再应用。"
            )
        for uid, unit in overlay.units.items():
            if uid not in template_uids and unit.has_translation() and uid not in overlay.fuzzy_uids:
                overlay_unmatched.append({"file": overlay.path, "key": unit.key, "source": unit.source})
    if overlay_unmatched:
        preview = "、".join(f"{item['key']!r}" for item in overlay_unmatched[:5])
        more = "…" if len(overlay_unmatched) > 5 else ""
        warnings.append(
            f"译文文件中有 {len(overlay_unmatched)} 条译文未匹配到模板（键/源文/上下文不同），未使用：{preview}{more}"
        )

    summary: dict[str, Any] = {
        "total": len(catalog.units),
        "preserved": 0,
        "partial_preserved": 0,
        "filled": 0,
        "overwritten": 0,
        "still_empty": 0,
        "conflicts": 0,
        "form_mismatch": 0,
        "no_match": 0,
        "skipped_fuzzy": skipped_fuzzy,
        "unmatched_overlay": len(overlay_unmatched),
        "filled_via": {"translation": 0, "tm_exact": 0, "tm_normalized": 0},
    }
    items: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    for unit in catalog.units:
        was_translated = unit.has_translation()
        if was_translated and not overwrite:
            summary["preserved"] += 1
            partial = not unit.is_complete()
            if partial:
                summary["partial_preserved"] += 1
            items.append(
                {
                    "key": unit.key,
                    "uid": unit.uid,
                    "context": unit.context,
                    "source": unit.source,
                    "action": "kept",
                    "via": "template",
                    "match": None,
                    "context_matched": None,
                    "complete": unit.is_complete(),
                    "reason": "partial_existing" if partial else None,
                    "translation": list(unit.forms),
                }
            )
            continue

        chosen_forms: list[str] | None = None
        chosen_via: str | None = None
        chosen_match: str | None = None
        chosen_context_matched: bool | None = None
        reason: str | None = None
        form_mismatch_happened = False

        # 1) 已有译文文件按 uid（键 / context+source+comment / msgctxt+msgid+复数）精确覆盖。
        for overlay in overlays:
            if chosen_forms is not None:
                break
            candidate = overlay.units.get(unit.uid)
            if candidate is None or not candidate.has_translation():
                continue
            if unit.uid in overlay.fuzzy_uids:
                continue
            if len(candidate.forms) != len(unit.forms):
                form_mismatch_happened = True
                warnings.append(
                    f"译文 {overlay.path or '(内存)'} 中 {unit.key!r} 有 {len(candidate.forms)} 个形式，"
                    f"模板有 {len(unit.forms)} 个槽位，已跳过该来源。"
                )
                continue
            chosen_forms = list(candidate.forms)
            chosen_via = "translation"
            chosen_match = "overlay"
            chosen_context_matched = True

        # 2) TM：精确 → 规范化；上下文优先；冲突/多形式不唯一时跳过。
        tm_result = None
        if chosen_forms is None and tm is not None:
            tm_result = tm.lookup(
                source=unit.source,
                plural_source=unit.plural_source if unit.plural else "",
                plural=unit.plural,
                context=unit.context,
                mode=match_mode,
                ignore_case=ignore_case,
            )
            if tm_result.status == "match" and tm_result.forms is not None:
                if len(tm_result.forms) != len(unit.forms):
                    form_mismatch_happened = True
                    warnings.append(
                        f"TM 中 {unit.key!r} 有 {len(tm_result.forms)} 个译文形式，模板有 {len(unit.forms)} 个槽位，"
                        "未自动填充。"
                    )
                else:
                    chosen_forms = list(tm_result.forms)
                    chosen_via = "tm"
                    chosen_match = tm_result.match_type
                    chosen_context_matched = tm_result.context_matched
            elif tm_result.status == "conflict":
                reason = "conflict"
                summary["conflicts"] += 1
                conflicts.append(
                    {
                        "key": unit.key,
                        "context": unit.context,
                        "source": unit.source,
                        "plural": unit.plural,
                        "variants": tm_result.variants,
                        "message": tm_result.message,
                    }
                )

        if form_mismatch_happened:
            summary["form_mismatch"] += 1

        if chosen_forms is not None:
            unit.forms = list(chosen_forms)
            unit.extra["unfinished"] = False
            unit.extra["fuzzy"] = False
            if was_translated:
                summary["overwritten"] += 1
                action = "overwritten"
            else:
                summary["filled"] += 1
                action = "filled"
            if chosen_via == "translation":
                summary["filled_via"]["translation"] += 1
            elif chosen_via == "tm" and chosen_match == "exact":
                summary["filled_via"]["tm_exact"] += 1
            elif chosen_via == "tm":
                summary["filled_via"]["tm_normalized"] += 1
            items.append(
                {
                    "key": unit.key,
                    "uid": unit.uid,
                    "context": unit.context,
                    "source": unit.source,
                    "action": action,
                    "via": chosen_via,
                    "match": chosen_match,
                    "context_matched": chosen_context_matched,
                    "complete": unit.is_complete(),
                    "reason": None,
                    "translation": list(unit.forms),
                }
            )
            continue

        # 没有找到可用译文。
        if was_translated:
            # overwrite 模式但没有可用来源：保留原有非空译文，不清空。
            summary["preserved"] += 1
            partial = not unit.is_complete()
            if partial:
                summary["partial_preserved"] += 1
            if reason is None and not form_mismatch_happened:
                reason = "no_match"
                summary["no_match"] += 1
            items.append(
                {
                    "key": unit.key,
                    "uid": unit.uid,
                    "context": unit.context,
                    "source": unit.source,
                    "action": "kept",
                    "via": "template",
                    "match": None,
                    "context_matched": None,
                    "complete": unit.is_complete(),
                    "reason": reason,
                    "translation": list(unit.forms),
                }
            )
        else:
            summary["still_empty"] += 1
            if reason is None:
                reason = "no_match"
                summary["no_match"] += 1
            items.append(
                {
                    "key": unit.key,
                    "uid": unit.uid,
                    "context": unit.context,
                    "source": unit.source,
                    "action": "unfilled",
                    "via": None,
                    "match": None,
                    "context_matched": None,
                    "complete": False,
                    "reason": reason,
                    "translation": list(unit.forms),
                }
            )

    report: dict[str, Any] = {
        "schema": APPLY_SCHEMA,
        "tool": f"hanhua-everything {__version__}",
        "generated_at": _now(),
        "format": catalog.format,
        "template": catalog.path,
        "output": output_path,
        "target_language": catalog.target_language,
        "options": {
            "match_mode": match_mode,
            "ignore_case": ignore_case,
            "overwrite": overwrite,
        },
        "sources": {
            "tm": list(tm_paths),
            "translation": [overlay.path for overlay in overlays],
        },
        "summary": summary,
        "items": items,
        "conflicts": conflicts,
        "overlay_unmatched": overlay_unmatched,
        "warnings": warnings,
    }
    return ApplyOutcome(catalog=catalog, report=report)


__all__ = ["ApplyOutcome", "apply_translations"]
