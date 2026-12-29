"""纯 Python qm_converter（vendored 增强版）单元测试。"""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _support  # noqa: F401,E402

from hanhua.vendor import qm_converter as qmc


class QmBinaryTests(unittest.TestCase):
    def _messages(self) -> list[qmc.Message]:
        return [
            qmc.Message(source="Hello, %1!", translations=["你好，%1！"], context="MainWindow"),
            qmc.Message(
                source="%n file(s) selected",
                translations=["已选择 %n 个文件"],
                context="StatusBar",
                numerus=True,
            ),
            qmc.Message(source="Save", translations=["保存"], context="MainWindow", comment="verb"),
        ]

    def test_roundtrip_and_sections(self) -> None:
        original = self._messages()
        data = qmc.messages_to_qm(original)
        self.assertEqual(data[:16], qmc.QM_MAGIC_BYTES)
        sections = qmc._read_sections(data)
        self.assertIn(qmc.SECTION_HASHES, sections)
        self.assertIn(qmc.SECTION_MESSAGES, sections)
        self.assertNotIn(qmc.SECTION_NUMERUS, sections)
        parsed = qmc.parse_qm(data)
        self.assertEqual(len(parsed), 3)
        by_source = {message.source: message for message in parsed}
        self.assertEqual(by_source["Hello, %1!"].translations, ["你好，%1！"])
        self.assertEqual(by_source["Hello, %1!"].context, "MainWindow")
        self.assertEqual(by_source["Save"].comment, "verb")
        self.assertEqual(by_source["%n file(s) selected"].translations, ["已选择 %n 个文件"])
        # 单形式复数在 QM 中只留下一个 translation，是否复数只能靠源文 %n 推断。
        self.assertEqual(len(by_source["%n file(s) selected"].translations), 1)

    def test_utf8_source_context_comment_and_hash(self) -> None:
        message = qmc.Message(
            source="设置页面",
            translations=["Settings page"],
            context="设置上下文",
            comment="中文消歧",
            unfinished=False,
        )
        data = qmc.messages_to_qm([message])
        parsed = qmc.parse_qm(data)
        self.assertEqual(parsed[0].source, "设置页面")
        self.assertEqual(parsed[0].context, "设置上下文")
        self.assertEqual(parsed[0].comment, "中文消歧")
        hashes = qmc._read_sections(data)[qmc.SECTION_HASHES]
        (hash_value, offset), = struct.iter_unpack(">LL", hashes)
        expected = qmc._elf_hash("设置页面".encode("utf-8"), "中文消歧".encode("utf-8"))
        self.assertEqual(hash_value, expected)
        self.assertEqual(offset, 0)

    def test_hash_table_is_sorted(self) -> None:
        data = qmc.messages_to_qm(self._messages())
        hashes = qmc._read_sections(data)[qmc.SECTION_HASHES]
        entries = list(struct.iter_unpack(">LL", hashes))
        self.assertEqual(entries, sorted(entries))
        self.assertEqual(len(entries), 3)

    def test_numerus_rules_section(self) -> None:
        rules = bytes([0x11, 1, 0xFD, 0x29, 11, 0xFF, 0x14, 2, 4, 0xFD, 0x2C, 10, 19])
        data = qmc.messages_to_qm(self._messages(), numerus_rules=rules)
        sections = qmc._read_sections(data)
        self.assertEqual(sections.get(qmc.SECTION_NUMERUS), rules)
        self.assertEqual(len(qmc.parse_qm(data)), 3)

    def test_empty_messages_produces_valid_empty_qm(self) -> None:
        data = qmc.messages_to_qm([])
        self.assertEqual(qmc.parse_qm(data), [])

    def test_invalid_qm_errors(self) -> None:
        with self.assertRaises(qmc.QmParseError):
            qmc.parse_qm(b"short")
        with self.assertRaises(qmc.QmParseError):
            qmc.parse_qm(b"\x00" * 32)
        with self.assertRaises(qmc.QmParseError):
            qmc.parse_qm(qmc.QM_MAGIC_BYTES)
        # 截断 messages 段
        valid = qmc.messages_to_qm(self._messages())
        with self.assertRaises(qmc.QmParseError):
            qmc.parse_qm(valid[:-3])

    def test_missing_messages_section(self) -> None:
        data = qmc.QM_MAGIC_BYTES + qmc._write_section(qmc.SECTION_HASHES, b"")
        with self.assertRaises(qmc.QmParseError) as ctx:
            qmc.parse_qm(data)
        self.assertIn("messages section", str(ctx.exception))


class TsXmlTests(unittest.TestCase):
    def test_ts_roundtrip_preserves_metadata(self) -> None:
        messages = [
            qmc.Message(
                source="Light",
                translations=["浅色"],
                context="SettingsPage",
                comment="theme",
                extracomment="Theme name",
                translatorcomment="keep short",
                locations=[("src/settingspage.cpp", 62)],
            ),
            qmc.Message(
                source="%n file(s) selected",
                translations=["已选择 %n 个文件"],
                context="StatusBar",
                numerus=True,
            ),
            qmc.Message(source="New string", translations=[""], context="Main", unfinished=True),
            qmc.Message(source="Old string", translations=["旧"], context="Main", obsolete=True),
        ]
        xml = qmc.messages_to_ts(messages, language="zh_CN", source_language="en")
        self.assertIn("<TS version=", xml)
        self.assertIn('language="zh_CN"', xml)
        self.assertIn('sourcelanguage="en"', xml)
        parsed, meta = qmc.parse_ts(xml)
        self.assertEqual((meta.language, meta.source_language), ("zh_CN", "en"))
        self.assertEqual(len(parsed), 4)
        first = parsed[0]
        self.assertEqual(first.comment, "theme")
        self.assertEqual(first.extracomment, "Theme name")
        self.assertEqual(first.translatorcomment, "keep short")
        self.assertEqual(first.locations, [("src/settingspage.cpp", 62)])
        plural = parsed[1]
        self.assertTrue(plural.is_plural)
        self.assertTrue(plural.numerus)
        self.assertEqual(plural.translations, ["已选择 %n 个文件"])
        self.assertTrue(parsed[2].unfinished)
        self.assertFalse(parsed[2].is_plural)
        self.assertTrue(parsed[3].obsolete)

    def test_single_form_plural_keeps_numerus_flag(self) -> None:
        xml = qmc.messages_to_ts(
            [qmc.Message(source="%n item(s)", translations=["%n 项"], context="C", numerus=True)],
            language="zh_CN",
        )
        self.assertIn('numerus="yes"', xml)
        parsed, _ = qmc.parse_ts(xml)
        self.assertTrue(parsed[0].is_plural)
        self.assertTrue(parsed[0].numerus)
        self.assertEqual(parsed[0].translations, ["%n 项"])
        # 单形式复数不能被当成单数消息。
        self.assertIn("<numerusform>%n 项</numerusform>", xml)

    def test_empty_plural_gets_unfinished_type(self) -> None:
        xml = qmc.messages_to_ts(
            [qmc.Message(source="%n item(s)", translations=[""], context="C", numerus=True, unfinished=True)],
            language="zh_CN",
        )
        self.assertIn('type="unfinished"', xml)
        parsed, _ = qmc.parse_ts(xml)
        self.assertEqual(parsed[0].translations, [""])
        self.assertTrue(parsed[0].is_plural)
        self.assertTrue(parsed[0].unfinished)

    def test_finished_translation_has_no_unfinished_type(self) -> None:
        xml = qmc.messages_to_ts(
            [qmc.Message(source="Save", translations=["保存"], context="C")],
            language="zh_CN",
        )
        self.assertNotIn("unfinished", xml)
        self.assertIn('<translation>保存</translation>', xml)

    def test_invalid_ts_errors(self) -> None:
        with self.assertRaises(qmc.TsParseError):
            qmc.parse_ts("<TS><context>")
        with self.assertRaises(qmc.TsParseError) as ctx:
            qmc.parse_ts("<not-ts/>")
        self.assertIn("TS", str(ctx.exception))

    def test_compile_ts_writes_qm(self) -> None:
        ts = qmc.messages_to_ts(
            [qmc.Message(source="Hello", translations=["你好"], context="Demo")],
            language="zh_CN",
        )
        with tempfile.TemporaryDirectory() as tmp:
            ts_path = Path(tmp) / "demo_zh_CN.ts"
            qm_path = Path(tmp) / "demo_zh_CN.qm"
            ts_path.write_text(ts, encoding="utf-8")
            out = qmc.compile_ts(ts_path, qm_path)
            self.assertEqual(out, qm_path)
            parsed = qmc.parse_qm(qm_path.read_bytes())
            self.assertEqual(parsed[0].translations, ["你好"])
            self.assertEqual(parsed[0].context, "Demo")
            decompiled = qmc.decompile(qm_path, Path(tmp) / "back.ts", language="zh_CN")
            parsed_ts, meta = qmc.parse_ts(decompiled.read_text(encoding="utf-8"))
            self.assertEqual(meta.language, "zh_CN")
            self.assertEqual(parsed_ts[0].source, "Hello")


if __name__ == "__main__":
    unittest.main()
