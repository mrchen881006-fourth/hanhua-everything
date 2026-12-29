"""统一的异常类型。

CLI 会捕获 :class:`HanhuaError`，把消息原样展示给用户并以退出码 1 结束；
因此所有面向用户的错误都应抛出该类型（或其子类），消息里写清楚
“哪里错了 + 应该怎么修”。
"""

from __future__ import annotations


class HanhuaError(Exception):
    """hanhua 的可预期错误：消息面向最终用户，应可操作。"""


class FormatError(HanhuaError):
    """输入文件格式不合法（TS/PO/MO/JSON/TM 等）。"""


class UsageError(HanhuaError):
    """参数组合或输入输出路径不合法。"""


class NotFoundError(HanhuaError):
    """输入文件或 TM 条目不存在。"""


__all__ = ["HanhuaError", "FormatError", "UsageError", "NotFoundError"]
