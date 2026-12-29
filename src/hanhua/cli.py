"""命令行入口：``hanhua`` / ``python -m hanhua``。

退出码约定：0 = 成功（或 QA 通过）；1 = 可预期错误（文件/格式/参数组合/QA 不通过）；
2 = argparse 用法错误（未知参数、缺必填项等）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from .adapters import format_help, get_adapter
from .apply import apply_translations
from .discover import (
    DEFAULT_MAX_DEPTH,
    DEFAULT_MAX_FILES,
    discover_resources,
    format_discovery,
)
from .doctor import format_doctor, run_doctor
from .errors import HanhuaError, UsageError
from .io_utils import (
    atomic_write_text,
    dump_json,
    refuse_output_collision,
    refuse_same_path,
)
from .languages import DEFAULT_TARGET_LANGUAGE
from .service import build_tm_from_inputs, run_qa_files
from .tm import TranslationMemory

_EPILOG = """\
工作流（不原地修改输入，输出必须写到新路径）：
  extract → (tm build → tm apply / apply) → qa → compile

三格式快速示例（在仓库根目录执行）：
  hanhua extract --format qt --input examples/qt/app_en.ts --output out/template.ts
  hanhua tm build --input examples/qt/app_zh_CN.ts --output out/tm.json
  hanhua apply --format qt --template out/template.ts --tm out/tm.json --output out/zh_CN.ts
  hanhua qa --format qt --source examples/qt/app_en.ts --target out/zh_CN.ts --output out/qa.json
  hanhua compile --format qt --input out/zh_CN.ts --output out/zh_CN.qm

先看看一个软件目录里有哪些可本地化资源（只读）：
  hanhua discover "C:\\Program Files\\SomeApp"
  hanhua discover examples --json

核心约定：
  * 只填空译文；--overwrite 才会覆盖模板里已有译文；冲突/形式不符/fuzzy 只记录不猜测。
  * qa 的 JSON 报告始终打印到 stdout；--output 同时写入文件；默认 error 级问题非零退出。
  * JSON 的模板/中间产物是双语工作表（*.worksheet.json 或任意 .json 文件名，按 schema 识别），
    compile 才输出运行时使用的目标 locale JSON。
  * 目标语言默认 zh-CN；Qt/Gettext 已带语言元数据时以文件为准，可用 --target-language 覆盖 QA。

完整说明与已知限制见 README.md。
"""


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------


def _add_format(parser: argparse.ArgumentParser, *, required: bool = True) -> None:
    parser.add_argument(
        "--format",
        "-f",
        required=required,
        default=None,
        metavar="FORMAT",
        help=f"格式：{format_help()}。可写别名（ts/qm/json-i18n/po/pot 等）。",
    )


def _add_match_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--match",
        choices=("auto", "exact", "normalized"),
        default="auto",
        help="TM 匹配：auto=先精确后规范化（默认）；exact=仅原样；normalized=仅规范化（NFKC、折叠空白）。",
    )
    parser.add_argument(
        "--ignore-case",
        action="store_true",
        help="规范化匹配时忽略大小写（casefold）；精确匹配始终区分大小写。",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="覆盖模板中已有的非空译文（默认只填空译文；无可用来源时不会清空原文）。",
    )
    parser.add_argument(
        "--report",
        metavar="PATH",
        default=None,
        help="把逐条 apply 结果（含冲突、跳过原因）写成 JSON 文件。",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hanhua",
        description=(
            "hanhua-everything（汉化一切）—— 通用本地化流水线：Qt TS/QM、JSON i18n、Gettext PO/MO；"
            "翻译记忆（TM）、占位符/复数/空译文 QA、纯 Python 编译。它不是自动翻译器。"
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"hanhua-everything {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>", required=True)

    # doctor ------------------------------------------------------------
    p = sub.add_parser(
        "doctor",
        help="自检：Python 版本、适配器、QM/MO/JSON 往返、占位符与 CJK 引擎",
        description="运行环境与引擎自检；会真实执行一次 QM/MO/JSON 往返。控制台脚本缺失只作提示，不影响退出码。",
    )
    p.add_argument("--json", action="store_true", help="输出机器可读 JSON（默认人类可读文本）。")
    p.set_defaults(handler=_cmd_doctor)

    # discover ----------------------------------------------------------
    p = sub.add_parser(
        "discover",
        help="扫描软件目录，发现可能的 Qt / Gettext / JSON i18n 资源（只读、有限深度）",
        description=(
            "只读扫描一个软件目录，寻找可能的本地化资源并给出格式、角色、检测到的语言与下一步命令提示。"
            "识别 Qt .ts/.qm、Gettext .po/.pot/.mo 与语言包形状的 JSON（跳过 package.json 等配置）；"
            "不进入隐藏目录、node_modules、.git 等，不跟随符号链接，不修改任何文件。"
            "发现结果只是线索，是否能用于汉化仍取决于软件实际加载机制。"
        ),
    )
    p.add_argument("directory", metavar="DIR", help="要扫描的软件目录（只读）")
    p.add_argument("--json", action="store_true", help="输出机器可读 JSON（默认人类可读文本）。")
    p.add_argument("--output", "-o", default=None, metavar="PATH", help="同时把 JSON 报告写入该文件（UTF-8）。")
    p.add_argument(
        "--max-depth",
        type=int,
        default=DEFAULT_MAX_DEPTH,
        metavar="N",
        help=f"向下进入的子目录层数，0 表示只看根目录（默认 {DEFAULT_MAX_DEPTH}）。",
    )
    p.add_argument(
        "--max-files",
        type=int,
        default=DEFAULT_MAX_FILES,
        metavar="N",
        help=f"最多检查的普通文件数（默认 {DEFAULT_MAX_FILES}），达到后停止并提示结果可能不完整。",
    )
    p.add_argument("--no-json", action="store_true", help="不扫描 JSON 文件（只找 Qt 与 Gettext 资源）。")
    p.set_defaults(handler=_cmd_discover)

    # extract -----------------------------------------------------------
    p = sub.add_parser(
        "extract",
        help="从源资源提取目标语言空模板（保留上下文/复数/注释）",
        description=(
            "读取源资源并输出目标语言的空模板。Qt 输出 .ts（保留 context/comment/location/numerus）；"
            "Gettext 输出带目标语言表头的 .po；JSON 输出双语工作表（schema=hanhua.json-i18n-worksheet/1）。"
            "不扫描 C++/QML 源码，Qt 源目录请先用 lupdate 生成 .ts。"
        ),
    )
    _add_format(p)
    p.add_argument("--input", "-i", required=True, metavar="PATH", help="源资源文件（.ts/.qm、.json、.pot/.po）")
    p.add_argument("--output", "-o", required=True, metavar="PATH", help="输出模板路径（不能与输入相同）")
    p.add_argument(
        "--target-language",
        default=DEFAULT_TARGET_LANGUAGE,
        metavar="TAG",
        help=f"目标语言（默认 {DEFAULT_TARGET_LANGUAGE}；zh_CN / zh-CN / en / ru 等均可，决定复数槽位）。",
    )
    p.add_argument("--source-language", default="", metavar="TAG", help="可选：写入模板的源语言标记（覆盖文件元数据）。")
    p.set_defaults(handler=_cmd_extract)

    # apply -------------------------------------------------------------
    p = sub.add_parser(
        "apply",
        help="把 TM 和/或已有译文文件应用到模板（默认只填空译文）",
        description=(
            "把已有译文文件（--translation，按 uid 精确覆盖：Qt=context+source+comment；Gettext=msgctxt+msgid+复数；"
            "JSON=点路径）与翻译记忆（--tm，精确/规范化匹配、上下文优先）应用到模板。"
            "默认只填空译文并保留已有译文；冲突、fuzzy、形式数量不符只记录在报告中，不强行填充。"
        ),
    )
    _add_format(p)
    p.add_argument("--template", required=True, metavar="PATH", help="模板文件（extract 产物；JSON 必须是工作表）")
    p.add_argument("--output", "-o", required=True, metavar="PATH", help="输出文件路径（不能与模板或任何输入相同）")
    p.add_argument("--tm", action="append", default=[], metavar="PATH", help="TM 文件（可重复，目标语言须兼容）")
    p.add_argument(
        "--translation",
        action="append",
        default=[],
        metavar="PATH",
        help="已有译文文件（可重复；Qt .ts/.qm，Gettext .po，JSON 工作表或原生 JSON）",
    )
    _add_match_options(p)
    p.set_defaults(handler=_cmd_apply)

    # tm ----------------------------------------------------------------
    tm = sub.add_parser("tm", help="翻译记忆：build 构建（记录冲突）/ apply 应用到模板", description="翻译记忆（TM）子命令。")
    tm_sub = tm.add_subparsers(dest="tm_command", metavar="<tm-command>", required=True)

    p = tm_sub.add_parser(
        "build",
        help="从已译文件（TS/QM/PO/JSON 工作表/配对 JSON）或平行语料构建 TM",
        description=(
            "从已译 Qt .ts/.qm、Gettext .po、JSON 工作表（*.worksheet.json）或原生 JSON 源/译配对、"
            "以及平行语料（--corpus .jsonl/.json/.tsv）构建 TM。--input 可按扩展名自动识别格式并可混合；"
            "同一源文出现多种译文时记录在 TM 的 conflicts 中，apply 时无法按上下文唯一确定就不自动填充。"
        ),
    )
    p.add_argument("--input", "-i", action="append", default=[], metavar="PATH", help="已译文件（可重复；自动识别 .ts/.qm/.po/.pot/.json）")
    p.add_argument("--corpus", action="append", default=[], metavar="PATH", help="平行语料（可重复；.jsonl/.ndjson/.json/.tsv）")
    p.add_argument(
        "--source",
        default=None,
        metavar="PATH",
        help="原生 JSON 源/译配对时的另一份 JSON：--input zh-CN.json --source en.json；"
        "若文件名带语言码，会自动识别哪份是译文（如 --input en.json --source existing_zh.json 也可）。",
    )
    _add_format(p, required=False)
    p.add_argument("--target-language", default="", metavar="TAG", help="TM 目标语言（默认取输入文件元数据/文件名；语料可用它指定）")
    p.add_argument("--output", "-o", required=True, metavar="PATH", help="输出 TM JSON 路径（建议 .json）")
    p.set_defaults(handler=_cmd_tm_build)

    p = tm_sub.add_parser(
        "apply",
        help="把 TM 应用到模板（只填空译文；记录冲突与跳过）",
        description="等价于只带 --tm 的 `hanhua apply`：按精确/规范化匹配填充空译文，上下文优先；冲突/形式不符不自动填充。",
    )
    _add_format(p)
    p.add_argument("--template", required=True, metavar="PATH", help="模板文件（extract 产物）")
    p.add_argument("--output", "-o", required=True, metavar="PATH", help="输出文件路径（不能与模板或 TM 相同）")
    p.add_argument("--tm", action="append", required=True, metavar="PATH", help="TM 文件（可重复，目标语言须兼容）")
    _add_match_options(p)
    p.set_defaults(handler=_cmd_tm_apply)

    # compile -----------------------------------------------------------
    p = sub.add_parser(
        "compile",
        help="编译：Qt TS→QM；Gettext PO→MO（或规范化 PO）；JSON 工作表→目标 locale JSON",
        description=(
            "校验结构后输出运行时产物。Qt：只编译全部形式非空的已译消息，空/未完成消息跳过（运行时回退源文）；"
            "多形式语言写入 NumerusRules。Gettext：默认输出 MO（跳过空译文与 fuzzy）；"
            "若 --output 以 .po 结尾则输出规范化 PO。JSON：输出嵌套/扁平目标 JSON，--missing 控制缺键行为。"
        ),
    )
    _add_format(p)
    p.add_argument("--input", "-i", required=True, metavar="PATH", help="待编译文件（.ts / .po / JSON 工作表）")
    p.add_argument("--output", "-o", default=None, metavar="PATH", help="输出路径（默认：Qt→同名 .qm；Gettext→同名 .mo；JSON→<名>.compiled.json）")
    p.add_argument("--style", choices=("auto", "nested", "flat"), default="auto", help="仅 JSON：输出嵌套或扁平结构（默认沿用工作表 style）")
    p.add_argument(
        "--missing",
        choices=("source", "empty", "omit"),
        default="source",
        help="仅 JSON：缺失译文如何处理：source=回退源文（默认）/ empty=写空串 / omit=省略该键",
    )
    p.set_defaults(handler=_cmd_compile)

    # qa ----------------------------------------------------------------
    p = sub.add_parser(
        "qa",
        help="质量检查：空译文、占位符、HTML 标签、Qt/Gettext 复数、fuzzy、未翻译、CJK 比例",
        description=(
            "输出 JSON 报告到 stdout（--output 同时写文件）。默认 error 级问题（空译文、占位符/标签不一致、"
            "复数形式数量不符、缺失条目等）导致退出码 1；warning 级（疑似未翻译、低 CJK 比例、fuzzy、多余条目）"
            "默认不影响退出码，可用 --fail-on warning 收紧。"
        ),
    )
    _add_format(p)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", "-i", metavar="PATH", help="单文件模式：双语模板或目标文件（TS/QM、PO、JSON 工作表）")
    group.add_argument("--target", metavar="PATH", help="配对模式：目标文件（配合 --source；JSON 原生译文必须用此模式）")
    p.add_argument("--source", default=None, metavar="PATH", help="源文件/模板（配对 QA；缺失条目会报 MISSING_IN_TARGET）")
    p.add_argument("--output", "-o", default=None, metavar="PATH", help="同时把 JSON 报告写入该文件（stdout 仍输出报告）")
    p.add_argument("--target-language", default=None, metavar="TAG", help="覆盖目标语言（影响复数数量与 CJK 检查；默认取文件元数据/文件名）")
    p.add_argument("--min-cjk-ratio", type=float, default=0.3, metavar="0..1", help="CJK 目标语言的最低 CJK 比例，低于则 warning（默认 0.3）")
    p.add_argument("--allow-empty", action="store_true", help="把空译文从 error 降级为 warning（阶段性检查用）")
    p.add_argument("--fail-on", choices=("error", "warning", "never"), default="error", help="退出阈值（默认 error）")
    p.add_argument(
        "--placeholder-families",
        default="auto",
        metavar="LIST",
        help="启用的占位符族：auto（按格式默认）/ none / all / 逗号列表（qt,printf,brace,dollar,html）。"
        "已知不适用时可关闭，例如 --placeholder-families brace,dollar,html。",
    )
    p.set_defaults(handler=_cmd_qa)

    return parser


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def _cmd_doctor(args: argparse.Namespace) -> int:
    report = run_doctor()
    if args.json:
        sys.stdout.write(dump_json(report))
    else:
        print(format_doctor(report))
    return 0 if report["ok"] else 1


def _cmd_discover(args: argparse.Namespace) -> int:
    output_path = Path(args.output) if args.output else None
    if output_path is not None and output_path.exists() and output_path.is_dir():
        raise UsageError(f"--output 需要文件路径，但 {output_path} 是目录。")
    report = discover_resources(
        args.directory,
        max_depth=args.max_depth,
        max_files=args.max_files,
        include_json=not args.no_json,
    )
    text = dump_json(report)
    if output_path is not None:
        resolved_output = output_path.resolve()
        for candidate in report["candidates"]:
            if Path(candidate["path"]).resolve() == resolved_output:
                raise UsageError(
                    f"--output 指向了扫描到的候选资源 {candidate['relative_path']}；"
                    "discover 不覆盖输入，请换一个输出路径。"
                )
        atomic_write_text(output_path, text)
    if args.json:
        sys.stdout.write(text)
    else:
        print(format_discovery(report))
        if output_path is not None:
            print(f"JSON 报告: {output_path}")
    return 0


def _cmd_extract(args: argparse.Namespace) -> int:
    adapter = get_adapter(args.format)
    source_path = Path(args.input)
    output_path = Path(args.output)
    refuse_same_path(source_path, output_path, input_role="源文件", output_role="输出模板")
    result = adapter.extract(
        source_path,
        output_path,
        target_language=args.target_language,
        source_language=args.source_language,
    )
    print(f"已提取 {result.entries} 条消息（其中复数 {result.plural_entries} 条）[format={result.format}, target={result.target_language}]")
    if result.skipped_obsolete:
        print(f"已跳过 obsolete/过期条目 {result.skipped_obsolete} 条")
    print(f"模板: {result.output}")
    for warning in result.warnings:
        print(f"提示: {warning}", file=sys.stderr)
    return 0


def _print_apply_result(report: dict[str, Any], output_path: Path, report_path: str | None) -> None:
    summary = report["summary"]
    via = summary["filled_via"]
    print(
        f"已应用（{report['format']}）: 共 {summary['total']} 条；保留 {summary['preserved']}"
        + (f"（其中部分复数保留 {summary['partial_preserved']}）" if summary["partial_preserved"] else "")
        + f"；填充 {summary['filled']}（翻译文件 {via['translation']}，TM 精确 {via['tm_exact']}，TM 规范化 {via['tm_normalized']}）"
        + f"；覆盖 {summary['overwritten']}；仍为空 {summary['still_empty']}"
    )
    print(f"产物: {output_path}")
    for conflict in report.get("conflicts", []):
        variants = " | ".join(
            f"{'/'.join(variant['forms'])}" + (f"（{variant['context']}）" if variant.get("context") else "")
            for variant in conflict.get("variants", [])
        )
        print(f"冲突未填充: {conflict['key']!r} — {conflict.get('message', '')} 变体: {variants or '（见报告）'}", file=sys.stderr)
    for warning in report.get("warnings", []):
        print(f"警告: {warning}", file=sys.stderr)
    if report_path:
        print(f"报告: {report_path}")
    elif report.get("conflicts") or report.get("warnings"):
        print("提示: 加 --report apply.json 可保存逐条动作、冲突变体与跳过原因。", file=sys.stderr)


def _run_apply(args: argparse.Namespace, translation_paths: Sequence[str]) -> int:
    adapter = get_adapter(args.format)
    template_path = Path(args.template)
    output_path = Path(args.output)
    tm_paths = [Path(path) for path in (args.tm or [])]
    translation_files = [Path(path) for path in translation_paths]
    report_path = Path(args.report) if args.report else None

    protected: dict[str, str | Path] = {"模板": template_path}
    for index, path in enumerate(tm_paths):
        protected[f"TM[{index}]"] = path
    for index, path in enumerate(translation_files):
        protected[f"译文文件[{index}]"] = path
    refuse_output_collision(output_path, protected)
    if report_path is not None:
        refuse_output_collision(report_path, {**protected, "输出文件": output_path})

    template = adapter.load(template_path)
    tms = [TranslationMemory.load(path) for path in tm_paths]
    overlays = [adapter.load_overlay(path) for path in translation_files]

    outcome = apply_translations(
        template,
        tms=tms,
        overlays=overlays,
        match_mode=args.match,
        ignore_case=args.ignore_case,
        overwrite=args.overwrite,
        tm_paths=[str(path) for path in tm_paths],
        output_path=str(output_path),
    )
    adapter.write(outcome.catalog, output_path)
    if report_path is not None:
        atomic_write_text(report_path, dump_json(outcome.report))
    _print_apply_result(outcome.report, output_path, str(report_path) if report_path else None)
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    if not args.tm and not args.translation:
        raise UsageError(
            "apply 需要至少一个 `--tm <TM 文件>` 或 `--translation <已有译文文件>`。"
            "若只想提取模板请用 extract；只想用 TM 也可用 `hanhua tm apply`。"
        )
    return _run_apply(args, args.translation)


def _cmd_tm_apply(args: argparse.Namespace) -> int:
    return _run_apply(args, [])


def _cmd_tm_build(args: argparse.Namespace) -> int:
    output_path = Path(args.output)
    protected: dict[str, str | Path] = {}
    for index, path in enumerate(args.input or []):
        protected[f"输入文件[{index}]"] = path
    for index, path in enumerate(args.corpus or []):
        protected[f"平行语料[{index}]"] = path
    if args.source:
        protected["源文件/配对文件"] = args.source
    refuse_output_collision(output_path, protected)

    memory, stats = build_tm_from_inputs(
        args.input or [],
        args.corpus or [],
        fmt_override=args.format,
        source_path=args.source,
        target_language=args.target_language,
    )
    memory.save(output_path)

    target = stats.get("target_language") or ""
    print(
        f"TM 已构建: {stats['entries']} 条源文 / {stats['occurrences']} 次出现 / 冲突 {stats['conflicts']} 条；"
        f"跳过空译文 {stats['skipped_empty']} 条（文件）、{stats['corpus_skipped_empty']} 条（语料），fuzzy {stats['skipped_fuzzy']} 条"
    )
    print(f"目标语言: {target or '（未标注）'}")
    if stats.get("skipped_empty_source"):
        print(f"提示: 跳过 source 为空的消息 {stats['skipped_empty_source']} 条。", file=sys.stderr)
    print(f"TM: {output_path}")
    if not stats["entries"]:
        print("警告: 未从输入中得到任何已译条目（空译文/fuzzy 会被跳过）；请检查输入文件是否真的包含译文。", file=sys.stderr)

    conflicts = memory.to_dict()["conflicts"]
    for conflict in conflicts[:10]:
        variant_text = " | ".join(
            f"{'/'.join(variant['forms'])}" + (f"（{variant['context']}）" if variant.get("context") else "")
            for variant in conflict.get("variants", [])
        )
        plural_mark = " [复数]" if conflict.get("plural") else ""
        print(
            f"冲突已记录: {conflict['source']!r}{plural_mark} — {variant_text}；apply 时优先按上下文消歧，无法消歧则不自动填充。",
            file=sys.stderr,
        )
    if len(conflicts) > 10:
        print(f"提示: 其余 {len(conflicts) - 10} 条冲突已写入 {output_path} 的 conflicts 字段。", file=sys.stderr)
    return 0


def _cmd_compile(args: argparse.Namespace) -> int:
    adapter = get_adapter(args.format)
    input_path = Path(args.input)
    if adapter.name != "json" and (args.style != "auto" or args.missing != "source"):
        raise UsageError("--style 与 --missing 仅适用于 `--format json`；Qt/Gettext 的缺译文由运行时回退源文。")
    if args.output:
        output_path = Path(args.output)
    elif adapter.name == "qt":
        output_path = input_path.with_suffix(".qm")
    elif adapter.name == "gettext":
        output_path = input_path.with_suffix(".mo")
    else:
        name = input_path.name
        if name.endswith(".worksheet.json"):
            output_path = input_path.with_name(name[: -len(".worksheet.json")] + ".compiled.json")
        else:
            output_path = input_path.with_name(input_path.stem + ".compiled.json")
    refuse_same_path(input_path, output_path, input_role="输入文件", output_role="编译产物")

    catalog = adapter.load(input_path)
    if adapter.name == "json":
        result = adapter.compile(catalog, output_path, style=args.style, missing=args.missing)
    else:
        result = adapter.compile(catalog, output_path)

    if result.kind == "qm":
        extra = f"、obsolete {result.skipped_obsolete}" if result.skipped_obsolete else ""
        print(f"已编译 QM: {result.compiled} 条消息 → {result.output}（{result.bytes_written} 字节；跳过空译文/未完成 {result.skipped_empty} 条{extra}）")
    elif result.kind == "mo":
        extra = f"、obsolete {result.skipped_obsolete}" if result.skipped_obsolete else ""
        print(
            f"已编译 MO: {result.compiled} 条消息 → {result.output}（{result.bytes_written} 字节；"
            f"跳过空译文 {result.skipped_empty} 条、fuzzy {result.skipped_fuzzy} 条{extra}）"
        )
    elif result.kind == "po":
        print(f"已写出规范化 PO: {result.compiled} 条消息 → {result.output}（{result.bytes_written} 字节）")
    elif result.kind == "json":
        resolved_style = catalog.meta.get("style", "nested") if args.style == "auto" else args.style
        missing_bits: list[str] = []
        if result.fallback_source:
            missing_bits.append(f"缺失回退源文 {result.fallback_source} 条")
        if result.omitted:
            missing_bits.append(f"省略缺键 {result.omitted} 条")
        suffix = "；" + "，".join(missing_bits) if missing_bits else ""
        print(f"已生成 JSON: {result.compiled} 条 → {result.output}（style={resolved_style}{suffix}）")
    else:
        print(f"已编译: {result.compiled} 条 → {result.output}")
    for warning in result.warnings:
        print(f"提示: {warning}", file=sys.stderr)
    return 0


def _cmd_qa(args: argparse.Namespace) -> int:
    adapter = get_adapter(args.format)
    target_path = Path(args.target if args.target is not None else args.input)
    source_path = Path(args.source) if args.source else None
    report_path = Path(args.output) if args.output else None

    protected: dict[str, str | Path] = {"目标文件": target_path}
    if source_path is not None:
        protected["源文件"] = source_path
    if report_path is not None:
        refuse_output_collision(report_path, protected)

    report = run_qa_files(
        adapter,
        target_path,
        source_path=source_path,
        target_language=args.target_language,
        min_cjk_ratio=args.min_cjk_ratio,
        allow_empty=args.allow_empty,
        fail_on=args.fail_on,
        families_spec=args.placeholder_families,
    )
    text = dump_json(report)
    if report_path is not None:
        atomic_write_text(report_path, text)
    sys.stdout.write(text)
    return int(report["summary"]["exit_code"])


_HANDLERS = {
    "doctor": _cmd_doctor,
    "discover": _cmd_discover,
    "extract": _cmd_extract,
    "apply": _cmd_apply,
    "tm": lambda args: _cmd_tm_build(args) if args.tm_command == "build" else _cmd_tm_apply(args),
    "compile": _cmd_compile,
    "qa": _cmd_qa,
}


def _force_utf8_stdio() -> None:
    """Windows 控制台/管道默认编码可能不是 UTF-8；统一成 UTF-8，避免中文报告乱码。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def main(argv: Sequence[str] | None = None) -> int:
    _force_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = _HANDLERS[args.command]
    try:
        return int(handler(args) or 0)
    except HanhuaError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"错误: 文件操作失败：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已中断。", file=sys.stderr)
        return 130


__all__ = ["build_parser", "main"]
