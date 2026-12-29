"""``hanhua discover``：只读资源发现、候选识别、边界与 CLI 行为。"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.adapters import get_adapter
from hanhua.cli import main
from hanhua.discover import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_FILES,
    DISCOVER_SCHEMA,
    SKIP_DIRS,
    discover_resources,
    format_discovery,
    register_detector,
    unregister_detector,
)
from hanhua.errors import UsageError
from hanhua.vendor import qm_converter as qmc


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def write_bytes(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def run_cli(*args: object) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(arg) for arg in args])
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


PO_TEMPLATE = (
    'msgid ""\n'
    'msgstr ""\n'
    '"Project-Id-Version: Discover Demo 1.0\\n"\n'
    '"MIME-Version: 1.0\\n"\n'
    '"Content-Type: text/plain; charset=UTF-8\\n"\n'
    '"Content-Transfer-Encoding: 8bit\\n"\n'
    "\n"
    'msgid "Save"\n'
    'msgstr ""\n'
    "\n"
    'msgid "Open"\n'
    'msgstr ""\n'
)

PO_TRANSLATION = (
    'msgid ""\n'
    'msgstr ""\n'
    '"Language: zh_CN\\n"\n'
    '"MIME-Version: 1.0\\n"\n'
    '"Content-Type: text/plain; charset=UTF-8\\n"\n'
    '"Content-Transfer-Encoding: 8bit\\n"\n'
    '"Plural-Forms: nplurals=1; plural=0;\\n"\n'
    "\n"
    'msgid "Save"\n'
    'msgstr "保存"\n'
    "\n"
    'msgid "Open"\n'
    'msgstr "打开"\n'
)


def build_qt_fixture(root: Path) -> dict[str, Path]:
    """在 root 下放一组 Qt 源/译文/QM 与 Gettext 模板/译文/MO 样例。"""
    source_ts = root / "qt" / "app_en.ts"
    legacy_ts = root / "qt" / "legacy_zh_CN.ts"
    source_messages = [
        qmc.Message(source="Save", translations=[], context="MainWindow"),
        qmc.Message(source="%n file(s) selected", translations=[], context="MainWindow", numerus=True),
    ]
    translated_messages = [
        qmc.Message(source="Save", translations=["保存"], context="MainWindow"),
        qmc.Message(source="%n file(s) selected", translations=["已选择 %n 个文件"], context="MainWindow", numerus=True),
    ]
    write(source_ts, qmc.messages_to_ts(source_messages, language="en", source_language="en"))
    write(legacy_ts, qmc.messages_to_ts(translated_messages, language="zh_CN", source_language="en"))
    qm_path = write_bytes(root / "qt" / "app_zh_CN.qm", qmc.messages_to_qm(translated_messages))

    pot = write(root / "po" / "app.pot", PO_TEMPLATE)
    po = write(root / "po" / "zh_CN.po", PO_TRANSLATION)
    adapter = get_adapter("gettext")
    catalog = adapter.load(po)
    mo = root / "po" / "zh_CN.mo"
    adapter.compile(catalog, mo)
    return {"source_ts": source_ts, "legacy_ts": legacy_ts, "qm": qm_path, "pot": pot, "po": po, "mo": mo}


class DiscoverBuiltinTests(unittest.TestCase):
    def test_discovers_all_builtin_formats_with_roles_and_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            qt = build_qt_fixture(root)
            json_dir = root / "locales"
            write(json_dir / "en.json", json.dumps({"app": {"title": "Hanhua Demo"}, "welcome": "Hello, {name}!"}))
            write(json_dir / "zh-CN.json", json.dumps({"app": {"title": "汉化演示"}, "welcome": "你好，{name}！"}, ensure_ascii=False))
            write(json_dir / "broken.json", "{not valid json")
            write(root / "package.json", json.dumps({"name": "demo", "version": "1.0.0"}))
            write(root / "notes.txt", "not a localization resource")
            write(root / "data.json", json.dumps({"answer": 42, "name": "demo"}))

            before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in root.rglob("*") if path.is_file()}

            report = discover_resources(root)

            self.assertEqual(report["schema"], DISCOVER_SCHEMA)
            self.assertEqual(report["root"], str(root.resolve()))
            self.assertEqual(report["options"], {"max_depth": DEFAULT_MAX_DEPTH, "max_files": DEFAULT_MAX_FILES, "include_json": True})
            self.assertEqual(report["counts"], {"qt": 3, "json": 2, "gettext": 3, "total": 8})
            by_rel = {item["relative_path"]: item for item in report["candidates"]}
            self.assertEqual(
                sorted(by_rel),
                sorted(
                    [
                        "qt/app_en.ts",
                        "qt/legacy_zh_CN.ts",
                        "qt/app_zh_CN.qm",
                        "po/app.pot",
                        "po/zh_CN.po",
                        "po/zh_CN.mo",
                        "locales/en.json",
                        "locales/zh-CN.json",
                    ]
                ),
            )

            # 空模板（含空复数 <translation ...></translation>）必须判为源文，不能误判为已有译文。
            self.assertEqual(by_rel["qt/app_en.ts"]["kind"], "qt-ts")
            self.assertEqual(by_rel["qt/app_en.ts"]["role"], "source")
            self.assertEqual(by_rel["qt/app_en.ts"]["language"], "en")
            self.assertIn("extract --format qt", by_rel["qt/app_en.ts"]["hint"])
            self.assertEqual(by_rel["qt/legacy_zh_CN.ts"]["role"], "translation")
            self.assertEqual(by_rel["qt/legacy_zh_CN.ts"]["language"], "zh-CN")
            self.assertIn("tm build", by_rel["qt/legacy_zh_CN.ts"]["hint"])
            self.assertEqual(by_rel["qt/app_zh_CN.qm"]["kind"], "qt-qm")
            self.assertEqual(by_rel["qt/app_zh_CN.qm"]["role"], "compiled")
            self.assertEqual(by_rel["qt/app_zh_CN.qm"]["language"], "zh-CN")

            self.assertEqual(by_rel["po/app.pot"]["kind"], "gettext-pot")
            self.assertEqual(by_rel["po/app.pot"]["role"], "template")
            self.assertEqual(by_rel["po/zh_CN.po"]["kind"], "gettext-po")
            self.assertEqual(by_rel["po/zh_CN.po"]["role"], "translation")
            self.assertEqual(by_rel["po/zh_CN.po"]["language"], "zh-CN")
            self.assertIn("extract --format gettext", by_rel["po/app.pot"]["hint"])
            self.assertEqual(by_rel["po/zh_CN.mo"]["kind"], "gettext-mo")
            self.assertEqual(by_rel["po/zh_CN.mo"]["role"], "compiled")
            # .mo 不能被本工具读取：提示必须指向 .po，而不是建议把 .mo 传给 --input。
            self.assertIn("不能直接读取 .mo", by_rel["po/zh_CN.mo"]["hint"])
            self.assertIn(".po 源文件", by_rel["po/zh_CN.mo"]["hint"])

            self.assertEqual(by_rel["locales/en.json"]["kind"], "json-i18n")
            self.assertEqual(by_rel["locales/en.json"]["role"], "source")
            self.assertIn("extract --format json", by_rel["locales/en.json"]["hint"])
            self.assertEqual(by_rel["locales/zh-CN.json"]["role"], "translation")
            self.assertEqual(by_rel["locales/zh-CN.json"]["language"], "zh-CN")

            # package.json、无语言特征的 data.json、notes.txt 与损坏的 broken.json 都不是候选。
            self.assertNotIn("package.json", {item["name"] for item in report["candidates"]})
            self.assertNotIn("data.json", {item["name"] for item in report["candidates"]})
            # 损坏的语言包被忽略但记录 warning，不中断扫描。
            self.assertEqual(len(report["warnings"]), 1)
            self.assertIn("locales/broken.json", report["warnings"][0])
            self.assertIn("JSON", report["warnings"][0])
            self.assertFalse(report["scanned"]["truncated"])
            self.assertGreater(report["by_kind"]["qt-ts"], 0)

            # 只读：扫描前后所有文件内容不变，且没有新增文件。
            after = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in root.rglob("*") if path.is_file()}
            self.assertEqual(before, after)

            # 可 JSON 序列化；候选按相对路径排序。
            json.dumps(report)
            self.assertEqual([item["relative_path"] for item in report["candidates"]], sorted(by_rel, key=lambda s: (s.lower(), s)))

    def test_worksheet_detected_by_schema_and_tm_file_is_not_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            worksheet = {
                "schema": "hanhua.json-i18n-worksheet/1",
                "format": "json",
                "source_language": "en",
                "target_language": "zh-CN",
                "style": "nested",
                "entries": [
                    {"key": "app.title", "source": "Hanhua Demo", "translation": "汉化演示"},
                    {"key": "app.save", "source": "Save", "translation": ""},
                ],
            }
            write(root / "data" / "anything.json", json.dumps(worksheet, ensure_ascii=False))
            write(root / "out" / "app.tm.json", json.dumps({"schema": "hanhua.tm/1", "entries": []}))
            report = discover_resources(root)
            self.assertEqual(report["counts"]["total"], 1)
            candidate = report["candidates"][0]
            self.assertEqual(candidate["relative_path"], "data/anything.json")
            self.assertEqual(candidate["kind"], "json-worksheet")
            self.assertEqual(candidate["role"], "worksheet")
            self.assertEqual(candidate["language"], "zh-CN")
            self.assertIn("工作表 2 条，已译 1 条", candidate["hint"])
            self.assertIn("compile --format json", candidate["hint"])

    def test_json_with_arrays_or_numbers_is_flagged_in_hint_not_selected_when_mostly_non_strings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "locales" / "en.json", json.dumps({"title": "Hello", "subtitle": "World", "items": [1, 2, 3], "count": 2}))
            write(root / "locales" / "numbers.json", json.dumps({"one": 1, "two": 2}))
            report = discover_resources(root)
            self.assertEqual([item["relative_path"] for item in report["candidates"]], ["locales/en.json"])
            hint = report["candidates"][0]["hint"]
            self.assertIn("非字符串叶子", hint)
            self.assertIn("只接受字符串与嵌套对象", hint)

    def test_invalid_binary_magic_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_bytes(root / "fake.qm", b"not a qm file at all")
            write_bytes(root / "fake.mo", b"not a mo file at all")
            write(root / "not_ts.ts", "plain text, not XML")
            write(root / "not_po.po", "just some prose\n")
            report = discover_resources(root)
            self.assertEqual(report["counts"]["total"], 0)
            self.assertEqual(report["candidates"], [])
            self.assertEqual(report["warnings"], [])
            self.assertGreaterEqual(report["scanned"]["ignored_files"], 4)

    def test_missing_depth_and_file_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "top.ts", qmc.messages_to_ts([qmc.Message(source="Top", translations=[])]) )
            write(root / "a" / "mid.ts", qmc.messages_to_ts([qmc.Message(source="Mid", translations=[])]) )
            write(root / "a" / "b" / "deep.ts", qmc.messages_to_ts([qmc.Message(source="Deep", translations=[])]) )
            depth0 = discover_resources(root, max_depth=0)
            self.assertEqual([item["relative_path"] for item in depth0["candidates"]], ["top.ts"])
            self.assertTrue(depth0["scanned"]["truncated"])
            depth1 = discover_resources(root, max_depth=1)
            self.assertEqual([item["relative_path"] for item in depth1["candidates"]], ["a/mid.ts", "top.ts"])
            self.assertTrue(depth1["scanned"]["truncated"])
            depth2 = discover_resources(root, max_depth=2)
            self.assertEqual(
                [item["relative_path"] for item in depth2["candidates"]],
                ["a/b/deep.ts", "a/mid.ts", "top.ts"],
            )
            self.assertFalse(depth2["scanned"]["truncated"])

            for index in range(4):
                write(root / f"z{index}.txt", "padding")
            limited = discover_resources(root, max_files=2)
            self.assertEqual(limited["scanned"]["files"], 2)
            self.assertTrue(limited["scanned"]["truncated"])
            self.assertIn("上限", format_discovery(limited))

            with self.assertRaises(UsageError):
                discover_resources(root, max_depth=-1)
            with self.assertRaises(UsageError):
                discover_resources(root, max_files=0)

    def test_skips_hidden_and_noise_directories(self) -> None:
        ts = qmc.messages_to_ts([qmc.Message(source="Save", translations=[])])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in (".hidden", "node_modules", ".git", "__pycache__", "hanhua-out"):
                write(root / name / "x.ts", ts)
            write(root / "app.ts", ts)
            report = discover_resources(root)
            self.assertEqual([item["relative_path"] for item in report["candidates"]], ["app.ts"])
            self.assertGreaterEqual(report["scanned"]["skipped_dirs"], 5)
            for name in ("node_modules", ".git", "__pycache__", "hanhua-out"):
                self.assertIn(name, SKIP_DIRS)

    def test_does_not_follow_symlinks_when_supported(self) -> None:
        ts = qmc.messages_to_ts([qmc.Message(source="Outside", translations=[])])
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            root = Path(tmp)
            target = write(Path(outside) / "outside.ts", ts)
            write(root / "real.ts", qmc.messages_to_ts([qmc.Message(source="Real", translations=[])]))
            link = root / "linked.ts"
            try:
                os.symlink(target, link)
            except (OSError, NotImplementedError, AttributeError):
                self.skipTest("当前平台/权限不支持创建符号链接")
            report = discover_resources(root)
            self.assertEqual([item["relative_path"] for item in report["candidates"]], ["real.ts"])
            self.assertEqual(report["scanned"]["symlinks_skipped"], 1)

    def test_include_json_false_and_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "locales" / "en.json", json.dumps({"hello": "Hello"}))
            write(root / "app.pot", PO_TEMPLATE)
            report = discover_resources(root, include_json=False)
            self.assertEqual(report["counts"], {"qt": 0, "json": 0, "gettext": 1, "total": 1})
            self.assertFalse(report["options"]["include_json"])
            self.assertNotIn("json", {item["format"] for item in report["candidates"]})

            empty = Path(tmp) / "empty-dir"
            empty.mkdir()
            nothing = discover_resources(empty)
            self.assertEqual(nothing["counts"]["total"], 0)
            self.assertIn("未发现", format_discovery(nothing))

    def test_bad_directory_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "does-not-exist"
            with self.assertRaises(UsageError) as ctx:
                discover_resources(missing)
            self.assertIn("不存在", str(ctx.exception))
            file_path = write(root / "app.ts", "<TS/>")
            with self.assertRaises(UsageError) as ctx:
                discover_resources(file_path)
            self.assertIn("不是目录", str(ctx.exception))

    def test_custom_detector_can_be_registered_and_removed(self) -> None:
        def detect(path: Path, relative_path: str) -> dict[str, object] | None:
            return {
                "kind": "demo-xliff",
                "language": "fr-FR",
                "role": "translation",
                "hint": "演示探测器：按业务规则处理",
            }

        register_detector(".xliff-demo", "demo", detect)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                write(root / "strings.fr.xliff-demo", "demo content")
                report = discover_resources(root)
                self.assertEqual(report["counts"]["total"], 1)
                candidate = report["candidates"][0]
                self.assertEqual(candidate["format"], "demo")
                self.assertEqual(candidate["kind"], "demo-xliff")
                self.assertEqual(candidate["language"], "fr-FR")
                self.assertEqual(candidate["hint"], "演示探测器：按业务规则处理")
                self.assertEqual(report["by_kind"], {"demo-xliff": 1})
        finally:
            self.assertTrue(unregister_detector(".xliff-demo"))
        self.assertFalse(unregister_detector(".xliff-demo"))
        with self.assertRaises(ValueError):
            register_detector("xliff", "demo", lambda path, rel: None)
        with self.assertRaises(ValueError):
            register_detector(".x", "", lambda path, rel: None)
        with self.assertRaises(ValueError):
            register_detector(".x", "demo", "not callable")  # type: ignore[arg-type]


class DiscoverCliTests(unittest.TestCase):
    def _fixture(self, root: Path) -> None:
        build_qt_fixture(root)
        write(root / "locales" / "en.json", json.dumps({"hello": "Hello"}))
        write(root / "locales" / "zh-CN.json", json.dumps({"hello": "你好"}, ensure_ascii=False))

    def test_cli_human_and_json_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            code, out, err = run_cli("discover", root)
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            self.assertIn("发现 8 个候选资源", out)
            self.assertIn("po/app.pot", out)
            self.assertIn("qt/app_en.ts", out)
            self.assertIn("提示:", out)
            self.assertIn("未修改任何文件", out)

            code, out, err = run_cli("discover", root, "--json")
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertEqual(report["schema"], DISCOVER_SCHEMA)
            self.assertEqual(report["counts"]["total"], 8)

            code, out, err = run_cli("discover", root, "--json", "--no-json")
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["counts"]["json"], 0)

    def test_cli_output_file_and_no_overwrite_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "scan"
            root.mkdir()
            self._fixture(root)
            report_path = base / "discover-report.json"
            try:
                code, out, err = run_cli("discover", root, "--output", report_path)
                self.assertEqual(code, 0, err)
                self.assertIn("JSON 报告", out)
                saved = json.loads(report_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["counts"]["total"], 8)

                # --output 指向扫描到的候选资源时必须拒绝，绝不覆盖输入。
                target = root / "locales" / "en.json"
                before = target.read_bytes()
                code, out, err = run_cli("discover", root, "--output", target, "--json")
                self.assertEqual(code, 1)
                self.assertIn("不覆盖输入", err)
                self.assertEqual(target.read_bytes(), before)
            finally:
                if report_path.exists():
                    report_path.unlink()

    def test_cli_errors_and_help(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code, out, err = run_cli("discover", root / "missing")
            self.assertEqual(code, 1)
            self.assertIn("不存在", err)
            code, out, err = run_cli("discover", write(root / "x.ts", "<TS/>"))
            self.assertEqual(code, 1)
            self.assertIn("不是目录", err)
            code, out, err = run_cli("discover", "--help")
            self.assertEqual(code, 0)
            for needle in ("DIR", "--json", "--output", "--max-depth", "--max-files", "--no-json", "只读"):
                self.assertIn(needle, out)
            code, out, err = run_cli("discover", root, "--max-depth", "-1")
            self.assertEqual(code, 1)
            self.assertIn("不能为负数", err)
            code, out, err = run_cli("discover", root, "--max-files", "0")
            self.assertEqual(code, 1)
            self.assertIn("必须 ≥ 1", err)

    def test_examples_directory_is_discoverable(self) -> None:
        report = discover_resources(_support.EXAMPLES)
        self.assertGreaterEqual(report["counts"]["qt"], 3)
        self.assertGreaterEqual(report["counts"]["json"], 3)
        self.assertGreaterEqual(report["counts"]["gettext"], 3)
        by_rel = {item["relative_path"]: item for item in report["candidates"]}
        self.assertEqual(by_rel["qt/app_en.ts"]["role"], "source")
        self.assertEqual(by_rel["qt/app_zh_CN.ts"]["role"], "translation")
        self.assertEqual(by_rel["json/en.json"]["role"], "source")
        self.assertEqual(by_rel["gettext/app.pot"]["role"], "template")
        self.assertEqual(by_rel["gettext/legacy_zh_CN.po"]["role"], "translation")


if __name__ == "__main__":
    unittest.main()
