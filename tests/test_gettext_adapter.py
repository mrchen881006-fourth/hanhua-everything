"""Gettext 适配器：PO 解析/写出、模板提取、TM/overlay 应用、MO 编译与标准库验证。"""

from __future__ import annotations

import gettext as pygettext
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.adapters import get_adapter
from hanhua.adapters.gettext_po import (
    PoEntry,
    build_mo,
    format_header_text,
    format_po,
    parse_header_text,
    parse_plural_forms,
    parse_po,
)
from hanhua.apply import apply_translations
from hanhua.errors import FormatError
from hanhua.service import build_tm_from_inputs, run_qa_files

EX = _support.EXAMPLES / "gettext"
ADAPTER = get_adapter("gettext")


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def fill_template(root: Path) -> tuple[Path, Path, Path, Path, Path]:
    """在临时目录跑一遍完整示例：extract → tm build → tm apply → apply manual → final PO。"""
    template = root / "template.po"
    tm_path = root / "tm.json"
    after_tm = root / "after_tm.po"
    final = root / "zh_CN.po"
    ADAPTER.extract(EX / "app.pot", template, target_language="zh_CN")
    memory, _stats = build_tm_from_inputs([EX / "legacy_zh_CN.po"])
    memory.save(tm_path)
    from hanhua.tm import TranslationMemory

    tm = TranslationMemory.load(tm_path)
    step1 = apply_translations(ADAPTER.load(template), tms=[tm], overwrite=False)
    ADAPTER.write(step1.catalog, after_tm)
    step2 = apply_translations(ADAPTER.load(after_tm), overlays=[ADAPTER.load_overlay(EX / "manual_zh_CN.po")])
    ADAPTER.write(step2.catalog, final)
    return template, tm_path, after_tm, final, root / "zh_CN.mo"


class PoParsingTests(unittest.TestCase):
    def test_parse_example_pot(self) -> None:
        doc = parse_po((EX / "app.pot").read_text(encoding="utf-8"), origin="app.pot")
        self.assertEqual(doc.header["Content-Type"], "text/plain; charset=UTF-8")
        self.assertEqual(doc.obsolete_count, 0)
        self.assertEqual(len(doc.entries), 10)
        self.assertEqual(doc.entries[0].msgid, "Hanhua Demo")
        self.assertEqual(doc.entries[0].extracted_comments, ["Application title"])
        plural = [entry for entry in doc.entries if entry.is_plural]
        self.assertEqual(len(plural), 1)
        self.assertEqual(plural[0].msgid, "You have %d new message")
        self.assertEqual(plural[0].msgid_plural, "You have %d new messages")
        self.assertEqual(plural[0].forms, [""])
        open_entries = [entry for entry in doc.entries if entry.msgid == "Open"]
        self.assertEqual({entry.msgctxt for entry in open_entries}, {"menu", "status"})

    def test_parse_legacy_metadata_and_fuzzy(self) -> None:
        doc = parse_po((EX / "legacy_zh_CN.po").read_text(encoding="utf-8"), origin="legacy.po")
        self.assertEqual(doc.header["Language"], "zh_CN")
        self.assertEqual(parse_plural_forms(doc.header), 1)
        self.assertEqual(len(doc.entries), 8)
        fuzzy = [entry for entry in doc.entries if entry.fuzzy]
        self.assertEqual(len(fuzzy), 1)
        self.assertEqual(fuzzy[0].msgid, "Read the <b>manual</b> first")
        self.assertEqual(fuzzy[0].forms, ["请先阅读<b>手册</b>"])
        save = [entry for entry in doc.entries if entry.msgid == "Save"][0]
        self.assertFalse(save.fuzzy)
        self.assertEqual(save.forms, ["保存"])

    def test_multiline_escapes_and_byte_escapes(self) -> None:
        text = (
            'msgid ""\n'
            'msgstr ""\n'
            '"Content-Type: text/plain; charset=UTF-8\\n"\n'
            "\n"
            '#. first line\n'
            '#: src/a.c:10 src/a.c:11\n'
            '#, c-format\n'
            'msgid ""\n'
            '"line1\\n"\n'
            '"line2 \\"quoted\\" and \\\\ slash"\n'
            'msgstr ""\n'
            '"第一行\\n"\n'
            '"第二行\\t制表"\n'
            "\n"
            'msgid "caf\\303\\251 \\x41 \\u4e2d"\n'
            'msgstr "café A 中"\n'
        )
        doc = parse_po(text, origin="<string>")
        entry = doc.entries[0]
        self.assertEqual(entry.msgid, 'line1\nline2 "quoted" and \\ slash')
        self.assertEqual(entry.forms, ["第一行\n第二行\t制表"])
        self.assertEqual(entry.extracted_comments, ["first line"])
        self.assertEqual(entry.references, ["src/a.c:10 src/a.c:11"])
        self.assertEqual(entry.flags, ["c-format"])
        self.assertEqual(doc.entries[1].msgid, "café A 中")
        self.assertEqual(doc.entries[1].forms, ["café A 中"])

    def test_header_helpers(self) -> None:
        header = parse_header_text("Project-Id-Version: Demo 1.0\nLanguage: zh_CN\nPlural-Forms: nplurals=1; plural=0;\n\n")
        self.assertEqual(header["Language"], "zh_CN")
        self.assertEqual(parse_plural_forms(header), 1)
        self.assertIsNone(parse_plural_forms({"Plural-Forms": "nonsense"}))
        self.assertIsNone(parse_plural_forms({}))
        ordered = format_header_text({"X-Custom": "1", "Plural-Forms": "nplurals=1; plural=0;", "Language": "zh_CN"})
        self.assertTrue(ordered.endswith("X-Custom: 1\n"))
        self.assertLess(ordered.index("Language:"), ordered.index("Plural-Forms:"))
        self.assertLess(ordered.index("Plural-Forms:"), ordered.index("X-Custom:"))

    def test_obsolete_entries_are_ignored_and_counted(self) -> None:
        text = (
            'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
            'msgid "Current"\nmsgstr "当前"\n\n'
            '#~ msgid "Old one"\n#~ msgstr "旧一"\n\n'
            '#~ msgid "Old two"\n#~ msgstr "旧二"\n'
        )
        doc = parse_po(text)
        self.assertEqual([entry.msgid for entry in doc.entries], ["Current"])
        self.assertEqual(doc.obsolete_count, 2)

    def test_parse_errors_are_actionable(self) -> None:
        header = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
        cases = {
            "missing_msgstr": (header + 'msgid "No translation"\n', "缺少 msgstr"),
            "missing_msgid": (header + 'msgstr "only translation"\n', "缺少 msgid"),
            "plural_plain_msgstr": (
                header + 'msgid "One"\nmsgid_plural "Many"\nmsgstr "单个"\n',
                "msgstr[0]",
            ),
            "plural_gap": (
                header + 'msgid "One"\nmsgid_plural "Many"\nmsgstr[0] "一"\nmsgstr[2] "三"\n',
                "msgstr[1]",
            ),
            "bad_escape": (header + 'msgid "Bad \\q escape"\nmsgstr "x"\n', "未知转义"),
            "malformed_line": (header + "this is not po\n", "无法解析"),
            "duplicate": (header + 'msgid "Same"\nmsgstr "一"\n\nmsgid "Same"\nmsgstr "二"\n', "重复"),
            "duplicate_msgstr": (header + 'msgid "A"\nmsgstr "一"\nmsgstr "二"\n', "多个 msgstr"),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(FormatError) as ctx:
                    parse_po(text, origin="case.po")
                message = str(ctx.exception)
                self.assertIn("case.po", message)
                self.assertIn(expected, message)

    def test_non_utf8_charset_is_rejected(self) -> None:
        text = (
            'msgid ""\nmsgstr ""\n'
            '"Content-Type: text/plain; charset=ISO-8859-1\\n"\n\n'
            'msgid "Hello"\nmsgstr "Hallo"\n'
        )
        with self.assertRaises(FormatError) as ctx:
            parse_po(text, origin="latin.po")
        self.assertIn("ISO-8859-1", str(ctx.exception))
        self.assertIn("UTF-8", str(ctx.exception))
        self.assertIn("msgcat", str(ctx.exception))

    def test_format_parse_roundtrip(self) -> None:
        doc = parse_po((EX / "legacy_zh_CN.po").read_text(encoding="utf-8"))
        formatted = format_po(doc.header, doc.entries)
        reparsed = parse_po(formatted)
        self.assertEqual(reparsed.header, doc.header)
        self.assertEqual(len(reparsed.entries), len(doc.entries))
        for before, after in zip(doc.entries, reparsed.entries):
            self.assertEqual(before.msgid, after.msgid)
            self.assertEqual(before.msgctxt, after.msgctxt)
            self.assertEqual(before.msgid_plural, after.msgid_plural)
            self.assertEqual(before.forms, after.forms)
            self.assertEqual(before.flags, after.flags)
            self.assertEqual(before.extracted_comments, after.extracted_comments)
        # 长文本 + 换行 + 引号/反斜杠也能往返。
        long_value = '第一行 "引号" 与 \\ 反斜杠\n' + "很长的中文内容" * 20 + "\n结束"
        entry = PoEntry(msgid=long_value, forms=[long_value + "译文"], extracted_comments=["说明\n第二行"])
        text = format_po({"Language": "zh_CN", "Content-Type": "text/plain; charset=UTF-8"}, [entry])
        again = parse_po(text).entries[0]
        self.assertEqual(again.msgid, long_value)
        self.assertEqual(again.forms, [long_value + "译文"])
        self.assertEqual(again.extracted_comments, ["说明", "第二行"])


class GettextExtractTests(unittest.TestCase):
    def test_extract_pot_to_zh_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "template.po"
            result = ADAPTER.extract(EX / "app.pot", out, target_language="zh_CN")
            self.assertEqual((result.entries, result.plural_entries, result.skipped_obsolete), (10, 1, 0))
            self.assertEqual(result.target_language, "zh-CN")
            self.assertEqual(result.warnings, [])
            doc = parse_po(out.read_text(encoding="utf-8"))
            self.assertEqual(doc.header["Language"], "zh_CN")
            self.assertEqual(doc.header["Plural-Forms"], "nplurals=1; plural=0;")
            self.assertIn("charset=UTF-8", doc.header["Content-Type"])
            self.assertEqual(len(doc.entries), 10)
            self.assertTrue(all(all(form == "" for form in entry.forms) for entry in doc.entries))
            plural = [entry for entry in doc.entries if entry.is_plural][0]
            self.assertEqual(plural.forms, [""])
            self.assertEqual([entry.extracted_comments for entry in doc.entries if entry.msgid == "Hanhua Demo"], [["Application title"]])
            self.assertFalse(any(entry.fuzzy for entry in doc.entries))

    def test_extract_target_plural_forms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "template_ru.po"
            result = ADAPTER.extract(EX / "app.pot", out, target_language="ru_RU")
            doc = parse_po(out.read_text(encoding="utf-8"))
            self.assertEqual(result.target_language, "ru-RU")
            self.assertEqual(doc.header["Language"], "ru_RU")
            self.assertEqual(parse_plural_forms(doc.header), 3)
            plural = [entry for entry in doc.entries if entry.is_plural][0]
            self.assertEqual(len(plural.forms), 3)
            self.assertEqual(plural.forms, ["", "", ""])

    def test_extract_clears_fuzzy_and_unknown_language_falls_back(self) -> None:
        source = (
            'msgid ""\n'
            'msgstr ""\n'
            '"Project-Id-Version: Source 2.0\\n"\n'
            '"Language: en\\n"\n'
            '"Content-Type: text/plain; charset=UTF-8\\n"\n'
            '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n'
            "\n"
            "#. keep this note\n"
            "#, c-format, fuzzy\n"
            'msgid "Hello %s"\n'
            'msgstr "Hello %s"\n'
            "\n"
            'msgid "%d file"\n'
            'msgid_plural "%d files"\n'
            'msgstr[0] "%d file"\n'
            'msgstr[1] "%d files"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = write(root / "en.po", source)
            out = root / "template.po"
            ADAPTER.extract(src, out, target_language="zh_CN")
            doc = parse_po(out.read_text(encoding="utf-8"))
            hello = [entry for entry in doc.entries if entry.msgid == "Hello %s"][0]
            self.assertEqual(hello.flags, ["c-format"])
            self.assertFalse(hello.fuzzy)
            self.assertEqual(hello.forms, [""])
            self.assertEqual(hello.extracted_comments, ["keep this note"])
            self.assertEqual(doc.header["Language"], "zh_CN")
            self.assertEqual(doc.header["Project-Id-Version"], "Source 2.0")
            self.assertEqual(parse_plural_forms(doc.header), 1)
            self.assertNotEqual(doc.header.get("Language"), "en")

            out2 = root / "template_xx.po"
            result = ADAPTER.extract(src, out2, target_language="xx")
            doc2 = parse_po(out2.read_text(encoding="utf-8"))
            self.assertEqual(parse_plural_forms(doc2.header), 2)
            plural = [entry for entry in doc2.entries if entry.is_plural][0]
            self.assertEqual(len(plural.forms), 2)
            self.assertTrue(any("未知目标语言" in warning for warning in result.warnings))


class GettextApplyTests(unittest.TestCase):
    def test_build_tm_skips_fuzzy_and_records_context_conflict(self) -> None:
        tm, stats = build_tm_from_inputs([EX / "legacy_zh_CN.po"])
        self.assertEqual(tm.target_language, "zh-CN")
        self.assertEqual((stats["entries"], stats["occurrences"], stats["conflicts"]), (6, 7, 1))
        self.assertEqual(stats["skipped_fuzzy"], 1)
        conflict = tm.to_dict()["conflicts"][0]
        self.assertEqual(conflict["source"], "Open")
        self.assertEqual({variant["context"] for variant in conflict["variants"]}, {"menu", "status"})
        self.assertFalse(any(entry["source"] == "Read the <b>manual</b> first" for entry in tm.to_dict()["entries"]))

    def test_overlay_fuzzy_entries_are_not_applied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template = root / "template.po"
            ADAPTER.extract(EX / "app.pot", template, target_language="zh_CN")
            overlay = ADAPTER.load_overlay(EX / "legacy_zh_CN.po")
            self.assertEqual(len(overlay.fuzzy_uids), 1)
            outcome = apply_translations(ADAPTER.load(template), overlays=[overlay])
            summary = outcome.report["summary"]
            self.assertEqual(summary["filled"], 7)
            self.assertEqual(summary["skipped_fuzzy"], 1)
            self.assertEqual(summary["still_empty"], 3)
            self.assertEqual(summary["filled_via"]["translation"], 7)
            unfilled = {item["source"] for item in outcome.report["items"] if item["action"] == "unfilled"}
            self.assertIn("Read the <b>manual</b> first", unfilled)
            self.assertTrue(any("fuzzy" in warning for warning in outcome.report["warnings"]))
            fuzzy_unit = [unit for unit in outcome.catalog.units if unit.source == "Read the <b>manual</b> first"][0]
            self.assertTrue(fuzzy_unit.is_empty())

    def test_overlay_form_count_mismatch_is_skipped(self) -> None:
        overlay_text = (
            'msgid ""\nmsgstr ""\n"Language: ru_RU\\n"\n'
            '"Content-Type: text/plain; charset=UTF-8\\n"\n'
            '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
            'msgid "You have %d new message"\n'
            'msgid_plural "You have %d new messages"\n'
            'msgstr[0] "У вас %d новое сообщение"\n'
            'msgstr[1] "У вас %d новых сообщений"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template = root / "template.po"
            ADAPTER.extract(EX / "app.pot", template, target_language="zh_CN")
            overlay_path = write(root / "ru_overlay.po", overlay_text)
            outcome = apply_translations(ADAPTER.load(template), overlays=[ADAPTER.load_overlay(overlay_path)])
            summary = outcome.report["summary"]
            self.assertEqual(summary["filled"], 0)
            self.assertEqual(summary["form_mismatch"], 1)
            self.assertEqual(summary["still_empty"], 10)
            self.assertTrue(any("槽位" in warning for warning in outcome.report["warnings"]))

    def test_full_pipeline_tm_manual_compile_and_stdlib_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template, _tm_path, after_tm, final, mo_path = fill_template(root)
            after_tm_cat = ADAPTER.load(after_tm)
            self.assertEqual(sum(1 for unit in after_tm_cat.units if unit.is_complete()), 7)
            final_cat = ADAPTER.load(final)
            self.assertEqual(len(final_cat.units), 10)
            self.assertTrue(all(unit.is_complete() for unit in final_cat.units))
            self.assertFalse(any(unit.extra.get("fuzzy") for unit in final_cat.units))

            result = ADAPTER.compile(final_cat, mo_path)
            self.assertEqual(result.kind, "mo")
            self.assertEqual((result.compiled, result.skipped_empty, result.skipped_fuzzy), (10, 0, 0))
            self.assertEqual(result.bytes_written, mo_path.stat().st_size)

            translations = pygettext.GNUTranslations(io.BytesIO(mo_path.read_bytes()))
            self.assertIn("charset=UTF-8", translations.info().get("content-type", ""))
            self.assertEqual(translations.gettext("Save"), "保存")
            self.assertEqual(translations.gettext("Hanhua Demo"), "汉化演示")
            self.assertEqual(translations.gettext("Welcome, %(name)s!"), "欢迎你，%(name)s！")
            self.assertEqual(translations.gettext("Retry in %d seconds"), "将在 %d 秒后重试")
            self.assertEqual(translations.ngettext("You have %d new message", "You have %d new messages", 5), "你有 %d 条新消息")
            self.assertEqual(translations._catalog.get("menu\x04Open"), "打开")
            self.assertEqual(translations._catalog.get("status\x04Open"), "营业中")
            self.assertEqual(translations._catalog.get("errors\x04File not found: %s"), "找不到文件：%s")
            self.assertEqual(translations.gettext("Open the <b>settings</b> panel"), "打开<b>设置</b>面板")
            self.assertEqual(translations.gettext("Read the <b>manual</b> first"), "请先阅读<b>手册</b>")

            qa = run_qa_files(ADAPTER, final, source_path=EX / "app.pot")
            self.assertEqual(qa["issues"], [])
            self.assertEqual((qa["summary"]["errors"], qa["summary"]["warnings"], qa["summary"]["infos"]), (0, 0, 0))
            self.assertEqual((qa["summary"]["total"], qa["summary"]["translated"]), (10, 10))
            self.assertTrue(qa["summary"]["passed"])
            self.assertEqual(qa["target_language"], "zh-CN")


class GettextCompileTests(unittest.TestCase):
    def test_compile_skips_empty_and_fuzzy(self) -> None:
        po_text = (
            'msgid ""\nmsgstr ""\n"Language: zh_CN\\n"\n'
            '"Content-Type: text/plain; charset=UTF-8\\n"\n'
            '"Plural-Forms: nplurals=1; plural=0;\\n"\n\n'
            'msgid "Done"\nmsgstr "完成"\n\n'
            'msgid "Empty"\nmsgstr ""\n\n'
            '#, fuzzy\nmsgid "Fuzzy"\nmsgstr "模糊"\n\n'
            'msgid "One"\nmsgid_plural "Many"\nmsgstr[0] "多个"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            po_path = write(root / "zh_CN.po", po_text)
            catalog = ADAPTER.load(po_path)
            self.assertEqual((len(catalog.units), catalog.meta["nplurals"]), (4, 1))
            out = root / "zh_CN.mo"
            result = ADAPTER.compile(catalog, out)
            self.assertEqual((result.compiled, result.skipped_empty, result.skipped_fuzzy), (2, 1, 1))
            translations = pygettext.GNUTranslations(io.BytesIO(out.read_bytes()))
            self.assertEqual(translations.gettext("Done"), "完成")
            self.assertEqual(translations.gettext("Fuzzy"), "Fuzzy")
            self.assertEqual(translations.gettext("Empty"), "Empty")
            self.assertEqual(translations.ngettext("One", "Many", 3), "多个")

    def test_compile_to_po_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _template, _tm, _after, final, _mo = fill_template(root)
            catalog = ADAPTER.load(final)
            out = root / "normalized.po"
            result = ADAPTER.compile(catalog, out)
            self.assertEqual(result.kind, "po")
            self.assertEqual(result.compiled, 10)
            text = out.read_text(encoding="utf-8")
            self.assertNotEqual(text[:4], "\xde\x12\x04\x95")
            doc = parse_po(text)
            self.assertEqual(len(doc.entries), 10)
            self.assertEqual(doc.header["Language"], "zh_CN")
            self.assertFalse(any(entry.fuzzy for entry in doc.entries))

    def test_plural_form_count_mismatch_fails_compile(self) -> None:
        po_text = (
            'msgid ""\nmsgstr ""\n"Language: zh_CN\\n"\n'
            '"Content-Type: text/plain; charset=UTF-8\\n"\n'
            '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
            'msgid "%d file"\nmsgid_plural "%d files"\nmsgstr[0] "已选 %d 个文件"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            po_path = write(root / "bad.po", po_text)
            catalog = ADAPTER.load(po_path)
            self.assertEqual(catalog.meta["nplurals"], 2)
            out = root / "bad.mo"
            with self.assertRaises(FormatError) as ctx:
                ADAPTER.compile(catalog, out)
            message = str(ctx.exception)
            self.assertIn("nplurals=2", message)
            self.assertIn("msgstr", message)
            self.assertIn("hanhua qa", message)
            self.assertFalse(out.exists())

            qa = run_qa_files(ADAPTER, po_path)
            self.assertIn("GETTEXT_PLURAL_FORM_COUNT", [issue["code"] for issue in qa["issues"]])
            self.assertEqual(qa["summary"]["errors"], 1)
            self.assertEqual(qa["summary"]["exit_code"], 1)

    def test_missing_plural_forms_header_is_warned_and_filled(self) -> None:
        po_text = (
            'msgid ""\nmsgstr ""\n"Language: zh_CN\\n"\n'
            '"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
            'msgid "%d file"\nmsgid_plural "%d files"\nmsgstr[0] "已选 %d 个文件"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            po_path = write(root / "legend.po", po_text)
            catalog = ADAPTER.load(po_path)
            self.assertIsNone(catalog.meta["nplurals"])
            self.assertTrue(any("Plural-Forms" in warning for warning in catalog.warnings))
            qa = run_qa_files(ADAPTER, po_path)
            codes = [issue["code"] for issue in qa["issues"]]
            self.assertIn("GETTEXT_PLURAL_FORMS_UNKNOWN", codes)
            self.assertEqual(qa["summary"]["exit_code"], 1)

            out = root / "legend.mo"
            result = ADAPTER.compile(catalog, out)
            self.assertEqual(result.compiled, 1)
            self.assertTrue(any("Plural-Forms" in warning for warning in result.warnings))
            translations = pygettext.GNUTranslations(io.BytesIO(out.read_bytes()))
            self.assertIn("nplurals=1", translations.info().get("plural-forms", ""))
            self.assertEqual(translations.ngettext("%d file", "%d files", 2), "已选 %d 个文件")

    def test_build_mo_function_handles_header_and_plural_nul_separators(self) -> None:
        header = {"Language": "zh_CN", "Content-Type": "text/plain; charset=UTF-8", "Plural-Forms": "nplurals=1; plural=0;"}
        entries = [
            PoEntry(msgid="A", forms=["甲"]),
            PoEntry(msgid="B", forms=["乙"], msgctxt="ctx"),
            PoEntry(msgid="%d item", msgid_plural="%d items", forms=["%d 项"]),
        ]
        mo = build_mo(header, entries)
        self.assertEqual(mo[:4], b"\xde\x12\x04\x95")
        translations = pygettext.GNUTranslations(io.BytesIO(mo))
        self.assertEqual(translations.gettext("A"), "甲")
        self.assertEqual(translations._catalog.get("ctx\x04B"), "乙")
        self.assertEqual(translations.ngettext("%d item", "%d items", 9), "%d 项")


if __name__ == "__main__":
    unittest.main()
