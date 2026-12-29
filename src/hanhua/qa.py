"""QA 引擎：空译文、占位符、HTML 标签、复数形式、fuzzy、疑似未翻译、CJK 比例。

严重级别设计（可用 ``--allow-empty`` / ``--fail-on`` 调整退出阈值）：

* **error**：``EMPTY_TRANSLATION``（除非 ``--allow-empty``）、``PLACEHOLDER_MISMATCH``、
  ``MARKUP_MISMATCH``、``QT_PLURAL_FORM_COUNT``、``GETTEXT_PLURAL_FORM_COUNT``、
  ``GETTEXT_PLURAL_FORMS_UNKNOWN``、``MISSING_IN_TARGET``；
* **warning**：``FUZZY_TRANSLATION``、``UNTRANSLATED_SUSPECT``、``LOW_CJK_RATIO``、
  ``EXTRA_TARGET_ENTRY``；
* **info**：``PLURAL_RULES_UNKNOWN``（未知语言，跳过复数数量检查）。

退出码：``--fail-on error``（默认）时存在 error 即 1；``warning`` 时 error 或 warning 即 1；
``never`` 时恒 0。报告始终为 JSON。
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from . import __version__
from .errors import UsageError
from .languages import (
    cjk_ratio,
    cjk_stats,
    is_cjk_language,
    normalize_language_tag,
    qt_plural_info,
)
from .model import QA_SCHEMA, Catalog, Unit
from .placeholders import (
    diff_counters,
    markup_multiset,
    max_merge,
    placeholder_multiset,
    readable_text,
)

_FAIL_ON = ("error", "warning", "never")
_SEVERITIES = ("error", "warning", "info")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_issue(
    *,
    severity: str,
    code: str,
    message: str,
    entry: str = "",
    context: str = "",
    source: str = "",
    forms: Sequence[str] | None = None,
    uid: str = "",
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造与报告 schema 一致的 issue 字典（service 生成缺失/多余条目时复用）。"""
    if severity not in _SEVERITIES:
        raise ValueError(f"invalid severity: {severity}")
    issue: dict[str, Any] = {
        "severity": severity,
        "code": code,
        "message": message,
        "entry": entry,
        "context": context,
        "source": source,
        "forms": list(forms) if forms is not None else [],
        "details": details or {},
    }
    if uid:
        issue["uid"] = uid
    return issue


def _unit_issue(unit: Unit, *, severity: str, code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return make_issue(
        severity=severity,
        code=code,
        message=message,
        entry=unit.key,
        context=unit.context,
        source=unit.source,
        forms=unit.forms,
        uid=unit.uid,
        details=details,
    )


def _has_letters(text: str) -> bool:
    return any(ch.isalpha() for ch in text)


def _join_for_message(tokens: Iterable[str]) -> str:
    items = list(tokens)
    return "、".join(repr(token) for token in items) if items else "（无）"


def run_qa(
    catalog: Catalog,
    *,
    fmt: str,
    target_language: str,
    min_cjk_ratio: float = 0.3,
    allow_empty: bool = False,
    fail_on: str = "error",
    families: Sequence[str],
    pre_issues: Sequence[dict[str, Any]] = (),
    post_issues: Sequence[dict[str, Any]] = (),
    input_path: str = "",
    source_path: str | None = None,
) -> dict[str, Any]:
    """对一个已对齐的目录执行全部 QA 检查，返回 JSON 可序列化报告。"""
    if fail_on not in _FAIL_ON:
        raise UsageError(f"--fail-on 只能是 {' / '.join(_FAIL_ON)}，收到 {fail_on!r}。")
    if not 0.0 <= float(min_cjk_ratio) <= 1.0:
        raise UsageError(f"--min-cjk-ratio 必须在 0 到 1 之间，收到 {min_cjk_ratio!r}。")
    target = normalize_language_tag(target_language)
    cjk_target = is_cjk_language(target)
    unit_issues: list[dict[str, Any]] = []
    report_issues: list[dict[str, Any]] = []

    # ── Qt 复数规则提示（全局一次） ────────────────────────────────
    qt_plural_expected: int | None = None
    if fmt == "qt":
        info = qt_plural_info(target)
        if info is None:
            if any(unit.plural for unit in catalog.units):
                report_issues.append(
                    make_issue(
                        severity="info",
                        code="PLURAL_RULES_UNKNOWN",
                        message=(
                            f"未提供或无法识别目标语言 {target or '(空)'} 的 Qt 复数规则，已跳过复数形式数量检查"
                            "与低 CJK 比例判断以外的语言相关校验；可用 --target-language 指定已知语言代码（如 zh-CN）。"
                        ),
                    )
                )
        else:
            qt_plural_expected = info[0]

    # ── Gettext nplurals（全局一次） ──────────────────────────────
    gettext_nplurals: int | None = None
    gettext_plural_seen = False
    if fmt == "gettext":
        gettext_plural_seen = any(unit.plural for unit in catalog.units)
        raw_nplurals = catalog.meta.get("nplurals")
        if isinstance(raw_nplurals, int) and raw_nplurals > 0:
            gettext_nplurals = raw_nplurals
        elif gettext_plural_seen:
            report_issues.append(
                make_issue(
                    severity="error",
                    code="GETTEXT_PLURAL_FORMS_UNKNOWN",
                    message=(
                        "PO 含有复数条目，但表头缺少可解析的 `Plural-Forms: nplurals=N; plural=...;`。"
                        "请在表头补全（例如 zh_CN 用 `nplurals=1; plural=0;`），或重新 extract 生成正确表头。"
                    ),
                )
            )

    # ── 逐条检查 ──────────────────────────────────────────────────
    total_cjk = 0
    total_other = 0
    for unit in catalog.units:
        has_translation = unit.has_translation()
        non_empty_forms = [form for form in unit.forms if form.strip()]

        # 1. 空译文 / 部分复数缺失
        if not unit.is_complete():
            empty_indexes = [index for index, form in enumerate(unit.forms) if not form.strip()]
            partial = has_translation
            if len(unit.forms) > 1:
                if partial:
                    message = (
                        f"复数译文不完整：第 {', '.join(str(i + 1) for i in empty_indexes)} 个形式为空"
                        f"（共 {len(unit.forms)} 个形式）。请补全所有形式；可先用 hanhua tm apply / apply 复用已有译文。"
                    )
                else:
                    message = (
                        f"译文为空（需要 {len(unit.forms)} 个复数形式）。"
                        "请补全译文；可先用 hanhua tm apply / apply 复用已有译文，阶段性检查可加 --allow-empty。"
                    )
            else:
                message = "译文为空。请补全译文；可先用 hanhua tm apply / apply 复用已有译文，阶段性检查可加 --allow-empty。"
            unit_issues.append(
                _unit_issue(
                    unit,
                    severity="warning" if allow_empty else "error",
                    code="EMPTY_TRANSLATION",
                    message=message,
                    details={
                        "empty_forms": empty_indexes,
                        "forms_count": len(unit.forms),
                        "partial": partial,
                        "empty_forms_count": len(empty_indexes),
                    },
                )
            )

        if has_translation:
            # 2. 占位符：按多重集合比较；复数消息取各形式逐 token 最大次数。
            source_placeholders = max_merge(placeholder_multiset(text, fmt, families) for text in unit.source_forms())
            target_placeholders = max_merge(placeholder_multiset(text, fmt, families) for text in non_empty_forms)
            missing, extra = diff_counters(source_placeholders, target_placeholders)
            if missing or extra:
                parts: list[str] = []
                if missing:
                    parts.append(f"缺少 {_join_for_message(missing)}")
                if extra:
                    parts.append(f"多出 {_join_for_message(extra)}")
                unit_issues.append(
                    _unit_issue(
                        unit,
                        severity="error",
                        code="PLACEHOLDER_MISMATCH",
                        message=(
                            "占位符不一致：" + "；".join(parts) + "。翻译时请保留源文中的占位符种类与数量"
                            "（顺序可随语序调整）；若某族占位符不适用于本项目，可用 --placeholder-families 关闭。"
                        ),
                        details={
                            "missing_placeholders": missing,
                            "extra_placeholders": extra,
                            "source_placeholders": sorted(source_placeholders.elements()),
                            "translation_placeholders": sorted(target_placeholders.elements()),
                        },
                    )
                )

            # 3. HTML 标签（按多重集合比较标签名与开/闭；忽略属性）
            if "html" in families:
                source_markup = max_merge(markup_multiset(text) for text in unit.source_forms())
                target_markup = max_merge(markup_multiset(text) for text in non_empty_forms)
                missing_tags, extra_tags = diff_counters(source_markup, target_markup)
                if missing_tags or extra_tags:
                    parts = []
                    if missing_tags:
                        parts.append(f"缺少 {_join_for_message(missing_tags)}")
                    if extra_tags:
                        parts.append(f"多出 {_join_for_message(extra_tags)}")
                    unit_issues.append(
                        _unit_issue(
                            unit,
                            severity="error",
                            code="MARKUP_MISMATCH",
                            message=(
                                "HTML 标签不一致：" + "；".join(parts) + "。请保持开/闭标签的配对与数量"
                                "（标签属性可以翻译或调整）；若文本中的尖括号不是标签，可用 --placeholder-families 关闭 html 族。"
                            ),
                            details={
                                "missing_markup": missing_tags,
                                "extra_markup": extra_tags,
                                "source_markup": sorted(source_markup.elements()),
                                "translation_markup": sorted(target_markup.elements()),
                            },
                        )
                    )

            # 4. fuzzy（Gettext）
            if fmt == "gettext" and unit.extra.get("fuzzy"):
                unit_issues.append(
                    _unit_issue(
                        unit,
                        severity="warning",
                        code="FUZZY_TRANSLATION",
                        message=(
                            "译文被标记为 fuzzy：msgfmt / hanhua compile 不会将其编译进 MO，运行时会回退源文。"
                            "请复核后移除该条目的 fuzzy 标记（`#, fuzzy`）。"
                        ),
                    )
                )

            # 5. 疑似未翻译：译文与任一源文形式忽略大小写/首尾空白后相同，且含字母。
            suspect = False
            source_norms = {form.strip().casefold() for form in unit.source_forms() if form.strip()}
            for form in non_empty_forms:
                if form.strip().casefold() in source_norms and _has_letters(form):
                    suspect = True
                    break
            if suspect:
                unit_issues.append(
                    _unit_issue(
                        unit,
                        severity="warning",
                        code="UNTRANSLATED_SUSPECT",
                        message=(
                            "译文与源文相同（忽略大小写与首尾空白），疑似未翻译。"
                            "若这是品牌名/专有名词/代码字面量，可忽略该警告；否则请翻译。"
                        ),
                    )
                )

            # 6. 低 CJK 比例（仅 CJK 目标语言；已判为疑似未翻译的条目不重复报）
            if cjk_target and not suspect:
                cjk_chars = 0
                other_letters = 0
                for form in non_empty_forms:
                    # 去掉占位符/HTML 标签后再统计，避免 {name}、href 等变量名被误判为英文残留。
                    cjk, other = cjk_stats(readable_text(form, fmt, families))
                    cjk_chars += cjk
                    other_letters += other
                ratio = cjk_ratio(cjk_chars, other_letters)
                if other_letters > 0 and ratio < float(min_cjk_ratio):
                    unit_issues.append(
                        _unit_issue(
                            unit,
                            severity="warning",
                            code="LOW_CJK_RATIO",
                            message=(
                                f"译文 CJK 比例 {ratio:.2f} 低于阈值 {float(min_cjk_ratio):.2f}"
                                f"（CJK 字符 {cjk_chars}，其他字母 {other_letters}），疑似未完全翻译或残留英文。"
                                "若属于品牌名/产品名可忽略，或用 --min-cjk-ratio 调整阈值。"
                            ),
                            details={
                                "cjk_ratio": ratio,
                                "cjk_chars": cjk_chars,
                                "other_letters": other_letters,
                                "min_cjk_ratio": float(min_cjk_ratio),
                            },
                        )
                    )

        # 7. 复数形式数量（即使译文为空也要检查结构：槽位数量是模板质量的一部分）
        if unit.plural:
            if fmt == "qt" and qt_plural_expected is not None:
                if len(unit.forms) != qt_plural_expected:
                    unit_issues.append(
                        _unit_issue(
                            unit,
                            severity="error",
                            code="QT_PLURAL_FORM_COUNT",
                            message=(
                                f"Qt 复数形式数量不符：目标语言 {target} 需要 {qt_plural_expected} 个 numerusform，"
                                f"当前有 {len(unit.forms)} 个。请重新 extract 生成正确槽位的模板后重新应用译文，"
                                "或在 TS 中增删 <numerusform>。"
                            ),
                            details={
                                "expected": qt_plural_expected,
                                "actual": len(unit.forms),
                                "target_language": target,
                            },
                        )
                    )
            elif fmt == "gettext" and gettext_nplurals is not None:
                if len(unit.forms) != gettext_nplurals:
                    unit_issues.append(
                        _unit_issue(
                            unit,
                            severity="error",
                            code="GETTEXT_PLURAL_FORM_COUNT",
                            message=(
                                f"Gettext 复数形式数量不符：表头 nplurals={gettext_nplurals}，"
                                f"当前条目有 {len(unit.forms)} 个 msgstr 形式。请补全/删除多余的 msgstr[N]，"
                                "使数量与表头一致（通常重新 extract 生成模板再应用译文最稳妥）。"
                            ),
                            details={
                                "expected": gettext_nplurals,
                                "actual": len(unit.forms),
                                "target_language": target,
                            },
                        )
                    )

        # 7b. 全局 CJK 统计（含疑似未翻译的条目；统计前去掉占位符与 HTML 标签）
        for form in non_empty_forms:
            cjk, other = cjk_stats(readable_text(form, fmt, families))
            total_cjk += cjk
            total_other += other

    # ── 汇总 ──────────────────────────────────────────────────────
    issues: list[dict[str, Any]] = []
    issues.extend(pre_issues)
    issues.extend(unit_issues)
    issues.extend(report_issues)
    issues.extend(post_issues)

    counts = Counter(issue["severity"] for issue in issues)
    errors = counts.get("error", 0)
    warnings = counts.get("warning", 0)
    infos = counts.get("info", 0)
    by_code = Counter(issue["code"] for issue in issues)
    missing_in_target = sum(1 for issue in pre_issues if issue.get("code") == "MISSING_IN_TARGET")
    extra_target_entries = sum(1 for issue in post_issues if issue.get("code") == "EXTRA_TARGET_ENTRY")

    translated = sum(1 for unit in catalog.units if unit.is_complete())
    empty = sum(1 for unit in catalog.units if unit.is_empty())
    partial = sum(1 for unit in catalog.units if unit.has_translation() and not unit.is_complete())
    total = len(catalog.units) + missing_in_target

    if fail_on == "error":
        passed = errors == 0
    elif fail_on == "warning":
        passed = errors == 0 and warnings == 0
    else:
        passed = True

    summary: dict[str, Any] = {
        "total": total,
        "translated": translated,
        "empty": empty,
        "partial": partial,
        "missing_in_target": missing_in_target,
        "extra_target_entries": extra_target_entries,
        "errors": errors,
        "warnings": warnings,
        "infos": infos,
        "by_code": dict(sorted(by_code.items())),
        "suspected_untranslated": by_code.get("UNTRANSLATED_SUSPECT", 0),
        "low_cjk_ratio": by_code.get("LOW_CJK_RATIO", 0),
        "empty_translations": by_code.get("EMPTY_TRANSLATION", 0),
        "placeholder_mismatches": by_code.get("PLACEHOLDER_MISMATCH", 0),
        "markup_mismatches": by_code.get("MARKUP_MISMATCH", 0),
        "plural_form_errors": by_code.get("QT_PLURAL_FORM_COUNT", 0) + by_code.get("GETTEXT_PLURAL_FORM_COUNT", 0),
        "cjk_chars": total_cjk,
        "other_letters": total_other,
        "cjk_ratio": cjk_ratio(total_cjk, total_other),
        "passed": passed,
        "exit_code": 0 if passed else 1,
    }
    return {
        "schema": QA_SCHEMA,
        "tool": f"hanhua-everything {__version__}",
        "generated_at": _now(),
        "format": fmt,
        "input": input_path,
        "source": source_path,
        "target_language": target,
        "options": {
            "min_cjk_ratio": float(min_cjk_ratio),
            "allow_empty": bool(allow_empty),
            "fail_on": fail_on,
            "placeholder_families": list(families),
        },
        "summary": summary,
        "issues": issues,
    }


__all__ = ["make_issue", "run_qa"]
