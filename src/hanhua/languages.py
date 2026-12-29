"""语言标签、CJK 统计、Qt 与 Gettext 的复数规则表。

Qt 与 GNU gettext 对部分语言的复数形式数量定义并不相同（例如土耳其语：
Qt 6 视为 1 种形式，gettext 为 2 种）。因此这里分开维护两张表：

* :func:`qt_plural_info` —— 供 Qt 适配器生成 ``numerusform`` 与 QM 的
  NumerusRules 字节码使用，规则取自 Qt 6 ``qttools/src/linguist/shared/numerus.cpp``；
* :func:`gettext_plural_info` —— 供 PO 模板的表头 ``Plural-Forms`` 使用。

未知语言返回 ``None``：QA 会跳过“复数形式数量”检查并给出信息提示，而不是乱猜。
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

DEFAULT_TARGET_LANGUAGE = "zh-CN"

# ---------------------------------------------------------------------------
# 语言标签
# ---------------------------------------------------------------------------


def normalize_language_tag(tag: str | None) -> str:
    """把 ``zh_CN`` / ``zh-cn`` 规范成 ``zh-CN``；保留脚本与地区子标签。"""
    if not tag:
        return ""
    raw = str(tag).strip().replace("_", "-")
    parts = [part for part in raw.split("-") if part]
    if not parts:
        return ""
    result = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 2 and part.isalpha():
            result.append(part.upper())
        elif len(part) == 4 and part.isalpha():
            result.append(part.title())
        else:
            result.append(part)
    return "-".join(result)


def base_language(tag: str | None) -> str:
    normalized = normalize_language_tag(tag)
    return normalized.split("-", 1)[0] if normalized else ""


def to_posix_locale(tag: str | None) -> str:
    """Qt TS 的 ``language`` 属性与 gettext 的 ``Language:`` 习惯使用下划线形式。"""
    return normalize_language_tag(tag).replace("-", "_")


def language_matches(a: str | None, b: str | None) -> bool:
    """目标语言兼容性：``zh`` 与 ``zh-CN`` 兼容；``zh-CN`` 与 ``zh-TW`` 不兼容。"""
    na, nb = normalize_language_tag(a), normalize_language_tag(b)
    if not na or not nb:
        return True
    if na == nb:
        return True
    ba, bb = na.split("-", 1)[0], nb.split("-", 1)[0]
    if ba != bb:
        return False
    return "-" not in na or "-" not in nb


_CJK_LANGUAGE_BASES = {"zh", "ja", "ko", "yue"}


def is_cjk_language(tag: str | None) -> bool:
    """目标语言是否为中文/日文/韩文（低 CJK 比例检查仅对这些语言启用）。"""
    return base_language(tag) in _CJK_LANGUAGE_BASES


_FILENAME_STOPWORDS = {
    "app", "new", "old", "legacy", "template", "templates", "message", "messages",
    "locale", "locales", "source", "target", "compiled", "worksheet", "strings",
    "string", "translation", "translations", "demo", "sample", "example", "examples",
    "test", "tests", "tmp", "temp", "out", "final", "manual", "tm", "file", "files",
    "for", "the", "and", "all", "ui", "cli", "core", "data", "lang", "language",
}


def guess_language_from_filename(name: str | Path) -> str:
    """从 ``app_zh_CN.ts`` / ``existing_zh.po`` / ``en.json`` 之类的文件名猜语言标签。

    猜不出时返回空字符串；它只作为 ``--target-language`` 与文件头元数据都缺失时的回退。
    """
    stem = Path(name).name
    lower = stem.lower()
    for suffix in (
        ".compiled.json", ".worksheet.json", ".i18n.json", ".json", ".ts", ".qm",
        ".po", ".pot", ".mo", ".tm.json", ".xlf", ".xliff", ".txt",
    ):
        if lower.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    else:
        stem = Path(stem).stem
    match = re.search(r"(?:^|[._\-])([A-Za-z]{2,3})(?:[_-]([A-Za-z]{2}|[0-9]{3}))?$", stem)
    if not match:
        return ""
    lang, region = match.group(1), match.group(2)
    if lang.lower() in _FILENAME_STOPWORDS:
        return ""
    if region and region.lower() in _FILENAME_STOPWORDS:
        region = None
    return normalize_language_tag(lang + (f"-{region}" if region else ""))


# ---------------------------------------------------------------------------
# CJK 统计
# ---------------------------------------------------------------------------

_CJK_RANGES = (
    (0x3005, 0x3007),      # 々 〆 〇
    (0x3040, 0x30FF),      # 平假名 / 片假名
    (0x3100, 0x312F),      # 注音
    (0x31A0, 0x31BF),      # 注音扩展
    (0x3400, 0x4DBF),      # CJK 扩展 A
    (0x4E00, 0x9FFF),      # CJK 基本区
    (0xAC00, 0xD7AF),      # 谚文音节
    (0xF900, 0xFAFF),      # CJK 兼容表意
    (0x20000, 0x2EBEF),    # CJK 扩展 B–F
    (0x2F800, 0x2FA1F),    # CJK 兼容表意补充
    (0x30000, 0x323AF),    # CJK 扩展 G–H
)


def is_cjk_char(ch: str) -> bool:
    cp = ord(ch)
    return any(low <= cp <= high for low, high in _CJK_RANGES)


def cjk_stats(text: str) -> tuple[int, int]:
    """返回 ``(CJK 字符数, 其他字母数)``；数字、标点、空白不计入分母。"""
    cjk = 0
    other_letters = 0
    for ch in text:
        if is_cjk_char(ch):
            cjk += 1
        elif unicodedata.category(ch).startswith("L"):
            other_letters += 1
    return cjk, other_letters


def cjk_ratio(cjk: int, other_letters: int) -> float:
    total = cjk + other_letters
    if total <= 0:
        return 0.0
    return round(cjk / total, 4)


# ---------------------------------------------------------------------------
# Qt 复数规则（Qt 6 numerus.cpp 的字节码）
# ---------------------------------------------------------------------------

_Q_EQ = 0x01
_Q_LT = 0x02
_Q_LEQ = 0x03
_Q_BETWEEN = 0x04
_Q_NOT = 0x08
_Q_MOD_10 = 0x10
_Q_MOD_100 = 0x20
_Q_AND = 0xFD
_Q_OR = 0xFE
_Q_NEWRULE = 0xFF
_Q_NEQ = _Q_NOT | _Q_EQ
_Q_GEQ = _Q_NOT | _Q_LT
_Q_NOT_BETWEEN = _Q_NOT | _Q_BETWEEN

# 每组： (组内语言基础码, 复数形式数量, 字节码或 None)
_QT_GROUPS: list[tuple[set[str], int, bytes | None]] = [
    (
        {
            "zh", "ja", "ko", "vi", "th", "id", "ms", "hu", "fa", "tr", "jv", "su",
            "my", "bo", "dz", "fj", "gn", "na", "om", "tt", "yo", "za", "bi",
        },
        1,
        None,  # 1 种形式：不写 NumerusRules，QTranslator 的 numerusHelper 恒返回 0
    ),
    (
        {
            "en", "de", "nl", "sv", "da", "nb", "nn", "no", "es", "it", "el", "bg",
            "fi", "et", "ca", "gl", "eu", "af", "sq", "eo", "he", "hi", "bn", "ur",
            "sw", "ka", "kk", "ky", "mn", "ne", "pa", "ta", "te", "ml", "mr", "gu",
            "kn", "or", "si", "ps", "ku", "tg", "tk", "ug", "uz", "az", "ba", "la",
            "lb", "mg", "zu", "xh", "st", "tn", "ts", "ss", "ve", "nr", "ny", "sn",
            "so", "rw", "rn", "lg", "ln", "kg", "ak", "ee", "tw", "ha", "ig", "am",
        },
        2,
        bytes([_Q_EQ, 1]),
    ),
    (
        {"fr", "pt", "hy", "br", "ti", "wa", "fil"},
        2,
        bytes([_Q_LEQ, 1]),
    ),
    ({"lv"}, 3, bytes([_Q_MOD_10 | _Q_EQ, 1, _Q_AND, _Q_MOD_100 | _Q_NEQ, 11, _Q_NEWRULE, _Q_NEQ, 0])),
    ({"is"}, 2, bytes([_Q_MOD_10 | _Q_EQ, 1, _Q_AND, _Q_MOD_100 | _Q_NEQ, 11])),
    ({"ga", "dv", "iu", "ik", "mi", "se", "sm", "sa"}, 3, bytes([_Q_EQ, 1, _Q_NEWRULE, _Q_EQ, 2])),
    ({"gd"}, 4, bytes([_Q_EQ, 1, _Q_OR, _Q_EQ, 11, _Q_NEWRULE, _Q_EQ, 2, _Q_OR, _Q_EQ, 12, _Q_NEWRULE, _Q_BETWEEN, 3, 19])),
    ({"sk", "cs"}, 3, bytes([_Q_EQ, 1, _Q_NEWRULE, _Q_BETWEEN, 2, 4])),
    ({"mk"}, 3, bytes([_Q_MOD_10 | _Q_EQ, 1, _Q_NEWRULE, _Q_MOD_10 | _Q_EQ, 2])),
    ({"lt"}, 3, bytes([_Q_MOD_10 | _Q_EQ, 1, _Q_AND, _Q_MOD_100 | _Q_NEQ, 11, _Q_NEWRULE, _Q_MOD_10 | _Q_NEQ, 0, _Q_AND, _Q_MOD_100 | _Q_NOT_BETWEEN, 10, 19])),
    ({"ru", "uk", "be", "sr", "hr", "bs"}, 3, bytes([_Q_MOD_10 | _Q_EQ, 1, _Q_AND, _Q_MOD_100 | _Q_NEQ, 11, _Q_NEWRULE, _Q_MOD_10 | _Q_BETWEEN, 2, 4, _Q_AND, _Q_MOD_100 | _Q_NOT_BETWEEN, 10, 19])),
    ({"pl"}, 3, bytes([_Q_EQ, 1, _Q_NEWRULE, _Q_MOD_10 | _Q_BETWEEN, 2, 4, _Q_AND, _Q_MOD_100 | _Q_NOT_BETWEEN, 10, 19])),
    ({"ro"}, 3, bytes([_Q_EQ, 1, _Q_NEWRULE, _Q_EQ, 0, _Q_OR, _Q_MOD_100 | _Q_BETWEEN, 1, 19])),
    ({"sl"}, 4, bytes([_Q_MOD_100 | _Q_EQ, 1, _Q_NEWRULE, _Q_MOD_100 | _Q_EQ, 2, _Q_NEWRULE, _Q_MOD_100 | _Q_BETWEEN, 3, 4])),
    ({"mt"}, 4, bytes([_Q_EQ, 1, _Q_NEWRULE, _Q_EQ, 0, _Q_OR, _Q_MOD_100 | _Q_BETWEEN, 1, 10, _Q_NEWRULE, _Q_MOD_100 | _Q_BETWEEN, 11, 19])),
    ({"cy"}, 5, bytes([_Q_EQ, 0, _Q_NEWRULE, _Q_EQ, 1, _Q_NEWRULE, _Q_BETWEEN, 2, 5, _Q_NEWRULE, _Q_EQ, 6])),
    ({"ar"}, 6, bytes([_Q_EQ, 0, _Q_NEWRULE, _Q_EQ, 1, _Q_NEWRULE, _Q_EQ, 2, _Q_NEWRULE, _Q_MOD_100 | _Q_BETWEEN, 3, 10, _Q_NEWRULE, _Q_MOD_100 | _Q_GEQ, 11])),
]


def _split_tag(tag: str | None) -> tuple[str, str]:
    normalized = normalize_language_tag(tag)
    if not normalized:
        return "", ""
    parts = normalized.split("-")
    base = parts[0]
    region = parts[1] if len(parts) > 1 else ""
    return base, region


def qt_plural_info(tag: str | None) -> tuple[int, bytes | None] | None:
    """返回 ``(numerusform 数量, NumerusRules 字节码或 None)``；未知语言返回 ``None``。"""
    base, region = _split_tag(tag)
    if not base:
        return None
    # 欧洲葡萄牙语用英文式规则；pt / pt-BR 用 Qt 的法语式规则（n <= 1）。
    if base == "pt":
        return (2, bytes([_Q_EQ, 1])) if region == "PT" else (2, bytes([_Q_LEQ, 1]))
    for bases, count, rules in _QT_GROUPS:
        if base in bases:
            return count, rules
    return None


def qt_numerus_rules(tag: str | None) -> bytes | None:
    info = qt_plural_info(tag)
    return info[1] if info else None


# ---------------------------------------------------------------------------
# Gettext 复数规则（Plural-Forms 表头）
# ---------------------------------------------------------------------------

_GT_ONE = "nplurals=1; plural=0;"
_GT_ENGLISH = "nplurals=2; plural=(n != 1);"
_GT_FRENCH = "nplurals=2; plural=(n > 1);"

_GETTEXT_GROUPS: list[tuple[set[str], int, str]] = [
    ({"zh", "ja", "ko", "vi", "th", "id", "ms", "lo", "my", "km", "jv", "su"}, 1, _GT_ONE),
    (
        {
            "en", "de", "nl", "sv", "da", "nb", "nn", "no", "es", "it", "el", "bg",
            "fi", "et", "hu", "tr", "ca", "gl", "eu", "af", "sq", "eo", "he", "hi",
            "bn", "ur", "sw", "ka", "kk", "ky", "mn", "ne", "pa", "ta", "te", "ml",
            "mr", "gu", "kn", "or", "si", "ps", "ku", "tg", "tk", "ug", "uz", "az",
            "ba", "la", "lb", "mg", "zu", "xh", "st", "tn", "ts", "ss", "ve", "nr",
            "ny", "sn", "so", "rw", "rn", "lg", "ln", "kg", "ak", "ee", "tw", "ha",
            "ig", "am", "pt",
        },
        2,
        _GT_ENGLISH,
    ),
    ({"fr", "pt-br", "fa", "fil"}, 2, _GT_FRENCH),
    (
        {"ru", "uk", "be", "sr", "hr", "bs"},
        3,
        "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    ),
    ({"pl"}, 3, "nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);"),
    ({"cs", "sk"}, 3, "nplurals=3; plural=((n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2);"),
    ({"lt"}, 3, "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && (n%100<10 || n%100>=20) ? 1 : 2);"),
    ({"lv"}, 3, "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n != 0 ? 1 : 2);"),
    ({"ro"}, 3, "nplurals=3; plural=(n==1 ? 0 : (n==0 || (n%100 > 0 && n%100 < 20)) ? 1 : 2);"),
    ({"is"}, 2, "nplurals=2; plural=(n%10==1 && n%100!=11 ? 0 : 1);"),
    ({"sl"}, 4, "nplurals=4; plural=(n%100==1 ? 0 : n%100==2 ? 1 : n%100==3 || n%100==4 ? 2 : 3);"),
    ({"ar"}, 6, "nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : (n%100>=3 && n%100<=10) ? 3 : n%100>=11 ? 4 : 5);"),
    ({"ga"}, 5, "nplurals=5; plural=(n==1 ? 0 : n==2 ? 1 : n<7 ? 2 : n<11 ? 3 : 4);"),
]

_GETTEXT_FALLBACK = (2, _GT_ENGLISH)


def gettext_plural_info(tag: str | None) -> tuple[int, str] | None:
    """返回 ``(nplurals, 完整 Plural-Forms 值)``；未知语言返回 ``None``。"""
    normalized = normalize_language_tag(tag)
    if not normalized:
        return None
    base = normalized.split("-", 1)[0]
    region = normalized.split("-", 1)[1].lower() if "-" in normalized else ""
    for bases, count, expr in _GETTEXT_GROUPS:
        if normalized in bases or base in bases:
            if base == "pt" and region == "pt":
                return 2, _GT_ENGLISH
            if base == "pt" and region == "br":
                return 2, _GT_FRENCH
            return count, expr
    return None


def gettext_plural_or_fallback(tag: str | None) -> tuple[int, str, bool]:
    """提取模板用：未知语言按英文两形式回退，并告知调用方是否发生回退。"""
    info = gettext_plural_info(tag)
    if info is None:
        return _GETTEXT_FALLBACK[0], _GETTEXT_FALLBACK[1], True
    return info[0], info[1], False


__all__ = [
    "DEFAULT_TARGET_LANGUAGE",
    "base_language",
    "cjk_ratio",
    "cjk_stats",
    "gettext_plural_info",
    "gettext_plural_or_fallback",
    "guess_language_from_filename",
    "is_cjk_char",
    "is_cjk_language",
    "language_matches",
    "normalize_language_tag",
    "qt_numerus_rules",
    "qt_plural_info",
    "to_posix_locale",
]
