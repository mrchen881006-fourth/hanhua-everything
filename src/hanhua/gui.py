"""汉化一切图形界面（Tkinter，纯标准库、不联网）。

入口：``hanhua-gui``（安装后）或 ``python -m hanhua.gui``。也是 PyInstaller
窗口程序 ``hanhua-gui.exe`` 的入口。

界面只做一件事：把已有的本地化流水线（发现 → 提取模板 → 复用 TM / 已有译文
→ QA → 编译）以中文图形界面串起来。**它不是自动翻译器**：不会生成或猜测译文，
也不会把产物安装进目标软件；修改软件前请先备份，并按 README 的“备份与回滚”流程操作。

自检::

    python -m hanhua.gui --self-check            # 构建隐藏窗口并跑通三格式全流程
    python -m hanhua.gui --self-check --headless # 无显示环境：只跑核心流水线
    python -m hanhua.gui --self-check --self-check-output report.json

自检结果以 JSON 写到 stdout（或 --self-check-output 文件），成功退出码 0。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from . import __version__
from .adapters import FormatAdapter, adapter_for_path, get_adapter, resolve_format
from .apply import apply_translations
from .discover import discover_resources
from .errors import HanhuaError, UsageError
from .io_utils import atomic_write_text, dump_json, refuse_output_collision, refuse_same_path
from .languages import DEFAULT_TARGET_LANGUAGE, normalize_language_tag
from .service import build_tm_from_inputs, run_qa_files
from .tm import TranslationMemory

try:  # Tk 在部分 Linux 发行版上是可选组件；缺失时仍允许导入本模块与 --headless 自检。
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    _TK_IMPORT_ERROR: Exception | None = None
except Exception as exc:  # pragma: no cover - 取决于运行环境
    tk = None  # type: ignore[assignment]
    filedialog = None  # type: ignore[assignment]
    messagebox = None  # type: ignore[assignment]
    scrolledtext = None  # type: ignore[assignment]
    ttk = None  # type: ignore[assignment]
    _TK_IMPORT_ERROR = exc

GUI_SELFCHECK_SCHEMA = "hanhua.gui-selfcheck/1"

#: 界面里的格式下拉项（显示文本 → 内部格式名）。
FORMAT_LABELS: dict[str, str] = {
    "auto": "自动识别",
    "qt": "Qt（TS/QM）",
    "json": "JSON i18n",
    "gettext": "Gettext（PO/MO）",
}
_FORMAT_BY_LABEL: dict[str, str] = {label: code for code, label in FORMAT_LABELS.items()}

_FILE_TYPES = [
    ("本地化资源", "*.ts *.qm *.po *.pot *.mo *.json"),
    ("Qt", "*.ts *.qm"),
    ("Gettext", "*.po *.pot *.mo"),
    ("JSON", "*.json"),
    ("所有文件", "*.*"),
]


# ---------------------------------------------------------------------------
# Pure helpers (usable without a display; covered by tests)
# ---------------------------------------------------------------------------


def normalize_target(target_language: str | None) -> str:
    """规范化目标语言；空值回退 zh-CN。"""
    return normalize_language_tag(target_language) or DEFAULT_TARGET_LANGUAGE


def base_stem(path: str | Path) -> str:
    """输入文件名去掉扩展名后的基础名；`.worksheet.json`/`.tm.json` 一并去掉。"""
    name = Path(path).name
    lowered = name.lower()
    for composite in (".worksheet.json", ".tm.json"):
        if lowered.endswith(composite) and len(name) > len(composite):
            return name[: -len(composite)]
    return Path(name).stem


def _safe_target(target_language: str) -> str:
    normalized = normalize_target(target_language)
    return normalized.replace("/", "_").replace("\\", "_") or "target"


def output_paths(
    input_path: str | Path,
    format_name: str,
    target_language: str,
    output_dir: str | Path,
) -> dict[str, Path]:
    """计算 GUI 的确定性输出路径（模板 / 应用后译文 / QA 报告 / 编译产物 / TM / 应用报告）。

    ``format_name`` 可为 auto 或别名（ts/json-i18n/po 等）。
    """
    adapter = adapter_for_path(input_path) if format_name in ("", "auto") else get_adapter(format_name)
    fmt = adapter.name
    base = base_stem(input_path)
    target = _safe_target(target_language)
    out = Path(output_dir)
    if fmt == "qt":
        template = out / f"{base}.template.ts"
        translated = out / f"{base}.{target}.ts"
        compiled = out / f"{base}.{target}.qm"
    elif fmt == "gettext":
        template = out / f"{base}.template.po"
        translated = out / f"{base}.{target}.po"
        compiled = out / f"{base}.{target}.mo"
    elif fmt == "json":
        template = out / f"{base}.template.worksheet.json"
        translated = out / f"{base}.{target}.worksheet.json"
        compiled = out / f"{base}.{target}.json"
    else:  # 自定义适配器：沿用适配器声明的扩展名
        template = out / f"{base}.template{adapter.template_suffix or '.tmp'}"
        translated = out / f"{base}.{target}{adapter.template_suffix or '.tmp'}"
        compiled = out / f"{base}.{target}{adapter.compiled_suffix or '.out'}"
    return {
        "template": template,
        "translated": translated,
        "compiled": compiled,
        "qa": out / f"{base}.{target}.qa.json",
        "tm": out / f"{base}.tm.json",
        "apply_report": out / f"{base}.{target}.apply_report.json",
    }


@dataclass
class GuiPipeline:
    """与界面解耦的三格式流水线（GUI 与 --headless 自检共用，便于测试）。

    每一步都从磁盘读取当前状态：模板固定为 ``paths["template"]``，应用后的译文
    固定为 ``paths["translated"]``；不记录跨步骤的隐藏状态。
    """

    input_path: Path
    format: str = "auto"
    source_language: str = "en"
    target_language: str = DEFAULT_TARGET_LANGUAGE
    output_dir: Path = Path("hanhua-out")
    tm_path: Path | None = None
    translation_path: Path | None = None

    def __post_init__(self) -> None:
        self.input_path = Path(self.input_path).expanduser()
        self.output_dir = Path(self.output_dir).expanduser()
        self.tm_path = Path(self.tm_path).expanduser() if self.tm_path else None
        self.translation_path = Path(self.translation_path).expanduser() if self.translation_path else None
        self.target_language = normalize_target(self.target_language)
        self.source_language = (self.source_language or "").strip()
        if not self.input_path.exists():
            raise UsageError(f"资源文件不存在：{self.input_path}")
        if not self.input_path.is_file():
            raise UsageError(f"资源文件不是普通文件：{self.input_path}")
        fmt = (self.format or "auto").strip().lower()
        if fmt in ("", "auto"):
            adapter_for_path(self.input_path)  # 尽早给出“无法识别格式”的可操作错误
        else:
            resolve_format(fmt)  # 校验格式名/别名
        self.format = fmt

    # ── helpers ────────────────────────────────────────────────────

    @property
    def adapter(self) -> FormatAdapter:
        if self.format in ("", "auto"):
            return adapter_for_path(self.input_path)
        return get_adapter(self.format)

    @property
    def paths(self) -> dict[str, Path]:
        return output_paths(self.input_path, self.format, self.target_language, self.output_dir)

    def _require_tm_or_translation(self) -> None:
        if self.tm_path is None and self.translation_path is None:
            raise UsageError("请先选择 TM 文件或已有译文文件；也可以先点「从已有译文构建 TM」。")
        if self.tm_path is not None and not self.tm_path.is_file():
            raise UsageError(f"TM 文件不存在：{self.tm_path}")
        if self.translation_path is not None and not self.translation_path.is_file():
            raise UsageError(f"已有译文文件不存在：{self.translation_path}")

    # ── steps ──────────────────────────────────────────────────────

    def extract(self) -> dict[str, Any]:
        """从输入资源提取目标语言空模板，写到 ``paths['template']``。"""
        adapter = self.adapter
        output = self.paths["template"]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        refuse_same_path(self.input_path, output, input_role="资源文件", output_role="模板")
        result = adapter.extract(
            self.input_path,
            output,
            target_language=self.target_language,
            source_language=self.source_language,
        )
        return {
            "format": result.format,
            "entries": result.entries,
            "plural_entries": result.plural_entries,
            "skipped_obsolete": result.skipped_obsolete,
            "warnings": list(result.warnings),
            "output": str(output),
        }

    def build_tm(self) -> dict[str, Any]:
        """从「已有译文」文件构建 TM，写到 ``paths['tm']``（JSON 原生译文会与输入源文配对）。"""
        adapter = self.adapter
        if self.translation_path is None:
            raise UsageError("请先选择「已有译文」文件，再构建 TM。")
        if not self.translation_path.is_file():
            raise UsageError(f"已有译文文件不存在：{self.translation_path}")
        output = self.paths["tm"]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        protected: dict[str, str | Path] = {"资源文件": self.input_path, "已有译文": self.translation_path}
        refuse_output_collision(output, protected)
        memory, stats = build_tm_from_inputs(
            [self.translation_path],
            [],
            fmt_override=adapter.name,
            source_path=self.input_path if adapter.name == "json" else None,
            target_language=self.target_language,
        )
        memory.save(output)
        return {"stats": stats, "output": str(output), "target_language": memory.target_language}

    def apply(self) -> dict[str, Any]:
        """把 TM 与/或已有译文应用到模板，写到 ``paths['translated']`` 并写出应用报告。"""
        adapter = self.adapter
        self._require_tm_or_translation()
        template = self.paths["template"]
        if not template.is_file():
            raise UsageError(f"找不到模板：{template}。请先点击「提取模板」。")
        output = self.paths["translated"]
        report_path = self.paths["apply_report"]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        protected: dict[str, str | Path] = {"模板": template, "资源文件": self.input_path}
        if self.tm_path is not None:
            protected["TM"] = self.tm_path
        if self.translation_path is not None:
            protected["已有译文"] = self.translation_path
        refuse_output_collision(output, protected)
        refuse_output_collision(report_path, {**protected, "输出文件": output})

        template_catalog = adapter.load(template)
        tms = [TranslationMemory.load(self.tm_path)] if self.tm_path is not None else []
        overlays = [adapter.load_overlay(self.translation_path)] if self.translation_path is not None else []
        outcome = apply_translations(
            template_catalog,
            tms=tms,
            overlays=overlays,
            match_mode="auto",
            ignore_case=False,
            overwrite=False,
            tm_paths=[str(self.tm_path)] if self.tm_path is not None else [],
            output_path=str(output),
        )
        adapter.write(outcome.catalog, output)
        atomic_write_text(report_path, dump_json(outcome.report))
        return {
            "summary": outcome.report["summary"],
            "conflicts": len(outcome.report.get("conflicts", [])),
            "warnings": list(outcome.report.get("warnings", [])),
            "output": str(output),
            "report": str(report_path),
        }

    def qa(self) -> dict[str, Any]:
        """对“应用后的译文（否则模板）”运行 QA，报告写到 ``paths['qa']``；返回完整报告。"""
        adapter = self.adapter
        paths = self.paths
        target = paths["translated"] if paths["translated"].is_file() else paths["template"]
        if not target.is_file():
            raise UsageError("还没有可检查的译文：请先点击「提取模板」，再点击「应用 TM」。")
        report_path = paths["qa"]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        refuse_output_collision(report_path, {"目标": target, "资源文件": self.input_path})
        report = run_qa_files(
            adapter,
            target,
            source_path=self.input_path,
            target_language=self.target_language,
        )
        atomic_write_text(report_path, dump_json(report))
        report["_report_path"] = str(report_path)
        return report

    def compile(self) -> dict[str, Any]:
        """编译“应用后的译文（否则模板）”为运行时产物，写到 ``paths['compiled']``。"""
        adapter = self.adapter
        paths = self.paths
        source = paths["translated"] if paths["translated"].is_file() else paths["template"]
        if not source.is_file():
            raise UsageError("还没有可编译的文件：请先点击「提取模板」，再点击「应用 TM」。")
        output = paths["compiled"]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        refuse_same_path(source, output, input_role="待编译文件", output_role="编译产物")
        refuse_output_collision(output, {"资源文件": self.input_path})
        catalog = adapter.load(source)
        result = adapter.compile(catalog, output)
        return {
            "kind": result.kind,
            "compiled": result.compiled,
            "skipped_empty": result.skipped_empty,
            "skipped_fuzzy": result.skipped_fuzzy,
            "skipped_obsolete": result.skipped_obsolete,
            "bytes_written": result.bytes_written,
            "warnings": list(result.warnings),
            "output": str(output),
        }


def format_qa_report(report: dict[str, Any]) -> str:
    """把 QA JSON 报告排版成适合 GUI 文本框阅读的中文摘要 + 问题明细。"""
    summary = report.get("summary", {})
    passed = bool(summary.get("passed"))
    ratio = float(summary.get("cjk_ratio", 0.0) or 0.0)
    lines = [
        f"QA 结果：{'通过' if passed else '未通过'}（exit_code={summary.get('exit_code')}）",
        (
            f"条目 {summary.get('total', 0)}：已译 {summary.get('translated', 0)}，空译文 {summary.get('empty', 0)}，"
            f"部分译文 {summary.get('partial', 0)}，目标缺失 {summary.get('missing_in_target', 0)}"
        ),
        (
            f"问题：错误 {summary.get('errors', 0)} / 警告 {summary.get('warnings', 0)} / 提示 {summary.get('infos', 0)}；"
            f"CJK 比例 {ratio:.1%}；目标语言 {report.get('target_language') or '（未标注）'}"
        ),
    ]
    issues = report.get("issues", [])
    severity_labels = {"error": "错误", "warning": "警告", "info": "提示"}
    if issues:
        lines.append("问题明细：")
        for issue in issues[:200]:
            severity = severity_labels.get(str(issue.get("severity")), str(issue.get("severity")))
            where = issue.get("entry") or issue.get("context") or ""
            context = f"（上下文：{issue.get('context')}）" if issue.get("context") else ""
            lines.append(f"  [{severity}] {issue.get('code')}: {issue.get('message')} {where}{context}".rstrip())
        if len(issues) > 200:
            lines.append(f"  …… 其余 {len(issues) - 200} 条见 QA 报告文件。")
    else:
        lines.append("没有发现问题。")
    report_path = report.get("_report_path")
    if report_path:
        lines.append(f"报告文件：{report_path}")
    return "\n".join(lines)


def _open_directory(path: Path) -> None:
    """用系统文件管理器打开目录（不联网、不执行目录里的任何程序）。"""
    system = platform.system()
    if system == "Windows":
        os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606 - 仅打开目录
    elif system == "Darwin":
        subprocess.Popen(["open", str(path)])  # noqa: S603, S607
    else:
        subprocess.Popen(["xdg-open", str(path)])  # noqa: S603, S607


# ---------------------------------------------------------------------------
# Tkinter application
# ---------------------------------------------------------------------------


class HanhuaGui:
    """主窗口。所有按钮处理器返回 bool 并设置 ``last_error``，便于无头自检驱动。"""

    def __init__(self, root: Any, *, self_check: bool = False) -> None:
        if tk is None:  # pragma: no cover - 仅在无 Tk 环境触发
            raise RuntimeError(f"Tkinter 不可用：{_TK_IMPORT_ERROR}")
        self.root = root
        self.self_check = self_check
        self.last_error: str | None = None
        self._candidates: list[dict[str, Any]] = []
        self._busy = False
        self.status_var = tk.StringVar(value="就绪：请选择软件目录并点击「扫描发现」，或直接选择资源文件。")
        self.software_var = tk.StringVar(value="")
        self.input_var = tk.StringVar(value="")
        self.format_var = tk.StringVar(value=FORMAT_LABELS["auto"])
        self.source_var = tk.StringVar(value="en")
        self.target_var = tk.StringVar(value=DEFAULT_TARGET_LANGUAGE)
        self.tm_var = tk.StringVar(value="")
        self.translation_var = tk.StringVar(value="")
        self.output_var = tk.StringVar(value="")

        root.title(f"汉化一切 · Hanhua Everything {__version__}")
        try:
            root.geometry("1120x840")
            root.minsize(920, 660)
        except Exception:  # pragma: no cover
            pass
        self._build_ui()
        self._log(f"汉化一切（Hanhua Everything）{__version__} 界面已就绪。")
        self._log("提示：本工具不是自动翻译器。请先备份原始资源，在独立输出目录中生成并验证译文后再替换。")
        self._log("流程：① 扫描发现并点击候选（或手动选择文件）→ ② 提取模板 → ③ 选择 TM/已有译文 → 应用 TM → ④ QA → ⑤ 编译。")

    # ── UI construction ────────────────────────────────────────────

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=10)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=1)

        # 输入区
        box = ttk.LabelFrame(outer, text="1. 选择软件目录或资源文件", padding=8)
        box.grid(row=0, column=0, sticky="ew")
        box.columnconfigure(1, weight=1)

        ttk.Label(box, text="软件目录").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=3)
        ttk.Entry(box, textvariable=self.software_var).grid(row=0, column=1, sticky="ew", pady=3)
        ttk.Button(box, text="浏览目录…", command=self.on_browse_directory).grid(row=0, column=2, padx=(6, 0), pady=3)
        ttk.Button(box, text="扫描发现", command=self.on_discover).grid(row=0, column=3, padx=(6, 0), pady=3)

        ttk.Label(box, text="资源文件").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=3)
        ttk.Entry(box, textvariable=self.input_var).grid(row=1, column=1, sticky="ew", pady=3)
        ttk.Button(box, text="浏览文件…", command=self.on_browse_file).grid(row=1, column=2, padx=(6, 0), pady=3)

        line = ttk.Frame(box)
        line.grid(row=2, column=0, columnspan=4, sticky="ew", pady=3)
        ttk.Label(line, text="格式").pack(side="left")
        format_box = ttk.Combobox(
            line,
            textvariable=self.format_var,
            values=list(FORMAT_LABELS.values()),
            state="readonly",
            width=18,
        )
        format_box.pack(side="left", padx=(6, 18))
        ttk.Label(line, text="源语言").pack(side="left")
        ttk.Entry(line, textvariable=self.source_var, width=10).pack(side="left", padx=(6, 18))
        ttk.Label(line, text="目标语言").pack(side="left")
        ttk.Entry(line, textvariable=self.target_var, width=10).pack(side="left", padx=(6, 0))
        ttk.Label(line, text="（源语言如 en；目标语言默认 zh-CN）", foreground="#555555").pack(side="left", padx=(10, 0))

        ttk.Label(box, text="TM 文件").grid(row=3, column=0, sticky="w", padx=(0, 6), pady=3)
        ttk.Entry(box, textvariable=self.tm_var).grid(row=3, column=1, sticky="ew", pady=3)
        ttk.Button(box, text="浏览 TM…", command=self.on_browse_tm).grid(row=3, column=2, padx=(6, 0), pady=3)

        ttk.Label(box, text="已有译文").grid(row=4, column=0, sticky="w", padx=(0, 6), pady=3)
        ttk.Entry(box, textvariable=self.translation_var).grid(row=4, column=1, sticky="ew", pady=3)
        ttk.Button(box, text="浏览译文…", command=self.on_browse_translation).grid(row=4, column=2, padx=(6, 0), pady=3)

        ttk.Label(box, text="输出目录").grid(row=5, column=0, sticky="w", padx=(0, 6), pady=3)
        ttk.Entry(box, textvariable=self.output_var).grid(row=5, column=1, sticky="ew", pady=3)
        ttk.Button(box, text="浏览输出…", command=self.on_browse_output).grid(row=5, column=2, padx=(6, 0), pady=3)
        ttk.Label(
            box,
            text="输出目录留空时默认使用「资源文件所在目录/hanhua-out」；不会写入目标软件安装目录。",
            foreground="#555555",
        ).grid(row=6, column=0, columnspan=4, sticky="w", pady=(2, 0))

        # 操作按钮
        actions = ttk.Frame(outer)
        actions.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        buttons = [
            ("① 提取模板", self.on_extract),
            ("构建 TM", self.on_build_tm),
            ("② 应用 TM", self.on_apply),
            ("③ 运行 QA", self.on_qa),
            ("④ 编译", self.on_compile),
            ("打开输出目录", self.on_open_output),
        ]
        for text, command in buttons:
            ttk.Button(actions, text=text, command=command).pack(side="left", padx=(0, 6))

        # 候选 + 日志
        middle = ttk.PanedWindow(outer, orient="horizontal")
        middle.grid(row=2, column=0, sticky="nsew")
        left = ttk.LabelFrame(middle, text="2. 发现的候选资源（点击可填入资源文件与格式）", padding=6)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        self.candidate_list = tk.Listbox(left, height=12, exportselection=False, activestyle="dotbox")
        self.candidate_list.grid(row=0, column=0, sticky="nsew")
        candidate_scroll = ttk.Scrollbar(left, orient="vertical", command=self.candidate_list.yview)
        candidate_scroll.grid(row=0, column=1, sticky="ns")
        self.candidate_list.configure(yscrollcommand=candidate_scroll.set)
        self.candidate_list.bind("<<ListboxSelect>>", self.on_candidate_select)
        middle.add(left, weight=2)

        right = ttk.LabelFrame(middle, text="3. 运行日志", padding=6)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self.log_text = scrolledtext.ScrolledText(right, height=12, wrap="word", state="disabled")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        middle.add(right, weight=3)

        # QA 结果
        qa_box = ttk.LabelFrame(outer, text="4. QA 结果", padding=6)
        qa_box.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        qa_box.columnconfigure(0, weight=1)
        self.qa_text = scrolledtext.ScrolledText(qa_box, height=9, wrap="word", state="disabled")
        self.qa_text.grid(row=0, column=0, sticky="ew")

        ttk.Label(outer, textvariable=self.status_var, anchor="w", foreground="#1f4e79").grid(
            row=4, column=0, sticky="ew", pady=(6, 0)
        )

    # ── small UI utilities ─────────────────────────────────────────

    def _log(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _show_qa(self, text: str) -> None:
        self.qa_text.configure(state="normal")
        self.qa_text.delete("1.0", "end")
        self.qa_text.insert("end", text)
        self.qa_text.configure(state="disabled")

    def _error(self, message: str) -> None:
        self.last_error = message
        self._log(f"[错误] {message}")
        if not self.self_check and messagebox is not None:
            try:
                messagebox.showerror("汉化一切", message)
            except Exception:  # pragma: no cover - 窗口关闭等
                pass

    def _info(self, message: str, title: str = "汉化一切") -> None:
        if not self.self_check and messagebox is not None:
            try:
                messagebox.showinfo(title, message)
            except Exception:  # pragma: no cover
                pass

    def _current_format(self) -> str:
        return _FORMAT_BY_LABEL.get(self.format_var.get().strip(), "auto")

    def _set_format_from_path(self, path: Path) -> None:
        suffix = path.suffix.lower()
        if suffix in (".ts", ".qm"):
            self.format_var.set(FORMAT_LABELS["qt"])
        elif suffix in (".po", ".pot", ".mo"):
            self.format_var.set(FORMAT_LABELS["gettext"])
        elif suffix == ".json":
            self.format_var.set(FORMAT_LABELS["json"])
        else:
            self.format_var.set(FORMAT_LABELS["auto"])

    def _default_output_for(self, path: Path) -> None:
        current = self.output_var.get().strip()
        if not current:
            self.output_var.set(str(path.parent / "hanhua-out"))

    def _collect_pipeline(self) -> GuiPipeline:
        input_text = self.input_var.get().strip()
        if not input_text:
            raise UsageError("请先选择资源文件（可先扫描候选并点击一个，或点击「浏览文件…」手动选择）。")
        input_path = Path(input_text).expanduser()
        if not input_path.exists():
            raise UsageError(f"资源文件不存在：{input_path}")
        if not input_path.is_file():
            raise UsageError(f"资源文件不是普通文件：{input_path}")
        self._default_output_for(input_path)
        output_dir = Path(self.output_var.get().strip()).expanduser()
        tm_text = self.tm_var.get().strip()
        translation_text = self.translation_var.get().strip()
        return GuiPipeline(
            input_path=input_path,
            format=self._current_format(),
            source_language=self.source_var.get().strip(),
            target_language=self.target_var.get().strip(),
            output_dir=output_dir,
            tm_path=Path(tm_text).expanduser() if tm_text else None,
            translation_path=Path(translation_text).expanduser() if translation_text else None,
        )

    def _run(self, title: str, action: Callable[[GuiPipeline], None]) -> bool:
        if self._busy:
            self._error("上一个操作尚未结束，请稍候。")
            return False
        self._busy = True
        self.last_error = None
        self.status_var.set(f"正在{title}…")
        try:
            if tk is not None and self.root is not None:
                try:
                    self.root.configure(cursor="watch")
                    self.root.update_idletasks()
                except Exception:  # pragma: no cover
                    pass
            pipeline = self._collect_pipeline()
            pipeline.output_dir.mkdir(parents=True, exist_ok=True)
            action(pipeline)
            self.status_var.set(f"{title}完成。输出目录：{pipeline.output_dir}")
            return True
        except (HanhuaError, OSError, ValueError, RuntimeError) as exc:
            self._error(f"{title}失败：{exc}")
            self.status_var.set(f"{title}失败，请查看日志。")
            return False
        except Exception as exc:  # noqa: BLE001 - 界面必须把未知错误展示给用户而不是崩溃
            self._error(f"{title}失败：{type(exc).__name__}: {exc}")
            self.status_var.set(f"{title}失败，请查看日志。")
            return False
        finally:
            self._busy = False
            if tk is not None and self.root is not None:
                try:
                    self.root.configure(cursor="")
                    self.root.update_idletasks()
                except Exception:  # pragma: no cover
                    pass

    # ── browse handlers ────────────────────────────────────────────

    def on_browse_directory(self) -> None:
        if filedialog is None:  # pragma: no cover
            return
        initial = self.software_var.get().strip() or None
        chosen = filedialog.askdirectory(title="选择软件目录（只读扫描）", initialdir=initial, mustexist=True)
        if chosen:
            self.software_var.set(chosen)
            if not self.output_var.get().strip():
                self.output_var.set(str(Path(chosen) / "hanhua-out"))
            self._log(f"已选择软件目录：{chosen}。点击「扫描发现」查找候选资源。")

    def on_browse_file(self) -> None:
        if filedialog is None:  # pragma: no cover
            return
        initial = self.software_var.get().strip() or None
        chosen = filedialog.askopenfilename(title="选择本地化资源文件", initialdir=initial, filetypes=_FILE_TYPES)
        if chosen:
            path = Path(chosen)
            self.input_var.set(chosen)
            self._set_format_from_path(path)
            self._default_output_for(path)
            self._log(f"已选择资源文件：{chosen}（格式：{self.format_var.get()}）")

    def on_browse_tm(self) -> None:
        if filedialog is None:  # pragma: no cover
            return
        chosen = filedialog.askopenfilename(title="选择翻译记忆（TM JSON）", filetypes=[("TM JSON", "*.json"), ("所有文件", "*.*")])
        if chosen:
            self.tm_var.set(chosen)
            self._log(f"已选择 TM 文件：{chosen}")

    def on_browse_translation(self) -> None:
        if filedialog is None:  # pragma: no cover
            return
        chosen = filedialog.askopenfilename(title="选择已有译文文件", filetypes=_FILE_TYPES)
        if chosen:
            self.translation_var.set(chosen)
            self._log(f"已选择已有译文：{chosen}")

    def on_browse_output(self) -> None:
        if filedialog is None:  # pragma: no cover
            return
        initial = self.output_var.get().strip() or self.software_var.get().strip() or None
        chosen = filedialog.askdirectory(title="选择输出目录（与目标软件安装目录分开更安全）", initialdir=initial, mustexist=False)
        if chosen:
            self.output_var.set(chosen)
            self._log(f"输出目录：{chosen}")

    # ── discovery ──────────────────────────────────────────────────

    def on_discover(self) -> bool:
        directory = self.software_var.get().strip()
        if not directory:
            input_text = self.input_var.get().strip()
            if input_text:
                directory = str(Path(input_text).expanduser().parent)
                self.software_var.set(directory)
        if not directory:
            self._error("请先选择软件目录（或直接选择资源文件后点击「扫描发现」）。")
            return False
        try:
            report = discover_resources(directory)
        except Exception as exc:  # noqa: BLE001 - 发现失败要展示原因，不崩溃
            self._error(f"扫描发现失败：{exc}")
            return False
        self.last_error = None
        self._candidates = list(report["candidates"])
        self.candidate_list.delete(0, "end")
        role_labels = {
            "source": "疑似源文",
            "translation": "疑似译文",
            "template": "源文/模板",
            "compiled": "已编译",
            "worksheet": "双语工作表",
            "candidate": "待确认",
        }
        for candidate in self._candidates:
            role = role_labels.get(candidate["role"], candidate["role"])
            language = candidate["language"] or "语言未识别"
            self.candidate_list.insert("end", f"[{candidate['format']}] {candidate['relative_path']}（{role}，{language}）")
        scanned = report["scanned"]
        counts = report["counts"]
        self._log(
            f"扫描发现：{scanned['directories']} 个目录、{scanned['files']} 个文件；"
            f"找到 {counts['total']} 个候选（Qt {counts['qt']} / JSON {counts['json']} / Gettext {counts['gettext']}）。"
        )
        for warning in report.get("warnings", []):
            self._log(f"警告：{warning}")
        if scanned["truncated"]:
            self._log("提示：已达深度/文件数上限，结果可能不完整（可调大上限或分目录扫描）。")
        if not self._candidates:
            self._log("未发现可识别的候选资源；可手动选择资源文件，或阅读 README 的格式与适配器说明。")
            self.status_var.set("扫描发现完成：0 个候选")
        else:
            self._log("请点击左侧候选条目填入「资源文件」与「格式」；发现结果只是线索，是否可用取决于软件实际加载机制。")
            self.status_var.set(f"扫描发现完成：{counts['total']} 个候选，点击左侧条目继续。")
        return True

    def on_candidate_select(self, event: Any = None) -> None:
        selection = self.candidate_list.curselection()
        if not selection:
            return
        index = int(selection[0])
        if index >= len(self._candidates):
            return
        candidate = self._candidates[index]
        path = Path(candidate["path"])
        self.input_var.set(str(path))
        fmt = candidate.get("format", "auto")
        self.format_var.set(FORMAT_LABELS.get(fmt, FORMAT_LABELS["auto"]))
        self._default_output_for(path)
        self._log(f"已选择候选：{candidate['relative_path']}（{candidate.get('role', '')}）。{candidate.get('hint', '')}")
        self.status_var.set(f"已填入资源文件：{candidate['relative_path']}（{self.format_var.get()}）")

    # ── action handlers ────────────────────────────────────────────

    def on_extract(self) -> bool:
        def action(pipeline: GuiPipeline) -> None:
            result = pipeline.extract()
            self._log(
                f"已提取 {result['entries']} 条消息（复数 {result['plural_entries']} 条）"
                f"[format={result['format']}, target={normalize_target(pipeline.target_language)}]"
            )
            if result["skipped_obsolete"]:
                self._log(f"已跳过 obsolete/过期条目 {result['skipped_obsolete']} 条。")
            self._log(f"模板：{result['output']}")
            for warning in result["warnings"]:
                self._log(f"提示：{warning}")

        return self._run("提取模板", action)

    def on_build_tm(self) -> bool:
        def action(pipeline: GuiPipeline) -> None:
            built = pipeline.build_tm()
            stats = built["stats"]
            self._log(
                f"TM 已构建：{stats['entries']} 条源文 / {stats['occurrences']} 次出现 / 冲突 {stats['conflicts']} 条；"
                f"目标语言 {built['target_language'] or '（未标注）'}。"
            )
            self._log(f"TM：{built['output']}")
            self.tm_var.set(built["output"])
            self._log("已自动把新 TM 填入「TM 文件」；现在可清空「已有译文」后点击「应用 TM」。")

        return self._run("构建 TM", action)

    def on_apply(self) -> bool:
        def action(pipeline: GuiPipeline) -> None:
            result = pipeline.apply()
            summary = result["summary"]
            via = summary["filled_via"]
            self._log(
                f"已应用（{pipeline.adapter.name}）：共 {summary['total']} 条；保留 {summary['preserved']}；"
                f"填充 {summary['filled']}（已有译文 {via['translation']}，TM 精确 {via['tm_exact']}，TM 规范化 {via['tm_normalized']}）；"
                f"覆盖 {summary['overwritten']}；仍为空 {summary['still_empty']}。"
            )
            self._log(f"译文：{result['output']}")
            if result["conflicts"]:
                self._log(
                    f"有 {result['conflicts']} 条冲突未自动填充（已写入应用报告，请查看后人工补齐或减少歧义）。"
                )
            for warning in result["warnings"]:
                self._log(f"警告：{warning}")
            self._log(f"应用报告：{result['report']}")
            self._info(f"已应用到：\n{result['output']}\n\n仍为空 {summary['still_empty']} 条。请继续点击「运行 QA」。", "应用完成")

        return self._run("应用 TM", action)

    def on_qa(self) -> bool:
        def action(pipeline: GuiPipeline) -> None:
            report = pipeline.qa()
            summary = report["summary"]
            self._show_qa(format_qa_report(report))
            self._log(
                f"QA 完成：{'通过' if summary['passed'] else '未通过'}；错误 {summary['errors']} / 警告 {summary['warnings']} / "
                f"提示 {summary['infos']}；问题 {len(report.get('issues', []))} 条。"
            )
            self._log(f"QA 报告：{report['_report_path']}")
            self._info(
                f"QA {'通过' if summary['passed'] else '未通过'}：错误 {summary['errors']}，警告 {summary['warnings']}，提示 {summary['infos']}。\n详情见下方 QA 结果区。",
                "QA 完成",
            )

        return self._run("运行 QA", action)

    def on_compile(self) -> bool:
        def action(pipeline: GuiPipeline) -> None:
            result = pipeline.compile()
            self._log(
                f"已编译（{result['kind']}）：{result['compiled']} 条 → {result['output']}（{result['bytes_written']} 字节；"
                f"跳过空译文 {result['skipped_empty']} 条、fuzzy {result['skipped_fuzzy']} 条）。"
            )
            for warning in result["warnings"]:
                self._log(f"提示：{warning}")
            self._log("编译产物可以交给产品适配器/安装器；请先在目标软件中验证，不要直接覆盖已安装文件。")
            self._info(f"编译完成：\n{result['output']}\n\n请按 README 的备份/回滚流程进行安装与验证。", "编译完成")

        return self._run("编译", action)

    def on_open_output(self) -> None:
        output_text = self.output_var.get().strip()
        if not output_text:
            input_text = self.input_var.get().strip()
            if not input_text:
                self._error("还没有输出目录：请先选择资源文件并提取模板。")
                return
            output_text = str(Path(input_text).expanduser().parent / "hanhua-out")
            self.output_var.set(output_text)
        output_dir = Path(output_text).expanduser()
        if not output_dir.is_dir():
            self._error(f"输出目录还不存在：{output_dir}。请先执行「提取模板」等操作。")
            return
        try:
            _open_directory(output_dir)
            self._log(f"已在系统文件管理器中打开：{output_dir}")
        except Exception as exc:  # noqa: BLE001
            self._error(f"无法打开输出目录：{exc}。目录位置：{output_dir}")


# ---------------------------------------------------------------------------
# Self-check (headless-friendly, also drives the real Tk widgets)
# ---------------------------------------------------------------------------


def _write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _create_selfcheck_samples(root: Path) -> dict[str, dict[str, Any]]:
    """生成三格式原创微型样例（不依赖 examples/，便携 exe 内也能自检）。"""
    from .vendor import qm_converter as qmc

    samples: dict[str, dict[str, Any]] = {}

    qt_dir = root / "samples" / "qt"
    qt_source = [
        qmc.Message(source="Save", translations=[], context="MainWindow"),
        qmc.Message(source="Hello, %1!", translations=[], context="MainWindow"),
    ]
    qt_legacy = [
        qmc.Message(source="Save", translations=["保存"], context="MainWindow"),
        qmc.Message(source="Hello, %1!", translations=["你好，%1！"], context="MainWindow"),
    ]
    _write_text(qt_dir / "app_en.ts", qmc.messages_to_ts(qt_source, language="en", source_language="en"))
    _write_text(qt_dir / "legacy_zh_CN.ts", qmc.messages_to_ts(qt_legacy, language="zh_CN", source_language="en"))
    samples["qt"] = {"input": qt_dir / "app_en.ts", "translation": qt_dir / "legacy_zh_CN.ts", "use_tm": True, "sample_dir": qt_dir}

    json_dir = root / "samples" / "json"
    json_source = {"app": {"save": "Save", "title": "Hanhua Demo"}, "welcome": "Hello, {name}!"}
    json_legacy = {"app": {"save": "保存", "title": "汉化演示"}, "welcome": "你好，{name}！"}
    _write_text(json_dir / "en.json", json.dumps(json_source, ensure_ascii=False, indent=2) + "\n")
    _write_text(json_dir / "legacy_zh-CN.json", json.dumps(json_legacy, ensure_ascii=False, indent=2) + "\n")
    samples["json"] = {"input": json_dir / "en.json", "translation": json_dir / "legacy_zh-CN.json", "use_tm": False, "sample_dir": json_dir}

    gettext_dir = root / "samples" / "gettext"
    pot_text = (
        "# Hanhua GUI self-check source template.\n"
        "msgid \"\"\n"
        "msgstr \"\"\n"
        "\"Project-Id-Version: Hanhua GUI Self-check 1.0\\n\"\n"
        "\"MIME-Version: 1.0\\n\"\n"
        "\"Content-Type: text/plain; charset=UTF-8\\n\"\n"
        "\"Content-Transfer-Encoding: 8bit\\n\"\n"
        "\n"
        "msgid \"Save\"\n"
        "msgstr \"\"\n"
        "\n"
        "msgid \"Open\"\n"
        "msgstr \"\"\n"
    )
    po_text = (
        "msgid \"\"\n"
        "msgstr \"\"\n"
        "\"Language: zh_CN\\n\"\n"
        "\"MIME-Version: 1.0\\n\"\n"
        "\"Content-Type: text/plain; charset=UTF-8\\n\"\n"
        "\"Content-Transfer-Encoding: 8bit\\n\"\n"
        "\"Plural-Forms: nplurals=1; plural=0;\\n\"\n"
        "\n"
        "msgid \"Save\"\n"
        "msgstr \"保存\"\n"
        "\n"
        "msgid \"Open\"\n"
        "msgstr \"打开\"\n"
    )
    _write_text(gettext_dir / "app.pot", pot_text)
    _write_text(gettext_dir / "legacy_zh_CN.po", po_text)
    samples["gettext"] = {"input": gettext_dir / "app.pot", "translation": gettext_dir / "legacy_zh_CN.po", "use_tm": True, "sample_dir": gettext_dir}
    return samples


def _exercise_pipeline_headless(sample: dict[str, Any], fmt: str, out_dir: Path) -> dict[str, Any]:
    """不创建窗口，直接用 GuiPipeline 跑完整流程。"""
    pipeline = GuiPipeline(
        input_path=sample["input"],
        format=fmt,
        source_language="en",
        target_language="zh-CN",
        output_dir=out_dir,
        translation_path=sample["translation"],
    )
    extracted = pipeline.extract()
    if sample["use_tm"]:
        built = pipeline.build_tm()
        pipeline.tm_path = Path(built["output"])
        pipeline.translation_path = None
    applied = pipeline.apply()
    qa_report = pipeline.qa()
    compiled = pipeline.compile()
    paths = pipeline.paths
    checks = {
        "template_exists": paths["template"].is_file(),
        "applied_exists": paths["translated"].is_file(),
        "qa_passed": bool(qa_report["summary"]["passed"]) and qa_report["summary"]["errors"] == 0 and qa_report["summary"]["warnings"] == 0,
        "compile_exists": paths["compiled"].is_file() and paths["compiled"].stat().st_size > 0,
    }
    return {
        "checks": checks,
        "entries": extracted["entries"],
        "applied": applied["summary"],
        "qa": qa_report["summary"],
        "compiled": {"kind": compiled["kind"], "compiled": compiled["compiled"], "bytes": compiled["bytes_written"]},
        "outputs": {key: path.name for key, path in paths.items()},
    }


def _exercise_pipeline_tk(app: "HanhuaGui", sample: dict[str, Any], fmt: str, out_dir: Path) -> dict[str, Any]:
    """创建真实窗口部件后，按用户点击顺序驱动按钮处理器。"""
    app.software_var.set(str(sample["sample_dir"]))
    app.input_var.set("")
    app.tm_var.set("")
    app.translation_var.set("")
    app.output_var.set(str(out_dir))
    app.format_var.set(FORMAT_LABELS[fmt])
    app.source_var.set("en")
    app.target_var.set("zh-CN")
    checks: dict[str, bool] = {}
    if not app.on_discover():
        raise RuntimeError(f"扫描发现失败：{app.last_error}")
    checks["discovered"] = len(app._candidates) >= 2
    app.input_var.set(str(sample["input"]))
    app.translation_var.set(str(sample["translation"]))
    if not app.on_extract():
        raise RuntimeError(f"提取模板失败：{app.last_error}")
    if sample["use_tm"]:
        if not app.on_build_tm():
            raise RuntimeError(f"构建 TM 失败：{app.last_error}")
        if not app.tm_var.get().strip():
            raise RuntimeError("构建 TM 后未自动填入 TM 路径")
        app.translation_var.set("")
    if not app.on_apply():
        raise RuntimeError(f"应用 TM 失败：{app.last_error}")
    if not app.on_qa():
        raise RuntimeError(f"QA 失败：{app.last_error}")
    qa_text = app.qa_text.get("1.0", "end")
    checks["qa_widget_shows_passed"] = "QA 结果：通过" in qa_text
    if not app.on_compile():
        raise RuntimeError(f"编译失败：{app.last_error}")
    pipeline = app._collect_pipeline()
    paths = pipeline.paths
    checks["template_exists"] = paths["template"].is_file()
    checks["applied_exists"] = paths["translated"].is_file()
    checks["compile_exists"] = paths["compiled"].is_file() and paths["compiled"].stat().st_size > 0
    qa_report = json.loads(paths["qa"].read_text(encoding="utf-8"))
    checks["qa_report_passed"] = bool(qa_report["summary"]["passed"]) and qa_report["summary"]["errors"] == 0
    checks["log_has_compile"] = "已编译" in app.log_text.get("1.0", "end")
    return {
        "checks": checks,
        "qa": qa_report["summary"],
        "compiled": {"output": paths["compiled"].name, "bytes": paths["compiled"].stat().st_size},
        "outputs": {key: path.name for key, path in paths.items()},
        "candidates": [candidate["relative_path"] for candidate in app._candidates],
    }


def run_self_check(*, headless: bool = False) -> dict[str, Any]:
    """GUI 自检：默认构建隐藏 Tk 窗口并按按钮流程跑通三格式；``headless=True`` 只跑核心流水线。"""
    started = time.time()
    report: dict[str, Any] = {
        "schema": GUI_SELFCHECK_SCHEMA,
        "tool": f"hanhua-everything {__version__}",
        "version": __version__,
        "ok": False,
        "ui_mode": "headless" if headless else "tk",
        "ui_built": False,
        "tk_version": "",
        "formats": {},
        "errors": [],
    }
    root = None
    try:
        with tempfile.TemporaryDirectory(prefix="hanhua-gui-selfcheck-") as tmp:
            tmp_root = Path(tmp)
            samples = _create_selfcheck_samples(tmp_root)
            app: HanhuaGui | None = None
            if not headless:
                if tk is None:
                    report["errors"].append(f"Tkinter 不可用：{_TK_IMPORT_ERROR}")
                    return report
                try:
                    root = tk.Tk()
                    root.withdraw()
                    report["tk_version"] = str(tk.TkVersion)
                    app = HanhuaGui(root, self_check=True)
                    root.update_idletasks()
                    report["ui_built"] = True
                except Exception as exc:  # noqa: BLE001
                    report["errors"].append(f"无法创建 Tk 窗口：{type(exc).__name__}: {exc}")
                    return report
            for fmt in ("qt", "json", "gettext"):
                sample = samples[fmt]
                out_dir = sample["sample_dir"] / "hanhua-out"
                try:
                    if app is not None:
                        result = _exercise_pipeline_tk(app, sample, fmt, out_dir)
                    else:
                        result = _exercise_pipeline_headless(sample, fmt, out_dir)
                except Exception as exc:  # noqa: BLE001
                    report["formats"][fmt] = {"checks": {}, "error": f"{type(exc).__name__}: {exc}"}
                    report["errors"].append(f"{fmt} 自检失败：{type(exc).__name__}: {exc}")
                    continue
                failed = [name for name, passed in result["checks"].items() if not passed]
                result["passed"] = not failed
                if failed:
                    report["errors"].append(f"{fmt} 未通过检查：{', '.join(failed)}")
                report["formats"][fmt] = result
    except Exception as exc:  # noqa: BLE001
        report["errors"].append(f"自检异常：{type(exc).__name__}: {exc}")
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:  # pragma: no cover
                pass
    checks = [value for fmt in report["formats"].values() for value in fmt.get("checks", {}).values()]
    report["ok"] = bool(report["ui_built"] or headless) and not report["errors"] and len(checks) >= 12 and all(checks)
    report["elapsed_seconds"] = round(time.time() - started, 3)
    return report


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _force_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hanhua-gui",
        description="汉化一切（Hanhua Everything）图形界面：纯标准库 Tkinter，不联网，不是自动翻译器。",
    )
    parser.add_argument("--version", action="version", version=f"hanhua-everything {__version__}")
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="不进入主循环：构建隐藏窗口并按按钮流程跑通 发现→提取→应用→QA→编译（输出 JSON，退出码 0 表示通过）。",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="仅与 --self-check 连用：不创建窗口，只验证核心流水线（无显示环境或未安装 Tk 时用）。",
    )
    parser.add_argument(
        "--self-check-output",
        metavar="PATH",
        default=None,
        help="与 --self-check 连用：把 JSON 自检报告写入文件（窗口程序没有控制台时用）。",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    # 窗口程序（PyInstaller --windowed）下 stdout/stderr 可能为 None；重定向到 devnull 避免 print 崩溃。
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    _force_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.headless and not args.self_check:
        parser.error("--headless 只能与 --self-check 一起使用。")
    if args.self_check_output and not args.self_check:
        parser.error("--self-check-output 只能与 --self-check 一起使用。")
    if args.self_check:
        output = Path(args.self_check_output).expanduser() if args.self_check_output else None
        if output is not None and output.exists() and output.is_dir():
            parser.error(f"--self-check-output 需要文件路径，但 {output} 是目录。")
        report = run_self_check(headless=args.headless)
        text = dump_json(report)
        if output is not None:
            atomic_write_text(output, text)
        else:
            # 指定了 --self-check-output 时以文件为准：窗口程序（无控制台/句柄不可写）
            # 也能可靠拿到结果，避免解释器退出时刷新 stdout 失败。
            sys.stdout.write(text)
        return 0 if report["ok"] else 1
    if tk is None:
        print(
            f"无法启动图形界面：Tkinter 不可用（{_TK_IMPORT_ERROR}）。"
            "Windows 官方 Python 自带 Tk；Linux 请安装 python3-tk，或改用 hanhua 命令行。",
            file=sys.stderr,
        )
        return 1
    try:
        root = tk.Tk()
    except Exception as exc:  # noqa: BLE001
        print(f"无法创建窗口（可能没有可用的显示环境）：{exc}。可改用 hanhua 命令行。", file=sys.stderr)
        return 1
    HanhuaGui(root)
    root.mainloop()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

__all__ = [
    "FORMAT_LABELS",
    "GUI_SELFCHECK_SCHEMA",
    "GuiPipeline",
    "HanhuaGui",
    "base_stem",
    "build_parser",
    "format_qa_report",
    "main",
    "output_paths",
    "run_self_check",
]
