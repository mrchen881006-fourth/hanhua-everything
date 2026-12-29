"""CLI 端到端：命令/帮助、三格式流水线、QA 退出码、防覆盖保护、真实入口。"""

from __future__ import annotations

import contextlib
import gettext as pygettext
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.cli import main
from hanhua.vendor import qm_converter as qmc

EX = _support.EXAMPLES
ROOT = _support.ROOT
SRC = _support.SRC


def run_cli(*args: object) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(arg) for arg in args])
        except SystemExit as exc:  # argparse 用法错误/--help
            code = int(exc.code) if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def write_ts(path: Path, messages: list[qmc.Message], language: str = "zh_CN") -> Path:
    return write(path, qmc.messages_to_ts(messages, language=language, source_language="en"))


class HelpAndDoctorTests(unittest.TestCase):
    def test_top_level_help_and_version(self) -> None:
        code, out, err = run_cli("--help")
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        for command in ("doctor", "discover", "extract", "apply", "tm", "compile", "qa"):
            self.assertIn(command, out)
        self.assertIn("不是自动翻译器", out)
        self.assertIn("extract → (tm build → tm apply / apply) → qa → compile", out)
        code, out, _ = run_cli("--version")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "hanhua-everything 2.0.0")

    def test_subcommand_help(self) -> None:
        expectations = {
            "extract": ["--target-language", "--output", "--source-language"],
            "apply": ["--template", "--tm", "--translation", "--overwrite", "--report"],
            "compile": ["--style", "--missing", "--output"],
            "qa": ["--source", "--target", "--min-cjk-ratio", "--allow-empty", "--fail-on", "--placeholder-families"],
            "doctor": ["--json"],
        }
        for command, needles in expectations.items():
            with self.subTest(command=command):
                code, out, _ = run_cli(command, "--help")
                self.assertEqual(code, 0, command)
                for needle in needles:
                    self.assertIn(needle, out, f"{command} --help 缺少 {needle}")
        code, out, _ = run_cli("tm", "--help")
        self.assertEqual(code, 0)
        self.assertIn("build", out)
        self.assertIn("apply", out)
        code, out, _ = run_cli("tm", "build", "--help")
        self.assertEqual(code, 0)
        for needle in ("--input", "--corpus", "--source", "--format", "--target-language"):
            self.assertIn(needle, out)

    def test_doctor_text_and_json(self) -> None:
        code, out, err = run_cli("doctor")
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("[ OK ] qt_qm", out)
        self.assertIn("[ OK ] gettext_mo", out)
        self.assertIn("全部关键检查通过", out)
        self.assertNotIn("[FAIL]", out)
        code, out, _ = run_cli("doctor", "--json")
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertEqual(report["schema"], "hanhua.doctor/1")
        self.assertEqual(report["failed"], 0)
        ids = {check["id"] for check in report["checks"]}
        for expected in (
            "python_version",
            "package",
            "adapters",
            "discover",
            "qt_qm",
            "gettext_mo",
            "json_i18n",
            "placeholders",
            "cjk",
            "console_script",
            "gui_script",
        ):
            self.assertIn(expected, ids)
        self.assertTrue(all(check["status"] in ("ok", "info") for check in report["checks"]))

    def test_subprocess_entry_emits_utf8_json(self) -> None:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        proc = subprocess.run(
            [sys.executable, "-m", "hanhua", "doctor", "--json"],
            cwd=ROOT,
            env=env,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        report = json.loads(proc.stdout.decode("utf-8"))
        self.assertTrue(report["ok"])
        proc2 = subprocess.run([sys.executable, "-m", "hanhua", "--version"], cwd=ROOT, env=env, capture_output=True)
        self.assertEqual(proc2.returncode, 0)
        self.assertEqual(proc2.stdout.decode("utf-8").strip(), "hanhua-everything 2.0.0")


class QtCliFlowTests(unittest.TestCase):
    def test_qt_end_to_end_cli_and_readme_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            code, stdout, stderr = run_cli(
                "extract", "--format", "qt", "--input", EX / "qt" / "app_en.ts",
                "--output", out / "template.ts", "--target-language", "zh_CN",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("已提取 15 条消息", stdout)
            self.assertIn("其中复数 1 条", stdout)
            template = out / "template.ts"
            self.assertTrue(template.exists())

            code, stdout, stderr = run_cli("tm", "build", "--input", EX / "qt" / "legacy_zh_CN.ts", "--output", out / "tm.json")
            self.assertEqual(code, 0, stderr)
            self.assertIn("12 条源文", stdout)
            self.assertIn("冲突 1 条", stdout)
            self.assertIn("Light", stderr)
            tm = json.loads((out / "tm.json").read_text(encoding="utf-8"))
            self.assertEqual(tm["stats"]["conflicts"], 1)

            code, stdout, stderr = run_cli(
                "tm", "apply", "--format", "qt", "--template", template, "--tm", out / "tm.json",
                "--output", out / "after_tm.ts", "--report", out / "tm_apply.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("填充 13", stdout)
            self.assertIn("仍为空 2", stdout)
            after_report = json.loads((out / "tm_apply.json").read_text(encoding="utf-8"))
            self.assertEqual(after_report["schema"], "hanhua.apply/1")
            self.assertEqual(after_report["summary"]["filled"], 13)
            self.assertEqual(after_report["summary"]["still_empty"], 2)
            self.assertEqual(after_report["output"], str(out / "after_tm.ts"))

            code, stdout, stderr = run_cli(
                "apply", "--format", "qt", "--template", out / "after_tm.ts",
                "--translation", EX / "qt" / "manual_zh_CN.ts",
                "--output", out / "zh_CN.ts", "--report", out / "apply.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("填充 2", stdout)
            self.assertIn("仍为空 0", stdout)
            apply_report = json.loads((out / "apply.json").read_text(encoding="utf-8"))
            self.assertEqual(apply_report["summary"]["filled_via"]["translation"], 2)
            self.assertEqual(apply_report["sources"]["translation"], [str(EX / "qt" / "manual_zh_CN.ts")])

            code, stdout, stderr = run_cli(
                "qa", "--format", "qt", "--source", EX / "qt" / "app_en.ts", "--target", out / "zh_CN.ts",
                "--output", out / "qa.json",
            )
            self.assertEqual(code, 0, stderr)
            report = json.loads(stdout)
            self.assertEqual(json.loads((out / "qa.json").read_text(encoding="utf-8")), report)
            self.assertEqual(report["issues"], [])
            self.assertTrue(report["summary"]["passed"])
            self.assertEqual(report["summary"]["total"], 15)
            self.assertEqual(report["summary"]["cjk_ratio"], 1.0)

            code, stdout, stderr = run_cli("compile", "--format", "qt", "--input", out / "zh_CN.ts", "--output", out / "zh_CN.qm")
            self.assertEqual(code, 0, stderr)
            self.assertIn("已编译 QM: 15 条消息", stdout)
            messages = qmc.parse_qm((out / "zh_CN.qm").read_bytes())
            self.assertEqual(len(messages), 15)

            # 根 README 的演示命令：直接 QA 仓库里的 examples/qt/app_zh_CN.ts。
            code, stdout, stderr = run_cli(
                "qa", "--format", "qt", "--source", EX / "qt" / "app_en.ts",
                "--target", EX / "qt" / "app_zh_CN.ts", "--output", out / "readme_qa.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertEqual(json.loads(stdout)["summary"]["errors"], 0)
            self.assertTrue((out / "readme_qa.json").exists())

    def test_apply_without_sources_is_usage_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code, _stdout, stderr = run_cli(
                "apply", "--format", "qt", "--template", EX / "qt" / "app_en.ts", "--output", root / "out.ts",
            )
            self.assertEqual(code, 1)
            self.assertIn("至少一个", stderr)
            self.assertIn("--tm", stderr)
            self.assertIn("--translation", stderr)


class JsonCliFlowTests(unittest.TestCase):
    def test_guide_style_json_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            # 与接入指南一致的命令写法：模板文件名为 out/template.json。
            code, stdout, stderr = run_cli(
                "extract", "--format", "json", "--input", EX / "json" / "en.json",
                "--output", out / "template.json", "--target-language", "zh-CN", "--source-language", "en",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("已提取 12 条消息", stdout)
            sheet = json.loads((out / "template.json").read_text(encoding="utf-8"))
            self.assertEqual(sheet["schema"], "hanhua.json-i18n-worksheet/1")
            self.assertEqual(len(sheet["entries"]), 12)

            # 指南里的配对写法：--input 源文、--source 已有译文（按文件名语言自动识别方向）。
            code, stdout, stderr = run_cli(
                "tm", "build", "--input", EX / "json" / "en.json", "--source", EX / "json" / "legacy_zh-CN.json",
                "--output", out / "tm.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("冲突 1 条", stdout)
            tm = json.loads((out / "tm.json").read_text(encoding="utf-8"))
            self.assertEqual(tm["target_language"], "zh-CN")
            self.assertEqual(tm["stats"], {"entries": 9, "occurrences": 10, "conflicts": 1})

            code, stdout, stderr = run_cli(
                "tm", "apply", "--format", "json", "--template", out / "template.json", "--tm", out / "tm.json",
                "--output", out / "zh_CN.json", "--report", out / "tm_apply.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("填充 8", stdout)
            self.assertIn("仍为空 4", stdout)
            self.assertIn("冲突未填充", stderr)
            self.assertIn("common.open", stderr)
            tm_apply = json.loads((out / "tm_apply.json").read_text(encoding="utf-8"))
            self.assertEqual((tm_apply["summary"]["conflicts"], tm_apply["summary"]["still_empty"]), (2, 4))

            # 指南的 QA 写法：--source 是提取出的模板工作表，--target 是 applied 工作表；此时 4 条空译文 → 非零退出。
            code, stdout, stderr = run_cli(
                "qa", "--format", "json", "--source", out / "template.json", "--target", out / "zh_CN.json",
                "--output", out / "qa_incomplete.json",
            )
            self.assertEqual(code, 1)
            report = json.loads(stdout)
            self.assertEqual(report["summary"]["errors"], 4)
            self.assertEqual({issue["code"] for issue in report["issues"]}, {"EMPTY_TRANSLATION"})
            self.assertEqual(report["target_language"], "zh-CN")
            self.assertEqual(json.loads((out / "qa_incomplete.json").read_text(encoding="utf-8"))["summary"]["errors"], 4)

            # 用人工译文补齐剩余 4 条（两个歧义 Open + promo + items）。
            code, stdout, stderr = run_cli(
                "apply", "--format", "json", "--template", out / "zh_CN.json",
                "--translation", EX / "json" / "manual_zh-CN.json",
                "--output", out / "zh_CN.worksheet.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("填充 4", stdout)
            complete = json.loads((out / "zh_CN.worksheet.json").read_text(encoding="utf-8"))
            self.assertTrue(all(entry["translation"] for entry in complete["entries"]))

            code, stdout, stderr = run_cli(
                "qa", "--format", "json", "--source", out / "template.json",
                "--target", out / "zh_CN.worksheet.json", "--output", out / "qa.json",
            )
            self.assertEqual(code, 0, stderr)
            report = json.loads(stdout)
            self.assertEqual(report["issues"], [])
            self.assertEqual(report["summary"]["translated"], 12)

            # 指南的 compile 写法：--input 是工作表 out/zh_CN.json 类型（这里用完整工作表），输出运行时嵌套 JSON。
            code, stdout, stderr = run_cli(
                "compile", "--format", "json", "--input", out / "zh_CN.worksheet.json",
                "--output", out / "zh_CN.compiled.json", "--missing", "source",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("已生成 JSON: 12 条", stdout)
            compiled = json.loads((out / "zh_CN.compiled.json").read_text(encoding="utf-8"))
            self.assertNotIn("schema", compiled)
            self.assertEqual(compiled["common"]["open"], "打开")
            self.assertEqual(compiled["status"]["open"], "营业中")
            self.assertEqual(compiled["app"]["tagline"], "一次翻译，处处复用")

            # 原生 JSON 配对 QA（--source 源文、--target 目标）也能通过。
            code, stdout, stderr = run_cli(
                "qa", "--format", "json", "--source", EX / "json" / "en.json",
                "--target", out / "zh_CN.compiled.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertEqual(json.loads(stdout)["issues"], [])

    def test_default_compile_output_and_native_requires_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code, _stdout, stderr = run_cli(
                "extract", "--format", "json", "--input", EX / "json" / "en.json",
                "--output", root / "template.json", "--target-language", "zh-CN",
            )
            self.assertEqual(code, 0, stderr)
            code, stdout, stderr = run_cli("compile", "--format", "json", "--input", root / "template.json")
            self.assertEqual(code, 0, stderr)
            default_out = root / "template.compiled.json"
            self.assertTrue(default_out.exists())
            self.assertIn(str(default_out), stdout)
            output = json.loads(default_out.read_text(encoding="utf-8"))
            self.assertEqual(output["app"]["name"], "Hanhua Demo")  # 缺失默认回退源文
            self.assertIn("缺失回退源文 12 条", stdout)

            code, _stdout, stderr = run_cli("qa", "--format", "json", "--input", EX / "json" / "en.json")
            self.assertEqual(code, 1)
            self.assertIn("--source", stderr)
            self.assertIn("工作表", stderr)


class GettextCliFlowTests(unittest.TestCase):
    def test_gettext_end_to_end_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            code, stdout, stderr = run_cli(
                "extract", "--format", "gettext", "--input", EX / "gettext" / "app.pot",
                "--output", out / "template.po", "--target-language", "zh_CN",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("已提取 10 条消息", stdout)

            code, stdout, stderr = run_cli("tm", "build", "--input", EX / "gettext" / "legacy_zh_CN.po", "--output", out / "tm.json")
            self.assertEqual(code, 0, stderr)
            self.assertIn("6 条源文", stdout)
            self.assertIn("冲突 1 条", stdout)
            self.assertIn("fuzzy 1 条", stdout)
            self.assertIn("Open", stderr)

            code, stdout, stderr = run_cli(
                "apply", "--format", "gettext", "--template", out / "template.po", "--tm", out / "tm.json",
                "--translation", EX / "gettext" / "manual_zh_CN.po", "--output", out / "zh_CN.po",
                "--report", out / "apply.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("填充 10", stdout)
            self.assertIn("翻译文件 3", stdout)
            self.assertIn("TM 精确 7", stdout)
            self.assertIn("仍为空 0", stdout)
            report = json.loads((out / "apply.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["filled_via"], {"translation": 3, "tm_exact": 7, "tm_normalized": 0})

            code, stdout, stderr = run_cli("compile", "--format", "gettext", "--input", out / "zh_CN.po", "--output", out / "zh_CN.mo")
            self.assertEqual(code, 0, stderr)
            self.assertIn("已编译 MO: 10 条消息", stdout)
            self.assertIn("跳过空译文 0 条、fuzzy 0 条", stdout)
            translations = pygettext.GNUTranslations(io.BytesIO((out / "zh_CN.mo").read_bytes()))
            self.assertEqual(translations.gettext("Save"), "保存")
            self.assertEqual(translations.gettext("Retry in %d seconds"), "将在 %d 秒后重试")
            self.assertEqual(translations.ngettext("You have %d new message", "You have %d new messages", 2), "你有 %d 条新消息")
            self.assertEqual(translations._catalog.get("menu\x04Open"), "打开")
            self.assertEqual(translations._catalog.get("status\x04Open"), "营业中")

            # --output 以 .po 结尾 → 输出规范化 PO 而不是 MO。
            code, stdout, stderr = run_cli(
                "compile", "--format", "gettext", "--input", out / "zh_CN.po", "--output", out / "normalized.po",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("已写出规范化 PO: 10 条消息", stdout)
            normalized_text = (out / "normalized.po").read_text(encoding="utf-8")
            self.assertTrue(normalized_text.startswith('msgid ""'))
            self.assertIn("Language: zh_CN\\n", normalized_text)
            self.assertIn('msgid "Save"', normalized_text)

            code, stdout, stderr = run_cli(
                "qa", "--format", "gettext", "--source", EX / "gettext" / "app.pot",
                "--target", out / "zh_CN.po", "--output", out / "qa.json",
            )
            self.assertEqual(code, 0, stderr)
            qa = json.loads(stdout)
            self.assertEqual(qa["issues"], [])
            self.assertEqual((qa["summary"]["total"], qa["summary"]["translated"]), (10, 10))
            self.assertEqual(qa["summary"]["cjk_ratio"], 1.0)


class QaExitCodeTests(unittest.TestCase):
    def test_qa_error_warning_and_never_thresholds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty = write_ts(
                root / "empty_zh_CN.ts",
                [
                    qmc.Message(source="Save", translations=[""], context="C", unfinished=True),
                    qmc.Message(source="OK", translations=["OK"], context="C", unfinished=False),
                ],
            )
            code, stdout, stderr = run_cli("qa", "--format", "qt", "--input", empty)
            self.assertEqual(code, 1, stderr)
            report = json.loads(stdout)
            self.assertEqual([(issue["code"], issue["severity"]) for issue in report["issues"]], [("EMPTY_TRANSLATION", "error"), ("UNTRANSLATED_SUSPECT", "warning")])
            self.assertEqual(report["summary"]["exit_code"], 1)

            code, stdout, _ = run_cli("qa", "--format", "qt", "--input", empty, "--allow-empty")
            self.assertEqual(code, 0)
            report = json.loads(stdout)
            self.assertEqual((report["summary"]["errors"], report["summary"]["warnings"]), (0, 2))
            self.assertTrue(report["summary"]["passed"])

            code, stdout, _ = run_cli("qa", "--format", "qt", "--input", empty, "--fail-on", "warning")
            self.assertEqual(code, 1)

            code, stdout, _ = run_cli("qa", "--format", "qt", "--input", empty, "--fail-on", "never")
            self.assertEqual(code, 0)
            report = json.loads(stdout)
            self.assertEqual(report["summary"]["errors"], 1)
            self.assertTrue(report["summary"]["passed"])

    def test_qa_placeholder_mismatch_and_families_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = write_ts(
                root / "zh_CN.ts",
                [qmc.Message(source="Hello %1", translations=["你好"], context="C", unfinished=False)],
            )
            code, stdout, _ = run_cli("qa", "--format", "qt", "--input", path)
            self.assertEqual(code, 1)
            report = json.loads(stdout)
            self.assertEqual([issue["code"] for issue in report["issues"]], ["PLACEHOLDER_MISMATCH"])
            self.assertEqual(report["issues"][0]["details"]["missing_placeholders"], ["%1"])

            code, stdout, _ = run_cli("qa", "--format", "qt", "--input", path, "--placeholder-families", "brace,dollar,html")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(stdout)["issues"], [])

            code, _stdout, stderr = run_cli("qa", "--format", "qt", "--input", path, "--placeholder-families", "qt,bogus")
            self.assertEqual(code, 1)
            self.assertIn("bogus", stderr)
            self.assertIn("未知的占位符族", stderr)

    def test_qa_pair_missing_entry_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = write_ts(
                root / "src.ts",
                [
                    qmc.Message(source="Save", translations=[""], context="C", unfinished=True),
                    qmc.Message(source="Open", translations=[""], context="C", unfinished=True),
                ],
                language="en",
            )
            target = write_ts(
                root / "zh_CN.ts",
                [qmc.Message(source="Save", translations=["保存"], context="C", unfinished=False)],
            )
            code, stdout, _ = run_cli("qa", "--format", "qt", "--source", source, "--target", target)
            self.assertEqual(code, 1)
            report = json.loads(stdout)
            self.assertEqual([(issue["code"], issue["entry"]) for issue in report["issues"]], [("MISSING_IN_TARGET", "C::Open")])
            self.assertEqual(report["summary"]["missing_in_target"], 1)
            self.assertEqual((report["summary"]["total"], report["summary"]["translated"]), (2, 1))

    def test_qa_invalid_ratio_is_error(self) -> None:
        code, _stdout, stderr = run_cli("qa", "--format", "qt", "--input", EX / "qt" / "app_zh_CN.ts", "--min-cjk-ratio", "1.5")
        self.assertEqual(code, 1)
        self.assertIn("--min-cjk-ratio", stderr)


class SafetyAndErrorTests(unittest.TestCase):
    def test_output_must_not_overwrite_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "en.json"
            source.write_text((EX / "json" / "en.json").read_text(encoding="utf-8"), encoding="utf-8")
            original = source.read_bytes()

            code, _stdout, stderr = run_cli("extract", "--format", "json", "--input", source, "--output", source)
            self.assertEqual(code, 1)
            self.assertIn("拒绝", stderr)
            self.assertEqual(source.read_bytes(), original)

            code, _stdout, stderr = run_cli(
                "compile", "--format", "qt", "--input", EX / "qt" / "app_zh_CN.ts", "--output", EX / "qt" / "app_zh_CN.ts",
            )
            self.assertEqual(code, 1)
            self.assertIn("拒绝", stderr)

            code, _stdout, stderr = run_cli(
                "qa", "--format", "qt", "--input", EX / "qt" / "app_zh_CN.ts", "--output", EX / "qt" / "app_zh_CN.ts",
            )
            self.assertEqual(code, 1)
            self.assertIn("拒绝", stderr)

            template = root / "template.worksheet.json"
            run_cli("extract", "--format", "json", "--input", EX / "json" / "en.json", "--output", template, "--target-language", "zh-CN")
            code, _stdout, stderr = run_cli(
                "apply", "--format", "json", "--template", template, "--translation", EX / "json" / "manual_zh-CN.json",
                "--output", template,
            )
            self.assertEqual(code, 1)
            self.assertIn("拒绝", stderr)
            # 报告不能覆盖输出或模板。
            code, _stdout, stderr = run_cli(
                "apply", "--format", "json", "--template", template, "--translation", EX / "json" / "manual_zh-CN.json",
                "--output", root / "filled.json", "--report", root / "filled.json",
            )
            self.assertEqual(code, 1)
            self.assertIn("输出路径与输出文件相同", stderr)
            code, _stdout, stderr = run_cli(
                "apply", "--format", "json", "--template", template, "--translation", EX / "json" / "manual_zh-CN.json",
                "--output", root / "filled.json", "--report", template,
            )
            self.assertEqual(code, 1)
            self.assertIn("输出路径与模板相同", stderr)

    def test_missing_files_unknown_formats_and_bad_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.ts"
            code, _stdout, stderr = run_cli("extract", "--format", "qt", "--input", missing, "--output", root / "out.ts")
            self.assertEqual(code, 1)
            self.assertIn("找不到", stderr)
            self.assertIn("missing.ts", stderr)

            code, _stdout, stderr = run_cli("extract", "--format", "yaml", "--input", EX / "json" / "en.json", "--output", root / "out.yaml")
            self.assertEqual(code, 1)
            self.assertIn("未知格式", stderr)
            self.assertIn("qt", stderr)

            code, _stdout, stderr = run_cli("explode")
            self.assertEqual(code, 2)
            self.assertIn("invalid choice", stderr)

            code, _stdout, stderr = run_cli("compile", "--format", "qt", "--input", EX / "qt" / "app_zh_CN.ts", "--style", "flat")
            self.assertEqual(code, 1)
            self.assertIn("仅适用于", stderr)

            code, _stdout, stderr = run_cli(
                "tm", "build", "--input", EX / "json" / "legacy_zh-CN.json", "--output", root / "tm.json",
            )
            self.assertEqual(code, 1)
            self.assertIn("--source", stderr)
            self.assertIn("工作表", stderr)

            code, _stdout, stderr = run_cli(
                "tm", "build", "--input", EX / "qt" / "legacy_zh_CN.ts",
                "--output", EX / "qt" / "legacy_zh_CN.ts",
            )
            self.assertEqual(code, 1)
            self.assertIn("拒绝", stderr)

    def test_tm_build_guide_style_pair_via_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tm_path = Path(tmp) / "tm.json"
            code, stdout, stderr = run_cli(
                "tm", "build", "--input", EX / "json" / "en.json",
                "--source", EX / "json" / "legacy_zh-CN.json", "--output", tm_path,
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("9 条源文", stdout)
            self.assertIn("冲突 1 条", stdout)
            tm = json.loads(tm_path.read_text(encoding="utf-8"))
            self.assertEqual(tm["target_language"], "zh-CN")
            self.assertEqual(tm["conflicts"][0]["source"], "Open")

    def test_format_aliases_work(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code, stdout, stderr = run_cli(
                "extract", "--format", "ts", "--input", EX / "qt" / "app_en.ts", "--output", root / "template.ts",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("[format=qt", stdout)
            code, stdout, stderr = run_cli(
                "extract", "--format", "po", "--input", EX / "gettext" / "app.pot", "--output", root / "template.po",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("[format=gettext", stdout)
            code, stdout, stderr = run_cli(
                "extract", "--format", "json-i18n", "--input", EX / "json" / "en.json", "--output", root / "template.json",
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("[format=json", stdout)


if __name__ == "__main__":
    unittest.main()
