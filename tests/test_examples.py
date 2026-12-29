"""示例脚本与示例语料约束：真实可运行、全部 QA 通过、不含专有二进制/大文件。"""

from __future__ import annotations

import gettext as pygettext
import io
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.vendor import qm_converter as qmc

ROOT = _support.ROOT
EXAMPLES = _support.EXAMPLES
SRC = _support.SRC

TEXT_SUFFIXES = {".ts", ".po", ".pot", ".json", ".md", ".py", ".tsv", ".jsonl"}


class ExamplesEndToEndTests(unittest.TestCase):
    def test_run_examples_script_produces_passing_report_and_artifacts(self) -> None:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "scripts/run_examples.py"],
            cwd=ROOT,
            env=env,
            capture_output=True,
        )
        stdout = proc.stdout.decode("utf-8", errors="replace")
        stderr = proc.stderr.decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, f"stdout:\n{stdout}\nstderr:\n{stderr}")
        self.assertIn("示例全部通过", stdout)
        for fmt in ("Qt", "JSON", "Gettext"):
            self.assertIn(fmt, stdout)

        report = (EXAMPLES / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("# 汉化一切（hanhua-everything）端到端示例运行记录", report)
        self.assertIn("项核对全部通过", report)
        self.assertNotIn("❌", report)
        self.assertIn("生成时间", report)
        for needed in ("tm build", "tm apply", "apply --format", "compile --format", "qa --format"):
            self.assertIn(needed, report)

        expected_totals = {"qt": 15, "json": 12, "gettext": 10}
        for fmt, total in expected_totals.items():
            qa_path = EXAMPLES / "_out" / fmt / "qa.json"
            self.assertTrue(qa_path.exists(), qa_path)
            qa = json.loads(qa_path.read_text(encoding="utf-8"))
            self.assertTrue(qa["summary"]["passed"], fmt)
            self.assertEqual(qa["summary"]["errors"], 0, fmt)
            self.assertEqual(qa["summary"]["warnings"], 0, fmt)
            self.assertEqual(qa["summary"]["infos"], 0, fmt)
            self.assertEqual(qa["summary"]["total"], total, fmt)
            self.assertEqual(qa["summary"]["translated"], total, fmt)
            self.assertEqual(qa["issues"], [], fmt)
            self.assertGreater(qa["summary"]["cjk_ratio"], 0.8, fmt)

        qt_messages = qmc.parse_qm((EXAMPLES / "_out" / "qt" / "zh_CN.qm").read_bytes())
        self.assertEqual(len(qt_messages), 15)
        self.assertEqual((EXAMPLES / "qt" / "app_zh_CN.ts").read_bytes(), (EXAMPLES / "_out" / "qt" / "zh_CN.ts").read_bytes())

        compiled_json = json.loads((EXAMPLES / "_out" / "json" / "zh-CN.json").read_text(encoding="utf-8"))
        self.assertEqual(compiled_json["common"]["open"], "打开")
        self.assertEqual(compiled_json["status"]["open"], "营业中")

        mo = pygettext.GNUTranslations(io.BytesIO((EXAMPLES / "_out" / "gettext" / "zh_CN.mo").read_bytes()))
        self.assertEqual(mo.gettext("Save"), "保存")
        self.assertEqual(mo.ngettext("You have %d new message", "You have %d new messages", 3), "你有 %d 条新消息")
        self.assertEqual(mo._catalog.get("menu\x04Open"), "打开")

        tm_reports = [EXAMPLES / "_out" / fmt / "tm.json" for fmt in expected_totals]
        for path in tm_reports:
            tm = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(tm["schema"], "hanhua.tm/1")
            self.assertGreaterEqual(tm["stats"]["conflicts"], 1, path)
            self.assertEqual(len(tm["conflicts"]), tm["stats"]["conflicts"], path)

    def test_examples_are_original_small_and_portable(self) -> None:
        allowed_binary = {".qm", ".mo"}
        forbidden_suffix = {".exe", ".dll", ".rcc", ".msi", ".dylib", ".so", ".zip", ".7z", ".pem"}
        checked = 0
        for path in sorted(EXAMPLES.rglob("*")):
            if not path.is_file():
                continue
            checked += 1
            size = path.stat().st_size
            self.assertLess(size, 256 * 1024, f"示例文件过大：{path} ({size} bytes)")
            suffix = path.suffix.lower()
            self.assertNotIn(suffix, forbidden_suffix, f"示例中不应包含二进制/资源包：{path}")
            if suffix in allowed_binary:
                self.assertLess(size, 32 * 1024, f"编译产物应很小：{path}")
                continue
            self.assertIn(suffix, TEXT_SUFFIXES, f"示例中出现未预期的文件类型：{path}")
            text = path.read_text(encoding="utf-8")
            # 不应包含 Windows 盘符绝对路径或 POSIX 用户主目录绝对路径（报告里的包路径已被脱敏为 <hanhua-everything>）。
            self.assertIsNone(
                re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/][A-Za-z]", text),
                f"示例不应包含本机绝对路径：{path}",
            )
            self.assertIsNone(
                re.search(r"/(?:home|Users)/[^/\s]+/", text),
                f"示例不应包含本机绝对路径：{path}",
            )
        # examples/_out is generated by scripts/run_examples.py and is git-ignored, so a
        # clean CI checkout only has the hand-authored source examples (currently 11).
        # Do not require generated artifacts here; the end-to-end example step covers them.
        self.assertGreaterEqual(checked, 10)
        # 根 README 演示命令引用的两个示例文件必须存在。
        self.assertTrue((EXAMPLES / "qt" / "app_en.ts").exists())
        self.assertTrue((EXAMPLES / "qt" / "app_zh_CN.ts").exists())


if __name__ == "__main__":
    unittest.main()
