"""文件读写工具：统一 UTF-8、原子写入、可操作的错误信息、输入输出同路径保护。"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .errors import HanhuaError, UsageError


def _display(path: str | Path) -> str:
    return str(path)


def read_text(path: str | Path, *, label: str = "文件") -> str:
    """按 UTF-8 读取文本（容忍 UTF-8 BOM 与带 BOM 的 UTF-16），失败时给出可操作错误。"""
    p = Path(path)
    if not p.exists():
        raise HanhuaError(f"找不到{label}：{_display(p)}。请检查路径是否正确（相对路径相对于当前目录）。")
    if p.is_dir():
        raise HanhuaError(f"{label}路径是一个目录而不是文件：{_display(p)}。请传入具体文件。")
    try:
        data = p.read_bytes()
    except OSError as exc:
        raise HanhuaError(f"无法读取{label} {_display(p)}：{exc.strerror or exc}。请检查文件权限或是否被占用。") from exc
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        # Qt TS 偶尔由旧工具写成 UTF-16；带 BOM 时兼容读取。其余格式仍要求 UTF-8。
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            try:
                return data.decode("utf-16")
            except UnicodeDecodeError:
                pass
        raise HanhuaError(
            f"{label} {_display(p)} 不是有效的 UTF-8 文本（字节偏移 {exc.start}）。"
            "请先转为 UTF-8（例如 VS Code 另存为 UTF-8 / PO 可用 msgcat --to-code=UTF-8）。"
        ) from exc


def read_json(path: str | Path, *, label: str = "JSON 文件") -> Any:
    """读取并解析 JSON；错误信息包含行列号。"""
    text = read_text(path, label=label)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise HanhuaError(
            f"{label} {_display(path)} 解析失败：第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}。"
            "请检查 JSON 语法（尾随逗号、引号、转义）。"
        ) from exc


def dump_json(data: Any) -> str:
    """稳定的 JSON 文本：UTF-8、不转义中文、两空格缩进、末尾换行。"""
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def ensure_parent(path: str | Path) -> Path:
    p = Path(path)
    parent = p.parent
    if str(parent) not in ("", "."):
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HanhuaError(f"无法创建输出目录 {parent}：{exc.strerror or exc}。请检查路径与权限。") from exc
    return p


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    """先写同目录临时文件再原子替换，避免写一半留下损坏产物。"""
    p = ensure_parent(path)
    tmp_name: str | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent or Path(".")))
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, p)
        tmp_name = None
    except OSError as exc:
        raise HanhuaError(f"无法写入 {_display(p)}：{exc.strerror or exc}。请检查磁盘空间、目录权限或文件是否被占用。") from exc
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def atomic_write_text(path: str | Path, text: str) -> None:
    """以 UTF-8 + LF 原子写入文本。"""
    atomic_write_bytes(path, text.encode("utf-8"))


def resolved(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def refuse_same_path(input_path: str | Path, output_path: str | Path, *, input_role: str = "输入", output_role: str = "输出") -> None:
    """拒绝把输出写到输入上，防止覆盖原始模板/译文。"""
    if resolved(input_path) == resolved(output_path):
        raise UsageError(
            f"拒绝把{output_role}写到{input_role}上（{_display(output_path)}）：hanhua 不会原地修改输入文件，"
            "以免破坏模板或原始译文。请输出到新文件，验证后再自行替换并保留备份。"
        )


def refuse_output_collision(output_path: str | Path, protected: dict[str, str | Path]) -> None:
    """确保输出路径不与任何受保护输入（模板、源文、TM、报告等）相同。"""
    out = resolved(output_path)
    for role, path in protected.items():
        if resolved(path) == out:
            raise UsageError(
                f"拒绝：输出路径与{role}相同：{_display(output_path)}。请为不同产物指定不同文件名，避免互相覆盖。"
            )


__all__ = [
    "atomic_write_bytes",
    "atomic_write_text",
    "dump_json",
    "ensure_parent",
    "read_json",
    "read_text",
    "refuse_output_collision",
    "refuse_same_path",
    "resolved",
]
