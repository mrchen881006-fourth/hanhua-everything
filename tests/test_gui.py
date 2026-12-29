"""GUI 入口：无显示可测的流水线、路径规则、QA 文本、--self-check 与 headless 自检。"""

from __future__ import annotations

import contextlib
import gettext as pygettext
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua import __version__
from hanhua import gui as gui_module
from hanhua.errors import UsageError
from hanhua.gui import (
    FORMAT_LABELS,
    GUI_SELFCHECK_SCHEMA,
    GuiPipeline,
    base_stem,
    format_qa_report,
    main as gui_main,
    normalize_target,
    output_paths,
    run_self_check,
)
from hanhua.vendor import qm_converter as qmc

EX = _support.EXAMPLES


def run_gui_cli(*args: object) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = gui_main([str(arg) for arg in args])
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


class GuiHelperTests(unittest.TestCase):
    def test_base_stem_and_target_normalization(self) -> None:
        self.assertEqual(base_stem("app_en.ts"), "app_en")
        self.assertEqual(base_stem("zh-CN.worksheet.json"), "zh-CN")
        self.assertEqual(base_stem("en.tm.json"), "en")
        self.assertEqual(base_stem(Path("nested") / "messages_zh_CN.po"), "messages_zh_CN")
        self.assertEqual(normalize_target("zh_CN"), "zh-CN")
        self.assertEqual(normalize_target(""), "zh-CN")
        self.assertEqual(normalize_target(None), "zh-CN")
        self.assertEqual(normalize_target("en"), "en")

    def test_output_paths_for_all_formats(self) -> None:
        out = Path("out")
        qt = output_paths(Path("in/app_en.ts"), "qt", "zh-CN", out)
        self.assertEqual(qt["template"].name, "app_en.template.ts")
        self.assertEqual(qt["translated"].name, "app_en.zh-CN.ts")
        self.assertEqual(qt["compiled"].name, "app_en.zh-CN.qm")
        self.assertEqual(qt["qa"].name, "app_en.zh-CN.qa.json")
        self.assertEqual(qt["tm"].name, "app_en.tm.json")
        self.assertEqual(qt["apply_report"].name, "app_en.zh-CN.apply_report.json")

        js = output_paths(Path("in/en.json"), "json", "zh-CN", out)
        self.assertEqual(js["template"].name, "en.template.worksheet.json")
        self.assertEqual(js["translated"].name, "en.zh-CN.worksheet.json")
        self.assertEqual(js["compiled"].name, "en.zh-CN.json")

        po = output_paths(Path("in/app.pot"), "gettext", "zh_CN", out)
        self.assertEqual(po["template"].name, "app.template.po")
        self.assertEqual(po["translated"].name, "app.zh-CN.po")
        self.assertEqual(po["compiled"].name, "app.zh-CN.mo")

        # auto/别名按扩展名/别名解析
        auto_po = output_paths(Path("in/app.pot"), "auto", "zh-CN", out)
        self.assertEqual(auto_po, output_paths(Path("in/app.pot"), "gettext", "zh-CN", out))
        alias = output_paths(Path("in/app_en.ts"), "ts", "zh-CN", out)
        self.assertEqual(alias, qt)

    def test_format_labels_cover_dropdown(self) -> None:
        self.assertEqual(FORMAT_LABELS["auto"], "自动识别")
        self.assertIn("qt", FORMAT_LABELS)
        self.assertIn("json", FORMAT_LABELS)
        self.assertIn("gettext", FORMAT_LABELS)

    def test_format_qa_report_pass_and_fail(self) -> None:
        passed = {
            "summary": {
                "passed": True,
                "exit_code": 0,
                "total": 15,
                "translated": 15,
                "empty": 0,
                "partial": 0,
                "missing_in_target": 0,
                "errors": 0,
                "warnings": 0,
                "infos": 0,
                "cjk_ratio": 0.95,
            },
            "target_language": "zh-CN",
            "issues": [],
        }
        text = format_qa_report(passed)
        self.assertIn("QA 结果：通过", text)
        self.assertIn("条目 15", text)
        self.assertIn("没有发现问题", text)
        self.assertIn("95.0%", text)

        failed = {
            "summary": {
                "passed": False,
                "exit_code": 1,
                "total": 2,
                "translated": 0,
                "empty": 2,
                "partial": 0,
                "missing_in_target": 0,
                "errors": 2,
                "warnings": 1,
                "infos": 0,
                "cjk_ratio": 0.0,
            },
            "target_language": "zh-CN",
            "issues": [
                {"severity": "error", "code": "EMPTY_TRANSLATION", "message": "译文为空", "entry": "a", "context": "Main"},
                {"severity": "warning", "code": "UNTRANSLATED_SUSPECT", "message": "疑似未翻译", "entry": "b"},
            ],
            "_report_path": "out/app.zh-CN.qa.json",
        }
        text = format_qa_report(failed)
        self.assertIn("QA 结果：未通过", text)
        self.assertIn("[错误] EMPTY_TRANSLATION", text)
        self.assertIn("[警告] UNTRANSLATED_SUSPECT", text)
        self.assertIn("报告文件：out/app.zh-CN.qa.json", text)


class GuiPipelineTests(unittest.TestCase):
    def test_qt_pipeline_combines_tm_and_manual_translation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            pipeline = GuiPipeline(
                input_path=EX / "qt" / "app_en.ts",
                format="qt",
                target_language="zh-CN",
                output_dir=out_dir,
                translation_path=EX / "qt" / "legacy_zh_CN.ts",
            )
            extracted = pipeline.extract()
            self.assertEqual(extracted["entries"], 15)
            self.assertEqual(extracted["plural_entries"], 1)
            self.assertEqual(pipeline.paths["template"].name, "app_en.template.ts")
            self.assertTrue(pipeline.paths["template"].is_file())

            built = pipeline.build_tm()
            self.assertEqual(built["stats"]["conflicts"], 1)
            self.assertEqual(built["target_language"], "zh-CN")
            tm_path = Path(built["output"])
            self.assertEqual(tm_path.name, "app_en.tm.json")
            self.assertTrue(tm_path.is_file())

            # 同时使用 TM 与人工补齐的 manual 文件
            pipeline.tm_path = tm_path
            pipeline.translation_path = EX / "qt" / "manual_zh_CN.ts"
            applied = pipeline.apply()
            self.assertEqual(applied["summary"]["filled"], 15)
            self.assertEqual(applied["summary"]["still_empty"], 0)
            self.assertEqual(applied["summary"]["filled_via"]["translation"], 2)
            self.assertTrue(pipeline.paths["apply_report"].is_file())

            report = pipeline.qa()
            self.assertTrue(report["summary"]["passed"], report["issues"])
            self.assertEqual(report["summary"]["total"], 15)
            self.assertEqual(report["summary"]["errors"], 0)
            self.assertEqual(report["summary"]["warnings"], 0)
            self.assertTrue(pipeline.paths["qa"].is_file())
            self.assertEqual(json.loads(pipeline.paths["qa"].read_text(encoding="utf-8"))["summary"]["passed"], True)

            compiled = pipeline.compile()
            self.assertEqual(compiled["kind"], "qm")
            self.assertEqual(compiled["compiled"], 15)
            self.assertGreater(compiled["bytes_written"], 0)
            messages = qmc.parse_qm(pipeline.paths["compiled"].read_bytes())
            self.assertEqual(len(messages), 15)

    def test_json_pipeline_with_tm_and_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            pipeline = GuiPipeline(
                input_path=EX / "json" / "en.json",
                format="json",
                target_language="zh-CN",
                output_dir=out_dir,
                translation_path=EX / "json" / "legacy_zh-CN.json",
            )
            extracted = pipeline.extract()
            self.assertEqual(extracted["entries"], 12)
            self.assertTrue(pipeline.paths["template"].name.endswith(".template.worksheet.json"))

            built = pipeline.build_tm()
            self.assertEqual(built["stats"]["conflicts"], 1)
            self.assertEqual(built["target_language"], "zh-CN")
            self.assertEqual(json.loads(Path(built["output"]).read_text(encoding="utf-8"))["stats"]["conflicts"], 1)
            pipeline.tm_path = Path(built["output"])
            pipeline.translation_path = EX / "json" / "manual_zh-CN.json"

            applied = pipeline.apply()
            self.assertEqual(applied["summary"]["still_empty"], 0)
            self.assertEqual(applied["summary"]["filled"], 12)
            # 显式人工译文（manual）优先填入 Open 的两个键，因此合并应用后不再留下冲突；
            # 冲突本身记录在 TM 与应用报告中（见上）。

            report = pipeline.qa()
            self.assertTrue(report["summary"]["passed"], report["issues"])
            self.assertEqual(report["summary"]["total"], 12)
            self.assertEqual(report["summary"]["errors"], 0)

            compiled = pipeline.compile()
            self.assertEqual(compiled["kind"], "json")
            data = json.loads(pipeline.paths["compiled"].read_text(encoding="utf-8"))
            self.assertEqual(data["common"]["open"], "打开")
            self.assertEqual(data["status"]["open"], "营业中")
            self.assertEqual(data["welcome"], "欢迎你，{name}！你有 {count} 条新消息。")
            self.assertTrue(pipeline.paths["compiled"].name == "en.zh-CN.json")

    def test_gettext_pipeline_with_tm_and_manual_translation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            pipeline = GuiPipeline(
                input_path=EX / "gettext" / "app.pot",
                format="gettext",
                target_language="zh-CN",
                output_dir=out_dir,
                translation_path=EX / "gettext" / "legacy_zh_CN.po",
            )
            extracted = pipeline.extract()
            self.assertEqual(extracted["entries"], 10)
            built = pipeline.build_tm()
            self.assertEqual(built["stats"]["skipped_fuzzy"], 1)
            pipeline.tm_path = Path(built["output"])
            pipeline.translation_path = EX / "gettext" / "manual_zh_CN.po"

            applied = pipeline.apply()
            self.assertEqual(applied["summary"]["still_empty"], 0)
            self.assertEqual(applied["summary"]["filled"], 10)
            report = pipeline.qa()
            self.assertTrue(report["summary"]["passed"], report["issues"])
            self.assertEqual(report["summary"]["total"], 10)

            compiled = pipeline.compile()
            self.assertEqual(compiled["kind"], "mo")
            self.assertEqual(compiled["compiled"], 10)
            translations = pygettext.GNUTranslations(io.BytesIO(pipeline.paths["compiled"].read_bytes()))
            self.assertEqual(translations.gettext("Save"), "保存")
            self.assertEqual(translations.ngettext("You have %d new message", "You have %d new messages", 3), "你有 %d 条新消息")
            self.assertEqual(translations._catalog.get("menu\x04Open"), "打开")

    def test_pipeline_preconditions_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "out"
            with self.assertRaises(UsageError):
                GuiPipeline(input_path=root / "missing.ts", output_dir=out_dir)
            with self.assertRaises(UsageError):
                GuiPipeline(input_path=root, output_dir=out_dir)
            with self.assertRaises(UsageError):
                GuiPipeline(input_path=EX / "qt" / "app_en.ts", format="xlf", output_dir=out_dir)

            pipeline = GuiPipeline(
                input_path=EX / "qt" / "app_en.ts",
                format="auto",
                target_language="zh-CN",
                output_dir=out_dir,
                translation_path=EX / "qt" / "manual_zh_CN.ts",
            )
            self.assertEqual(pipeline.adapter.name, "qt")
            with self.assertRaises(UsageError) as ctx:
                pipeline.apply()
            self.assertIn("提取模板", str(ctx.exception))
            with self.assertRaises(UsageError) as ctx:
                pipeline.qa()
            self.assertIn("还没有可检查的译文", str(ctx.exception))
            with self.assertRaises(UsageError) as ctx:
                pipeline.compile()
            self.assertIn("还没有可编译的文件", str(ctx.exception))

            pipeline2 = GuiPipeline(input_path=EX / "qt" / "app_en.ts", output_dir=out_dir)
            with self.assertRaises(UsageError) as ctx:
                pipeline2.apply()
            self.assertIn("TM 文件或已有译文文件", str(ctx.exception))
            with self.assertRaises(UsageError) as ctx:
                pipeline2.build_tm()
            self.assertIn("已有译文", str(ctx.exception))

            # 模板存在但尚无译文时，QA 仍能产出报告（不通过），GUI 用来提示空译文。
            pipeline2.extract()
            report = pipeline2.qa()
            self.assertFalse(report["summary"]["passed"])
            self.assertGreater(report["summary"]["errors"], 0)
            self.assertTrue(pipeline2.paths["qa"].is_file())

    def test_nonexistent_tm_or_translation_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = GuiPipeline(
                input_path=EX / "qt" / "app_en.ts",
                target_language="zh-CN",
                output_dir=Path(tmp) / "out",
                tm_path=Path(tmp) / "missing-tm.json",
            )
            pipeline.extract()
            with self.assertRaises(UsageError) as ctx:
                pipeline.apply()
            self.assertIn("TM 文件不存在", str(ctx.exception))
            pipeline2 = GuiPipeline(
                input_path=EX / "qt" / "app_en.ts",
                target_language="zh-CN",
                output_dir=Path(tmp) / "out2",
                translation_path=Path(tmp) / "missing-zh.ts",
            )
            pipeline2.extract()
            with self.assertRaises(UsageError) as ctx:
                pipeline2.apply()
            self.assertIn("已有译文文件不存在", str(ctx.exception))


class GuiSelfCheckTests(unittest.TestCase):
    def test_headless_self_check_passes_all_formats(self) -> None:
        report = run_self_check(headless=True)
        self.assertEqual(report["schema"], GUI_SELFCHECK_SCHEMA)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["ui_mode"], "headless")
        self.assertFalse(report["ui_built"])
        self.assertEqual(report["version"], __version__)
        self.assertEqual(report["errors"], [])
        self.assertEqual(sorted(report["formats"]), ["gettext", "json", "qt"])
        for fmt, result in report["formats"].items():
            with self.subTest(fmt=fmt):
                self.assertTrue(result["passed"], result.get("error"))
                self.assertTrue(all(result["checks"].values()))
                self.assertTrue(result["checks"]["qa_passed"])
                self.assertTrue(result["checks"]["compile_exists"])
                self.assertEqual(result["qa"]["errors"], 0)
                self.assertGreater(result["compiled"]["bytes"], 0)
            # 不泄漏临时目录绝对路径到输出（输出只记录文件名）
            self.assertNotIn("hanhua-gui-selfcheck-", json.dumps(result, ensure_ascii=False))

    def test_cli_headless_self_check_and_output_file(self) -> None:
        code, out, err = run_gui_cli("--self-check", "--headless")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertEqual(report["ui_mode"], "headless")

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "gui-selfcheck.json"
            code, out, err = run_gui_cli("--self-check", "--headless", "--self-check-output", target)
            self.assertEqual(code, 0, err)
            saved = json.loads(target.read_text(encoding="utf-8"))
            self.assertTrue(saved["ok"])
            self.assertEqual(saved["schema"], GUI_SELFCHECK_SCHEMA)

    def test_cli_version_and_argument_errors(self) -> None:
        code, out, err = run_gui_cli("--version")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), f"hanhua-everything {__version__}")
        code, out, err = run_gui_cli("--headless")
        self.assertEqual(code, 2)
        self.assertIn("--self-check", err)
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run_gui_cli("--self-check", "--headless", "--self-check-output", tmp)
            self.assertEqual(code, 2)
            self.assertIn("--self-check-output", err)

    def test_tk_self_check_builds_widgets_and_runs_buttons(self) -> None:
        if gui_module.tk is None:
            self.skipTest(f"当前环境没有 Tkinter：{gui_module._TK_IMPORT_ERROR}")
        report = run_self_check(headless=False)
        if not report["ui_built"]:
            self.skipTest("当前环境无法创建 Tk 窗口（无显示环境）：" + "; ".join(report["errors"]))
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["ui_mode"], "tk")
        self.assertTrue(report["tk_version"])
        self.assertEqual(report["errors"], [])
        for fmt, result in report["formats"].items():
            with self.subTest(fmt=fmt):
                self.assertTrue(result["passed"], result.get("error"))
                self.assertTrue(result["checks"]["discovered"])
                self.assertTrue(result["checks"]["qa_widget_shows_passed"])
                self.assertTrue(result["checks"]["log_has_compile"])
                self.assertTrue(result["checks"]["compile_exists"])
        # 通过真实入口再验证一次隐藏窗口自检（含 --self-check-output，窗口程序无控制台时用）。
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "tk-selfcheck.json"
            code, out, err = run_gui_cli("--self-check", "--self-check-output", target)
            if code == 1 and not target.exists():
                self.skipTest("无法在当前环境创建 Tk 窗口")
            saved = json.loads(target.read_text(encoding="utf-8"))
            if not saved["ui_built"]:
                self.skipTest("无法在当前环境创建 Tk 窗口")
            self.assertEqual(code, 0, saved["errors"])
            self.assertTrue(saved["ok"])


if __name__ == "__main__":
    unittest.main()
