"""适配器注册表与内置适配器加载。"""

from __future__ import annotations

from pathlib import Path

from ..errors import UsageError
from .base import FormatAdapter

_REGISTRY: dict[str, FormatAdapter] = {}
_ALIASES: dict[str, str] = {
    "ts": "qt",
    "qm": "qt",
    "qt-ts": "qt",
    "json-i18n": "json",
    "i18n-json": "json",
    "po": "gettext",
    "pot": "gettext",
    "mo": "gettext",
    "gettext-po": "gettext",
}
_BUILTIN_LOADED = False


def register_adapter(adapter: FormatAdapter, *, aliases: dict[str, str] | None = None) -> None:
    """注册适配器；重复注册同名格式会覆盖（便于测试或扩展）。"""
    if not adapter.name:
        raise ValueError("adapter.name must not be empty")
    _REGISTRY[adapter.name] = adapter
    if aliases:
        for alias, target in aliases.items():
            _ALIASES[alias.lower()] = target


def _ensure_builtins() -> None:
    global _BUILTIN_LOADED
    if _BUILTIN_LOADED:
        return
    _BUILTIN_LOADED = True
    # 延迟导入，避免适配器模块与注册表循环依赖。
    from .gettext_po import GettextAdapter
    from .json_i18n import JsonAdapter
    from .qt import QtAdapter

    register_adapter(QtAdapter(), aliases={"ts": "qt", "qm": "qt", "qt-ts": "qt"})
    register_adapter(JsonAdapter(), aliases={"json-i18n": "json", "i18n-json": "json"})
    register_adapter(GettextAdapter(), aliases={"po": "gettext", "pot": "gettext", "mo": "gettext", "gettext-po": "gettext"})


def available_formats() -> list[str]:
    _ensure_builtins()
    return list(_REGISTRY)


def format_help() -> str:
    _ensure_builtins()
    parts = []
    for name, adapter in _REGISTRY.items():
        aliases = sorted(alias for alias, target in _ALIASES.items() if target == name)
        alias_text = f"；别名 {', '.join(aliases)}" if aliases else ""
        parts.append(f"{name} = {adapter.label}{alias_text}")
    return "；".join(parts)


def resolve_format(name: str) -> str:
    """把格式名或别名解析成规范格式名；未知格式给出可用列表。"""
    _ensure_builtins()
    key = (name or "").strip().lower()
    if key in _REGISTRY:
        return key
    if key in _ALIASES and _ALIASES[key] in _REGISTRY:
        return _ALIASES[key]
    raise UsageError(
        f"未知格式 {name!r}。支持：{', '.join(_REGISTRY)}（别名：{', '.join(sorted(_ALIASES))}）。"
    )


def get_adapter(name: str) -> FormatAdapter:
    _ensure_builtins()
    canonical = resolve_format(name)
    return _REGISTRY[canonical]


def adapter_for_path(path: str | Path) -> FormatAdapter:
    """按扩展名自动选择适配器（用于 ``tm build --input`` 与 ``--source``）。"""
    _ensure_builtins()
    suffix = Path(path).suffix.lower()
    for adapter in _REGISTRY.values():
        if suffix in adapter.source_suffixes:
            return adapter
    # .pot 也属于 gettext 源
    if suffix == ".pot":
        return _REGISTRY["gettext"]
    raise UsageError(
        f"无法根据扩展名识别 {path} 的格式。支持：{format_help()}。请显式传入 --format，或改用受支持的扩展名。"
    )


__all__ = [
    "FormatAdapter",
    "adapter_for_path",
    "available_formats",
    "format_help",
    "get_adapter",
    "register_adapter",
    "resolve_format",
]
