# 汉化一切（hanhua-everything）端到端示例运行记录

> 本文件由 `python scripts/run_examples.py` 自动生成，内容全部来自真实运行输出（非手写）。
> 生成时间：2026-12-29 14:45:25 UTC；hanhua-everything 2.0.0；Python 3.13.2；平台：Windows-11-10.0.26300-SP0。
> 示例语料均为项目原创的微型演示数据（“Hanhua Demo”），不含任何专有二进制或大文件。

## 结果总览

| 格式 | 最终条目 | QA 结果 | 复用来源 |
|---|---:|---|---|
| Qt | 15 | 通过；errors=0、warnings=0、infos=0；CJK 比例 1.0 | legacy_zh_CN.ts 建 TM（13 条，Light 冲突按上下文消歧）+ manual_zh_CN.ts 补 2 条新文案 |
| JSON | 12 | 通过；errors=0、warnings=0、infos=0；CJK 比例 1.0 | legacy_zh-CN.json 建 TM（8 条；Open 歧义冲突跳过 2 条）+ manual_zh-CN.json 补 4 条 |
| Gettext | 10 | 通过；errors=0、warnings=0、infos=0；CJK 比例 1.0 | legacy_zh_CN.po 建 TM（7 条；fuzzy 跳过）+ manual_zh_CN.po 补 3 条（复核 + 新文案） |

三套示例都完整执行了 `extract → tm build → tm apply → apply --translation → compile → qa`；
其中 TM 复用既有译文/旧版译法，冲突与 fuzzy 只会跳过并记录，由人工译文文件补齐。

## 断言核对

共 34 项核对全部通过（任一失败脚本会以非零退出并中止）：

1. ✅ doctor 全部关键检查通过
2. ✅ Qt QA 通过（0 error / 0 warning / 0 info）
3. ✅ Qt 15 条全部为已完成译文
4. ✅ Qt TM：12 条源文 / 13 次出现 / 1 条冲突（Light）
5. ✅ Qt tm apply：精确填充 13 条，按上下文消歧 0 冲突，仍空 2 条（新增文案）
6. ✅ Qt 上下文消歧：SettingsPage::Light=浅色，FontPage::Light=细体
7. ✅ Qt apply --translation：补齐 2 条新文案，仍空 0 条
8. ✅ Qt QM 可解析且含 15 条译文
9. ✅ Qt QM：复数消息保留中文单形式 numerusform
10. ✅ Qt QM：上下文消歧与占位符/标签译文正确
11. ✅ Qt QM 的 HTML 标签译文完整
12. ✅ examples/qt/app_zh_CN.ts 与最新示例产物一致
13. ✅ JSON QA 通过（0 error / 0 warning / 0 info）
14. ✅ JSON 12 条全部为已完成译文
15. ✅ JSON TM：9 条源文 / 10 次出现 / 1 条冲突（Open）
16. ✅ JSON tm apply：填充 8 条，Open 无上下文歧义 → 2 条冲突跳过，2 条无匹配
17. ✅ JSON 冲突条目被记录而非猜测（common.open / status.open）
18. ✅ JSON apply --translation：补入 4 条（两个 Open + promo + items）
19. ✅ JSON 编译输出为嵌套结构（非工作表）
20. ✅ JSON 冲突按上下文/键正确落地：common.open=打开，status.open=营业中
21. ✅ JSON 占位符原样保留：$1、{percent}、{{count}}、{name}
22. ✅ JSON HTML 链接完整
23. ✅ Gettext QA 通过（0 error / 0 warning / 0 info）
24. ✅ Gettext 10 条全部为已完成译文
25. ✅ Gettext TM：6 条源文 / 7 次出现 / 1 条冲突（Open）
26. ✅ Gettext tm apply：填充 7 条（含两个上下文的 Open + 复数），仍空 3 条（fuzzy 需复核 + 新文案）
27. ✅ Gettext 上下文消歧：menu::Open=打开，status::Open=营业中
28. ✅ Gettext apply --translation：补入 3 条（复核后的 fuzzy 条目 + 2 条新文案）
29. ✅ Gettext 最终 PO 不含 fuzzy 标记
30. ✅ MO 可被 Python gettext 加载（UTF-8 表头）
31. ✅ MO 单数/命名占位符译文
32. ✅ MO 复数译文（zh_CN nplurals=1）
33. ✅ MO msgctxt 译文
34. ✅ MO HTML 富文本标签保留

## 0. 环境自检

### `hanhua doctor`

```text
hanhua-everything 2.0.0 · doctor
环境：Python 3.13.2 / Windows-11-10.0.26300-SP0

[ OK ] python_version: Python 3.13.2（要求 ≥ 3.10）
[ OK ] package: hanhua-everything 2.0.0 @ <hanhua-everything>\src\hanhua
[ OK ] adapters: 已注册：qt, json, gettext
[ OK ] discover: 目录发现：JSON 语言包与 Gettext PO 候选识别正常（只读、限深、不修改文件）
[ OK ] qt_qm: TS→QM→解析往返一致（中文译文、UTF-8 源文、上下文、俄语 3 形式复数 + NumerusRules 0x88）
[ OK ] gettext_mo: PO→MO→Python gettext 读取一致（含 msgctxt 与复数）
[ OK ] json_i18n: 嵌套 JSON → 点路径工作表 → 嵌套目标 JSON 往返一致（4 条）
[ OK ] placeholders: Qt / printf / 花括号 / ${name} / HTML 标签抽取正常（按多重集合比较）
[ OK ] cjk: '你好 world' → CJK 2 字符 / 其他字母 5 个，比例 0.2857
[INFO] console_script: 未在 PATH 找到 `hanhua`：当前可用 `python -m hanhua`（记得 PYTHONPATH=src 或已安装）；安装 console script 请在本包目录运行 `python -m pip install -e .`。
[INFO] gui_script: 未在 PATH 找到 `hanhua-gui`：可运行 `python -m hanhua.gui`，或使用便携包中的 `hanhua-gui.exe`。

结果：9 项通过，0 项失败，2 项提示 —— 全部关键检查通过
```

## 环境自检

### `hanhua doctor`

退出码：0

输出：

```text
hanhua-everything 2.0.0 · doctor
环境：Python 3.13.2 / Windows-11-10.0.26300-SP0

[ OK ] python_version: Python 3.13.2（要求 ≥ 3.10）
[ OK ] package: hanhua-everything 2.0.0 @ <hanhua-everything>\src\hanhua
[ OK ] adapters: 已注册：qt, json, gettext
[ OK ] discover: 目录发现：JSON 语言包与 Gettext PO 候选识别正常（只读、限深、不修改文件）
[ OK ] qt_qm: TS→QM→解析往返一致（中文译文、UTF-8 源文、上下文、俄语 3 形式复数 + NumerusRules 0x88）
[ OK ] gettext_mo: PO→MO→Python gettext 读取一致（含 msgctxt 与复数）
[ OK ] json_i18n: 嵌套 JSON → 点路径工作表 → 嵌套目标 JSON 往返一致（4 条）
[ OK ] placeholders: Qt / printf / 花括号 / ${name} / HTML 标签抽取正常（按多重集合比较）
[ OK ] cjk: '你好 world' → CJK 2 字符 / 其他字母 5 个，比例 0.2857
[INFO] console_script: 未在 PATH 找到 `hanhua`：当前可用 `python -m hanhua`（记得 PYTHONPATH=src 或已安装）；安装 console script 请在本包目录运行 `python -m pip install -e .`。
[INFO] gui_script: 未在 PATH 找到 `hanhua-gui`：可运行 `python -m hanhua.gui`，或使用便携包中的 `hanhua-gui.exe`。

结果：9 项通过，0 项失败，2 项提示 —— 全部关键检查通过
```

## 1. Qt（TS → TM → TS → QM）

### `hanhua extract --format qt --input examples/qt/app_en.ts --output examples/_out/qt/template.ts --target-language zh_CN`

退出码：0

输出：

```text
已提取 15 条消息（其中复数 1 条）[format=qt, target=zh-CN]
模板: examples\_out\qt\template.ts
```

### `hanhua tm build --input examples/qt/legacy_zh_CN.ts --output examples/_out/qt/tm.json`

退出码：0

输出：

```text
TM 已构建: 12 条源文 / 13 次出现 / 冲突 1 条；跳过空译文 0 条（文件）、0 条（语料），fuzzy 0 条
目标语言: zh-CN
TM: examples\_out\qt\tm.json
```

stderr：

```text
冲突已记录: 'Light' — 细体（FontPage） | 浅色（SettingsPage）；apply 时优先按上下文消歧，无法消歧则不自动填充。
```

### `hanhua tm apply --format qt --template examples/_out/qt/template.ts --tm examples/_out/qt/tm.json --output examples/_out/qt/zh_CN.after_tm.ts --report examples/_out/qt/tm_apply_report.json`

退出码：0

输出：

```text
已应用（qt）: 共 15 条；保留 0；填充 13（翻译文件 0，TM 精确 13，TM 规范化 0）；覆盖 0；仍为空 2
产物: examples\_out\qt\zh_CN.after_tm.ts
报告: examples\_out\qt\tm_apply_report.json
```

### `hanhua apply --format qt --template examples/_out/qt/zh_CN.after_tm.ts --translation examples/qt/manual_zh_CN.ts --output examples/_out/qt/zh_CN.ts --report examples/_out/qt/apply_report.json`

退出码：0

输出：

```text
已应用（qt）: 共 15 条；保留 13；填充 2（翻译文件 2，TM 精确 0，TM 规范化 0）；覆盖 0；仍为空 0
产物: examples\_out\qt\zh_CN.ts
报告: examples\_out\qt\apply_report.json
```

### `hanhua compile --format qt --input examples/_out/qt/zh_CN.ts --output examples/_out/qt/zh_CN.qm`

退出码：0

输出：

```text
已编译 QM: 15 条消息 → examples\_out\qt\zh_CN.qm（904 字节；跳过空译文/未完成 0 条）
```

### `hanhua qa --format qt --source examples/qt/app_en.ts --target examples/_out/qt/zh_CN.ts --output examples/_out/qt/qa.json`

退出码：0

输出：

```text
{
  "schema": "hanhua.qa/1",
  "tool": "hanhua-everything 2.0.0",
  "generated_at": "2026-12-29T14:45:22Z",
  "format": "qt",
  "input": "examples\\_out\\qt\\zh_CN.ts",
  "source": "examples\\qt\\app_en.ts",
  "target_language": "zh-CN",
  "options": {
    "min_cjk_ratio": 0.3,
    "allow_empty": false,
    "fail_on": "error",
    "placeholder_families": [
      "qt",
      "brace",
      "dollar",
      "html"
    ]
  },
  "summary": {
    "total": 15,
    "translated": 15,
    "empty": 0,
    "partial": 0,
    "missing_in_target": 0,
    "extra_target_entries": 0,
    "errors": 0,
    "warnings": 0,
    "infos": 0,
    "by_code": {},
    "suspected_untranslated": 0,
    "low_cjk_ratio": 0,
    "empty_translations": 0,
    "placeholder_mismatches": 0,
    "markup_mismatches": 0,
    "plural_form_errors": 0,
    "cjk_chars": 53,
    "other_letters": 0,
    "cjk_ratio": 1.0,
    "passed": true,
    "exit_code": 0
  },
  "issues": []
}
```

说明：`tm_apply_report.json` 中 `Light` 的两条分别按 `SettingsPage` / `FontPage` 上下文命中；
`apply_report.json` 显示 `manual_zh_CN.ts` 只补了 2 条新增文案。最终 TS 已同步为 `examples/qt/app_zh_CN.ts`。

## 2. JSON i18n（嵌套源文 → 点路径工作表 → 目标 JSON）

### `hanhua extract --format json --input examples/json/en.json --output examples/_out/json/template.worksheet.json --target-language zh-CN --source-language en`

退出码：0

输出：

```text
已提取 12 条消息（其中复数 0 条）[format=json, target=zh-CN]
模板: examples\_out\json\template.worksheet.json
```

### `hanhua tm build --input examples/json/legacy_zh-CN.json --source examples/json/en.json --output examples/_out/json/tm.json`

退出码：0

输出：

```text
TM 已构建: 9 条源文 / 10 次出现 / 冲突 1 条；跳过空译文 2 条（文件）、0 条（语料），fuzzy 0 条
目标语言: zh-CN
TM: examples\_out\json\tm.json
```

stderr：

```text
冲突已记录: 'Open' — 打开 | 营业中；apply 时优先按上下文消歧，无法消歧则不自动填充。
```

### `hanhua tm apply --format json --template examples/_out/json/template.worksheet.json --tm examples/_out/json/tm.json --output examples/_out/json/zh-CN.after_tm.worksheet.json --report examples/_out/json/tm_apply_report.json`

退出码：0

输出：

```text
已应用（json）: 共 12 条；保留 0；填充 8（翻译文件 0，TM 精确 8，TM 规范化 0）；覆盖 0；仍为空 4
产物: examples\_out\json\zh-CN.after_tm.worksheet.json
报告: examples\_out\json\tm_apply_report.json
```

stderr：

```text
冲突未填充: 'common.open' — TM 中该源文有 2 种译文且模板没有上下文，无法唯一确定。 变体: 打开 | 营业中
冲突未填充: 'status.open' — TM 中该源文有 2 种译文且模板没有上下文，无法唯一确定。 变体: 打开 | 营业中
```

### `hanhua apply --format json --template examples/_out/json/zh-CN.after_tm.worksheet.json --translation examples/json/manual_zh-CN.json --output examples/_out/json/zh-CN.worksheet.json --report examples/_out/json/apply_report.json`

退出码：0

输出：

```text
已应用（json）: 共 12 条；保留 8；填充 4（翻译文件 4，TM 精确 0，TM 规范化 0）；覆盖 0；仍为空 0
产物: examples\_out\json\zh-CN.worksheet.json
报告: examples\_out\json\apply_report.json
```

### `hanhua compile --format json --input examples/_out/json/zh-CN.worksheet.json --output examples/_out/json/zh-CN.json --missing source`

退出码：0

输出：

```text
已生成 JSON: 12 条 → examples\_out\json\zh-CN.json（style=nested）
```

### `hanhua qa --format json --source examples/json/en.json --target examples/_out/json/zh-CN.json --output examples/_out/json/qa.json`

退出码：0

输出：

```text
{
  "schema": "hanhua.qa/1",
  "tool": "hanhua-everything 2.0.0",
  "generated_at": "2026-12-29T14:45:23Z",
  "format": "json",
  "input": "examples\\_out\\json\\zh-CN.json",
  "source": "examples\\json\\en.json",
  "target_language": "zh-CN",
  "options": {
    "min_cjk_ratio": 0.3,
    "allow_empty": false,
    "fail_on": "error",
    "placeholder_families": [
      "printf",
      "brace",
      "dollar",
      "html"
    ]
  },
  "summary": {
    "total": 12,
    "translated": 12,
    "empty": 0,
    "partial": 0,
    "missing_in_target": 0,
    "extra_target_entries": 0,
    "errors": 0,
    "warnings": 0,
    "infos": 0,
    "by_code": {},
    "suspected_untranslated": 0,
    "low_cjk_ratio": 0,
    "empty_translations": 0,
    "placeholder_mismatches": 0,
    "markup_mismatches": 0,
    "plural_form_errors": 0,
    "cjk_chars": 57,
    "other_letters": 0,
    "cjk_ratio": 1.0,
    "passed": true,
    "exit_code": 0
  },
  "issues": []
}
```

说明：JSON 的模板与 `apply`/`tm apply` 产物是双语工作表（`schema=hanhua.json-i18n-worksheet/1`）；
`compile` 才输出运行时嵌套 JSON。TM 中 `Open` 有“打开 / 营业中”两种译法且 JSON 没有上下文，
因此 `tm apply` 报 2 条冲突并跳过，由 `manual_zh-CN.json` 按点路径显式补入；冲突记录见 `tm_apply_report.json`。

## 3. Gettext（POT → PO → MO）

### `hanhua extract --format gettext --input examples/gettext/app.pot --output examples/_out/gettext/template.po --target-language zh_CN`

退出码：0

输出：

```text
已提取 10 条消息（其中复数 1 条）[format=gettext, target=zh-CN]
模板: examples\_out\gettext\template.po
```

### `hanhua tm build --input examples/gettext/legacy_zh_CN.po --output examples/_out/gettext/tm.json`

退出码：0

输出：

```text
TM 已构建: 6 条源文 / 7 次出现 / 冲突 1 条；跳过空译文 0 条（文件）、0 条（语料），fuzzy 1 条
目标语言: zh-CN
TM: examples\_out\gettext\tm.json
```

stderr：

```text
冲突已记录: 'Open' — 打开（menu） | 营业中（status）；apply 时优先按上下文消歧，无法消歧则不自动填充。
```

### `hanhua tm apply --format gettext --template examples/_out/gettext/template.po --tm examples/_out/gettext/tm.json --output examples/_out/gettext/zh_CN.after_tm.po --report examples/_out/gettext/tm_apply_report.json`

退出码：0

输出：

```text
已应用（gettext）: 共 10 条；保留 0；填充 7（翻译文件 0，TM 精确 7，TM 规范化 0）；覆盖 0；仍为空 3
产物: examples\_out\gettext\zh_CN.after_tm.po
报告: examples\_out\gettext\tm_apply_report.json
```

### `hanhua apply --format gettext --template examples/_out/gettext/zh_CN.after_tm.po --translation examples/gettext/manual_zh_CN.po --output examples/_out/gettext/zh_CN.po --report examples/_out/gettext/apply_report.json`

退出码：0

输出：

```text
已应用（gettext）: 共 10 条；保留 7；填充 3（翻译文件 3，TM 精确 0，TM 规范化 0）；覆盖 0；仍为空 0
产物: examples\_out\gettext\zh_CN.po
报告: examples\_out\gettext\apply_report.json
```

### `hanhua compile --format gettext --input examples/_out/gettext/zh_CN.po --output examples/_out/gettext/zh_CN.mo`

退出码：0

输出：

```text
已编译 MO: 10 条消息 → examples\_out\gettext\zh_CN.mo（922 字节；跳过空译文 0 条、fuzzy 0 条）
```

### `hanhua qa --format gettext --source examples/gettext/app.pot --target examples/_out/gettext/zh_CN.po --output examples/_out/gettext/qa.json`

退出码：0

输出：

```text
{
  "schema": "hanhua.qa/1",
  "tool": "hanhua-everything 2.0.0",
  "generated_at": "2026-12-29T14:45:25Z",
  "format": "gettext",
  "input": "examples\\_out\\gettext\\zh_CN.po",
  "source": "examples\\gettext\\app.pot",
  "target_language": "zh-CN",
  "options": {
    "min_cjk_ratio": 0.3,
    "allow_empty": false,
    "fail_on": "error",
    "placeholder_families": [
      "printf",
      "brace",
      "dollar",
      "html"
    ]
  },
  "summary": {
    "total": 10,
    "translated": 10,
    "empty": 0,
    "partial": 0,
    "missing_in_target": 0,
    "extra_target_entries": 0,
    "errors": 0,
    "warnings": 0,
    "infos": 0,
    "by_code": {},
    "suspected_untranslated": 0,
    "low_cjk_ratio": 0,
    "empty_translations": 0,
    "placeholder_mismatches": 0,
    "markup_mismatches": 0,
    "plural_form_errors": 0,
    "cjk_chars": 43,
    "other_letters": 0,
    "cjk_ratio": 1.0,
    "passed": true,
    "exit_code": 0
  },
  "issues": []
}
```

说明：旧版 PO 中 `Read the <b>manual</b> first` 标记为 fuzzy，`tm build` 跳过该条（不计入 TM），
`tm apply` 后仍为空；`manual_zh_CN.po` 复核后去掉 fuzzy 标记并补入，另补 2 条新文案。
`compile` 产出 MO 后由 Python 标准库 `gettext` 实际加载并核对单数、复数、`msgctxt` 与 HTML 译文。

## 复现

```powershell
cd hanhua-everything
python scripts/run_examples.py
python -m unittest discover -s tests -v
```

> `scripts/run_examples.py` 通过 `python -m hanhua` 调用（自动设置 `PYTHONPATH=src`），无需先安装包；
> 安装后可直接使用等价的 `hanhua ...` 命令。QA 报告同时打印到 stdout 并写入 `--output` 指定的 JSON 文件。
