#!/usr/bin/env python3
"""运行 Qt / JSON / Gettext 三套端到端示例，并把真实输出写入 examples/REPORT.md。

用法（在仓库根目录，无需安装包）::

    python scripts/run_examples.py

脚本只写 ``examples/_out/**``、``examples/REPORT.md``，并把 Qt 最终产物同步为
``examples/qt/app_zh_CN.ts``（根 README 的演示命令会直接对它做 QA）。
所有示例语料均为项目原创的微型演示数据（“Hanhua Demo”），不含任何专有二进制。
"""

from __future__ import annotations

import gettext as pygettext
import io
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC = PKG_ROOT / "src"
EXAMPLES = PKG_ROOT / "examples"
OUT = EXAMPLES / "_out"
REPORT_PATH = EXAMPLES / "REPORT.md"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from hanhua import __version__  # noqa: E402
from hanhua.adapters import get_adapter  # noqa: E402
from hanhua.vendor import qm_converter as qmc  # noqa: E402


def _rel(path: str | Path) -> str:
    try:
        return Path(path).resolve().relative_to(PKG_ROOT).as_posix()
    except ValueError:
        return str(path)


def _sanitize(text: str) -> str:
    """去掉本机绝对路径（doctor 会报告包所在路径），让报告可移植、可提交。"""
    roots = {
        str(PKG_ROOT),
        str(PKG_ROOT.resolve()),
        PKG_ROOT.as_posix(),
        PKG_ROOT.resolve().as_posix(),
    }
    for root in sorted(roots, key=len, reverse=True):
        text = text.replace(root, "<hanhua-everything>")
    return text


class Runner:
    def __init__(self) -> None:
        self.sections: list[tuple[str, list[dict[str, Any]]]] = []
        self.current: list[dict[str, Any]] | None = None
        self.checks: list[tuple[str, bool, str]] = []

    def section(self, title: str) -> None:
        self.current = []
        self.sections.append((title, self.current))

    def check(self, name: str, condition: bool, detail: str = "") -> None:
        self.checks.append((name, bool(condition), detail))
        if not condition:
            raise AssertionError(f"示例核对失败：{name} {detail}")

    def run(self, *args: object, expect: int = 0) -> subprocess.CompletedProcess[bytes]:
        argv = [str(arg) for arg in args]
        command = [sys.executable, "-m", "hanhua", *argv]
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(command, cwd=PKG_ROOT, env=env, capture_output=True)
        stdout = proc.stdout.decode("utf-8", errors="replace")
        stderr = proc.stderr.decode("utf-8", errors="replace")
        display = "hanhua " + subprocess.list2cmdline(argv)
        if self.current is None:
            raise RuntimeError("section() 尚未调用")
        self.current.append({"cmd": display, "returncode": proc.returncode, "stdout": stdout, "stderr": stderr})
        if proc.returncode != expect:
            raise SystemExit(
                f"命令返回码 {proc.returncode}（期望 {expect}）：{display}\n--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}"
            )
        return proc


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _qa(proc: subprocess.CompletedProcess[bytes]) -> dict[str, Any]:
    return json.loads(proc.stdout.decode("utf-8"))


def run_qt(runner: Runner) -> dict[str, Any]:
    runner.section("1. Qt（TS → TM → TS → QM）")
    runner.run(
        "extract", "--format", "qt", "--input", "examples/qt/app_en.ts",
        "--output", "examples/_out/qt/template.ts", "--target-language", "zh_CN",
    )
    runner.run(
        "tm", "build", "--input", "examples/qt/legacy_zh_CN.ts",
        "--output", "examples/_out/qt/tm.json",
    )
    runner.run(
        "tm", "apply", "--format", "qt",
        "--template", "examples/_out/qt/template.ts",
        "--tm", "examples/_out/qt/tm.json",
        "--output", "examples/_out/qt/zh_CN.after_tm.ts",
        "--report", "examples/_out/qt/tm_apply_report.json",
    )
    runner.run(
        "apply", "--format", "qt",
        "--template", "examples/_out/qt/zh_CN.after_tm.ts",
        "--translation", "examples/qt/manual_zh_CN.ts",
        "--output", "examples/_out/qt/zh_CN.ts",
        "--report", "examples/_out/qt/apply_report.json",
    )
    runner.run(
        "compile", "--format", "qt",
        "--input", "examples/_out/qt/zh_CN.ts",
        "--output", "examples/_out/qt/zh_CN.qm",
    )
    qa_proc = runner.run(
        "qa", "--format", "qt",
        "--source", "examples/qt/app_en.ts",
        "--target", "examples/_out/qt/zh_CN.ts",
        "--output", "examples/_out/qt/qa.json",
    )

    qa = _qa(qa_proc)
    runner.check("Qt QA 通过（0 error / 0 warning / 0 info）", qa["summary"]["passed"] and qa["summary"]["errors"] == 0 and qa["summary"]["warnings"] == 0 and qa["summary"]["infos"] == 0, str(qa["summary"]))
    runner.check("Qt 15 条全部为已完成译文", qa["summary"]["total"] == 15 and qa["summary"]["translated"] == 15 and qa["summary"]["empty"] == 0, str(qa["summary"]))

    tm = _json(OUT / "qt" / "tm.json")
    runner.check("Qt TM：12 条源文 / 13 次出现 / 1 条冲突（Light）", tm["stats"] == {"entries": 12, "occurrences": 13, "conflicts": 1} and tm["conflicts"][0]["source"] == "Light", str(tm["stats"]))
    tm_apply = _json(OUT / "qt" / "tm_apply_report.json")
    runner.check("Qt tm apply：精确填充 13 条，按上下文消歧 0 冲突，仍空 2 条（新增文案）", tm_apply["summary"]["filled"] == 13 and tm_apply["summary"]["filled_via"]["tm_exact"] == 13 and tm_apply["summary"]["conflicts"] == 0 and tm_apply["summary"]["still_empty"] == 2, str(tm_apply["summary"]))
    light_items = [item for item in tm_apply["items"] if item["source"] == "Light"]
    runner.check("Qt 上下文消歧：SettingsPage::Light=浅色，FontPage::Light=细体", sorted((item["context"], item["translation"][0]) for item in light_items) == [("FontPage", "细体"), ("SettingsPage", "浅色")], str(light_items))
    apply_report = _json(OUT / "qt" / "apply_report.json")
    runner.check("Qt apply --translation：补齐 2 条新文案，仍空 0 条", apply_report["summary"]["filled"] == 2 and apply_report["summary"]["filled_via"]["translation"] == 2 and apply_report["summary"]["still_empty"] == 0, str(apply_report["summary"]))

    messages = qmc.parse_qm((OUT / "qt" / "zh_CN.qm").read_bytes())
    by_context_source = {(msg.context, msg.source): msg for msg in messages}
    runner.check("Qt QM 可解析且含 15 条译文", len(messages) == 15, f"messages={len(messages)}")
    runner.check("Qt QM：复数消息保留中文单形式 numerusform", by_context_source[("StatusBar", "%n file(s) selected")].translations == ["已选择 %n 个文件"], str(by_context_source.get(("StatusBar", "%n file(s) selected"))))
    runner.check("Qt QM：上下文消歧与占位符/标签译文正确", by_context_source[("SettingsPage", "Light")].translations == ["浅色"] and by_context_source[("FontPage", "Light")].translations == ["细体"] and by_context_source[("MainWindow", "Welcome back, %1!")].translations == ["欢迎回来，%1！"], "")
    runner.check("Qt QM 的 HTML 标签译文完整", "帮助页面" in by_context_source[("FontPage", 'Show <b>%1</b> in the <a href="help">help</a>')].translations[0], "")

    # 同步为根 README 演示命令引用的示例目标（TS 输出不含时间戳，字节稳定）。
    final_ts = OUT / "qt" / "zh_CN.ts"
    shutil.copyfile(final_ts, EXAMPLES / "qt" / "app_zh_CN.ts")
    runner.check("examples/qt/app_zh_CN.ts 与最新示例产物一致", (EXAMPLES / "qt" / "app_zh_CN.ts").read_bytes() == final_ts.read_bytes(), "")
    return {"qa": qa, "steps": len(runner.current or [])}


def run_json(runner: Runner) -> dict[str, Any]:
    runner.section("2. JSON i18n（嵌套源文 → 点路径工作表 → 目标 JSON）")
    runner.run(
        "extract", "--format", "json", "--input", "examples/json/en.json",
        "--output", "examples/_out/json/template.worksheet.json",
        "--target-language", "zh-CN", "--source-language", "en",
    )
    runner.run(
        "tm", "build", "--input", "examples/json/legacy_zh-CN.json",
        "--source", "examples/json/en.json",
        "--output", "examples/_out/json/tm.json",
    )
    runner.run(
        "tm", "apply", "--format", "json",
        "--template", "examples/_out/json/template.worksheet.json",
        "--tm", "examples/_out/json/tm.json",
        "--output", "examples/_out/json/zh-CN.after_tm.worksheet.json",
        "--report", "examples/_out/json/tm_apply_report.json",
    )
    runner.run(
        "apply", "--format", "json",
        "--template", "examples/_out/json/zh-CN.after_tm.worksheet.json",
        "--translation", "examples/json/manual_zh-CN.json",
        "--output", "examples/_out/json/zh-CN.worksheet.json",
        "--report", "examples/_out/json/apply_report.json",
    )
    runner.run(
        "compile", "--format", "json",
        "--input", "examples/_out/json/zh-CN.worksheet.json",
        "--output", "examples/_out/json/zh-CN.json", "--missing", "source",
    )
    qa_proc = runner.run(
        "qa", "--format", "json",
        "--source", "examples/json/en.json",
        "--target", "examples/_out/json/zh-CN.json",
        "--output", "examples/_out/json/qa.json",
    )

    qa = _qa(qa_proc)
    runner.check("JSON QA 通过（0 error / 0 warning / 0 info）", qa["summary"]["passed"] and qa["summary"]["errors"] == 0 and qa["summary"]["warnings"] == 0 and qa["summary"]["infos"] == 0, str(qa["summary"]))
    runner.check("JSON 12 条全部为已完成译文", qa["summary"]["total"] == 12 and qa["summary"]["translated"] == 12 and qa["summary"]["empty"] == 0, str(qa["summary"]))

    tm = _json(OUT / "json" / "tm.json")
    runner.check("JSON TM：9 条源文 / 10 次出现 / 1 条冲突（Open）", tm["stats"] == {"entries": 9, "occurrences": 10, "conflicts": 1} and tm["conflicts"][0]["source"] == "Open", str(tm["stats"]))
    tm_apply = _json(OUT / "json" / "tm_apply_report.json")
    runner.check("JSON tm apply：填充 8 条，Open 无上下文歧义 → 2 条冲突跳过，2 条无匹配", tm_apply["summary"]["filled"] == 8 and tm_apply["summary"]["conflicts"] == 2 and tm_apply["summary"]["still_empty"] == 4 and tm_apply["summary"]["no_match"] == 2, str(tm_apply["summary"]))
    conflict_keys = sorted(item["key"] for item in tm_apply["items"] if item["reason"] == "conflict")
    runner.check("JSON 冲突条目被记录而非猜测（common.open / status.open）", conflict_keys == ["common.open", "status.open"], str(conflict_keys))
    apply_report = _json(OUT / "json" / "apply_report.json")
    runner.check("JSON apply --translation：补入 4 条（两个 Open + promo + items）", apply_report["summary"]["filled"] == 4 and apply_report["summary"]["filled_via"]["translation"] == 4 and apply_report["summary"]["still_empty"] == 0, str(apply_report["summary"]))

    compiled = _json(OUT / "json" / "zh-CN.json")
    runner.check("JSON 编译输出为嵌套结构（非工作表）", "schema" not in compiled and compiled["app"]["name"] == "汉化演示" and compiled["menu"]["settings"] == "设置", "")
    runner.check("JSON 冲突按上下文/键正确落地：common.open=打开，status.open=营业中", compiled["common"]["open"] == "打开" and compiled["status"]["open"] == "营业中", "")
    runner.check("JSON 占位符原样保留：$1、{percent}、{{count}}、{name}", compiled["promo"] == "立即升级仅需 $1，立省 {percent}%" and compiled["items"] == "购物车中有 {{count}} 件商品" and compiled["welcome"] == "欢迎你，{name}！你有 {count} 条新消息。", "")
    runner.check("JSON HTML 链接完整", 'href="docs"' in compiled["help"] and "文档" in compiled["help"], compiled["help"])
    return {"qa": qa, "steps": len(runner.current or [])}


def run_gettext(runner: Runner) -> dict[str, Any]:
    runner.section("3. Gettext（POT → PO → MO）")
    runner.run(
        "extract", "--format", "gettext", "--input", "examples/gettext/app.pot",
        "--output", "examples/_out/gettext/template.po", "--target-language", "zh_CN",
    )
    runner.run(
        "tm", "build", "--input", "examples/gettext/legacy_zh_CN.po",
        "--output", "examples/_out/gettext/tm.json",
    )
    runner.run(
        "tm", "apply", "--format", "gettext",
        "--template", "examples/_out/gettext/template.po",
        "--tm", "examples/_out/gettext/tm.json",
        "--output", "examples/_out/gettext/zh_CN.after_tm.po",
        "--report", "examples/_out/gettext/tm_apply_report.json",
    )
    runner.run(
        "apply", "--format", "gettext",
        "--template", "examples/_out/gettext/zh_CN.after_tm.po",
        "--translation", "examples/gettext/manual_zh_CN.po",
        "--output", "examples/_out/gettext/zh_CN.po",
        "--report", "examples/_out/gettext/apply_report.json",
    )
    runner.run(
        "compile", "--format", "gettext",
        "--input", "examples/_out/gettext/zh_CN.po",
        "--output", "examples/_out/gettext/zh_CN.mo",
    )
    qa_proc = runner.run(
        "qa", "--format", "gettext",
        "--source", "examples/gettext/app.pot",
        "--target", "examples/_out/gettext/zh_CN.po",
        "--output", "examples/_out/gettext/qa.json",
    )

    qa = _qa(qa_proc)
    runner.check("Gettext QA 通过（0 error / 0 warning / 0 info）", qa["summary"]["passed"] and qa["summary"]["errors"] == 0 and qa["summary"]["warnings"] == 0 and qa["summary"]["infos"] == 0, str(qa["summary"]))
    runner.check("Gettext 10 条全部为已完成译文", qa["summary"]["total"] == 10 and qa["summary"]["translated"] == 10 and qa["summary"]["empty"] == 0, str(qa["summary"]))

    tm = _json(OUT / "gettext" / "tm.json")
    runner.check("Gettext TM：6 条源文 / 7 次出现 / 1 条冲突（Open）", tm["stats"] == {"entries": 6, "occurrences": 7, "conflicts": 1} and tm["conflicts"][0]["source"] == "Open", str(tm["stats"]))
    tm_apply = _json(OUT / "gettext" / "tm_apply_report.json")
    runner.check("Gettext tm apply：填充 7 条（含两个上下文的 Open + 复数），仍空 3 条（fuzzy 需复核 + 新文案）", tm_apply["summary"]["filled"] == 7 and tm_apply["summary"]["still_empty"] == 3 and tm_apply["summary"]["conflicts"] == 0 and tm_apply["summary"]["skipped_fuzzy"] == 0, str(tm_apply["summary"]))
    open_items = [item for item in tm_apply["items"] if item["source"] == "Open"]
    runner.check("Gettext 上下文消歧：menu::Open=打开，status::Open=营业中", sorted((item["context"], item["translation"][0]) for item in open_items) == [("menu", "打开"), ("status", "营业中")], str(open_items))
    apply_report = _json(OUT / "gettext" / "apply_report.json")
    runner.check("Gettext apply --translation：补入 3 条（复核后的 fuzzy 条目 + 2 条新文案）", apply_report["summary"]["filled"] == 3 and apply_report["summary"]["still_empty"] == 0, str(apply_report["summary"]))

    final_units = {unit.uid: unit for unit in get_adapter("gettext").load(OUT / "gettext" / "zh_CN.po").units}
    runner.check("Gettext 最终 PO 不含 fuzzy 标记", not any(unit.extra.get("fuzzy") for unit in final_units.values()), "")

    mo_bytes = (OUT / "gettext" / "zh_CN.mo").read_bytes()
    translations = pygettext.GNUTranslations(io.BytesIO(mo_bytes))
    runner.check("MO 可被 Python gettext 加载（UTF-8 表头）", "charset=UTF-8" in translations.info().get("content-type", ""), str(translations.info()))
    runner.check("MO 单数/命名占位符译文", translations.gettext("Save") == "保存" and translations.gettext("Welcome, %(name)s!") == "欢迎你，%(name)s！" and translations.gettext("Retry in %d seconds") == "将在 %d 秒后重试", "")
    runner.check("MO 复数译文（zh_CN nplurals=1）", translations.ngettext("You have %d new message", "You have %d new messages", 5) == "你有 %d 条新消息", "")
    runner.check("MO msgctxt 译文", translations._catalog.get("menu\x04Open") == "打开" and translations._catalog.get("status\x04Open") == "营业中" and translations._catalog.get("errors\x04File not found: %s") == "找不到文件：%s", "")
    runner.check("MO HTML 富文本标签保留", translations.gettext("Open the <b>settings</b> panel") == "打开<b>设置</b>面板" and translations.gettext("Read the <b>manual</b> first") == "请先阅读<b>手册</b>", "")
    return {"qa": qa, "steps": len(runner.current or [])}


def render_report(runner: Runner, doctor_proc: subprocess.CompletedProcess[bytes], summary: list[tuple[str, dict[str, Any]]]) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines: list[str] = []
    lines.append("# 汉化一切（hanhua-everything）端到端示例运行记录")
    lines.append("")
    lines.append("> 本文件由 `python scripts/run_examples.py` 自动生成，内容全部来自真实运行输出（非手写）。")
    lines.append(f"> 生成时间：{now}；hanhua-everything {__version__}；Python {platform.python_version()}；平台：{platform.platform()}。")
    lines.append("> 示例语料均为项目原创的微型演示数据（“Hanhua Demo”），不含任何专有二进制或大文件。")
    lines.append("")
    lines.append("## 结果总览")
    lines.append("")
    lines.append("| 格式 | 最终条目 | QA 结果 | 复用来源 |")
    lines.append("|---|---:|---|---|")
    for fmt, data in summary:
        qa = data["qa"]
        s = qa["summary"]
        result = f"通过；errors={s['errors']}、warnings={s['warnings']}、infos={s['infos']}；CJK 比例 {s['cjk_ratio']}"
        source = {
            "Qt": "legacy_zh_CN.ts 建 TM（13 条，Light 冲突按上下文消歧）+ manual_zh_CN.ts 补 2 条新文案",
            "JSON": "legacy_zh-CN.json 建 TM（8 条；Open 歧义冲突跳过 2 条）+ manual_zh-CN.json 补 4 条",
            "Gettext": "legacy_zh_CN.po 建 TM（7 条；fuzzy 跳过）+ manual_zh_CN.po 补 3 条（复核 + 新文案）",
        }.get(fmt, "")
        lines.append(f"| {fmt} | {s['total']} | {result} | {source} |")
    lines.append("")
    lines.append("三套示例都完整执行了 `extract → tm build → tm apply → apply --translation → compile → qa`；")
    lines.append("其中 TM 复用既有译文/旧版译法，冲突与 fuzzy 只会跳过并记录，由人工译文文件补齐。")
    lines.append("")
    lines.append("## 断言核对")
    lines.append("")
    lines.append(f"共 {len(runner.checks)} 项核对全部通过（任一失败脚本会以非零退出并中止）：")
    lines.append("")
    for index, (name, ok, _detail) in enumerate(runner.checks, 1):
        lines.append(f"{index}. {'✅' if ok else '❌'} {name}")
    lines.append("")
    lines.append("## 0. 环境自检")
    lines.append("")
    lines.append("### `hanhua doctor`")
    lines.append("")
    lines.append("```text")
    lines.append(_sanitize(doctor_proc.stdout.decode("utf-8", errors="replace")).rstrip())
    lines.append("```")
    lines.append("")
    for section_title, steps in runner.sections:
        lines.append(f"## {section_title}")
        lines.append("")
        for step in steps:
            lines.append(f"### `{step['cmd']}`")
            lines.append("")
            lines.append(f"退出码：{step['returncode']}")
            lines.append("")
            lines.append("输出：")
            lines.append("")
            lines.append("```text")
            stdout = _sanitize(step["stdout"]).rstrip()
            lines.append(stdout if stdout else "（无 stdout）")
            lines.append("```")
            lines.append("")
            if step["stderr"].strip():
                lines.append("stderr：")
                lines.append("")
                lines.append("```text")
                lines.append(_sanitize(step["stderr"]).rstrip())
                lines.append("```")
                lines.append("")
        if section_title.startswith("1. Qt"):
            lines.append("说明：`tm_apply_report.json` 中 `Light` 的两条分别按 `SettingsPage` / `FontPage` 上下文命中；")
            lines.append("`apply_report.json` 显示 `manual_zh_CN.ts` 只补了 2 条新增文案。最终 TS 已同步为 `examples/qt/app_zh_CN.ts`。")
            lines.append("")
        elif section_title.startswith("2. JSON"):
            lines.append("说明：JSON 的模板与 `apply`/`tm apply` 产物是双语工作表（`schema=hanhua.json-i18n-worksheet/1`）；")
            lines.append("`compile` 才输出运行时嵌套 JSON。TM 中 `Open` 有“打开 / 营业中”两种译法且 JSON 没有上下文，")
            lines.append("因此 `tm apply` 报 2 条冲突并跳过，由 `manual_zh-CN.json` 按点路径显式补入；冲突记录见 `tm_apply_report.json`。")
            lines.append("")
        elif section_title.startswith("3. Gettext"):
            lines.append("说明：旧版 PO 中 `Read the <b>manual</b> first` 标记为 fuzzy，`tm build` 跳过该条（不计入 TM），")
            lines.append("`tm apply` 后仍为空；`manual_zh_CN.po` 复核后去掉 fuzzy 标记并补入，另补 2 条新文案。")
            lines.append("`compile` 产出 MO 后由 Python 标准库 `gettext` 实际加载并核对单数、复数、`msgctxt` 与 HTML 译文。")
            lines.append("")
    lines.append("## 复现")
    lines.append("")
    lines.append("```powershell")
    lines.append("cd hanhua-everything")
    lines.append("python scripts/run_examples.py")
    lines.append("python -m unittest discover -s tests -v")
    lines.append("```")
    lines.append("")
    lines.append("> `scripts/run_examples.py` 通过 `python -m hanhua` 调用（自动设置 `PYTHONPATH=src`），无需先安装包；")
    lines.append("> 安装后可直接使用等价的 `hanhua ...` 命令。QA 报告同时打印到 stdout 并写入 `--output` 指定的 JSON 文件。")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    if OUT.exists():
        shutil.rmtree(OUT)
    for sub in ("qt", "json", "gettext"):
        (OUT / sub).mkdir(parents=True, exist_ok=True)

    runner = Runner()
    runner.section("环境自检")
    doctor_proc = runner.run("doctor")
    runner.check("doctor 全部关键检查通过", b"[FAIL]" not in doctor_proc.stdout and "全部关键检查通过".encode() in doctor_proc.stdout, "")

    summary: list[tuple[str, dict[str, Any]]] = []
    summary.append(("Qt", run_qt(runner)))
    summary.append(("JSON", run_json(runner)))
    summary.append(("Gettext", run_gettext(runner)))

    report = render_report(runner, doctor_proc, summary)
    REPORT_PATH.write_text(report, encoding="utf-8", newline="\n")

    print(f"示例全部通过：{len(runner.checks)} 项核对；输出目录 examples/_out/；报告 examples/REPORT.md")
    for fmt, data in summary:
        s = data["qa"]["summary"]
        print(f"  {fmt}: {s['total']} 条全部完成，QA errors={s['errors']} warnings={s['warnings']} infos={s['infos']}，CJK 比例 {s['cjk_ratio']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
