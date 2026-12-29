"""环境与能力自检（``hanhua doctor``）。

不只检查 Python 版本：会用内存/临时目录真实跑一遍 TS→QM→解析、PO→MO→Python
``gettext`` 读取、JSON 嵌套往返、占位符抽取与 CJK 统计，确认引擎当前可用。
"""

from __future__ import annotations

import gettext as pygettext
import io
import json
import platform
import shutil
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .languages import cjk_ratio, cjk_stats, qt_numerus_rules, qt_plural_info
from .model import DOCTOR_SCHEMA
from .placeholders import find_placeholders, markup_multiset


@dataclass(slots=True)
class Check:
    id: str
    title: str
    status: str  # ok | fail | info
    detail: str


def _check_python() -> str:
    current = sys.version_info
    if current < (3, 10):
        raise RuntimeError(f"需要 Python 3.10+，当前为 {platform.python_version()}")
    return f"Python {platform.python_version()}（要求 ≥ 3.10）"


def _check_adapters() -> str:
    from .adapters import available_formats

    names = available_formats()
    missing = [name for name in ("qt", "json", "gettext") if name not in names]
    if missing:
        raise RuntimeError(f"缺少适配器：{', '.join(missing)}")
    return f"已注册：{', '.join(names)}"


def _check_qt_qm() -> str:
    from .vendor import qm_converter as qmc

    messages = [
        qmc.Message(source="Hello, %1!", translations=["你好，%1！"], context="DoctorDemo"),
        qmc.Message(
            source="%n file(s) selected",
            translations=["выбрано %n файл", "выбрано %n файла", "выбрано %n файлов"],
            context="DoctorDemo",
            numerus=True,
        ),
        qmc.Message(source="设置", translations=["Settings"], context="DoctorDemo"),
    ]
    rules = qt_numerus_rules("ru")
    if not rules:
        raise RuntimeError("缺少俄语 NumerusRules（qt_numerus_rules('ru') 返回空）")
    data = qmc.messages_to_qm(messages, numerus_rules=rules)
    sections = qmc._read_sections(data)
    if qmc.SECTION_NUMERUS not in sections:
        raise RuntimeError("QM 缺少 NumerusRules(0x88) 段")
    parsed = qmc.parse_qm(data)
    by_source = {msg.source: msg for msg in parsed}
    if len(parsed) != 3:
        raise RuntimeError(f"QM 往返消息数不符：{len(parsed)} != 3")
    if by_source["Hello, %1!"].translations != ["你好，%1！"]:
        raise RuntimeError("QM 往返译文不一致")
    if by_source["设置"].translations != ["Settings"]:
        raise RuntimeError("QM 往返的非 ASCII 源文（UTF-8）不一致")
    if by_source["%n file(s) selected"].translations != messages[1].translations:
        raise RuntimeError("QM 往返复数形式不一致")
    if qt_plural_info("zh-CN")[0] != 1:
        raise RuntimeError("Qt 中文复数形式数量应为 1")
    return "TS→QM→解析往返一致（中文译文、UTF-8 源文、上下文、俄语 3 形式复数 + NumerusRules 0x88）"


def _check_gettext_mo() -> str:
    from .adapters import get_adapter

    adapter = get_adapter("gettext")
    po_text = (
        'msgid ""\n'
        'msgstr ""\n'
        '"Language: zh_CN\\n"\n'
        '"MIME-Version: 1.0\\n"\n'
        '"Content-Type: text/plain; charset=UTF-8\\n"\n'
        '"Content-Transfer-Encoding: 8bit\\n"\n'
        '"Plural-Forms: nplurals=1; plural=0;\\n"\n'
        "\n"
        'msgid "Hello"\n'
        'msgstr "你好"\n'
        "\n"
        'msgctxt "Menu"\n'
        'msgid "Open"\n'
        'msgstr "打开"\n'
        "\n"
        'msgid "%d file"\n'
        'msgid_plural "%d files"\n'
        'msgstr[0] "%d 个文件"\n'
    )
    with tempfile.TemporaryDirectory(prefix="hanhua-doctor-") as tmp:
        root = Path(tmp)
        po_path = root / "zh_CN.po"
        mo_path = root / "zh_CN.mo"
        po_path.write_text(po_text, encoding="utf-8")
        catalog = adapter.load(po_path)
        result = adapter.compile(catalog, mo_path)
        if result.compiled != 3:
            raise RuntimeError(f"MO 编译条数不符：{result.compiled} != 3")
        translations = pygettext.GNUTranslations(io.BytesIO(mo_path.read_bytes()))
        if translations.gettext("Hello") != "你好":
            raise RuntimeError("MO 单数 lookup 失败")
        if translations.ngettext("%d file", "%d files", 3) != "%d 个文件":
            raise RuntimeError("MO 复数 lookup 失败")
        if translations._catalog.get("Menu\x04Open") != "打开":
            raise RuntimeError("MO msgctxt lookup 失败")
    return "PO→MO→Python gettext 读取一致（含 msgctxt 与复数）"


def _check_json_roundtrip() -> str:
    from .adapters import get_adapter

    adapter = get_adapter("json")
    source = {
        "app": {"title": "Hanhua", "menu": {"save": "Save", "open": "Open"}},
        "welcome": "Hello, {name}!",
    }
    with tempfile.TemporaryDirectory(prefix="hanhua-doctor-") as tmp:
        root = Path(tmp)
        src_path = root / "en.json"
        tpl_path = root / "template.json"
        out_path = root / "zh-CN.json"
        src_path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
        extracted = adapter.extract(src_path, tpl_path, target_language="zh-CN", source_language="en")
        if extracted.entries != 4:
            raise RuntimeError(f"JSON 提取条数不符：{extracted.entries} != 4")
        catalog = adapter.load(tpl_path)
        for unit in catalog.units:
            unit.forms = ["译文：" + unit.source]
        compiled = adapter.compile(catalog, out_path, missing="source")
        output = json.loads(out_path.read_text(encoding="utf-8"))
        keys = []

        def walk(node: dict[str, Any], prefix: str = "") -> None:
            for key, value in node.items():
                full = f"{prefix}.{key}" if prefix else key
                if isinstance(value, dict):
                    walk(value, full)
                else:
                    keys.append(full)

        walk(output)
        if sorted(keys) != ["app.menu.open", "app.menu.save", "app.title", "welcome"]:
            raise RuntimeError(f"JSON 点路径往返不一致：{keys}")
        if output["app"]["menu"]["save"] != "译文：Save":
            raise RuntimeError("JSON 译文未保留")
    return "嵌套 JSON → 点路径工作表 → 嵌套目标 JSON 往返一致（4 条）"


def _check_placeholders() -> str:
    qt = find_placeholders("%2 和 %1", "qt")
    if qt != ["%1", "%2"]:
        raise RuntimeError(f"Qt 占位符抽取异常：{qt}")
    printf = find_placeholders("%1$s has %02d items, %(name)s and %s", "gettext")
    expected_printf = sorted(["%1$s", "%d", "%(name)s", "%s"])
    if printf != expected_printf:
        raise RuntimeError(f"printf 占位符抽取异常：{printf} != {expected_printf}")
    brace = find_placeholders("Hi {name}, {{count}} items for ${user}", "json")
    if brace != sorted(["${user}", "{name}", "{{count}}"]):
        raise RuntimeError(f"花括号/美元占位符抽取异常：{brace}")
    tags = markup_multiset("<b>Hi</b> <a href='#'>link</a>")
    if tags != {"<b>": 1, "</b>": 1, "<a>": 1, "</a>": 1}:
        raise RuntimeError(f"HTML 标签抽取异常：{dict(tags)}")
    return "Qt / printf / 花括号 / ${name} / HTML 标签抽取正常（按多重集合比较）"


def _check_cjk() -> str:
    cjk, other = cjk_stats("你好 world")
    if (cjk, other) != (2, 5):
        raise RuntimeError(f"CJK 统计异常：{(cjk, other)} != (2, 5)")
    ratio = cjk_ratio(cjk, other)
    if abs(ratio - 2 / 7) > 0.001:
        raise RuntimeError(f"CJK 比例异常：{ratio}")
    return f"'你好 world' → CJK 2 字符 / 其他字母 5 个，比例 {ratio:.4f}"


def _check_console_script() -> Check:
    path = shutil.which("hanhua")
    if path:
        return Check("console_script", "console script `hanhua` 可用", "ok", path)
    return Check(
        "console_script",
        "console script `hanhua` 可用",
        "info",
        "未在 PATH 找到 `hanhua`：当前可用 `python -m hanhua`（记得 PYTHONPATH=src 或已安装）；"
        "安装 console script 请在本包目录运行 `python -m pip install -e .`。",
    )


def _check_gui_script() -> Check:
    path = shutil.which("hanhua-gui")
    if path:
        return Check("gui_script", "console script `hanhua-gui` 可用", "ok", path)
    return Check(
        "gui_script",
        "console script `hanhua-gui` 可用",
        "info",
        "未在 PATH 找到 `hanhua-gui`：可运行 `python -m hanhua.gui`，或使用便携包中的 `hanhua-gui.exe`。",
    )


def _check_discovery() -> str:
    from .discover import discover_resources

    with tempfile.TemporaryDirectory(prefix="hanhua-doctor-") as tmp:
        root = Path(tmp)
        (root / "en.json").write_text('{"hello": "Hello"}', encoding="utf-8")
        (root / "zh_CN.po").write_text(
            'msgid ""\nmsgstr ""\n"Language: zh_CN\\n"\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
            'msgid "Hello"\nmsgstr "你好"\n',
            encoding="utf-8",
        )
        report = discover_resources(root)
        kinds = {item["kind"] for item in report["candidates"]}
        if not {"json-i18n", "gettext-po"} <= kinds:
            raise RuntimeError(f"目录发现结果不符合预期：{sorted(kinds)}")
        if report["counts"]["total"] != 2:
            raise RuntimeError(f"目录发现候选数不符：{report['counts']}")
    return "目录发现：JSON 语言包与 Gettext PO 候选识别正常（只读、限深、不修改文件）"


def run_doctor() -> dict[str, Any]:
    checks: list[Check] = []

    def record(check_id: str, title: str, fn: Callable[[], str]) -> None:
        try:
            detail = fn()
            checks.append(Check(check_id, title, "ok", detail))
        except Exception as exc:  # noqa: BLE001 - doctor 要报告失败原因而不是崩溃
            checks.append(Check(check_id, title, "fail", f"{type(exc).__name__}: {exc}"))

    record("python_version", "Python 版本 ≥ 3.10", _check_python)
    record(
        "package",
        "hanhua-everything 可导入",
        lambda: f"hanhua-everything {__version__} @ {Path(__file__).resolve().parent}",
    )
    record("adapters", "适配器注册表", _check_adapters)
    record("discover", "软件目录资源发现", _check_discovery)
    record("qt_qm", "Qt QM 纯 Python 编解码", _check_qt_qm)
    record("gettext_mo", "Gettext MO 纯 Python 编译", _check_gettext_mo)
    record("json_i18n", "JSON i18n 嵌套/点路径往返", _check_json_roundtrip)
    record("placeholders", "占位符与 HTML 标签抽取", _check_placeholders)
    record("cjk", "CJK 比例统计", _check_cjk)
    checks.append(_check_console_script())
    checks.append(_check_gui_script())

    passed = sum(1 for check in checks if check.status == "ok")
    failed = sum(1 for check in checks if check.status == "fail")
    info = sum(1 for check in checks if check.status == "info")
    return {
        "schema": DOCTOR_SCHEMA,
        "tool": f"hanhua-everything {__version__}",
        "version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "ok": failed == 0,
        "passed": passed,
        "failed": failed,
        "info": info,
        "checks": [asdict(check) for check in checks],
    }


def format_doctor(report: dict[str, Any]) -> str:
    labels = {"ok": "[ OK ]", "fail": "[FAIL]", "info": "[INFO]"}
    lines = [f"hanhua-everything {report['version']} · doctor", f"环境：Python {report['python']} / {report['platform']}", ""]
    for check in report["checks"]:
        lines.append(f"{labels.get(check['status'], '[????]')} {check['id']}: {check['detail']}")
    lines.append("")
    verdict = "全部关键检查通过" if report["ok"] else "存在失败项，请先修复后再使用"
    lines.append(f"结果：{report['passed']} 项通过，{report['failed']} 项失败，{report['info']} 项提示 —— {verdict}")
    return "\n".join(lines)


__all__ = ["Check", "format_doctor", "run_doctor"]
