"""产品独立性与仓库治理：版本、布局、文档、CI、零网络/零旧路径审计。"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua import __version__
from hanhua.cli import build_parser

ROOT = _support.ROOT
SRC = _support.SRC

REQUIRED_TOP_LEVEL = [
    "pyproject.toml",
    "README.md",
    "QUICKSTART.md",
    "LICENSE",
    "NOTICE.md",
    "SUPPORT.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    ".gitignore",
    ".gitattributes",
    ".github/workflows/ci.yml",
    "docs/ADAPTERS.md",
    "src/hanhua/discover.py",
    "src/hanhua/gui.py",
    "src/hanhua/py.typed",
    "tests/test_discover.py",
    "tests/test_gui.py",
]


class VersionAndLayoutTests(unittest.TestCase):
    def test_version_is_2_0_0_everywhere(self) -> None:
        self.assertEqual(__version__, "2.0.0")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, r'(?m)^name = "hanhua-everything"$')
        self.assertRegex(pyproject, r'(?m)^version = "2\.0\.0"$')
        self.assertRegex(pyproject, r'(?m)^hanhua = "hanhua\.cli:main"$')
        self.assertRegex(pyproject, r'(?m)^hanhua-gui = "hanhua\.gui:main"$')
        self.assertIn('license = "GPL-3.0-only"', pyproject)
        self.assertIn('license-files = ["LICENSE"]', pyproject)
        self.assertIn("dependencies = []", pyproject)

    def test_cli_identity(self) -> None:
        parser = build_parser()
        self.assertEqual(parser.prog, "hanhua")
        self.assertIn("hanhua-everything", parser.description or "")
        self.assertIn("不是自动翻译器", parser.description or "")
        # discover 子命令与既有命令都在
        subactions = [
            action for action in parser._actions if hasattr(action, "choices") and action.dest == "command"
        ]
        self.assertEqual(len(subactions), 1)
        commands = set(subactions[0].choices or {})
        self.assertEqual(commands, {"doctor", "discover", "extract", "apply", "tm", "compile", "qa"})

    def test_required_files_exist(self) -> None:
        missing = [rel for rel in REQUIRED_TOP_LEVEL if not (ROOT / rel).is_file()]
        self.assertEqual(missing, [], f"缺少发布所需文件：{missing}")
        for rel in ("examples/qt/app_en.ts", "examples/json/en.json", "examples/gettext/app.pot", "scripts/run_examples.py"):
            self.assertTrue((ROOT / rel).is_file(), rel)
        self.assertFalse((ROOT / "packages").exists(), "2.0.0 是根目录布局，不应再有 packages/ 层级")

    def test_license_is_gpl_3(self) -> None:
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("GNU GENERAL PUBLIC LICENSE", text)
        self.assertIn("Version 3, 29 June 2007", text)
        self.assertIn("GPL-3.0-only", (ROOT / "pyproject.toml").read_text(encoding="utf-8"))


class SourceHygieneTests(unittest.TestCase):
    def test_no_legacy_package_paths_or_local_absolute_paths_in_src(self) -> None:
        offenders: list[str] = []
        for path in sorted((SRC / "hanhua").rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            rel = path.relative_to(ROOT).as_posix()
            if "packages/hanhua" in text or "packages\\hanhua" in text:
                offenders.append(f"{rel}: 旧 packages/ 路径")
            if "hanhua-core" in text or "hanhua_core" in text:
                offenders.append(f"{rel}: 旧包名 hanhua-core")
            if re.search(r"D:\\deekseep|[A-Za-z]:\\Users\\", text):
                offenders.append(f"{rel}: 本机绝对路径")
            if re.search(r"(?<![A-Za-z])[A-Za-z]:\\[A-Za-z]", text):
                offenders.append(f"{rel}: Windows 盘符绝对路径")
        self.assertEqual(offenders, [])

    def test_no_network_or_telemetry_modules_imported_in_src(self) -> None:
        banned = re.compile(
            r"^\s*(?:import|from)\s+(urllib|requests|httpx|aiohttp|socket|http\.client|ftplib|smtplib|telnetlib|ssl|websockets?)\b",
            re.MULTILINE,
        )
        offenders: list[str] = []
        for path in sorted((SRC / "hanhua").rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            for match in banned.finditer(text):
                offenders.append(f"{path.relative_to(ROOT).as_posix()}: {match.group(0).strip()}")
        self.assertEqual(offenders, [], "核心与 GUI 必须纯本地、无网络依赖")
        gui_text = (SRC / "hanhua" / "gui.py").read_text(encoding="utf-8")
        # GUI 只允许为“打开输出目录”调用系统文件管理器；不得出现下载/上传/更新检查。
        for needle in ("urlopen", "requests.get", "httpx.", "pip install", "update check", "检查更新"):
            self.assertNotIn(needle, gui_text.lower())

    def test_no_legacy_brand_in_src_or_tests_or_examples(self) -> None:
        # 不直接写出旧实例品牌名（保持本仓库引用为零）；从 README 唯一的生态实例链接提取其仓库 slug 做审计。
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        slugs = re.findall(r"github\.com/mrchen881006-fourth/([A-Za-z0-9._-]+)", readme)
        self.assertEqual(len(slugs), 1, "README 应只在生态实例节链接一次独立实例仓库")
        slug = slugs[0]
        self.assertNotEqual(slug.lower(), "hanhua-everything")
        # 该实例仓库 slug 的词根（去掉 -zh-assistant 等后缀）不应出现在源码、测试、示例或 pyproject 中。
        brand = slug.lower().split("-")[0]
        self.assertGreaterEqual(len(brand), 6)
        targets: list[Path] = []
        targets += sorted((SRC / "hanhua").rglob("*.py"))
        targets += sorted((ROOT / "tests").glob("*.py"))
        targets += [ROOT / "pyproject.toml", ROOT / "scripts" / "run_examples.py"]
        targets += [path for path in sorted((ROOT / "examples").rglob("*")) if path.is_file() and path.suffix in {".json", ".ts", ".po", ".pot", ".md", ".py"}]
        offenders = []
        for path in targets:
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if brand in text.lower():
                offenders.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(offenders, [], "源码/测试/示例中出现了实例品牌引用")

        # README 中生态实例链接只出现一次（同一行/同一节）；全文只允许这个 slug 出现。
        self.assertEqual(readme.lower().count(brand), 1, "README 只能在生态实例节提及一次该实例")

    def test_docs_are_about_hanhua_everything(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for needle in (
            "汉化一切",
            "hanhua-everything",
            "2.0.0",
            "不是自动翻译器",
            "discover",
            "hanhua-gui",
            "生态实例",
            "备份",
            "适配器",
            "GPL-3.0-only",
            "快速开始",
        ):
            self.assertIn(needle, readme, f"README 缺少：{needle}")
        self.assertNotIn("packages/hanhua-core", readme)
        self.assertNotIn("packages\\hanhua-core", readme)
        for doc in ("QUICKSTART.md", "NOTICE.md", "SUPPORT.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "docs/ADAPTERS.md"):
            text = (ROOT / doc).read_text(encoding="utf-8")
            self.assertGreater(len(text.strip()), 200, f"{doc} 内容过短")
            self.assertNotIn("packages/hanhua-core", text, doc)


class GovernanceDocsTests(unittest.TestCase):
    def test_support_statement(self) -> None:
        text = (ROOT / "SUPPORT.md").read_text(encoding="utf-8")
        for needle in (
            "TVi9di5dPQZQySo37uLqEpRuABu13Cia2Ww",
            "TRC-20",
            "10 USDT",
            "自愿",
            "不退款",
            "非购买",
            "风险",
        ):
            self.assertIn(needle, text, f"SUPPORT.md 缺少：{needle}")
        self.assertIn("support-card.png", text, "SUPPORT.md 应展示通用支持卡片二维码")

    def test_notice_attributions(self) -> None:
        text = (ROOT / "NOTICE.md").read_text(encoding="utf-8")
        for needle in ("Hiddify", "Qt", "CLDR", "world-cities", "OpenCC", "未随", "PyInstaller", "GPL-3.0-only"):
            self.assertIn(needle, text, f"NOTICE.md 缺少：{needle}")

    def test_ci_runs_tests_on_python_312_and_313_and_builds_wheel(self) -> None:
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("3.12", ci)
        self.assertIn("3.13", ci)
        self.assertIn("unittest discover -s tests", ci)
        self.assertIn("pip wheel . --no-deps", ci)
        self.assertIn("pull_request", ci)
        for forbidden in ("pypi", "twine upload", "gh-pages", "deploy-pages", "docker push"):
            self.assertNotIn(forbidden, ci.lower(), "CI 不应包含部署/发布步骤")

    def test_git_attributes_and_ignore(self) -> None:
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("* text=auto", attributes)
        self.assertIn("binary", attributes)
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for needle in ("__pycache__", "*.egg-info", "build/", ".venv"):
            self.assertIn(needle, ignore)

    def test_changelog_has_both_versions(self) -> None:
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("2.0.0", text)
        self.assertIn("1.0.0", text)
        for needle in ("discover", "hanhua-gui", "PyInstaller", "wheel", "160"):
            self.assertIn(needle, text)

    def test_local_markdown_links_resolve(self) -> None:
        link_re = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
        missing: list[str] = []
        for doc in ("README.md", "QUICKSTART.md", "SUPPORT.md", "NOTICE.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "docs/ADAPTERS.md"):
            path = ROOT / doc
            text = path.read_text(encoding="utf-8")
            for raw in link_re.findall(text):
                target = raw.strip().split()[0].strip("<>")
                if not target or target.startswith(("#", "http://", "https://", "mailto:")):
                    continue
                target = target.split("#", 1)[0]
                if not target:
                    continue
                if not (path.parent / target).exists():
                    missing.append(f"{doc} -> {raw}")
        self.assertEqual(missing, [], f"文档中的本地链接不存在：{missing}")


class SampleIndependenceTests(unittest.TestCase):
    def test_examples_use_original_demo_corpus(self) -> None:
        report = (ROOT / "examples" / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("Hanhua Demo", report)
        self.assertIn("汉化一切", report)
        # 示例总体积应保持小巧、可随包分发。
        total = sum(path.stat().st_size for path in (ROOT / "examples").rglob("*") if path.is_file())
        self.assertLess(total, 2 * 1024 * 1024, f"examples/ 体积过大：{total} bytes")


if __name__ == "__main__":
    unittest.main()
