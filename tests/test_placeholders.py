"""占位符 / HTML 标签抽取与多重集合比较。"""

from __future__ import annotations

import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.errors import UsageError
from hanhua.placeholders import (
    DEFAULT_FAMILIES,
    diff_counters,
    find_placeholders,
    markup_multiset,
    max_merge,
    parse_families,
    placeholder_multiset,
)


class QtPlaceholderTests(unittest.TestCase):
    def test_qt_positional_and_plural_tokens(self) -> None:
        self.assertEqual(find_placeholders("%2 和 %1，共 %n 项", "qt"), ["%1", "%2", "%n"])
        self.assertEqual(find_placeholders("%L1 / %Ln / %99", "qt"), ["%99", "%L1", "%Ln"])
        # %0 不是合法 Qt 占位符；%% 是字面百分号。
        self.assertEqual(find_placeholders("%0 100%% %1", "qt"), ["%1"])

    def test_qt_default_profile_does_not_misread_printf(self) -> None:
        # Qt 中 %1s 应读作 %1 + 字面量 s；默认 Qt 族不启用 printf。
        self.assertEqual(find_placeholders("%1s", "qt"), ["%1"])
        self.assertEqual(find_placeholders("%1$s", "qt"), ["%1"])

    def test_qt_with_printf_enabled_consumes_printf_whole(self) -> None:
        self.assertEqual(find_placeholders("%1$s", "qt", ["printf", "qt"]), ["%1$s"])
        self.assertEqual(find_placeholders("%1$s and %2", "qt", ["printf", "qt"]), ["%1$s", "%2"])


class PrintfPlaceholderTests(unittest.TestCase):
    def test_printf_canonicalization(self) -> None:
        tokens = find_placeholders("%s %d %02d %-10s %+f %.2f %ld %1$s %(name)s", "gettext")
        expected = sorted(["%s", "%d", "%d", "%s", "%f", "%f", "%ld", "%1$s", "%(name)s"])
        self.assertEqual(tokens, expected)
        canon = placeholder_multiset("%02d/%-10s/%+f/%.2f/%ld", "gettext")
        self.assertEqual(canon, Counter({"%d": 1, "%s": 1, "%f": 2, "%ld": 1}))

    def test_percent_literals_are_not_placeholders(self) -> None:
        for text in ("100% done", "50% discount", "Done 100%", "%%", "just %"):
            with self.subTest(text=text):
                self.assertEqual(find_placeholders(text, "json"), [])

    def test_percent_mismatch_detected(self) -> None:
        missing, extra = diff_counters(
            placeholder_multiset("Hello %s", "json"),
            placeholder_multiset("你好 %d", "json"),
        )
        self.assertEqual(missing, ["%s"])
        self.assertEqual(extra, ["%d"])


class BraceDollarTests(unittest.TestCase):
    def test_single_and_double_brace(self) -> None:
        self.assertEqual(
            find_placeholders("Hi {name}, {0}, {}, {count!r}, {amount:.2f}, {{raw}}, { user }", "json"),
            sorted(["{name}", "{0}", "{}", "{count}", "{amount}", "{{raw}}", "{user}"]),
        )

    def test_double_brace_not_double_counted(self) -> None:
        self.assertEqual(placeholder_multiset("{{count}}", "json"), Counter({"{{count}}": 1}))

    def test_dollar_tokens(self) -> None:
        self.assertEqual(find_placeholders("${user} paid $1 or $12", "json"), sorted(["${user}", "$1", "$12"]))
        # 货币金额 $1.99 / $1.5 不应当成 $1 占位符。
        self.assertEqual(find_placeholders("only $1.99", "json"), [])

    def test_dollar_brace_not_double_counted_as_brace(self) -> None:
        self.assertEqual(placeholder_multiset("${user}", "json"), Counter({"${user}": 1}))

    def test_mixed_json_placeholders(self) -> None:
        text = "Hi {name}, %s, %(count)d, ${total}, $1, {{items}} and <b>%1</b>"
        tokens = placeholder_multiset(text, "json")
        self.assertEqual(tokens["{name}"], 1)
        self.assertEqual(tokens["%s"], 1)
        self.assertEqual(tokens["%(count)d"], 1)
        self.assertEqual(tokens["${total}"], 1)
        self.assertEqual(tokens["$1"], 1)
        self.assertEqual(tokens["{{items}}"], 1)
        # JSON 默认不启用 qt 族：%1 不单独出现。
        self.assertNotIn("%1", tokens)


class MarkupTests(unittest.TestCase):
    def test_html_tags_counts_and_attributes(self) -> None:
        tokens = markup_multiset('<b>Hi</b> <a href="x?a=1&b=2">link</a> <br/> <img src="a.png">')
        self.assertEqual(
            tokens,
            Counter({"<b>": 1, "</b>": 1, "<a>": 1, "</a>": 1, "<br>": 1, "<img>": 1}),
        )

    def test_plain_angle_brackets_ignored(self) -> None:
        self.assertEqual(markup_multiset("1 < 2 and 3 > 2"), Counter())
        self.assertEqual(markup_multiset("x < y > z, a<=b, c >= d"), Counter())


class CollectionTests(unittest.TestCase):
    def test_swapped_placeholders_compare_equal(self) -> None:
        source = placeholder_multiset("%1 和 %2", "qt")
        translated = placeholder_multiset("%2 和 %1", "qt")
        self.assertEqual(diff_counters(source, translated), ([], []))

    def test_duplicate_count_matters(self) -> None:
        missing, extra = diff_counters(
            placeholder_multiset("%s %s", "json"),
            placeholder_multiset("%s", "json"),
        )
        self.assertEqual(missing, ["%s"])
        self.assertEqual(extra, [])

    def test_max_merge_handles_plural_forms(self) -> None:
        merged = max_merge(
            [
                placeholder_multiset("One file", "gettext"),
                placeholder_multiset("%d files", "gettext"),
            ]
        )
        self.assertEqual(merged, Counter({"%d": 1}))
        merged2 = max_merge([placeholder_multiset("%s", "json"), placeholder_multiset("%s %s", "json")])
        self.assertEqual(merged2, Counter({"%s": 2}))


class FamiliesTests(unittest.TestCase):
    def test_default_families(self) -> None:
        self.assertEqual(parse_families(None, "qt"), DEFAULT_FAMILIES["qt"])
        self.assertNotIn("printf", parse_families("auto", "qt"))
        self.assertIn("printf", parse_families("auto", "gettext"))
        self.assertIn("printf", parse_families("auto", "json"))

    def test_special_specs(self) -> None:
        self.assertEqual(parse_families("none", "json"), ())
        self.assertEqual(parse_families("all", "json"), ("qt", "printf", "brace", "dollar", "html"))
        self.assertEqual(parse_families("qt,printf,qt", "qt"), ("qt", "printf"))
        self.assertEqual(placeholder_multiset("Hi {name} <b>x</b>", "json", []), Counter())

    def test_invalid_family_raises_actionable_error(self) -> None:
        with self.assertRaises(UsageError) as ctx:
            parse_families("qt,markdown", "qt")
        self.assertIn("markdown", str(ctx.exception))
        self.assertIn("html", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
