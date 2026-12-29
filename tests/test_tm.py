"""翻译记忆：规范化、精确/规范化匹配、上下文消歧、冲突记录、语料与合并。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.adapters import get_adapter
from hanhua.apply import apply_translations
from hanhua.corpus import load_corpus
from hanhua.errors import FormatError, HanhuaError, UsageError
from hanhua.model import Catalog, Unit
from hanhua.service import build_tm_from_inputs
from hanhua.tm import TMRow, TranslationMemory, normalize_text, rows_from_catalog

QT_EX = _support.EXAMPLES / "qt"
JSON_EX = _support.EXAMPLES / "json"
GT_EX = _support.EXAMPLES / "gettext"


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


class NormalizeTests(unittest.TestCase):
    def test_nfkc_and_whitespace(self) -> None:
        self.assertEqual(normalize_text("  Save\u00a0\u00a0changes\tnow\n"), "Save changes now")
        self.assertEqual(normalize_text("ＡＢＣ１２３"), "ABC123")
        self.assertEqual(normalize_text("e\u0301"), "é")
        self.assertEqual(normalize_text("a\u200bb\ufeffc"), "abc")
        self.assertEqual(normalize_text("line1\r\nline2\rline3"), "line1 line2 line3")

    def test_casefold_optional(self) -> None:
        self.assertEqual(normalize_text("Save Changes"), "Save Changes")
        self.assertNotEqual(normalize_text("Save"), normalize_text("save"))
        self.assertEqual(normalize_text("Save", ignore_case=True), normalize_text("save", ignore_case=True))


class TmBuildTests(unittest.TestCase):
    def test_build_from_qt_legacy_and_serialization(self) -> None:
        tm, stats = build_tm_from_inputs([QT_EX / "legacy_zh_CN.ts"])
        self.assertEqual(tm.target_language, "zh-CN")
        self.assertEqual((stats["entries"], stats["occurrences"], stats["conflicts"]), (12, 13, 1))
        data = tm.to_dict()
        self.assertEqual(data["schema"], "hanhua.tm/1")
        self.assertEqual(data["target_language"], "zh-CN")
        self.assertEqual(data["stats"], {"entries": 12, "occurrences": 13, "conflicts": 1})
        self.assertIn("created_at", data)
        conflict = data["conflicts"][0]
        self.assertEqual((conflict["source"], conflict["plural"]), ("Light", False))
        self.assertEqual(
            {(variant["context"], tuple(variant["forms"])) for variant in conflict["variants"]},
            {("SettingsPage", ("浅色",)), ("FontPage", ("细体",))},
        )
        light = [entry for entry in data["entries"] if entry["source"] == "Light"][0]
        self.assertTrue(light["conflict"])
        self.assertEqual(light["count"], 2)
        # 变体按 (context, forms) 排序：FontPage 在 SettingsPage 之前。
        self.assertEqual(light["forms"], [["细体"], ["浅色"]])

        with tempfile.TemporaryDirectory() as tmp:
            path = tm.save(Path(tmp) / "tm.json")
            loaded = TranslationMemory.load(path)
            self.assertEqual(loaded.target_language, "zh-CN")
            self.assertEqual(loaded.to_dict()["entries"], data["entries"])
            self.assertEqual(loaded.to_dict()["conflicts"], data["conflicts"])
            self.assertEqual(loaded.stats, {"entries": 12, "occurrences": 13, "conflicts": 1})

    def test_rows_from_catalog_skips_incomplete_and_fuzzy(self) -> None:
        catalog = Catalog(
            format="gettext",
            units=[
                Unit(uid="1", key="done", source="Done", forms=["完成"]),
                Unit(uid="2", key="empty", source="Empty", forms=[""]),
                Unit(uid="3", key="fuzzy", source="Fuzzy", forms=["模糊"], extra={"fuzzy": True}),
                Unit(uid="4", key="plural", source="One", plural=True, plural_source="Many", forms=["一", "多"]),
                Unit(uid="5", key="partial", source="P", plural=True, forms=["一", ""]),
                Unit(uid="6", key="nosource", source="", forms=["x"]),
            ],
        )
        rows, stats = rows_from_catalog(catalog)
        self.assertEqual([(row.source, row.forms) for row in rows], [("Done", ("完成",)), ("One", ("一", "多"))])
        self.assertEqual(stats, {"skipped_empty": 2, "skipped_fuzzy": 1, "skipped_empty_source": 1})

    def test_tm_load_rejects_other_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FormatError) as ctx:
                TranslationMemory.load(JSON_EX / "legacy_zh-CN.json")
            self.assertIn("hanhua.tm/1", str(ctx.exception))
            with self.assertRaises(HanhuaError) as ctx2:
                TranslationMemory.load(root / "missing.json")
            self.assertIn("找不到", str(ctx2.exception))
            bad = root / "bad.json"
            bad.write_text(json.dumps({"schema": "hanhua.tm/1", "entries": [{"source": "A"}]}), encoding="utf-8")
            with self.assertRaises(FormatError) as ctx3:
                TranslationMemory.load(bad)
            self.assertIn("variants", str(ctx3.exception))


class TmLookupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tm = TranslationMemory.from_rows(
            [
                TMRow("Save", ("保存",), context="MainWindow"),
                TMRow("Light", ("浅色",), context="SettingsPage"),
                TMRow("Light", ("细体",), context="FontPage"),
                TMRow("Open", ("打开",), context="FileMenu"),
                TMRow("Open", ("营业中",), context="StatusPage"),
                TMRow("Unique", ("唯一",), context="Somewhere"),
                TMRow("%n file(s) selected", ("已选择 %n 个文件",), plural=True, context="StatusBar"),
                TMRow("One file", ("一个文件",), plural=True, plural_source="%d files", context="GettextDemo"),
                TMRow("Save changes", ("保存更改",)),
            ],
            target_language="zh-CN",
        )

    def test_exact_and_normalized_modes(self) -> None:
        result = self.tm.lookup(source="Save", context="MainWindow")
        self.assertEqual((result.status, result.match_type, result.forms, result.context_matched), ("match", "exact", ("保存",), True))
        spaced = self.tm.lookup(source="  Save\u00a0\u00a0changes ", context="")
        self.assertEqual((spaced.status, spaced.match_type, spaced.forms), ("match", "normalized", ("保存更改",)))
        exact_only = self.tm.lookup(source="  Save\u00a0\u00a0changes ", mode="exact")
        self.assertEqual(exact_only.status, "none")
        normalized_only = self.tm.lookup(source="Save", mode="normalized", context="MainWindow")
        self.assertEqual((normalized_only.status, normalized_only.match_type), ("match", "normalized"))
        self.assertEqual(self.tm.lookup(source="Not there").status, "none")
        self.assertEqual(self.tm.lookup(source="Save", mode="exact").forms, ("保存",))

    def test_case_sensitivity_and_ignore_case(self) -> None:
        tm = TranslationMemory.from_rows([TMRow("Save", ("保存",))])
        self.assertEqual(tm.lookup(source="save").status, "none")
        # 规范化匹配忽略大小写时，源文 "SAVE" 可命中 "Save"。
        hit = tm.lookup(source="SAVE", ignore_case=True)
        self.assertEqual((hit.status, hit.match_type, hit.forms), ("match", "normalized", ("保存",)))
        self.assertEqual(tm.lookup(source="save", mode="normalized", ignore_case=True).status, "match")

    def test_context_preference_fallback_and_conflicts(self) -> None:
        exact_ctx = self.tm.lookup(source="Light", context="FontPage")
        self.assertEqual((exact_ctx.status, exact_ctx.forms, exact_ctx.context_matched), ("match", ("细体",), True))
        unique_fallback = self.tm.lookup(source="Unique", context="UnknownContext")
        self.assertEqual((unique_fallback.status, unique_fallback.forms, unique_fallback.context_matched), ("match", ("唯一",), False))
        no_context_conflict = self.tm.lookup(source="Light")
        self.assertEqual(no_context_conflict.status, "conflict")
        self.assertEqual(len(no_context_conflict.variants), 2)
        wrong_context_conflict = self.tm.lookup(source="Light", context="Elsewhere")
        self.assertEqual(wrong_context_conflict.status, "conflict")
        self.assertIn("没有上下文", wrong_context_conflict.message)

    def test_plural_shape_is_part_of_identity(self) -> None:
        hit = self.tm.lookup(source="%n file(s) selected", plural=True, context="StatusBar")
        self.assertEqual((hit.status, hit.forms), ("match", ("已选择 %n 个文件",)))
        # 单数模板不会匹配复数条目，反之亦然。
        self.assertEqual(self.tm.lookup(source="%n file(s) selected", plural=False).status, "none")
        self.assertEqual(self.tm.lookup(source="One file", plural=False).status, "none")
        gettext_hit = self.tm.lookup(source="One file", plural=True, plural_source="%d files", context="GettextDemo")
        self.assertEqual((gettext_hit.status, gettext_hit.forms), ("match", ("一个文件",)))
        # plural_source 不同则不算同一复数条目。
        self.assertEqual(self.tm.lookup(source="One file", plural=True, plural_source="%d files!", context="GettextDemo").status, "none")

    def test_same_context_different_translations_is_conflict(self) -> None:
        tm = TranslationMemory.from_rows([TMRow("Open", ("打开",), context="C"), TMRow("Open", ("开启",), context="C")])
        result = tm.lookup(source="Open", context="C")
        self.assertEqual(result.status, "conflict")
        self.assertEqual(tm.stats["conflicts"], 1)

    def test_merge_combines_variants_and_rejects_incompatible_targets(self) -> None:
        other = TranslationMemory.from_rows([TMRow("Open", ("开启",), context="OtherPage")], target_language="zh-CN")
        merged = TranslationMemory.merge([self.tm, other])
        self.assertEqual(merged.lookup(source="Open", context="OtherPage").forms, ("开启",))
        self.assertEqual(merged.lookup(source="Open", context="FileMenu").forms, ("打开",))
        self.assertEqual(merged.lookup(source="Open").status, "conflict")
        english = TranslationMemory.from_rows([TMRow("Save", ("Save",))], target_language="en")
        with self.assertRaises(UsageError) as ctx:
            TranslationMemory.merge([self.tm, english])
        self.assertIn("目标语言不一致", str(ctx.exception))


class TmApplyEdgeTests(unittest.TestCase):
    def test_form_count_mismatch_does_not_fill(self) -> None:
        tm = TranslationMemory.from_rows(
            [
                TMRow(
                    "%n file(s) selected",
                    ("выбран %n файл", "выбрано %n файла", "выбрано %n файлов"),
                    plural=True,
                    context="StatusBar",
                )
            ],
            target_language="zh-CN",
        )
        with tempfile.TemporaryDirectory() as tmp:
            template = Path(tmp) / "template.ts"
            get_adapter("qt").extract(QT_EX / "app_en.ts", template, target_language="zh_CN")
            outcome = apply_translations(get_adapter("qt").load(template), tms=[tm])
            summary = outcome.report["summary"]
            self.assertEqual(summary["filled"], 0)
            self.assertEqual(summary["form_mismatch"], 1)
            self.assertEqual(summary["still_empty"], 15)
            self.assertTrue(any("TM 中" in warning and "槽位" in warning for warning in outcome.report["warnings"]))
            plural_unit = [unit for unit in outcome.catalog.units if unit.plural][0]
            self.assertTrue(plural_unit.is_empty())

    def test_match_mode_and_ignore_case_control_fill(self) -> None:
        tm = TranslationMemory.from_rows([TMRow("Save   changes", ("保存更改",))], target_language="zh-CN")
        catalog = Catalog(
            format="json",
            target_language="zh-CN",
            units=[Unit(uid="save", key="save", source="save changes", forms=[""])],
            meta={"style": "flat"},
        )
        # 默认 auto：规范化可命中（空白折叠 + 不区分大小写未开启 → 大小写不同不命中）。
        self.assertEqual(apply_translations(catalog, tms=[tm]).report["summary"]["filled"], 0)
        # --ignore-case：规范化后大小写不敏感，命中。
        hit = apply_translations(catalog, tms=[tm], ignore_case=True)
        self.assertEqual(hit.report["summary"]["filled"], 1)
        self.assertEqual(hit.catalog.units[0].forms, ["保存更改"])
        self.assertEqual(hit.report["items"][0]["match"], "normalized")
        # 仅 exact：不进行规范化 → 不命中。
        self.assertEqual(apply_translations(catalog, tms=[tm], ignore_case=True, match_mode="exact").report["summary"]["filled"], 0)

    def test_target_language_mismatch_raises(self) -> None:
        tm = TranslationMemory.from_rows([TMRow("Save", ("Save",))], target_language="en")
        catalog = Catalog(format="json", target_language="zh-CN", units=[Unit(uid="save", key="save", source="Save", forms=[""])])
        with self.assertRaises(UsageError) as ctx:
            apply_translations(catalog, tms=[tm])
        self.assertIn("目标语言", str(ctx.exception))
        self.assertIn("en", str(ctx.exception))


class TmMixedSourcesAndCorpusTests(unittest.TestCase):
    def test_mixed_ts_po_and_corpus(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            corpus = write(
                Path(tmp) / "extra.jsonl",
                '{"source": "Cancel", "target": "取消", "context": "Dialog"}\n\n{"source": "Blank", "target": "   "}\n',
            )
            tm, stats = build_tm_from_inputs([QT_EX / "legacy_zh_CN.ts", GT_EX / "legacy_zh_CN.po"], [corpus])
            self.assertEqual(stats["entries"], 16)
            self.assertEqual(stats["occurrences"], 21)
            self.assertEqual(stats["conflicts"], 2)
            self.assertEqual((stats["skipped_fuzzy"], stats["skipped_empty"], stats["corpus_rows"], stats["corpus_skipped_empty"]), (1, 0, 2, 1))
            self.assertEqual(tm.target_language, "zh-CN")
            open_conflict = [entry for entry in tm.to_dict()["conflicts"] if entry["source"] == "Open"][0]
            self.assertEqual({variant["context"] for variant in open_conflict["variants"]}, {"FileMenu", "menu", "status"})
            self.assertEqual(tm.lookup(source="Cancel", context="Dialog").forms, ("取消",))

    def test_incompatible_target_languages_in_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            en = write(root / "en.po", 'msgid ""\nmsgstr ""\n"Language: en\\n"\n"Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "Save"\nmsgstr "Save"\n')
            zh = write(root / "zh.po", 'msgid ""\nmsgstr ""\n"Language: zh_CN\\n"\n"Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "Save"\nmsgstr "保存"\n')
            with self.assertRaises(UsageError) as ctx:
                build_tm_from_inputs([en, zh])
            self.assertIn("目标语言不一致", str(ctx.exception))
            with self.assertRaises(UsageError) as ctx2:
                build_tm_from_inputs([zh], target_language="en")
            self.assertIn("--target-language", str(ctx2.exception))
            with self.assertRaises(UsageError):
                build_tm_from_inputs([])

    def test_corpus_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows, stats = load_corpus(write(root / "a.jsonl", '{"source": "A", "target": "甲"}\n{"source": "B", "target": "乙", "context": "ctx"}\n'))
            self.assertEqual([(row.source, row.forms, row.context) for row in rows], [("A", ("甲",), ""), ("B", ("乙",), "ctx")])
            self.assertEqual(stats, {"total_rows": 2, "skipped_empty": 0})

            array = root / "b.json"
            array.write_text(json.dumps({"entries": [{"source": "A", "target": "甲"}, {"source": "%d file", "forms": ["%d 个文件"], "plural": True}, {"source": "Skip", "target": ""}]}, ensure_ascii=False), encoding="utf-8")
            rows, stats = load_corpus(array)
            self.assertEqual([(row.source, row.forms, row.plural) for row in rows], [("A", ("甲",), False), ("%d file", ("%d 个文件",), True)])
            self.assertEqual(stats, {"total_rows": 3, "skipped_empty": 1})

            tsv = write(root / "c.tsv", "source\ttarget\tcontext\tplural_source\tplural\nA\t甲\t\t\t\nOpen\t打开\tmenu\t\t\n%n items\t%n 项\t\t\tfalse\n")
            rows, stats = load_corpus(tsv)
            self.assertEqual([(row.source, row.forms, row.context, row.plural) for row in rows], [("A", ("甲",), "", False), ("Open", ("打开",), "menu", False), ("%n items", ("%n 项",), "", False)])
            self.assertEqual(stats["total_rows"], 3)

            forms_tsv = write(root / "d.tsv", 'source\ttarget\tforms\nOne\t\t["一", "多"]\n')
            rows, _ = load_corpus(forms_tsv)
            self.assertEqual((rows[0].forms, rows[0].plural), (("一", "多"), True))

            with self.assertRaises(UsageError):
                load_corpus(root / "missing.jsonl")
            with self.assertRaises(UsageError) as ctx:
                load_corpus(write(root / "bad.csv", "source,target\nA,B\n"))
            self.assertIn(".tsv", str(ctx.exception))

    def test_corpus_errors_are_actionable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = {
                "bad_json": ("x.jsonl", '{"source": "A", "target": "甲"}\n{not json}\n', "第 2 行"),
                "no_source": ("x2.jsonl", '{"target": "甲"}\n', "source"),
                "no_target": ("x3.jsonl", '{"source": "A"}\n', "缺少译文"),
                "both": ("x4.jsonl", '{"source": "A", "target": "甲", "forms": ["甲"]}\n', "同时给出"),
                "bad_plural": ("x5.json", '[{"source": "A", "target": "甲", "plural": "yes"}]', "true/false"),
                "tm_schema": ("x6.json", '{"schema": "hanhua.tm/1", "entries": []}', "--tm"),
                "bad_tsv_header": ("x7.tsv", "a\tb\nA\t甲\n", "source"),
            }
            for name, (filename, text, expected) in cases.items():
                with self.subTest(name=name):
                    path = write(root / filename, text)
                    with self.assertRaises(FormatError) as ctx:
                        load_corpus(path)
                    self.assertIn(expected, str(ctx.exception))
                    self.assertIn(filename, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
