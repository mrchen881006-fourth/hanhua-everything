"""适配器接口。

新增格式时继承 :class:`FormatAdapter`，在 ``adapters/__init__.py`` 注册即可，
CLI 与 TM/QA 核心无需修改。适配器只负责“格式 ↔ Catalog”的转换与格式相关的
编译/校验提示；TM 匹配、占位符/CJK QA 等通用逻辑在核心模块中完成。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from ..model import Catalog, CompileResult, ExtractResult, Overlay


class FormatAdapter(ABC):
    """一种本地化格式的适配器。"""

    name: str = ""
    label: str = ""
    source_suffixes: tuple[str, ...] = ()
    template_suffix: str = ""
    compiled_suffix: str = ""

    @abstractmethod
    def extract(
        self,
        source_path: Path,
        output_path: Path,
        *,
        target_language: str,
        source_language: str = "",
    ) -> ExtractResult:
        """从源资源生成目标语言的空模板（保留上下文/注释/复数槽位）。"""

    @abstractmethod
    def load(self, path: Path) -> Catalog:
        """读取双语模板或已译目录。"""

    @abstractmethod
    def load_overlay(self, path: Path) -> Overlay:
        """读取一份“已有译文”，按 uid 覆盖到模板；空译文与 fuzzy 条目不参与覆盖。"""

    def load_source(self, path: Path) -> Catalog:
        """读取源文资源（用于 QA ``--source`` 或 TM 配对）。

        默认与 :meth:`load` 相同；JSON 适配器因原生目标文件不含源文而覆盖此方法。
        """
        return self.load(path)

    @abstractmethod
    def write(self, catalog: Catalog, path: Path, **options: Any) -> None:
        """把 Catalog 写回本格式（模板或已填充的目录）。"""

    @abstractmethod
    def compile(self, catalog: Catalog, output_path: Path, **options: Any) -> CompileResult:
        """输出运行时产物（QM / MO / 目标 JSON 等）。"""

    def compile_options(self) -> dict[str, Any]:
        """返回该适配器 compile 支持的额外关键字选项及默认值（供 CLI 选择是否传入）。"""
        return {}


__all__ = ["FormatAdapter"]
