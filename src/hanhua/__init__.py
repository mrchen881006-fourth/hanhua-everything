"""hanhua-everything（汉化一切）—— 通用本地化流水线（Qt / JSON i18n / Gettext）。

运行时只依赖 Python 3.10+ 标准库。公共入口是 :func:`hanhua.cli.main` 与
``python -m hanhua`` / ``hanhua`` 命令行；图形界面入口是 :func:`hanhua.gui.main`
与 ``hanhua-gui`` / ``python -m hanhua.gui``。
"""

from __future__ import annotations

__version__ = "2.0.0"
__all__ = ["__version__"]
