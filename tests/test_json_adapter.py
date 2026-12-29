"""JSON i18n 适配器：嵌套键/点路径、工作表、编译缺键策略、配对 QA。"""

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
from hanhua.errors import FormatError, UsageError
from hanhua.model import WORKSHEET_SCHEMA, Catalog, Unit
from hanhua.service import build_tm_from_inputs, run_qa_files

EX = _support.EXAMPLES / "json"
ADAPTER = get_adapter("json")


def write_json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


class JsonExtractLoadTests(unittest.TestCase):
    def test_extract_nested_example_to_worksheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "template.json"
            result = ADAPTER.extract(EX / "en.json", out, target_language="zh-CN", source_language="en")
            self.assertEqual((result.entries, result.plural_entries), (12, 0))
            sheet = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(sheet["schema"], WORKSHEET_SCHEMA)
            self.assertEqual((sheet["format"], sheet["style"]), ("json", "nested"))
            self.assertEqual((sheet["source_language"], sheet["target_language"]), ("en", "zh-CN"))
            keys = [entry["key"] for entry in sheet["entries"]]
            self.assertEqual(
                keys,
                [
                    "app.name", "app.tagline", "menu.file", "menu.settings",
                    "common.open", "common.save", "common.cancel", "status.open",
                    "welcome", "help", "promo", "items",
                ],
            )
            self.assertTrue(all(entry["translation"] == "" for entry in sheet["entries"]))
            self.assertEqual(sheet["entries"][0]["source"], "Hanhua Demo")

            catalog = ADAPTER.load(out)
            self.assertEqual(catalog.target_language, "zh-CN")
            self.assertEqual(catalog.source_language, "en")
            self.assertEqual(catalog.meta["style"], "nested")
            self.assertEqual(len(catalog.units), 12)
            self.assertEqual(catalog.units[0].key, "app.name")
            self.assertTrue(all(unit.is_empty() for unit in catalog.units))

    def test_flat_source_detected_and_roundtrips_flat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = write_json(root / "en.json", {"app.title": "Hanhua", "app.save": "Save", "plain": "Plain"})
            out = root / "template.json"
            ADAPTER.extract(src, out, target_language="zh-CN")
            sheet = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(sheet["style"], "flat")
            self.assertEqual([entry["key"] for entry in sheet["entries"]], ["app.title", "app.save", "plain"])
            catalog = ADAPTER.load(out)
            self.assertEqual(catalog.meta["style"], "flat")
            for unit in catalog.units:
                unit.forms = ["译:" + unit.source]
            compiled = ADAPTER.compile(catalog, root / "zh-CN.json")
            self.assertEqual(compiled.kind, "json")
            output = json.loads((root / "zh-CN.json").read_text(encoding="utf-8"))
            self.assertEqual(output, {"app.title": "译:Hanhua", "app.save": "译:Save", "plain": "译:Plain"})
            self.assertNotIn("schema", output)

    def test_empty_object_contributes_no_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = write_json(root / "en.json", {"meta": {}, "title": "T", "nested": {"empty": {}}})
            result = ADAPTER.extract(src, root / "tpl.json", target_language="zh-CN")
            self.assertEqual(result.entries, 1)

    def test_load_native_json_as_template_is_actionable(self) -> None:
        with self.assertRaises(FormatError) as ctx:
            ADAPTER.load(EX / "en.json")
        message = str(ctx.exception)
        self.assertIn("原生 JSON", message)
        self.assertIn("工作表", message)
        self.assertIn("--translation", message)

    def test_overlay_native_keeps_empty_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_json(Path(tmp) / "zh-CN.json", {"a": "", "b": "乙", "c": "丙"})
            overlay = ADAPTER.load_overlay(path)
            self.assertEqual(set(overlay.units), {"a", "b", "c"})
            self.assertEqual(overlay.units["a"].forms, [""])
            self.assertEqual(overlay.units["b"].forms, ["乙"])
            self.assertEqual(overlay.units["b"].source, "")

    def test_worksheet_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = {
                "duplicate": {
                    "schema": WORKSHEET_SCHEMA, "style": "nested",
                    "entries": [
                        {"key": "a", "source": "A", "translation": ""},
                        {"key": "a", "source": "A2", "translation": ""},
                    ],
                },
                "bad_key": {
                    "schema": WORKSHEET_SCHEMA, "style": "nested",
                    "entries": [{"key": "a..b", "source": "A", "translation": ""}],
                },
                "non_string": {
                    "schema": WORKSHEET_SCHEMA, "style": "nested",
                    "entries": [{"key": "a", "source": "A", "translation": 3}],
                },
                "missing_entries": {"schema": WORKSHEET_SCHEMA, "style": "nested"},
                "bad_schema": {"schema": "something-else", "entries": []},
            }
            for name, payload in cases.items():
                with self.subTest(name=name):
                    path = write_json(root / f"{name}.json", payload)
                    with self.assertRaises(FormatError) as ctx:
                        ADAPTER.load(path)
                    self.assertIn(str(path), str(ctx.exception))

    def test_source_structure_errors_are_actionable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = {
                "dotted_nested_key": ({"app": {"a.b": "x"}}, "点号"),
                "array": ({"list": ["a", "b"]}, "数组"),
                "number": ({"count": 3}, "数字"),
                "boolean": ({"ok": True}, "布尔值"),
                "top_level_list": (["a", "b"], "顶层必须是对象"),
            }
            for name, (payload, expected) in cases.items():
                with self.subTest(name=name):
                    src = write_json(root / f"{name}.json", payload)
                    with self.assertRaises(FormatError) as ctx:
                        ADAPTER.load_source(src)
                    message = str(ctx.exception)
                    self.assertIn(expected, message)
                    self.assertIn(str(src), message)


class JsonCompileTests(unittest.TestCase):
    def _worksheet(self, root: Path, entries: list[tuple[str, str, str]]) -> Path:
        payload = {
            "schema": WORKSHEET_SCHEMA,
            "format": "json",
            "source_language": "en",
            "target_language": "zh-CN",
            "style": "nested",
            "entries": [{"key": key, "source": source, "translation": translation} for key, source, translation in entries],
        }
        return write_json(root / "sheet.json", payload)

    def test_missing_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sheet = self._worksheet(root, [("app.title", "Hanhua Demo", "汉化演示"), ("app.subtitle", "Subtitle", "")])
            catalog = ADAPTER.load(sheet)
            fallback = ADAPTER.compile(catalog, root / "fallback.json")
            self.assertEqual((fallback.compiled, fallback.fallback_source, fallback.omitted), (2, 1, 0))
            output = json.loads((root / "fallback.json").read_text(encoding="utf-8"))
            self.assertEqual(output, {"app": {"title": "汉化演示", "subtitle": "Subtitle"}})

            empty = ADAPTER.compile(catalog, root / "empty.json", missing="empty")
            self.assertEqual((empty.compiled, empty.fallback_source, empty.omitted), (2, 0, 0))
            self.assertEqual(json.loads((root / "empty.json").read_text(encoding="utf-8")), {"app": {"title": "汉化演示", "subtitle": ""}})

            omitted = ADAPTER.compile(catalog, root / "omitted.json", missing="omit")
            self.assertEqual((omitted.compiled, omitted.omitted), (1, 1))
            self.assertEqual(json.loads((root / "omitted.json").read_text(encoding="utf-8")), {"app": {"title": "汉化演示"}})

    def test_key_conflict_in_nested_mode_and_flat_escape_hatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sheet = self._worksheet(root, [("a", "A", "甲"), ("a.b", "B", "乙")])
            catalog = ADAPTER.load(sheet)
            with self.assertRaises(FormatError) as ctx:
                ADAPTER.compile(catalog, root / "bad.json")
            message = str(ctx.exception)
            self.assertIn("键冲突", message)
            self.assertIn("--style flat", message)
            self.assertFalse((root / "bad.json").exists())
            flat = ADAPTER.compile(catalog, root / "flat.json", style="flat")
            self.assertEqual(flat.compiled, 2)
            self.assertEqual(json.loads((root / "flat.json").read_text(encoding="utf-8")), {"a": "甲", "a.b": "乙"})

    def test_nested_tree_is_built_with_stable_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sheet = self._worksheet(
                root,
                [
                    ("a.b.c", "C", "丙"),
                    ("a.b.d", "D", "丁"),
                    ("a.e", "E", "戊"),
                    ("f", "F", "己"),
                ],
            )
            catalog = ADAPTER.load(sheet)
            ADAPTER.compile(catalog, root / "out.json")
            output = json.loads((root / "out.json").read_text(encoding="utf-8"))
            self.assertEqual(
                output,
                {"a": {"b": {"c": "丙", "d": "丁"}, "e": "戊"}, "f": "己"},
            )
            flat = ADAPTER.compile(catalog, root / "flat.json", style="flat")
            self.assertEqual(flat.compiled, 4)
            self.assertEqual(set(json.loads((root / "flat.json").read_text(encoding="utf-8"))), {"a.b.c", "a.b.d", "a.e", "f"})

    def test_unknown_options_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sheet = self._worksheet(root, [("a", "A", "甲")])
            with self.assertRaises(UsageError):
                ADAPTER.compile(ADAPTER.load(sheet), root / "x.json", style="weird")
            with self.assertRaises(UsageError):
                ADAPTER.compile(ADAPTER.load(sheet), root / "x.json", missing="weird")


class JsonWorkflowTests(unittest.TestCase):
    def test_tm_build_pair_orientation_and_apply_conflict(self) -> None:
        # 约定写法：--input 已有译文、--source 源文。
        tm, stats = build_tm_from_inputs([EX / "legacy_zh-CN.json"], source_path=EX / "en.json")
        self.assertEqual(tm.target_language, "zh-CN")
        self.assertEqual((stats["entries"], stats["occurrences"], stats["conflicts"]), (9, 10, 1))
        self.assertEqual(tm.to_dict()["conflicts"][0]["source"], "Open")

        # 接入指南写法：--input 源文、--source 已有译文；按文件名语言自动识别方向，结果一致。
        tm2, stats2 = build_tm_from_inputs([EX / "en.json"], source_path=EX / "legacy_zh-CN.json")
        self.assertEqual(stats2["entries"], 9)
        self.assertEqual(stats2["conflicts"], 1)
        self.assertEqual(tm2.to_dict()["entries"], tm.to_dict()["entries"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template_path = root / "template.worksheet.json"
            ADAPTER.extract(EX / "en.json", template_path, target_language="zh-CN", source_language="en")
            outcome = apply_translations(ADAPTER.load(template_path), tms=[tm])
            summary = outcome.report["summary"]
            self.assertEqual(summary["filled"], 8)
            self.assertEqual(summary["conflicts"], 2)
            self.assertEqual(summary["still_empty"], 4)
            self.assertEqual(summary["no_match"], 2)
            reasons = {(item["key"], item["reason"]) for item in outcome.report["items"] if item["action"] == "unfilled"}
            self.assertEqual(
                reasons,
                {("common.open", "conflict"), ("status.open", "conflict"), ("promo", "no_match"), ("items", "no_match")},
            )
            self.assertEqual(len(outcome.report["conflicts"]), 2)
            self.assertEqual({conflict["key"] for conflict in outcome.report["conflicts"]}, {"common.open", "status.open"})

            # 人工译文按 key 补入，覆盖两个歧义键与新文案。
            overlay = ADAPTER.load_overlay(EX / "manual_zh-CN.json")
            filled = apply_translations(outcome.catalog, overlays=[overlay])
            self.assertEqual(filled.report["summary"]["filled"], 4)
            self.assertEqual(filled.report["summary"]["still_empty"], 0)
            self.assertTrue(all(unit.is_complete() for unit in filled.catalog.units))

            sheet_out = root / "zh-CN.worksheet.json"
            ADAPTER.write(filled.catalog, sheet_out)
            compiled = ADAPTER.compile(ADAPTER.load(sheet_out), root / "zh-CN.json")
            self.assertEqual((compiled.compiled, compiled.fallback_source), (12, 0))
            output = json.loads((root / "zh-CN.json").read_text(encoding="utf-8"))
            self.assertEqual(output["common"]["open"], "打开")
            self.assertEqual(output["status"]["open"], "营业中")
            self.assertEqual(output["promo"], "立即升级仅需 $1，立省 {percent}%")
            self.assertEqual(output["items"], "购物车中有 {{count}} 件商品")

            # 工作表做 QA：全部通过。
            qa = run_qa_files(ADAPTER, sheet_out)
            self.assertEqual((qa["summary"]["errors"], qa["summary"]["warnings"]), (0, 0))
            self.assertTrue(qa["summary"]["passed"])

    def test_qa_native_pair_missing_extra_and_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = write_json(root / "en.json", {"app": {"title": "Hello", "save": "Save"}, "bye": "Bye %s", "empty": "Empty"})
            target = write_json(
                root / "zh-CN.json",
                {"app": {"title": "你好"}, "bye": "再见 %s", "extra": "多余", "empty": ""},
            )
            report = run_qa_files(ADAPTER, target, source_path=source)
            codes = [(issue["code"], issue["entry"], issue["severity"]) for issue in report["issues"]]
            self.assertIn(("MISSING_IN_TARGET", "app.save", "error"), codes)
            self.assertIn(("EXTRA_TARGET_ENTRY", "extra", "warning"), codes)
            self.assertIn(("EMPTY_TRANSLATION", "empty", "error"), codes)
            summary = report["summary"]
            self.assertEqual((summary["errors"], summary["warnings"]), (2, 1))
            self.assertEqual((summary["missing_in_target"], summary["extra_target_entries"]), (1, 1))
            self.assertEqual((summary["total"], summary["translated"], summary["empty"]), (4, 2, 1))
            self.assertEqual(summary["exit_code"], 1)
            self.assertFalse(summary["passed"])

    def test_qa_native_pair_pass_and_target_language_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = write_json(root / "en.json", {"title": "Hanhua Demo", "welcome": "Welcome, {name}!"})
            target = write_json(root / "zh-CN.json", {"title": "汉化演示", "welcome": "欢迎你，{name}！"})
            report = run_qa_files(ADAPTER, target, source_path=source)
            self.assertEqual(report["issues"], [])
            self.assertEqual(report["target_language"], "zh-CN")
            self.assertTrue(report["summary"]["passed"])
            self.assertEqual(report["summary"]["total"], 2)

            # 单文件模式直接给原生 JSON：无法取得源文，应给出可操作错误。
            with self.assertRaises(UsageError) as ctx:
                run_qa_files(ADAPTER, target)
            self.assertIn("--source", str(ctx.exception))
            self.assertIn("工作表", str(ctx.exception))

    def test_qa_worksheet_with_source_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template = root / "template.json"
            ADAPTER.extract(EX / "en.json", template, target_language="zh-CN")
            # 用工作表作为源（只有 source 有意义）+ 已填写的工作表作为目标。
            catalog = ADAPTER.load(template)
            translations = {
                "app.name": "汉化演示", "app.tagline": "一次翻译，处处复用",
                "menu.file": "文件", "menu.settings": "设置",
                "common.open": "打开", "common.save": "保存", "common.cancel": "取消",
                "status.open": "营业中",
                "welcome": "欢迎你，{name}！你有 {count} 条新消息。",
                "help": '详情请阅读<a href="docs">文档</a>。',
                "promo": "立即升级仅需 $1，立省 {percent}%",
                "items": "购物车中有 {{count}} 件商品",
            }
            for unit in catalog.units:
                unit.forms = [translations[unit.key]]
            target = root / "zh-CN.worksheet.json"
            ADAPTER.write(catalog, target)
            report = run_qa_files(ADAPTER, target, source_path=template)
            self.assertEqual(report["issues"], [])
            self.assertTrue(report["summary"]["passed"])
            # 去掉一条 → MISSING_IN_TARGET。
            catalog.units = [unit for unit in catalog.units if unit.key != "promo"]
            ADAPTER.write(catalog, target)
            report2 = run_qa_files(ADAPTER, target, source_path=template)
            self.assertIn(("MISSING_IN_TARGET", "promo"), [(issue["code"], issue["entry"]) for issue in report2["issues"]])
            self.assertEqual(report2["summary"]["errors"], 1)


if __name__ == "__main__":
    unittest.main()
