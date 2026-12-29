"""QA 引擎：空译文、占位符、HTML 标签、复数、fuzzy、未翻译、CJK 与退出阈值。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.errors import UsageError
from hanhua.model import Catalog, Unit
from hanhua.placeholders import parse_families
from hanhua.qa import make_issue, run_qa


def mk(
    source: str,
    forms: list[str] | str,
    *,
    context: str = "",
    plural: bool = False,
    plural_source: str = "",
    key: str | None = None,
    extra: dict | None = None,
) -> Unit:
    if isinstance(forms, str):
        forms = [forms]
    display = key or (f"{context}::{source}" if context else source)
    if plural and plural_source:
        display += f" [plural: {plural_source}]"
    uid = f"{context}\x1f{source}\x1f{plural_source}\x1f{len(forms)}"
    return Unit(
        uid=uid,
        key=display,
        source=source,
        forms=list(forms),
        plural=plural,
        plural_source=plural_source,
        context=context,
        extra=dict(extra or {}),
    )


def catalog(units: list[Unit], *, fmt: str = "qt", target: str = "zh-CN", meta: dict | None = None) -> Catalog:
    return Catalog(format=fmt, target_language=target, units=units, meta=dict(meta or {}))


def qa(
    cat: Catalog,
    *,
    fmt: str | None = None,
    target: str | None = None,
    min_cjk_ratio: float = 0.3,
    allow_empty: bool = False,
    fail_on: str = "error",
    families: tuple[str, ...] | None = None,
    **kwargs,
):
    fmt = fmt or cat.format
    target = cat.target_language if target is None else target
    if families is None:
        families = parse_families("auto", fmt)
    return run_qa(
        cat,
        fmt=fmt,
        target_language=target,
        min_cjk_ratio=min_cjk_ratio,
        allow_empty=allow_empty,
        fail_on=fail_on,
        families=families,
        **kwargs,
    )


def codes(report) -> list[str]:
    return [issue["code"] for issue in report["issues"]]


class CleanAndEmptyTests(unittest.TestCase):
    def test_clean_catalog_passes_and_reports_cjk(self) -> None:
        cat = catalog(
            [
                mk("Save", "保存", context="MainWindow"),
                mk("Welcome, %1!", "欢迎回来，%1！", context="MainWindow"),
                mk("%n file(s) selected", ["已选择 %n 个文件"], context="StatusBar", plural=True),
            ]
        )
        report = qa(cat)
        self.assertEqual(report["issues"], [])
        summary = report["summary"]
        self.assertEqual((summary["errors"], summary["warnings"], summary["infos"]), (0, 0, 0))
        self.assertEqual((summary["total"], summary["translated"], summary["empty"], summary["partial"]), (3, 3, 0, 0))
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["exit_code"], 0)
        self.assertEqual(summary["cjk_chars"], 2 + 4 + 6)  # 保存(2) + 欢迎回来(4) + 已选择个文件(6)；%1 不计
        self.assertEqual(summary["other_letters"], 0)
        self.assertEqual(summary["cjk_ratio"], 1.0)
        self.assertEqual(report["target_language"], "zh-CN")
        self.assertEqual(report["schema"], "hanhua.qa/1")
        self.assertEqual(report["options"]["placeholder_families"], ["qt", "brace", "dollar", "html"])

    def test_empty_translation_is_error_but_allow_empty_downgrades(self) -> None:
        cat = catalog([mk("Save", "保存"), mk("Open", "")])
        report = qa(cat)
        self.assertEqual(codes(report), ["EMPTY_TRANSLATION"])
        issue = report["issues"][0]
        self.assertEqual((issue["severity"], issue["entry"], issue["details"]["empty_forms"]), ("error", "Open", [0]))
        self.assertEqual((report["summary"]["errors"], report["summary"]["empty"], report["summary"]["translated"]), (1, 1, 1))
        self.assertFalse(report["summary"]["passed"])
        self.assertEqual(report["summary"]["exit_code"], 1)

        relaxed = qa(cat, allow_empty=True)
        self.assertEqual(relaxed["issues"][0]["severity"], "warning")
        self.assertEqual((relaxed["summary"]["errors"], relaxed["summary"]["warnings"]), (0, 1))
        self.assertTrue(relaxed["summary"]["passed"])
        strict = qa(cat, allow_empty=True, fail_on="warning")
        self.assertFalse(strict["summary"]["passed"])
        self.assertEqual(strict["summary"]["exit_code"], 1)

    def test_empty_translation_skips_placeholder_and_cjk_checks(self) -> None:
        cat = catalog([mk("Hello %1", "")])
        report = qa(cat, allow_empty=True)
        self.assertEqual(codes(report), ["EMPTY_TRANSLATION"])
        self.assertEqual(report["summary"]["warnings"], 1)
        self.assertEqual(report["summary"]["errors"], 0)

    def test_partial_plural_gets_one_empty_issue(self) -> None:
        cat = catalog(
            [mk("You have %d new message", ["已选 %d 个文件", ""], plural=True, plural_source="You have %d new messages")],
            fmt="gettext",
            meta={"nplurals": 2},
        )
        report = qa(cat)
        self.assertEqual(codes(report), ["EMPTY_TRANSLATION"])
        issue = report["issues"][0]
        self.assertEqual(issue["details"], {"empty_forms": [1], "forms_count": 2, "partial": True, "empty_forms_count": 1})
        self.assertIn("复数译文不完整", issue["message"])
        summary = report["summary"]
        self.assertEqual((summary["empty"], summary["partial"], summary["translated"]), (0, 1, 0))
        self.assertEqual(summary["empty_translations"], 1)


class PlaceholderQaTests(unittest.TestCase):
    def test_missing_and_extra_placeholders_are_errors(self) -> None:
        missing = qa(catalog([mk("Save %1 of %2", "保存 %1")]))
        self.assertEqual(codes(missing), ["PLACEHOLDER_MISMATCH"])
        issue = missing["issues"][0]
        self.assertEqual(issue["severity"], "error")
        self.assertEqual(issue["details"]["missing_placeholders"], ["%2"])
        self.assertEqual(issue["details"]["extra_placeholders"], [])
        self.assertIn("缺少", issue["message"])

        extra = qa(catalog([mk("Hello", "你好 %1")]))
        issue = extra["issues"][0]
        self.assertEqual(issue["details"]["extra_placeholders"], ["%1"])
        self.assertEqual(issue["details"]["missing_placeholders"], [])
        self.assertEqual(extra["summary"]["errors"], 1)

    def test_swapped_placeholders_pass_order_change(self) -> None:
        report = qa(catalog([mk("%1 of %2 saved", "已保存 %2，共 %1 项")]))
        self.assertEqual(report["issues"], [])
        self.assertTrue(report["summary"]["passed"])

    def test_duplicate_count_mismatch_is_error(self) -> None:
        report = qa(catalog([mk("Hello %s %s", "你好 %s", key="json")], fmt="json", target="zh-CN", meta={"style": "flat"}))
        self.assertEqual(codes(report), ["PLACEHOLDER_MISMATCH"])
        self.assertEqual(report["issues"][0]["details"]["missing_placeholders"], ["%s"])

    def test_printf_width_and_flags_are_normalized(self) -> None:
        report = qa(
            catalog(
                [mk("Total: %02d items", "合计：%d 项", key="total")],
                fmt="json",
                target="zh-CN",
                meta={"style": "flat"},
            )
        )
        self.assertEqual(report["issues"], [])

    def test_named_printf_and_brace_placeholders(self) -> None:
        bad_named = qa(
            catalog([mk("Hello, %(name)s!", "你好，%(user)s！", key="greet")], fmt="json", target="zh-CN", meta={"style": "flat"})
        )
        self.assertEqual(codes(bad_named), ["PLACEHOLDER_MISMATCH"])
        self.assertEqual(bad_named["issues"][0]["details"]["missing_placeholders"], ["%(name)s"])
        self.assertEqual(bad_named["issues"][0]["details"]["extra_placeholders"], ["%(user)s"])

        good = qa(
            catalog(
                [mk("Hello {name}, you have {{count}} items", "你好 {name}，你有 {{count}} 件商品", key="greet")],
                fmt="json",
                target="zh-CN",
                meta={"style": "flat"},
            )
        )
        self.assertEqual(good["issues"], [])

    def test_plural_placeholders_compare_against_source_union(self) -> None:
        ok = qa(
            catalog(
                [mk("You have %d new message", ["你有 %d 条新消息"], plural=True, plural_source="You have %d new messages")],
                fmt="gettext",
                meta={"nplurals": 1},
            )
        )
        self.assertEqual(ok["issues"], [])
        bad = qa(
            catalog(
                [mk("You have %d new message", ["你有新消息"], plural=True, plural_source="You have %d new messages")],
                fmt="gettext",
                meta={"nplurals": 1},
            )
        )
        self.assertEqual(codes(bad), ["PLACEHOLDER_MISMATCH"])
        self.assertEqual(bad["issues"][0]["details"]["missing_placeholders"], ["%d"])

    def test_placeholder_families_can_be_disabled(self) -> None:
        # 译文多了一个 dollar 族占位符；关闭该族后不再报错。
        cat2 = catalog([mk("Hello {name}", "你好 {name} $1", key="json")], fmt="json", target="zh-CN", meta={"style": "flat"})
        self.assertEqual(codes(qa(cat2)), ["PLACEHOLDER_MISMATCH"])
        disabled = qa(cat2, families=("brace", "html"))
        self.assertEqual(disabled["issues"], [])


class MarkupQaTests(unittest.TestCase):
    def test_missing_tags_are_errors_and_attributes_ignored(self) -> None:
        bad = qa(catalog([mk('Show <b>%1</b>', "显示 %1", context="C")]))
        self.assertEqual(codes(bad), ["MARKUP_MISMATCH"])
        issue = bad["issues"][0]
        self.assertEqual(issue["details"]["missing_markup"], ["</b>", "<b>"])
        self.assertEqual(issue["details"]["extra_markup"], [])
        self.assertEqual(issue["severity"], "error")

        good = qa(catalog([mk('Open <a href="old">docs</a> now', '立即打开<a href="new">文档</a>', context="C")]))
        self.assertEqual(good["issues"], [])

    def test_html_family_can_be_disabled(self) -> None:
        cat = catalog([mk('Show <b>%1</b>', "显示 %1", context="C")])
        families = parse_families("qt,brace,dollar", "qt")
        report = qa(cat, families=families)
        self.assertEqual(report["issues"], [])
        self.assertNotIn("html", report["options"]["placeholder_families"])


class PluralQaTests(unittest.TestCase):
    def test_qt_plural_form_count(self) -> None:
        bad = qa(catalog([mk("%n file(s)", ["%n 个文件", "%n 项"], context="C", plural=True)]))
        self.assertEqual(codes(bad), ["QT_PLURAL_FORM_COUNT"])
        issue = bad["issues"][0]
        self.assertEqual(issue["details"], {"expected": 1, "actual": 2, "target_language": "zh-CN"})
        self.assertIn("numerusform", issue["message"])
        self.assertEqual(bad["summary"]["plural_form_errors"], 1)

        good_zh = qa(catalog([mk("%n file(s)", ["已选择 %n 个文件"], context="C", plural=True)]))
        self.assertEqual(good_zh["issues"], [])

        good_ru = qa(
            catalog(
                [mk("%n file(s)", ["%n файл", "%n файла", "%n файлов"], context="C", plural=True)],
                target="ru-RU",
            )
        )
        self.assertEqual(good_ru["issues"], [])
        bad_ru = qa(
            catalog(
                [mk("%n file(s)", ["%n файл", "%n файла"], context="C", plural=True)],
                target="ru-RU",
            )
        )
        self.assertEqual(codes(bad_ru), ["QT_PLURAL_FORM_COUNT"])
        self.assertEqual(bad_ru["issues"][0]["details"]["expected"], 3)

    def test_qt_unknown_target_skips_check_with_info(self) -> None:
        cat = catalog([mk("%n file(s)", ["%n 个", "%n 项"], context="C", plural=True)], target="xx")
        report = qa(cat)
        self.assertEqual([(issue["code"], issue["severity"]) for issue in report["issues"]], [("PLURAL_RULES_UNKNOWN", "info")])
        self.assertEqual((report["summary"]["errors"], report["summary"]["warnings"], report["summary"]["infos"]), (0, 0, 1))
        self.assertTrue(report["summary"]["passed"])

    def test_gettext_plural_count_and_unknown_header(self) -> None:
        cat = catalog(
            [mk("One", ["一"], plural=True, plural_source="Many")],
            fmt="gettext",
            meta={"nplurals": 2},
        )
        report = qa(cat)
        self.assertEqual(codes(report), ["GETTEXT_PLURAL_FORM_COUNT"])
        self.assertEqual(report["issues"][0]["details"], {"expected": 2, "actual": 1, "target_language": "zh-CN"})
        self.assertEqual(report["summary"]["plural_form_errors"], 1)

        unknown = catalog(
            [
                mk("A", ["甲"], plural=True, plural_source="As"),
                mk("B", ["乙"], plural=True, plural_source="Bs"),
            ],
            fmt="gettext",
            meta={"nplurals": None},
        )
        report2 = qa(unknown)
        self.assertEqual(codes(report2), ["GETTEXT_PLURAL_FORMS_UNKNOWN"])
        # 两个复数条目，但表头缺失只报一次（全局结构问题）。
        self.assertEqual(report2["summary"]["errors"], 1)
        self.assertEqual(report2["summary"]["by_code"]["GETTEXT_PLURAL_FORMS_UNKNOWN"], 1)


class TranslationQualityTests(unittest.TestCase):
    def test_suspected_untranslated_warning(self) -> None:
        report = qa(catalog([mk("OK", "OK", context="C"), mk("Save", "保存", context="C")]))
        self.assertEqual(codes(report), ["UNTRANSLATED_SUSPECT"])
        issue = report["issues"][0]
        self.assertEqual((issue["severity"], issue["entry"]), ("warning", "C::OK"))
        self.assertEqual((report["summary"]["errors"], report["summary"]["warnings"]), (0, 1))
        self.assertEqual(report["summary"]["suspected_untranslated"], 1)
        self.assertTrue(report["summary"]["passed"])
        self.assertFalse(qa(catalog([mk("OK", "OK")]), fail_on="warning")["summary"]["passed"])
        # 只有标点/符号且与源文相同：不报疑似未翻译。
        punct = qa(catalog([mk("...", "...", context="C")]))
        self.assertEqual(punct["issues"], [])
        # 大小写不同也算疑似未翻译。
        self.assertEqual(codes(qa(catalog([mk("Save", "save", context="C")]))), ["UNTRANSLATED_SUSPECT"])

    def test_low_cjk_ratio_warning_and_threshold(self) -> None:
        cat = catalog([mk("Hello world", "Hello 世界", context="C")])
        report = qa(cat)
        self.assertEqual(codes(report), ["LOW_CJK_RATIO"])
        issue = report["issues"][0]
        self.assertEqual(issue["severity"], "warning")
        self.assertEqual(issue["details"], {"cjk_ratio": 0.2857, "cjk_chars": 2, "other_letters": 5, "min_cjk_ratio": 0.3})
        self.assertIn("CJK 比例", issue["message"])
        self.assertEqual(report["summary"]["low_cjk_ratio"], 1)
        self.assertTrue(report["summary"]["passed"])
        relaxed = qa(cat, min_cjk_ratio=0.2)
        self.assertEqual(relaxed["issues"], [])
        # 译文 "Hello 世界你好" 的 CJK 比例为 4/9≈0.444：默认 0.3 通过，收紧到 0.5 后被提示。
        mixed = catalog([mk("Hello", "Hello 世界你好", context="C")])
        self.assertEqual(qa(mixed)["issues"], [])
        strict = qa(mixed, min_cjk_ratio=0.5)
        self.assertEqual(codes(strict), ["LOW_CJK_RATIO"])

    def test_low_cjk_only_for_cjk_targets(self) -> None:
        cat = catalog([mk("Hello world", "Hello 世界", context="C")], target="en")
        report = qa(cat)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["summary"]["cjk_ratio"], 0.2857)
        self.assertEqual(report["summary"]["other_letters"], 5)

    def test_suspect_does_not_double_report_low_cjk(self) -> None:
        report = qa(catalog([mk("English only", "English only", context="C")]))
        self.assertEqual(codes(report), ["UNTRANSLATED_SUSPECT"])

    def test_fuzzy_warning_only_for_gettext(self) -> None:
        gettext_cat = catalog(
            [mk("Save", ["保存"], extra={"fuzzy": True})],
            fmt="gettext",
            meta={"nplurals": 1},
        )
        report = qa(gettext_cat)
        self.assertEqual(codes(report), ["FUZZY_TRANSLATION"])
        self.assertEqual(report["issues"][0]["severity"], "warning")
        self.assertEqual(report["summary"]["errors"], 0)
        qt_cat = catalog([mk("Save", ["保存"], context="C", extra={"fuzzy": True})])
        self.assertEqual(qa(qt_cat)["issues"], [])


class ThresholdAndSummaryTests(unittest.TestCase):
    def test_fail_on_modes(self) -> None:
        warning_cat = catalog([mk("OK", "OK", context="C")])
        self.assertTrue(qa(warning_cat, fail_on="error")["summary"]["passed"])
        self.assertFalse(qa(warning_cat, fail_on="warning")["summary"]["passed"])
        error_cat = catalog([mk("Hello %1", "你好", context="C")])
        self.assertFalse(qa(error_cat, fail_on="error")["summary"]["passed"])
        never = qa(error_cat, fail_on="never")
        self.assertTrue(never["summary"]["passed"])
        self.assertEqual(never["summary"]["exit_code"], 0)
        self.assertEqual(never["summary"]["errors"], 1)

    def test_invalid_options_raise(self) -> None:
        cat = catalog([mk("Save", "保存")])
        with self.assertRaises(UsageError):
            qa(cat, fail_on="sometimes")
        with self.assertRaises(UsageError):
            qa(cat, min_cjk_ratio=1.5)
        with self.assertRaises(UsageError):
            qa(cat, min_cjk_ratio=-0.1)

    def test_pre_and_post_issues_are_merged_and_counted(self) -> None:
        pre = [
            make_issue(
                severity="error",
                code="MISSING_IN_TARGET",
                message="missing",
                entry="gone",
                source="Gone",
                uid="u-gone",
            )
        ]
        post = [
            make_issue(
                severity="warning",
                code="EXTRA_TARGET_ENTRY",
                message="extra",
                entry="extra",
                forms=["多余"],
            )
        ]
        cat = catalog([mk("Save", "保存"), mk("Open", "打开")])
        report = qa(cat, pre_issues=pre, post_issues=post)
        self.assertEqual(codes(report), ["MISSING_IN_TARGET", "EXTRA_TARGET_ENTRY"])
        summary = report["summary"]
        self.assertEqual((summary["total"], summary["translated"], summary["missing_in_target"]), (3, 2, 1))
        self.assertEqual((summary["extra_target_entries"], summary["errors"], summary["warnings"]), (1, 1, 1))
        self.assertFalse(summary["passed"])
        self.assertEqual(summary["total"], summary["translated"] + summary["empty"] + summary["partial"] + summary["missing_in_target"])

    def test_summary_consistency_with_mixed_problems(self) -> None:
        cat = catalog(
            [
                mk("Save %1", "保存", context="C"),        # 占位符缺失
                mk("OK", "OK", context="C"),                # 疑似未翻译
                mk("Open", "", context="C"),                # 空
                mk("New", "New", context="C"),              # 疑似未翻译
            ]
        )
        report = qa(cat, allow_empty=False)
        summary = report["summary"]
        self.assertEqual(summary["total"], 4)
        self.assertEqual((summary["translated"], summary["empty"]), (3, 1))
        self.assertEqual(summary["errors"], 2)  # 占位符 + 空
        self.assertEqual(summary["warnings"], 2)  # OK + New
        self.assertEqual(summary["placeholder_mismatches"], 1)
        self.assertEqual(summary["empty_translations"], 1)
        self.assertEqual(sum(summary["by_code"].values()), len(report["issues"]))
        self.assertFalse(summary["passed"])
        self.assertEqual(report["issues"][0]["entry"], "C::Save %1")


if __name__ == "__main__":
    unittest.main()
