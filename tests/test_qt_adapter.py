"""Qt 适配器：TS 提取/加载/应用/写出、QM 编译与上下文/复数处理。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.adapters import get_adapter
from hanhua.apply import apply_translations
from hanhua.errors import FormatError, UsageError
from hanhua.model import Catalog, Unit
from hanhua.service import build_tm_from_inputs
from hanhua.vendor import qm_converter as qmc

EX = _support.EXAMPLES / "qt"
ADAPTER = get_adapter("qt")


def write_ts(path: Path, messages: list[qmc.Message], *, language: str = "zh_CN", source_language: str = "en") -> Path:
    path.write_text(qmc.messages_to_ts(messages, language=language, source_language=source_language), encoding="utf-8")
    return path


class QtExtractTests(unittest.TestCase):
    def test_extract_example_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "template.ts"
            result = ADAPTER.extract(EX / "app_en.ts", out, target_language="zh_CN")
            self.assertEqual((result.entries, result.plural_entries, result.skipped_obsolete), (15, 1, 0))
            self.assertEqual(result.target_language, "zh-CN")
            self.assertEqual(result.warnings, [])
            messages, meta = qmc.parse_ts(out.read_text(encoding="utf-8"))
            self.assertEqual((meta.language, meta.source_language), ("zh_CN", "en"))
            self.assertEqual(len(messages), 15)
            self.assertTrue(all(not any(form.strip() for form in message.translations) for message in messages))
            self.assertTrue(all(message.unfinished for message in messages))
            plural = [message for message in messages if message.is_plural]
            self.assertEqual(len(plural), 1)
            self.assertEqual(plural[0].source, "%n file(s) selected")
            self.assertEqual(plural[0].translations, [""])
            light = [message for message in messages if message.source == "Light"]
            self.assertEqual({message.context for message in light}, {"SettingsPage", "FontPage"})
            self.assertEqual({message.extracomment for message in light}, {"Theme name (bright)", "Font weight (thin)"})
            save = [message for message in messages if message.source == "Save"][0]
            self.assertEqual(save.locations, [("src/mainwindow.cpp", 40)])

            catalog = ADAPTER.load(out)
            self.assertEqual((catalog.target_language, catalog.source_language), ("zh-CN", "en"))
            self.assertEqual(len(catalog.units), 15)
            self.assertEqual(sum(1 for unit in catalog.units if unit.plural), 1)
            self.assertTrue(all(unit.is_empty() for unit in catalog.units))

    def test_extract_plural_forms_follow_target_language(self) -> None:
        source = qmc.Message(
            source="%n item(s)",
            translations=["%n item", "%n items"],
            context="Cart",
            numerus=True,
            unfinished=False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            src = write_ts(Path(tmp) / "cart_en.ts", [source], language="en")
            for target, expected in (("zh_CN", 1), ("ru_RU", 3), ("en", 2), ("tr", 1), ("ar", 6), ("fr", 2)):
                with self.subTest(target=target):
                    out = Path(tmp) / f"cart_{target}.ts"
                    result = ADAPTER.extract(src, out, target_language=target)
                    messages, meta = qmc.parse_ts(out.read_text(encoding="utf-8"))
                    self.assertEqual(meta.language, target)
                    self.assertTrue(messages[0].is_plural)
                    self.assertEqual(len(messages[0].translations), expected)
                    self.assertTrue(all(form == "" for form in messages[0].translations))
                    self.assertEqual(result.plural_entries, 1)
            # 未知语言：回退 2 形式，并在结果里给出提示。
            out = Path(tmp) / "cart_xx.ts"
            result = ADAPTER.extract(src, out, target_language="xx")
            messages, _ = qmc.parse_ts(out.read_text(encoding="utf-8"))
            self.assertEqual(len(messages[0].translations), 2)
            self.assertTrue(any("未知目标语言" in warning for warning in result.warnings))

    def test_extract_skips_obsolete_and_keeps_current(self) -> None:
        messages = [
            qmc.Message(source="Current", translations=["当前"], context="C", unfinished=False),
            qmc.Message(source="Dropped", translations=["已废弃"], context="C", obsolete=True, unfinished=False),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            src = write_ts(Path(tmp) / "src.ts", messages, language="en")
            out = Path(tmp) / "template.ts"
            result = ADAPTER.extract(src, out, target_language="zh_CN")
            self.assertEqual(result.entries, 1)
            self.assertEqual(result.skipped_obsolete, 1)
            parsed, _ = qmc.parse_ts(out.read_text(encoding="utf-8"))
            self.assertEqual([message.source for message in parsed], ["Current"])
            loaded = ADAPTER.load(src)
            self.assertEqual([unit.source for unit in loaded.units], ["Current"])
            self.assertEqual(loaded.meta["skipped_obsolete"], 1)

    def test_extract_from_qm_infers_plural_from_percent_n(self) -> None:
        source_messages = [
            qmc.Message(source="Hello", translations=["你好"], context="Demo", unfinished=False),
            qmc.Message(source="%n file(s) selected", translations=["已选择 %n 个文件"], context="Demo", numerus=True, unfinished=False),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            qm_path = Path(tmp) / "demo_zh_CN.qm"
            qm_path.write_bytes(qmc.messages_to_qm(source_messages))
            out = Path(tmp) / "template.ts"
            result = ADAPTER.extract(qm_path, out, target_language="zh_CN")
            self.assertEqual((result.entries, result.plural_entries), (2, 1))
            messages, meta = qmc.parse_ts(out.read_text(encoding="utf-8"))
            plural = [message for message in messages if message.is_plural]
            self.assertEqual(len(plural), 1)
            self.assertEqual(plural[0].source, "%n file(s) selected")
            self.assertEqual(plural[0].translations, [""])
            self.assertTrue(all(not any(form.strip() for form in message.translations) for message in messages))
            loaded = ADAPTER.load(qm_path)
            self.assertEqual(loaded.target_language, "zh-CN")
            self.assertTrue(any("QM 不保存 numerus 标记" in warning for warning in loaded.warnings))


class QtApplyTests(unittest.TestCase):
    def test_load_example_target(self) -> None:
        catalog = ADAPTER.load(EX / "app_zh_CN.ts")
        self.assertEqual((catalog.target_language, catalog.source_language), ("zh-CN", "en"))
        self.assertEqual(len(catalog.units), 15)
        self.assertTrue(all(unit.is_complete() for unit in catalog.units))
        light = {unit.context: unit for unit in catalog.units if unit.source == "Light"}
        self.assertEqual(light["SettingsPage"].forms, ["浅色"])
        self.assertEqual(light["FontPage"].forms, ["细体"])
        self.assertEqual(light["SettingsPage"].extra["extracomment"], "Theme name (bright)")
        plural = [unit for unit in catalog.units if unit.plural][0]
        self.assertEqual(plural.forms, ["已选择 %n 个文件"])
        self.assertEqual(len(plural.forms), 1)

    def test_tm_apply_from_legacy_resolves_contexts_and_leaves_new_strings(self) -> None:
        tm, stats = build_tm_from_inputs([EX / "legacy_zh_CN.ts"])
        self.assertEqual(tm.target_language, "zh-CN")
        self.assertEqual(stats["entries"], 12)
        self.assertEqual(stats["occurrences"], 13)
        self.assertEqual(stats["conflicts"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            template_path = Path(tmp) / "template.ts"
            ADAPTER.extract(EX / "app_en.ts", template_path, target_language="zh_CN")
            template = ADAPTER.load(template_path)
            outcome = apply_translations(template, tms=[tm], tm_paths=[str(EX / "legacy_zh_CN.ts")])
            summary = outcome.report["summary"]
            self.assertEqual(summary["filled"], 13)
            self.assertEqual(summary["filled_via"]["tm_exact"], 13)
            self.assertEqual(summary["filled_via"]["tm_normalized"], 0)
            self.assertEqual(summary["conflicts"], 0)
            self.assertEqual(summary["still_empty"], 2)
            self.assertEqual(summary["no_match"], 2)
            light = {unit.context: unit.forms[0] for unit in outcome.catalog.units if unit.source == "Light"}
            self.assertEqual(light, {"SettingsPage": "浅色", "FontPage": "细体"})
            unfilled = sorted(item["key"] for item in outcome.report["items"] if item["action"] == "unfilled")
            self.assertEqual(len(unfilled), 2)
            self.assertTrue(all("Show <b>" in key or "Signed in as" in key for key in unfilled))

            out = Path(tmp) / "after_tm.ts"
            ADAPTER.write(outcome.catalog, out)
            reloaded = ADAPTER.load(out)
            self.assertEqual(sum(1 for unit in reloaded.units if unit.is_complete()), 13)
            messages, _ = qmc.parse_ts(out.read_text(encoding="utf-8"))
            by_source = {message.source: message for message in messages}
            self.assertFalse(by_source["Save"].unfinished)
            self.assertTrue(by_source["Signed in as %1"].unfinished)

    def test_overlay_manual_fills_only_matching_uids(self) -> None:
        overlay = ADAPTER.load_overlay(EX / "manual_zh_CN.ts")
        self.assertEqual(len(overlay.units), 2)
        with tempfile.TemporaryDirectory() as tmp:
            template_path = Path(tmp) / "template.ts"
            ADAPTER.extract(EX / "app_en.ts", template_path, target_language="zh_CN")
            template = ADAPTER.load(template_path)
            outcome = apply_translations(template, overlays=[overlay])
            summary = outcome.report["summary"]
            self.assertEqual(summary["filled"], 2)
            self.assertEqual(summary["filled_via"]["translation"], 2)
            self.assertEqual(summary["still_empty"], 13)
            html_unit = [unit for unit in outcome.catalog.units if unit.source.startswith("Show <b>")][0]
            self.assertEqual(html_unit.forms, ['在<a href="help">帮助页面</a>中显示<b>%1</b>'])
            self.assertFalse(html_unit.extra["unfinished"])
            # 已填充的条目再应用同一 overlay 时默认保留，不重复填充。
            again = apply_translations(outcome.catalog, overlays=[overlay])
            self.assertEqual(again.report["summary"]["filled"], 0)
            self.assertEqual(again.report["summary"]["preserved"], 2)
            self.assertEqual(again.report["summary"]["still_empty"], 13)
            # --overwrite 也只覆盖已有译文的匹配项。
            overwritten = apply_translations(outcome.catalog, overlays=[overlay], overwrite=True)
            self.assertEqual(overwritten.report["summary"]["overwritten"], 2)
            self.assertEqual(overwritten.report["summary"]["filled"], 0)

    def test_overlay_unmatched_and_form_mismatch_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template_path = root / "template.ts"
            ADAPTER.extract(EX / "app_en.ts", template_path, target_language="zh_CN")
            # 构造：一条源文不存在于模板的 overlay；一条复数形式数量与 zh 模板槽位(1)不符的 overlay。
            extra_overlay = write_ts(
                root / "extra.ts",
                [qmc.Message(source="Not in template", translations=["模板里没有"], context="MainWindow", unfinished=False)],
            )
            plural_overlay = write_ts(
                root / "plural.ts",
                [
                    qmc.Message(
                        source="%n file(s) selected",
                        translations=["%n файл", "%n файла"],
                        context="StatusBar",
                        numerus=True,
                        unfinished=False,
                    )
                ],
                language="ru_RU",
            )
            outcome = apply_translations(
                ADAPTER.load(template_path),
                overlays=[ADAPTER.load_overlay(extra_overlay), ADAPTER.load_overlay(plural_overlay)],
            )
            summary = outcome.report["summary"]
            self.assertEqual(summary["unmatched_overlay"], 1)
            self.assertEqual(summary["form_mismatch"], 1)
            self.assertEqual(summary["filled"], 0)
            self.assertEqual(summary["still_empty"], 15)
            self.assertTrue(any("未匹配到模板" in warning for warning in outcome.report["warnings"]))
            self.assertTrue(any("个形式" in warning and "槽位" in warning for warning in outcome.report["warnings"]))
            plural_unit = [unit for unit in outcome.catalog.units if unit.plural][0]
            self.assertTrue(plural_unit.is_empty())

    def test_default_preserves_existing_translation_and_overwrite_replaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template = write_ts(
                root / "template.ts",
                [qmc.Message(source="Save", translations=["旧翻译"], context="MainWindow", unfinished=False)],
            )
            overlay = write_ts(
                root / "overlay.ts",
                [qmc.Message(source="Save", translations=["新翻译"], context="MainWindow", unfinished=False)],
            )
            kept = apply_translations(ADAPTER.load(template), overlays=[ADAPTER.load_overlay(overlay)])
            self.assertEqual(kept.report["summary"]["preserved"], 1)
            self.assertEqual(kept.report["summary"]["filled"], 0)
            self.assertEqual(kept.report["summary"]["overwritten"], 0)
            self.assertEqual(kept.catalog.units[0].forms, ["旧翻译"])
            replaced = apply_translations(ADAPTER.load(template), overlays=[ADAPTER.load_overlay(overlay)], overwrite=True)
            self.assertEqual(replaced.report["summary"]["overwritten"], 1)
            self.assertEqual(replaced.report["summary"]["filled"], 0)
            self.assertEqual(replaced.report["summary"]["preserved"], 0)
            self.assertEqual(replaced.catalog.units[0].forms, ["新翻译"])
            # overwrite 但没有可用来源时不清空已有译文。
            nothing = apply_translations(ADAPTER.load(template), tms=[], overlays=[], overwrite=True)
            self.assertEqual(nothing.catalog.units[0].forms, ["旧翻译"])
            self.assertEqual(nothing.report["summary"]["preserved"], 1)

    def test_disambiguation_comment_is_part_of_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template = write_ts(
                root / "template.ts",
                [
                    qmc.Message(source="Open", translations=[""], context="FileMenu", unfinished=True),
                    qmc.Message(source="Open", translations=[""], context="FileMenu", comment="verb", unfinished=True),
                ],
            )
            overlay = write_ts(
                root / "overlay.ts",
                [qmc.Message(source="Open", translations=["打开（动词）"], context="FileMenu", comment="verb", unfinished=False)],
            )
            loaded = ADAPTER.load(template)
            self.assertEqual(len({unit.uid for unit in loaded.units}), 2)
            self.assertTrue(any("[verb]" in unit.key for unit in loaded.units))
            outcome = apply_translations(loaded, overlays=[ADAPTER.load_overlay(overlay)])
            self.assertEqual(outcome.report["summary"]["filled"], 1)
            with_comment = [unit for unit in outcome.catalog.units if unit.comment == "verb"][0]
            without_comment = [unit for unit in outcome.catalog.units if unit.comment == ""][0]
            self.assertEqual(with_comment.forms, ["打开（动词）"])
            self.assertTrue(without_comment.is_empty())


class QtWriteCompileTests(unittest.TestCase):
    def test_write_load_roundtrip_preserves_metadata(self) -> None:
        catalog = ADAPTER.load(EX / "app_zh_CN.ts")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "zh_CN.ts"
            ADAPTER.write(catalog, out)
            reloaded = ADAPTER.load(out)
            self.assertEqual((reloaded.target_language, reloaded.source_language), ("zh-CN", "en"))
            self.assertEqual(len(reloaded.units), len(catalog.units))
            for before, after in zip(catalog.units, reloaded.units):
                self.assertEqual(before.uid, after.uid)
                self.assertEqual(before.forms, after.forms)
                self.assertEqual(before.plural, after.plural)
                self.assertEqual(before.extra.get("extracomment"), after.extra.get("extracomment"))
                self.assertEqual(before.extra.get("locations"), after.extra.get("locations"))
            self.assertEqual(len({unit.uid for unit in reloaded.units}), 15)

    def test_compile_example_target_to_qm(self) -> None:
        catalog = ADAPTER.load(EX / "app_zh_CN.ts")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "app_zh_CN.qm"
            result = ADAPTER.compile(catalog, out)
            self.assertEqual(result.kind, "qm")
            self.assertEqual(result.compiled, 15)
            self.assertEqual(result.skipped_empty, 0)
            self.assertEqual(result.bytes_written, out.stat().st_size)
            messages = qmc.parse_qm(out.read_bytes())
            self.assertEqual(len(messages), 15)
            by_key = {(message.context, message.source): message for message in messages}
            self.assertEqual(by_key[("MainWindow", "Save")].translations, ["保存"])
            self.assertEqual(by_key[("StatusBar", "%n file(s) selected")].translations, ["已选择 %n 个文件"])
            self.assertEqual(by_key[("FontPage", "Light")].translations, ["细体"])
            self.assertEqual(by_key[("SettingsPage", "Light")].translations, ["浅色"])

    def test_compile_skips_empty_and_unfinished_messages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template = root / "template.ts"
            ADAPTER.extract(EX / "app_en.ts", template, target_language="zh_CN")
            catalog = ADAPTER.load(template)
            out = root / "empty.qm"
            result = ADAPTER.compile(catalog, out)
            self.assertEqual(result.compiled, 0)
            self.assertEqual(result.skipped_empty, 15)
            self.assertEqual(qmc.parse_qm(out.read_bytes()), [])
            self.assertTrue(any("没有可编译" in warning for warning in result.warnings))

            # 已填一半：只编译完整的条目，部分复数的空槽仍然跳过。
            messages = [
                qmc.Message(source="Done", translations=["完成"], context="C", unfinished=False),
                qmc.Message(source="%n files", translations=["已选 %n 个文件"], context="C", numerus=True, unfinished=False),
                qmc.Message(source="Empty", translations=[""], context="C", unfinished=True),
            ]
            catalog = ADAPTER.load(write_ts(root / "partial.ts", messages))
            result = ADAPTER.compile(catalog, root / "partial.qm")
            self.assertEqual((result.compiled, result.skipped_empty), (2, 1))
            self.assertEqual(len(qmc.parse_qm((root / "partial.qm").read_bytes())), 2)

    def test_compile_rejects_wrong_plural_form_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 目标 zh_CN，但给了 2 个 numerusform：结构不合法，编译必须拒绝并给出可操作提示。
            bad = write_ts(
                root / "bad.ts",
                [qmc.Message(source="%n file(s)", translations=["一个文件", "多个文件"], context="C", numerus=True, unfinished=False)],
            )
            catalog = ADAPTER.load(bad)
            with self.assertRaises(FormatError) as ctx:
                ADAPTER.compile(catalog, root / "bad.qm")
            message = str(ctx.exception)
            self.assertIn("numerusform", message)
            self.assertIn("zh-CN", message)
            self.assertIn("hanhua qa", message)
            self.assertFalse((root / "bad.qm").exists())

    def test_compile_russian_writes_numerus_rules_and_three_forms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            messages = [
                qmc.Message(
                    source="%n file(s) selected",
                    translations=["выбран %n файл", "выбрано %n файла", "выбрано %n файлов"],
                    context="StatusBar",
                    numerus=True,
                    unfinished=False,
                )
            ]
            catalog = ADAPTER.load(write_ts(root / "ru.ts", messages, language="ru_RU", source_language="en"))
            self.assertEqual(catalog.target_language, "ru-RU")
            out = root / "ru.qm"
            result = ADAPTER.compile(catalog, out)
            self.assertEqual(result.compiled, 1)
            data = out.read_bytes()
            sections = qmc._read_sections(data)
            self.assertIn(qmc.SECTION_NUMERUS, sections)
            from hanhua.languages import qt_numerus_rules

            self.assertEqual(sections[qmc.SECTION_NUMERUS], qt_numerus_rules("ru"))
            parsed = qmc.parse_qm(data)
            self.assertEqual(len(parsed[0].translations), 3)
            self.assertEqual(parsed[0].translations[2], "выбрано %n файлов")

    def test_invalid_inputs_have_actionable_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(UsageError):
                ADAPTER.extract(root / "x.po", root / "out.ts", target_language="zh_CN")
            bad_xml = root / "bad.ts"
            bad_xml.write_text("<TS><context><name>X</name>", encoding="utf-8")
            with self.assertRaises(FormatError) as ctx:
                ADAPTER.load(bad_xml)
            self.assertIn(str(bad_xml), str(ctx.exception))
            self.assertIn("TS", str(ctx.exception))
            bad_qm = root / "bad.qm"
            bad_qm.write_bytes(b"not a qm file at all")
            with self.assertRaises(FormatError) as ctx2:
                ADAPTER.load(bad_qm)
            self.assertIn("QM", str(ctx2.exception))
            with self.assertRaises(UsageError):
                ADAPTER.load(root / "x.txt")

    def test_write_empty_catalog_marks_unfinished(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "empty.ts"
            catalog = Catalog(
                format="qt",
                target_language="zh-CN",
                source_language="en",
                units=[
                    Unit(uid="C\x1fNew\x1f", key="C::New", source="New", forms=[""], context="C"),
                    Unit(
                        uid="C\x1f%n items\x1f",
                        key="C::%n items",
                        source="%n items",
                        forms=["", ""],
                        plural=True,
                        context="C",
                    ),
                ],
            )
            ADAPTER.write(catalog, out)
            messages, _ = qmc.parse_ts(out.read_text(encoding="utf-8"))
            self.assertTrue(all(message.unfinished for message in messages))
            self.assertEqual(messages[1].translations, ["", ""])
            self.assertTrue(messages[1].is_plural)
            self.assertIn('type="unfinished"', out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
