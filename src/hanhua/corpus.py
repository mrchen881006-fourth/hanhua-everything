"""平行语料读取：用于 ``hanhua tm build --corpus``。

支持三种格式（均要求源文非空；空译文行会被跳过并计数）：

* ``.jsonl`` / ``.ndjson``：每行一个对象；
* ``.json``：对象数组，或 ``{"entries": [...]}``；
* ``.tsv``：首行为表头，至少包含 ``source`` 与 ``target``（或 ``translation`` / ``forms``），
  可选 ``context``、``plural_source``、``plural``。适合手工维护。

字段：``source``（必填）、``target`` / ``translation``（单数译文）、``forms``（复数形式数组，
优先于 target）、``context``、``plural_source``、``plural``（true/false）。```
{"source": "Save", "target": "保存", "context": "MainWindow"}
{"source": "%n file(s) selected", "forms": ["已选择 %n 个文件"], "plural": true}
```
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .errors import FormatError, UsageError
from .io_utils import read_text
from .tm import TMRow


def _blank(value: str) -> bool:
    return not value.strip()


def _row_from_mapping(raw: dict[str, Any], origin: str, where: str) -> TMRow | None:
    """把一条语料记录转成 TMRow；空译文返回 None（由调用方计入跳过）。"""
    source = raw.get("source")
    if not isinstance(source, str) or _blank(source):
        raise FormatError(f"{origin}：{where} 的 source 必须是非空字符串。")
    context = raw.get("context", "")
    if context is None:
        context = ""
    if not isinstance(context, str):
        raise FormatError(f"{origin}：{where} 的 context 必须是字符串。")
    plural_source = raw.get("plural_source", "")
    if plural_source is None:
        plural_source = ""
    if not isinstance(plural_source, str):
        raise FormatError(f"{origin}：{where} 的 plural_source 必须是字符串。")

    has_forms = "forms" in raw and raw.get("forms") is not None
    target_value = raw.get("target") if raw.get("target") is not None else raw.get("translation")
    has_target = target_value is not None
    if has_forms and has_target and isinstance(target_value, str) and not target_value.strip():
        # TSV 的 forms 列与空的 target 列同时存在时，视作只提供了 forms。
        has_target = False
    if has_forms and has_target:
        raise FormatError(f"{origin}：{where} 同时给出了 forms 与 target/translation，请只保留一种。")
    if not has_forms and not has_target:
        raise FormatError(
            f"{origin}：{where} 缺少译文：请提供 target（或 translation）字符串，或 forms 数组（复数形式）。"
        )

    if has_forms:
        forms_raw = raw.get("forms")
        if not isinstance(forms_raw, list) or not forms_raw:
            raise FormatError(f"{origin}：{where} 的 forms 必须是非空字符串数组。")
        forms: list[str] = []
        for index, form in enumerate(forms_raw):
            if not isinstance(form, str):
                raise FormatError(f"{origin}：{where} 的 forms[{index}] 必须是字符串。")
            forms.append(form)
    else:
        value = target_value
        if not isinstance(value, str):
            raise FormatError(f"{origin}：{where} 的 target/translation 必须是字符串。")
        forms = [value]

    plural_flag = raw.get("plural", False)
    if not isinstance(plural_flag, bool):
        raise FormatError(f"{origin}：{where} 的 plural 必须是 true/false。")
    plural = plural_flag or bool(plural_source) or len(forms) > 1

    if all(_blank(form) for form in forms):
        return None
    return TMRow(
        source=source,
        forms=tuple(forms),
        plural=plural,
        plural_source=plural_source,
        context=context,
    )


def _load_jsonl(text: str, origin: str) -> list[TMRow]:
    rows: list[TMRow] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise FormatError(
                f"{origin}：第 {lineno} 行 JSON 解析失败（第 {exc.colno} 列）：{exc.msg}。"
                "JSONL 每行应是一个完整 JSON 对象。"
            ) from exc
        if not isinstance(data, dict):
            raise FormatError(f"{origin}：第 {lineno} 行必须是 JSON 对象，实际为 {type(data).__name__}。")
        row = _row_from_mapping(data, origin, f"第 {lineno} 行")
        if row is not None:
            rows.append(row)
    return rows


def _load_json(text: str, origin: str, total: list[int]) -> list[TMRow]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FormatError(
            f"{origin}：JSON 解析失败：第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}。"
        ) from exc
    if isinstance(data, dict) and data.get("schema") == "hanhua.tm/1":
        raise FormatError(
            f"{origin} 是 TM 文件（schema=hanhua.tm/1），不是平行语料；请把它传给 --tm，或从已译文件/语料重建。"
        )
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        data = data["entries"]
    if not isinstance(data, list):
        raise FormatError(
            f"{origin}：平行语料 JSON 应为对象数组，或 {{\"entries\": [...]}}；实际为 {type(data).__name__}。"
        )
    rows: list[TMRow] = []
    for index, item in enumerate(data):
        total[0] += 1
        if not isinstance(item, dict):
            raise FormatError(f"{origin}：entries[{index}] 必须是 JSON 对象。")
        row = _row_from_mapping(item, origin, f"entries[{index}]")
        if row is not None:
            rows.append(row)
    return rows


def _load_tsv(text: str, origin: str, total: list[int]) -> list[TMRow]:
    reader = csv.reader(text.splitlines(), delimiter="\t")
    all_rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not all_rows:
        raise FormatError(f"{origin}：TSV 语料为空；首行应为表头（至少 source 与 target）。")
    header = [cell.strip().lower() for cell in all_rows[0]]
    if "source" not in header:
        raise FormatError(
            f"{origin}：TSV 首行必须是表头且包含 source 列（例如：source\\ttarget\\tcontext\\tplural_source）。"
        )
    if not any(name in header for name in ("target", "translation", "forms")):
        raise FormatError(f"{origin}：TSV 表头缺少 target / translation / forms 列之一。")
    rows: list[TMRow] = []
    for lineno, cells in enumerate(all_rows[1:], 2):
        total[0] += 1
        if len(cells) > len(header):
            raise FormatError(
                f"{origin}：第 {lineno} 行有 {len(cells)} 列，多于表头的 {len(header)} 列（检查是否漏了制表符）。"
            )
        record: dict[str, Any] = {}
        for index, name in enumerate(header):
            value = cells[index] if index < len(cells) else ""
            if name == "forms":
                if value.strip() == "":
                    continue
                try:
                    record["forms"] = json.loads(value)
                except json.JSONDecodeError as exc:
                    raise FormatError(
                        f"{origin}：第 {lineno} 行的 forms 列应为 JSON 数组（如 [\"形式1\", \"形式2\"]）：{exc.msg}。"
                    ) from exc
            elif name == "plural":
                lowered = value.strip().lower()
                if lowered == "":
                    continue
                if lowered in ("true", "1", "yes", "y"):
                    record["plural"] = True
                elif lowered in ("false", "0", "no", "n"):
                    record["plural"] = False
                else:
                    raise FormatError(f"{origin}：第 {lineno} 行的 plural 列只能是 true/false，实际为 {value!r}。")
            elif name in ("source", "target", "translation", "context", "plural_source"):
                record[name] = value
            # 其他列忽略
        row = _row_from_mapping(record, origin, f"第 {lineno} 行")
        if row is not None:
            rows.append(row)
    return rows


def load_corpus(path: str | Path) -> tuple[list[TMRow], dict[str, int]]:
    """读取平行语料文件，返回 ``(rows, stats)``；stats 含 ``total_rows`` 与 ``skipped_empty``。"""
    p = Path(path)
    if not p.exists():
        raise UsageError(f"找不到平行语料文件：{p}。请检查 --corpus 路径。")
    suffix = p.suffix.lower()
    text = read_text(p, label="平行语料")
    origin = str(p)
    total = [0]
    if suffix in (".jsonl", ".ndjson"):
        rows = _load_jsonl(text, origin)
        total[0] = sum(1 for line in text.splitlines() if line.strip())
        skipped = total[0] - len(rows)
    elif suffix == ".json":
        rows = _load_json(text, origin, total)
        skipped = total[0] - len(rows)
    elif suffix in (".tsv", ".tab"):
        rows = _load_tsv(text, origin, total)
        skipped = total[0] - len(rows)
    else:
        raise UsageError(
            f"不支持的平行语料扩展名 {suffix or '(无)'}：{p}。请使用 .jsonl / .ndjson / .json / .tsv。"
        )
    return rows, {"total_rows": total[0], "skipped_empty": skipped}


__all__ = ["load_corpus"]
