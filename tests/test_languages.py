"""语言标签、CJK 统计、Qt/Gettext 复数规则表与 NumerusRules 字节码。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.languages import (
    cjk_ratio,
    cjk_stats,
    gettext_plural_info,
    gettext_plural_or_fallback,
    guess_language_from_filename,
    is_cjk_char,
    is_cjk_language,
    language_matches,
    normalize_language_tag,
    qt_numerus_rules,
    qt_plural_info,
    to_posix_locale,
)


def numerus_index(rules: bytes, n: int) -> int:
    """按 Qt 6 qtranslator.cpp 的 numerusHelper 语义执行字节码（测试用小型解释器）。"""
    if not rules:
        return 0
    eof = len(rules)
    index = 0
    result = 0
    while True:
        or_value = False
        while True:
            and_value = True
            while True:
                opcode = rules[index]
                index += 1
                left = n
                if opcode & 0x10:
                    left %= 10
                elif opcode & 0x20:
                    left %= 100
                op = opcode & 0x07
                right = rules[index]
                index += 1
                if op == 0x01:
                    truth = left == right
                elif op == 0x02:
                    truth = left < right
                elif op == 0x03:
                    truth = left <= right
                elif op == 0x04:
                    top = rules[index]
                    index += 1
                    truth = right <= left <= top
                else:
                    raise AssertionError(f"unsupported opcode {op:#x}")
                if opcode & 0x08:
                    truth = not truth
                and_value = and_value and truth
                if index == eof or rules[index] != 0xFD:
                    break
                index += 1
            or_value = or_value or and_value
            if index == eof or rules[index] != 0xFE:
                break
            index += 1
        if or_value:
            return result
        result += 1
        if index == eof:
            return result
        assert rules[index] == 0xFF
        index += 1


class LanguageTagTests(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(normalize_language_tag("zh_CN"), "zh-CN")
        self.assertEqual(normalize_language_tag("zh-cn"), "zh-CN")
        self.assertEqual(normalize_language_tag("zh_hans_cn"), "zh-Hans-CN")
        self.assertEqual(normalize_language_tag("EN_us"), "en-US")
        self.assertEqual(normalize_language_tag(""), "")
        self.assertEqual(normalize_language_tag(None), "")
        self.assertEqual(to_posix_locale("zh-CN"), "zh_CN")

    def test_language_matches(self) -> None:
        self.assertTrue(language_matches("zh-CN", "zh_CN"))
        self.assertTrue(language_matches("zh", "zh-CN"))
        self.assertTrue(language_matches("", "zh-CN"))
        self.assertFalse(language_matches("zh-CN", "zh-TW"))
        self.assertFalse(language_matches("zh-CN", "en"))
        self.assertTrue(language_matches("en", "en-US"))

    def test_guess_language_from_filename(self) -> None:
        self.assertEqual(guess_language_from_filename("app_zh_CN.ts"), "zh-CN")
        self.assertEqual(guess_language_from_filename("existing_zh.po"), "zh")
        self.assertEqual(guess_language_from_filename("en.json"), "en")
        self.assertEqual(guess_language_from_filename("legacy_zh-CN.json"), "zh-CN")
        self.assertEqual(guess_language_from_filename("zh-CN.worksheet.json"), "zh-CN")
        self.assertEqual(guess_language_from_filename("zh-CN.compiled.json"), "zh-CN")
        self.assertEqual(guess_language_from_filename("template.json"), "")
        self.assertEqual(guess_language_from_filename("messages.pot"), "")
        self.assertEqual(guess_language_from_filename("app.ts"), "")


class PluralTableTests(unittest.TestCase):
    def test_qt_plural_counts(self) -> None:
        self.assertEqual(qt_plural_info("zh-CN")[0], 1)
        self.assertEqual(qt_plural_info("ja")[0], 1)
        self.assertEqual(qt_plural_info("en")[0], 2)
        self.assertEqual(qt_plural_info("de")[0], 2)
        self.assertEqual(qt_plural_info("fr")[0], 2)
        self.assertEqual(qt_plural_info("ru")[0], 3)
        self.assertEqual(qt_plural_info("pl")[0], 3)
        self.assertEqual(qt_plural_info("cs")[0], 3)
        self.assertEqual(qt_plural_info("sl")[0], 4)
        self.assertEqual(qt_plural_info("ar")[0], 6)
        # Qt 6 把土耳其语/匈牙利语视为 1 种形式；gettext 不是。
        self.assertEqual(qt_plural_info("tr")[0], 1)
        self.assertEqual(qt_plural_info("hu")[0], 1)
        self.assertEqual(gettext_plural_info("tr")[0], 2)
        self.assertEqual(gettext_plural_info("hu")[0], 2)
        self.assertIsNone(qt_plural_info("xx"))
        self.assertIsNone(qt_plural_info(""))

    def test_qt_portuguese_variants(self) -> None:
        # pt / pt-BR 用 n <= 1；pt-PT 用英文式 n != 1。
        self.assertEqual(numerus_index(qt_numerus_rules("pt-BR"), 0), 0)
        self.assertEqual(numerus_index(qt_numerus_rules("pt"), 0), 0)
        self.assertEqual(numerus_index(qt_numerus_rules("pt-PT"), 0), 1)
        self.assertEqual(numerus_index(qt_numerus_rules("pt-PT"), 1), 0)
        self.assertEqual(numerus_index(qt_numerus_rules("fr"), 1), 0)
        self.assertEqual(numerus_index(qt_numerus_rules("fr"), 2), 1)

    def test_gettext_plural_rules(self) -> None:
        self.assertEqual(gettext_plural_info("zh-CN"), (1, "nplurals=1; plural=0;"))
        self.assertEqual(gettext_plural_info("en"), (2, "nplurals=2; plural=(n != 1);"))
        self.assertEqual(gettext_plural_info("fr"), (2, "nplurals=2; plural=(n > 1);"))
        self.assertEqual(gettext_plural_info("ru")[0], 3)
        self.assertEqual(gettext_plural_info("pl")[0], 3)
        self.assertEqual(gettext_plural_info("ar")[0], 6)
        self.assertEqual(gettext_plural_info("ga")[0], 5)
        self.assertEqual(gettext_plural_info("pt-BR"), (2, "nplurals=2; plural=(n > 1);"))
        self.assertEqual(gettext_plural_info("pt-PT"), (2, "nplurals=2; plural=(n != 1);"))
        self.assertIsNone(gettext_plural_info("xx"))
        self.assertEqual(gettext_plural_or_fallback("xx"), (2, "nplurals=2; plural=(n != 1);", True))
        self.assertEqual(gettext_plural_or_fallback("zh-CN")[2], False)


class NumerusBytecodeTests(unittest.TestCase):
    def test_english_rules(self) -> None:
        rules = qt_numerus_rules("en")
        self.assertEqual([numerus_index(rules, n) for n in (0, 1, 2, 11)], [1, 0, 1, 1])

    def test_russian_rules(self) -> None:
        rules = qt_numerus_rules("ru")
        expected = {1: 0, 21: 0, 101: 0, 2: 1, 22: 1, 5: 2, 11: 2, 12: 2, 25: 2, 111: 2}
        for n, want in expected.items():
            with self.subTest(n=n):
                self.assertEqual(numerus_index(rules, n), want)

    def test_polish_rules(self) -> None:
        rules = qt_numerus_rules("pl")
        self.assertEqual(numerus_index(rules, 0), 2)
        self.assertEqual(numerus_index(rules, 1), 0)
        self.assertEqual(numerus_index(rules, 2), 1)
        self.assertEqual(numerus_index(rules, 5), 2)
        self.assertEqual(numerus_index(rules, 22), 1)
        self.assertEqual(numerus_index(rules, 21), 2)
        self.assertEqual(numerus_index(rules, 12), 2)

    def test_arabic_rules_cover_all_six_forms(self) -> None:
        rules = qt_numerus_rules("ar")
        indices = {numerus_index(rules, n) for n in (0, 1, 2, 3, 11, 100, 102, 200)}
        self.assertEqual(indices, {0, 1, 2, 3, 4, 5})

    def test_one_form_language_has_no_bytecode(self) -> None:
        self.assertIsNone(qt_numerus_rules("zh-CN"))
        self.assertIsNone(qt_numerus_rules("ja"))


class CjkTests(unittest.TestCase):
    def test_stats_and_ratio(self) -> None:
        self.assertEqual(cjk_stats("你好 world"), (2, 5))
        self.assertEqual(cjk_stats("你好，世界！123"), (4, 0))
        self.assertEqual(cjk_stats("!!!"), (0, 0))
        self.assertEqual(cjk_ratio(2, 5), round(2 / 7, 4))
        self.assertEqual(cjk_ratio(0, 0), 0.0)

    def test_cjk_char_ranges(self) -> None:
        self.assertTrue(is_cjk_char("中"))
        self.assertTrue(is_cjk_char("あ"))
        self.assertTrue(is_cjk_char("한"))
        self.assertFalse(is_cjk_char("A"))
        self.assertFalse(is_cjk_char("，"))

    def test_cjk_languages(self) -> None:
        self.assertTrue(is_cjk_language("zh-CN"))
        self.assertTrue(is_cjk_language("ja"))
        self.assertTrue(is_cjk_language("ko"))
        self.assertFalse(is_cjk_language("en"))
        self.assertFalse(is_cjk_language(""))


if __name__ == "__main__":
    unittest.main()
