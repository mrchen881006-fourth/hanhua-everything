# 汉化一切 · Hanhua Everything

**把已有译文和翻译记忆，安全地变成软件的中文界面资源。**

版本 **2.0.0** · Python **3.10+** · 运行时零第三方依赖 · **GPL-3.0-only** · Windows 便携包 / pip / GUI / CLI

> [!IMPORTANT]
> **它不是自动翻译器。** 不调用机器翻译或大模型，不生成、不猜测译文，也不扫描 C++/QML/JS 源码提取字符串。译文来自已有译文、翻译记忆或你的人工补译。它只做“发现 → 提取模板 → 复用/应用 → QA → 编译”的本地文件流程；**安装、备份与回滚由你或产品适配器负责**，本工具不修改目标软件。

## 它能帮你做什么

面向个人汉化者、软件维护者与翻译志愿者：软件升级后迁移旧中文（建 TM 复用）、整理开源中文语言包并检查漏译/占位符/复数、离线处理不愿上传的界面文案；每次操作都留 JSON 报告。

| 能做 | 不能做（需你或产品适配器） |
|---|---|
| 读取/规范化 Qt `.ts`/`.qm`、Gettext `.po`/`.pot`、JSON i18n；生成保留上下文、注释、location、复数槽位、占位符与 HTML 的模板 | 机器翻译 / LLM / 联网查词；不生成或猜测译文 |
| 从已译文件、JSON 源译配对、平行语料建 TM；精确/规范化匹配、上下文消歧，冲突只记录不猜 | 从源码提取字符串（Qt 用 `lupdate`，Gettext 用 `xgettext`）；语义/模糊匹配 |
| 用已有译文/TM 补齐模板；纯 Python 编译 QM/MO/原生 JSON | 自动修复占位符/复数；语法、术语、风格评审；完整 ICU 校验 |
| QA：空译文、占位符、HTML、复数数量、fuzzy、疑似未翻译、低 CJK、缺失/多余条目 | 打包 `.rcc`；安装到软件、写注册表、重启服务、备份/回滚 |
| `discover` 只读发现候选；GUI 串起流程；原子写、拒绝覆盖输入、JSON 报告 | 逆向加固/自校验二进制、硬编码 UI、加密或专有资源格式（需逐软件适配） |

示例语料均为原创微型 “Hanhua Demo”；质量来自“复用已有译文 + 人工补译”，不靠工具凭空生成。

## 支持格式与能力

| 格式 | 输入 | `extract` / `apply` 产物 | `compile` 产物 | 要点 |
|---|---|---|---|---|
| **Qt** | `.ts`、`.qm` | `.ts` | `.qm`（纯 Python） | context、消歧 comment、location、numerus；`%1`/`%L1`/`%n`；按目标语言生成复数槽位 |
| **JSON i18n** | 嵌套/扁平 `.json`、双语工作表 | 双语工作表 `.worksheet.json` | 原生目标 `.json` | 嵌套↔点路径；`--style`；`--missing source\|empty\|omit` |
| **Gettext** | `.pot`、`.po` | `.po` | `.mo`（或规范化 `.po`） | `msgctxt`、`msgid_plural`/`msgstr[N]`、fuzzy、`#.`/`#:` |

别名：`qt`←`ts`/`qm`/`qt-ts`；`json`←`json-i18n`/`i18n-json`；`gettext`←`po`/`pot`/`gettext-po`。`tm build --input` 按扩展名自动识别。**Gettext 只接受 `.pot`/`.po` 作为输入；`.mo` 是编译产物，请从 `.po` 重新生成**。Qt `.qm` 可作为 TM 输入。

- **Qt**：先用 `lupdate` 生成源 `.ts`（或提供已有 `.ts`/`.qm`）；不解析 C++/QML 源码。
- **Gettext**：先用 `xgettext` 生成 `.pot`；PO 仅支持 UTF-8（非 UTF-8 先 `msgcat --to-code=UTF-8`）。
- **JSON**：需已有源语言 JSON 或工作表；只接受**字符串叶子 + 嵌套对象**（数组、数字、布尔、`null` 报错并指出路径）。

**JSON 双语工作表**：原生 JSON 只有“键 → 译文”，无法同时支持 TM、缺键回退与源/目标对齐 QA。JSON 的模板与 `apply`/`tm apply` 产物因此是双语工作表（按内容 `schema` 识别，推荐 `*.worksheet.json`）：

```json
{
  "schema": "hanhua.json-i18n-worksheet/1",
  "format": "json", "source_language": "en", "target_language": "zh-CN", "style": "nested",
  "entries": [{ "key": "app.title", "source": "Hanhua Demo", "translation": "" }]
}
```

`apply`/`tm apply` 写出的 JSON 仍是工作表（哪怕命名为 `zh_CN.json`）；只有 `compile --format json` 输出运行时原生 JSON。工作表可直接作为 `--translation` 或 QA 目标；原生目标 JSON 可作 `--translation`/`--source`。嵌套键名不能含 `.`；`a` 与 `a.b` 不能同时嵌套编译（用 `--style flat`）。

**`hanhua discover <软件目录>`**：只读扫描并发现 Qt/Gettext/JSON 候选，输出格式、角色、语言、大小与下一步命令提示。默认深度 6、最多检查 20000 个文件；跳过隐藏目录与 `.git`、`node_modules`、`__pycache__`、`.venv`、`hanhua-out` 等，不跟随符号链接、不写文件。JSON 需“像语言包”（语言文件名、`locales`/`i18n`/`lang` 等目录、名称提示或本工具 `schema`），跳过 `package.json`、`tsconfig.json` 等；文本只嗅探前 256 KiB，JSON 最大 2 MiB。发现到 `.mo` 只是“已编译”线索，请找对应 `.po`。结果只是启发式线索；未发现候选时退出码仍为 0。

```powershell
hanhua discover examples
hanhua discover "C:\Program Files\SomeApp" --max-depth 8 --max-files 50000
hanhua discover examples --json --output out\discover.json
hanhua discover examples --no-json
```

## 快速开始

更短的速查见 [QUICKSTART.md](QUICKSTART.md)。本工具不联网，安装后即可离线使用。

### Windows 便携包（推荐：无需安装 Python）

从发布页或 `dist/hanhua-everything-2.0.0-windows-x64.zip` 取得 zip，**解压到有写权限的普通目录**（不要在压缩包里直接运行）：

1. 双击 `hanhua-gui.exe` 打开中文界面；或在解压目录打开 PowerShell。
2. 验证：

```powershell
cd D:\Tools\hanhua-everything
.\hanhua.exe --version      # hanhua-everything 2.0.0
.\hanhua.exe doctor         # 关键项应为 [ OK ]；INFO 不影响退出码
.\hanhua.exe discover examples
```

zip 含 `hanhua.exe`（CLI）、`hanhua-gui.exe`（窗口）、README、QUICKSTART、LICENSE、NOTICE、SUPPORT、CHANGELOG、CONTRIBUTING、SECURITY，以及 `examples/`、`scripts/`、`docs/`、`src/`、`tests/` 与 `pyproject.toml`（完整文档与源码随包，解压后 README 里的相对链接可直接打开）。exe 为 PyInstaller 单文件程序，首次启动需几秒自解压到临时目录；若出现未知发布者或安全软件提示，请先核对来源与哈希（见发布页/`dist\SHA256SUMS.txt`）。

**从源码构建 Windows 便携包**（在仓库根目录，需要已安装 PyInstaller 的 Python）：

```powershell
python -m pip install pyinstaller
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Python <python路径>
```

脚本会构建 `dist\hanhua.exe`、`dist\hanhua-gui.exe`，跑版本/`doctor`/`discover`/GUI 隐藏自检冒烟，构建 wheel，打包 zip 并写入 `dist\SHA256SUMS.txt`；详见 [packaging/build_windows.ps1](packaging/build_windows.ps1)。

### pip 安装（wheel 或源码）

要求 Python 3.10+。使用发布页或 `dist/` 中的 wheel（本项目不假定已上架 PyPI）：

```powershell
python -m pip install dist\hanhua_everything-2.0.0-py3-none-any.whl
hanhua --version            # hanhua-everything 2.0.0
hanhua doctor
hanhua-gui                  # 打开 GUI（需 Tkinter 与显示环境）
```

没有 wheel 时自行构建：`python -m pip wheel . --no-deps -w dist`；或 editable 安装 `python -m pip install -e .`。安装后可用 `hanhua`、`hanhua-gui` 以及 `python -m hanhua`、`python -m hanhua.gui`。Linux 上 GUI 需要系统 Tk（如 Debian/Ubuntu 的 `python3-tk`）与图形显示环境；无显示环境请用 CLI 或 `--self-check --headless`。

### 源码直接运行

```powershell
$env:PYTHONPATH = "src"
python -m hanhua --version
python -m hanhua doctor
python -m hanhua discover examples
python -m hanhua.gui          # 需 Tkinter 与显示环境
```

bash 下改为 `PYTHONPATH=src python -m hanhua ...`，路径分隔符用 `/`。测试与一键示例脚本不要求先安装或设置 `PYTHONPATH`。

### 一键跑通三套示例

```powershell
python scripts/run_examples.py
```

脚本通过 `python -m hanhua` 依次执行 Qt / JSON / Gettext 三套 `extract → tm build → tm apply → apply --translation → compile → qa`，逐项断言核对（任一失败即非零退出），把真实输出写入 [examples/REPORT.md](examples/REPORT.md)，产物放在 `examples/_out/`。它还会用纯 Python 解析 QM、用 Python 标准库 `gettext` 实际加载 MO 并核对单数/复数/`msgctxt`。

## 三格式真实示例

命令均在**仓库根目录**执行，输出到 `out\`（自动创建）。`hanhua` 已安装时直接使用；便携包替换为 `.\hanhua.exe`；源码方式先 `$env:PYTHONPATH = "src"` 并把 `hanhua` 换成 `python -m hanhua`；bash 下把 `\` 换成 `/`。

> 三套示例共用 `out\` 下的 `tm.json`、`qa.json` 等文件名，逐段运行会覆盖同名产物；想同时保留请把 `--output` 改到 `out\qt\`、`out\json\`、`out\gettext\`，或直接运行 `scripts/run_examples.py`（产物在 `examples/_out/`，互不覆盖）。

### Qt（15 条；`Light` 按上下文消歧）

```powershell
hanhua extract --format qt --input examples\qt\app_en.ts --output out\template.ts
hanhua tm build --input examples\qt\legacy_zh_CN.ts --output out\tm.json
hanhua tm apply --format qt --template out\template.ts --tm out\tm.json --output out\zh_CN.after_tm.ts --report out\tm_apply.json
hanhua apply --format qt --template out\zh_CN.after_tm.ts --translation examples\qt\manual_zh_CN.ts --output out\zh_CN.ts --report out\apply.json
hanhua compile --format qt --input out\zh_CN.ts --output out\zh_CN.qm
hanhua qa --format qt --source examples\qt\app_en.ts --target out\zh_CN.ts --output out\qa.json
```

结果：`extract` 15 条（复数 1）；`tm build` 12 条源文 / 13 次出现，`Light` 记录 1 条冲突；`tm apply` 填充 13 条（`FontPage`=细体、`SettingsPage`=浅色），仍空 2 条；`apply --translation` 由 `manual_zh_CN.ts` 补 2 条；`compile` 写 15 条到 `out\zh_CN.qm`；`qa` 通过（0 error / 0 warning / 0 info，CJK 比例 1.0）。

### JSON（12 条；`Open` 歧义冲突跳过，manual 补 4 条）

```powershell
hanhua extract --format json --input examples\json\en.json --output out\template.worksheet.json --target-language zh-CN --source-language en
hanhua tm build --input examples\json\legacy_zh-CN.json --source examples\json\en.json --output out\tm.json
hanhua tm apply --format json --template out\template.worksheet.json --tm out\tm.json --output out\zh-CN.after_tm.worksheet.json --report out\tm_apply.json
hanhua apply --format json --template out\zh-CN.after_tm.worksheet.json --translation examples\json\manual_zh-CN.json --output out\zh-CN.worksheet.json --report out\apply.json
hanhua compile --format json --input out\zh-CN.worksheet.json --output out\zh-CN.json --missing source
hanhua qa --format json --source examples\json\en.json --target out\zh-CN.json --output out\qa.json
```

结果：`extract` 12 条；`tm build` 9 条源文 / 10 次出现（`--source` 与旧版按点路径配对），`Open` 有“打开 / 营业中”两种译法且 JSON 无上下文，记 1 条冲突、跳过空译文 2 条；`tm apply` 填充 8 条，`common.open` 与 `status.open` 以冲突跳过（应用报告 2 条冲突），另有 2 条无匹配，共剩 4 条空；`apply --translation` 由 `manual_zh-CN.json` 按点路径补齐 4 条；`compile` 输出嵌套原生 JSON 12 条；`qa` 通过（0/0/0）。也可直接 `hanhua qa --format json --input out\zh-CN.worksheet.json`；原生目标 JSON 单独 QA 会报错，需像上面那样配对 `--source`。

### Gettext（10 条；fuzzy 跳过，人工复核并补 2 条新文案）

```powershell
hanhua extract --format gettext --input examples\gettext\app.pot --output out\template.po --target-language zh_CN
hanhua tm build --input examples\gettext\legacy_zh_CN.po --output out\tm.json
hanhua tm apply --format gettext --template out\template.po --tm out\tm.json --output out\zh_CN.after_tm.po --report out\tm_apply.json
hanhua apply --format gettext --template out\zh_CN.after_tm.po --translation examples\gettext\manual_zh_CN.po --output out\zh_CN.po --report out\apply.json
hanhua compile --format gettext --input out\zh_CN.po --output out\zh_CN.mo
hanhua qa --format gettext --source examples\gettext\app.pot --target out\zh_CN.po --output out\qa.json
```

结果：`extract` 10 条（复数 1）；`tm build` 跳过 1 条 `#, fuzzy`（`Read the <b>manual</b> first`，不进入 TM），得到 6 条源文 / 7 次出现，`Open` 在 `menu` 与 `status` 上下文译法不同，记 1 条冲突；`tm apply` 填充 7 条（两个 `Open` 正确消歧），仍空 3 条；`apply --translation` 由 `manual_zh_CN.po` 补入 3 条（复核并去掉 fuzzy 的 1 条 + 2 条新文案），最终 PO 无 fuzzy；`compile` 写 10 条到 `out\zh_CN.mo`；`qa` 通过（0/0/0）。人工复核 fuzzy 不可省略，工具不会自动“转正”。

真实 stdout/stderr、退出码与 QA JSON 见 [examples/REPORT.md](examples/REPORT.md)；语料在 [examples/qt/](examples/qt/)、[examples/json/](examples/json/)、[examples/gettext/](examples/gettext/)，生成产物在 [examples/_out/](examples/_out/)。

## 图形界面（GUI）

`hanhua-gui`（`python -m hanhua.gui` 等价，便携包为 `hanhua-gui.exe`）用 Tkinter 编写，**纯标准库、不联网**。它**不是自动翻译器**，也不提供逐条译文编辑：缺失译文需用已有译文文件（或外部编辑器/CLI 补齐）再应用。

**界面元素**：① 顶部“选择软件目录或资源文件”：**软件目录**（只用于扫描发现）、**资源文件**（真正输入；Gettext 用 `.po`）、**浏览目录…**、**扫描发现**、**浏览文件…**；**格式**下拉（`自动识别`、`Qt（TS/QM）`、`JSON i18n`、`Gettext（PO/MO）`，选文件时按扩展名自动切换）；**源语言**默认 `en`、**目标语言**默认 `zh-CN`；**TM 文件**、**已有译文**、**输出目录**（各有浏览按钮）。输出目录留空时默认 `<资源文件所在目录>/hanhua-out`，选软件目录时默认 `<软件目录>/hanhua-out`；不会主动写入软件安装目录。② 中部“发现的候选资源”，点击“扫描发现”后列出（与 CLI 同样的默认上限），点击候选填入资源文件与格式。③ “运行日志”。④ “QA 结果”：摘要（通过/未通过、错误/警告/提示、CJK 比例）与最多前 200 条问题；完整报告写入 QA 文件。

按钮：**① 提取模板**、**构建 TM**、**② 应用 TM**、**③ 运行 QA**、**④ 编译**、**打开输出目录**。

**推荐顺序**：选候选或手动选文件 → ① 提取模板 → 在“已有译文”选旧译文并点“构建 TM”（自动填入 TM 文件；原生 JSON 会与当前资源文件配对）→ ② 应用 TM（TM 与/或已有译文；只填空译文、不覆盖、`auto` 匹配；冲突/fuzzy/形式不符跳过并写入报告）→ ③ 运行 QA（检查已应用译文，否则检查模板；未通过时仍可继续，但不要安装未通过 QA 的产物）→ ④ 编译（已应用译文，否则模板；跳过规则与 CLI 一致）→ 打开输出目录。仍为空的条目需要你补译到“已有译文”文件后再应用。需要 `--overwrite`、`--match`、`--ignore-case`、`--allow-empty`、`--fail-on`、`--placeholder-families` 等高级选项时请用 CLI。

**输出命名**：`<base>` 为输入文件名去掉扩展名（`.worksheet.json`、`.tm.json` 整体去掉再取基础名）；`<target>` 为规范化目标语言（默认 `zh-CN`，`/`、`\` 替换为 `_`）。所有文件都写入所选输出目录。

- **Qt**（输入 `app_en.ts`）：`app_en.template.ts`、`app_en.zh-CN.ts`、`app_en.zh-CN.qa.json`、`app_en.zh-CN.qm`、`app_en.tm.json`、`app_en.zh-CN.apply_report.json`。
- **JSON**（输入 `en.json`）：`en.template.worksheet.json`、`en.zh-CN.worksheet.json`、`en.zh-CN.qa.json`、`en.zh-CN.json`、`en.tm.json`、`en.zh-CN.apply_report.json`。
- **Gettext**（输入 `app.pot`）：`app.template.po`、`app.zh-CN.po`、`app.zh-CN.qa.json`、`app.zh-CN.mo`、`app.tm.json`、`app.zh-CN.apply_report.json`。

即：模板 `<base>.template.<ext>`；应用后译文 `<base>.<target>.<ext>`（JSON 为 `.worksheet.json`）；QA `<base>.<target>.qa.json`；编译 `<base>.<target>.qm|.mo|.json`；TM `<base>.tm.json`；应用报告 `<base>.<target>.apply_report.json`。GUI 的格式下拉只列内置三种；自定义适配器请用 CLI 或同步扩展 GUI。

**GUI 自检**

```powershell
hanhua-gui --version
hanhua-gui --self-check
hanhua-gui --self-check --headless
hanhua-gui --self-check --self-check-output out\gui-selfcheck.json
```

- `--self-check`：不进入主循环，构建隐藏 Tk 窗口并驱动真实按钮流程，用临时生成的原创小样例跑通 Qt/JSON/Gettext 的“发现 → 提取 → 构建 TM/应用 → QA → 编译”；**未指定输出文件时把 JSON 报告（`schema=hanhua.gui-selfcheck/1`）打印到 stdout**，通过退出码 0，失败 1；临时文件自动清理。
- `--self-check --headless`：不创建窗口、不要求 Tkinter/显示环境，只跑核心 `GuiPipeline`；适合无显示环境或 CI。
- `--self-check-output PATH`：指定后**只把 JSON 报告写入该文件，不再打印到 stdout**（窗口程序 `hanhua-gui.exe` 无控制台，便携包中建议这样留档）。
- `--headless`、`--self-check-output` 只能与 `--self-check` 连用。`hanhua-gui` 无法导入 Tk 或无法创建窗口时提示并以退出码 1 结束。GUI 自动化测试在无 Tk/无显示环境时自动跳过。

## 命令参考

全局：`hanhua --help`；每个子命令有 `--help`；`hanhua --version` → `hanhua-everything 2.0.0`。退出码：`0` 成功/`qa` 通过/`discover` 完成（即使无候选）/GUI 自检通过；`1` 可预期错误、`qa` 未通过、`doctor` 有 `[FAIL]`、GUI 自检失败或无法启动；`2` argparse 用法错误；`130` CLI 被中断。可预期错误以 `错误: …` 写到 stderr，并尽量说明如何修复。

**`qa` 的 stdout 始终是完整 JSON 报告**，`--output` 只是另存文件。PowerShell 5.1 用 `>` 重定向 `qa` 的 stdout 会转成 UTF-16，留档请用 `--output qa.json` 或 `| Out-File -Encoding utf8 qa.json`。

**`hanhua doctor [--json]`**：自检 Python ≥ 3.10、版本、适配器、`discover`、TS→QM→解析往返、PO→MO→Python `gettext`、JSON 往返、占位符/HTML、CJK 统计、`hanhua`/`hanhua-gui` 是否在 PATH（仅 INFO）；任何 `[FAIL]` → 退出码 1；`--json` 输出 `schema=hanhua.doctor/1`。典型环境为若干 `[ OK ]` + 1–2 条 `[INFO]`（console script / GUI script 未进 PATH）。

**`hanhua discover <目录>`**：只读扫描并输出候选。`--json` 把 JSON 打印到 stdout（默认人类可读中文）；`--output/-o PATH` 同时把 JSON 写入文件（UTF-8；不能是目录，不能指向扫描到的候选资源）；`--max-depth N` 默认 `6`（`0` 只看根目录，不能为负）；`--max-files N` 默认 `20000`（必须 ≥ 1；达到后停止并标记 `truncated`）；`--no-json` 不扫描 JSON 文件。目录不存在或不是目录 → 退出码 1。JSON 报告（`schema=hanhua.discover/1`）字段：`root`；`options{max_depth,max_files,include_json}`；`scanned{directories,files,skipped_dirs,ignored_files,symlinks_skipped,truncated}`；`counts{qt,json,gettext,total}`；`by_kind`；`candidates[{path,relative_path,name,format,kind,language,role,size,hint}]`；`warnings`；`role` 为 `source`/`translation`/`template`/`compiled`/`worksheet`/`candidate`。

**`hanhua extract --format FORMAT --input PATH --output PATH`**：必填 `--format/-f`（`qt`/`json`/`gettext` 或别名）；`--input/-i` 源资源（Qt `.ts`/`.qm`；JSON 嵌套/扁平 `.json` 或工作表；Gettext `.pot`/`.po`）；`--output/-o` 模板路径（不能与输入相同）；`--target-language TAG` 默认 `zh-CN`（决定 Qt `numerusform` 数与 Gettext `nplurals`）；`--source-language TAG` 可选（覆盖源语言标记）。输出：Qt `.ts`；JSON 双语工作表；Gettext 带目标语言表头的 `.po`。打印提取条数、复数条数、obsolete 跳过数与提示（如未知语言复数规则回退）。

**`hanhua apply --format FORMAT --template PATH --output PATH [--tm ...] [--translation ...]`**（`hanhua tm apply` 是只接受 `--tm`（必填）的等价快捷方式，不支持 `--translation`）：

- `--tm PATH`：TM 文件，可重复；多个合并查询，目标语言须兼容。`--translation PATH`：已有译文，可重复（Qt `.ts`/`.qm`、Gettext `.po`、JSON 工作表或原生 JSON）；按 `uid` 精确覆盖（Qt=context+source+comment；Gettext=msgctxt+msgid+msgid_plural；JSON=点路径），**优先于 TM**，按传入顺序尝试。
- `--match auto|exact|normalized`（`auto` 默认，先精确后规范化；`exact` 只原样；`normalized` 只规范化）；`--ignore-case`（仅规范化匹配）；`--overwrite`（允许覆盖模板已有非空译文；无来源时不清空）；`--report PATH`（逐条动作 JSON，`schema=hanhua.apply/1`）。
- `--output/-o` 不能与模板、TM、译文相同；`apply` 至少给 `--tm` 或 `--translation`；建议始终加 `--report`。默认只填空译文；fuzzy、形式数量不符、TM 冲突跳过并记录。`--overwrite` 只针对译文槽位，不原地覆盖输入。

**`hanhua tm build [--input ...] [--corpus ...] --output PATH`**：

- `--input/-i` 已译文件，可重复，自动识别 `.ts`/`.qm`/`.po`/`.pot`/`.json`（不支持 `.mo`）；`--format` 可强制所有输入共用格式；不传时逐个按扩展名识别，可混合 TS + PO + JSON 工作表 + 语料。`--corpus` 平行语料（`.jsonl`/`.ndjson`/`.json`/`.tsv`），可重复。
- `--source PATH` 仅用于**原生 JSON 源/译配对**（如 `--input zh-CN.json --source en.json`）；文件名带语言码时自动判断方向；看不出时按“`--input` 是译文、`--source` 是源文”。`--target-language TAG` 可选（默认取文件元数据/文件名；语料可用它指定；不兼容报错）；`--output/-o` TM JSON（不能与输入/语料/`--source` 相同）。
- 跳过空译文、部分复数、fuzzy、obsolete；`.ts` 每个上下文是一条独立变体；原生 JSON 必须 `--source` 配对，工作表可直接输入。语料字段：`source`（必填非空）、`target` 或 `translation` 或 `forms`（二选一）、`context`、`plural_source`、`plural`；JSONL 每行一个对象；JSON 为对象数组或 `{"entries":[...]}`；TSV 首行表头含 `source` 与译文列（`forms` 为 JSON 数组）。
- 同一源文多译文时保留全部变体，`entries[].conflict=true` 并记入 `conflicts[]`，终端列出前 10 条。TM schema：`hanhua.tm/1`。

**`hanhua compile --format FORMAT --input PATH [--output PATH] [--style ...] [--missing ...]`**：

- 默认输出：Qt→同名 `.qm`；Gettext→同名 `.mo`；JSON→`<base>.compiled.json`（`*.worksheet.json` 去掉 `.worksheet`）；不能与输入相同。`--style auto|nested|flat` 与 `--missing source|empty|omit` 仅 JSON 可用（`auto` 沿用工作表 `style`；`source` 缺键回退源文，默认；`empty` 写空串；`omit` 省略键），Qt/Gettext 传入会被拒绝。
- **Qt**：只编译全部形式非空的已译消息；空/未完成跳过（运行时回退源文）；目标语言已知时校验复数槽位，不符则拒绝编译并提示先跑 `qa`；多形式语言写 NumerusRules。
- **Gettext**：MO 跳过空译文与 fuzzy，表头强制 UTF-8；`nplurals` 不符拒绝编译；缺 `Plural-Forms` 按目标语言补全并警告；`--output` 以 `.po`/`.pot` 结尾时输出规范化 PO（保留全部条目，不跳过）。**JSON**：嵌套键冲突（`a` 与 `a.b`）报错并提示 `--style flat`。

**`hanhua qa --format FORMAT (--input PATH | --source PATH --target PATH) [--output PATH]`**：

- `--input/-i` 单文件模式（双语模板或目标：TS/QM、PO、JSON 工作表；原生目标 JSON 不含源文，会报错并提示用 `--source`）；`--target PATH --source PATH` 配对模式（源有而目标缺失 → `MISSING_IN_TARGET` error；目标多出的非空条目 → `EXTRA_TARGET_ENTRY` warning）；`--output/-o` 另存 JSON（不能与目标/源相同）。
- `--target-language TAG` 覆盖目标语言；`--min-cjk-ratio 0..1` 默认 `0.3`；`--allow-empty` 把 `EMPTY_TRANSLATION` 降为 warning；`--fail-on error|warning|never` 默认 `error`（`warning` 收紧；`never` 恒 0，报告仍记录）；`--placeholder-families` 为 `auto`（默认，按格式）/`none`/`all`/逗号列表（`qt,printf,brace,dollar,html`；`html` 同时控制标签检查）。
- 只读取、不修改输入；stdout 是 `schema=hanhua.qa/1` 报告；退出码由 `summary.exit_code` 给出（0 通过，1 未通过）。问题代码见下节。

**GUI 入口**：`hanhua-gui`（`python -m hanhua.gui` / 便携包 `hanhua-gui.exe`），选项见[图形界面](#图形界面gui)。

## TM 复用与 QA

**身份**：Qt `uid = context \x1f source \x1f comment`（消歧 `<comment>`）；Gettext `uid = msgctxt \x1f msgid \x1f msgid_plural`；JSON `uid = 点路径键`。`--translation` 按 `uid` 精确匹配（源文/键/上下文改了就不命中，这是有意的安全行为）；跨版本按源文复用请用 TM。

**TM 匹配规则（冲突不猜测）**

1. `exact`：`(source, plural_source, plural)` 原样相等（大小写敏感）。
2. `normalized`：源文做 NFKC、去零宽字符（U+200B/200C/200D/FEFF）、统一换行、折叠连续空白、去首尾空白；`--ignore-case` 再做 casefold。`auto` 先精确，精确无命中才查规范化；**精确命中但冲突时不回退规范化**。
3. **上下文消歧**：模板 `context` 非空时优先同 `context` 变体；同上下文仍多种译文 → 冲突；没有同上下文变体时，仅当全局译文唯一才回退（`context_matched=false`），否则冲突。模板无 `context`（JSON、无上下文 PO、空上下文 Qt）时只有全局唯一才填充。
4. **复数**：`plural` 与 `plural_source` 必须一致；单数不匹配复数；译文形式数必须等于模板槽位数，否则不填充并计入 `form_mismatch`。
5. 冲突在 TM 构建写入 `conflicts[]`，应用报告与 stderr 再次列出，对应条目不自动填充。示例：Qt `Light` 靠 `FontPage`/`SettingsPage` 消歧；JSON `Open`（打开/营业中）无上下文被跳过；Gettext `Open` 靠 `menu`/`status` 消歧。

**应用的安全默认**：只填空译文（已有非空译文保留，含部分复数，报告 `partial_preserved`）；`--overwrite` 才覆盖（先 `--translation` 再 TM；都不可用则保留原译文，不清空）；`--translation` 优先于 TM，按序尝试；fuzzy、形式数量不符、未匹配 overlay 都跳过并记录。报告 `schema=hanhua.apply/1` 含 `summary`（`total/preserved/partial_preserved/filled/overwritten/still_empty/conflicts/form_mismatch/no_match/skipped_fuzzy/unmatched_overlay/filled_via`）、`items[]`（`action=kept|filled|overwritten|unfilled`、`via=template|translation|tm`、`match=overlay|exact|normalized`、`context_matched`、`reason`、`translation`）、`conflicts[]`、`overlay_unmatched[]`、`warnings[]`、`sources`。

**QA 问题代码**

| 代码 | 默认级别 | 触发与处理 |
|---|---|---|
| `EMPTY_TRANSLATION` | error（`--allow-empty` → warning） | 任一译文形式为空（复数部分缺失也算，`details.empty_forms`）；补齐译文 |
| `PLACEHOLDER_MISMATCH` | error | 占位符多重集合不同（`missing_placeholders`/`extra_placeholders`）；保持种类与数量，顺序可调；不适用族可关闭 |
| `MARKUP_MISMATCH` | error | HTML 开/闭标签数量不一致；保持配对，属性可改；可关闭 `html` 族 |
| `QT_PLURAL_FORM_COUNT` | error | Qt 复数 `numerusform` 数 ≠ 目标语言要求；重新 `extract` 再应用 |
| `GETTEXT_PLURAL_FORM_COUNT` | error | PO 复数 `msgstr` 数 ≠ 表头 `nplurals`；增删形式或修正表头 |
| `GETTEXT_PLURAL_FORMS_UNKNOWN` | error（全局一次） | PO 有复数但表头缺 `nplurals`；补 `Plural-Forms` 或重新 extract |
| `MISSING_IN_TARGET` | error | 源有而目标没有的条目；重新 extract 后应用或补条目 |
| `FUZZY_TRANSLATION` | warning | Gettext 条目带 `#, fuzzy` 且非空；复核后移除 fuzzy，否则不进 MO/TM |
| `UNTRANSLATED_SUSPECT` | warning | 译文与源文忽略大小写/首尾空白后相同且含字母；确认是否漏译 |
| `LOW_CJK_RATIO` | warning | CJK 目标语言下译文 CJK 比例 < `--min-cjk-ratio`；检查英文残留或调阈值 |
| `EXTRA_TARGET_ENTRY` | warning | 目标有源没有的非空条目；确认是否过期键 |
| `PLURAL_RULES_UNKNOWN` | info | Qt 目标语言未知且含复数条目；用 `--target-language` 指定已知语言 |

**CJK/未翻译**：`CJK 比例 = CJK 字符 / (CJK 字符 + 其他字母)`，数字、标点、空白不计；统计前去掉启用的占位符与 HTML 标签（避免 `{name}`、`href` 算英文残留）；CJK 含汉字、假名、谚文、注音等。`--min-cjk-ratio` 仅对中/日/韩目标启用；整体 `summary.cjk_ratio` 始终计算。译文与源文（含 `msgid_plural`）忽略大小写/首尾空白相同且含字母判为疑似未翻译，且不重复报低 CJK。摘要：`total = translated + empty + partial + missing_in_target`；`errors/warnings/infos` 按 issue 计；退出阈值只针对 error/warning（`info` 不影响）。报告字段：`format/input/source/target_language/options/summary/issues`（issue：`severity/code/message/entry/context/source/forms/details`）。

**占位符与 HTML**：按**多重集合**比较：`%1 和 %2` → `%2 和 %1` 合法；缺少、新增或数量不同报错；复数消息取各源/译形式逐 token 最大次数比较。族：`qt`（`%1`…`%99`、`%L1`…、`%n`、`%Ln`，`%%` 字面量，原样比较）；`printf`（`%s`/`%d`/`%02d`/`%-10s`/`%1$s`/`%(name)s`/`%n` 等，忽略 flags/宽度/精度，保留位置/命名参数、长度修饰与转换类型）；`brace`（`{name}`、`{0}`、`{}`、`{{name}}`、`{count!r}`、`{amount:.2f}`，只保留参数名并忽略 `!r`/格式说明符）；`dollar`（`${name}`、`$1`…`$99`，原样；`$1.99` 不识别为 `$1`）；`html`（`<tag>`、`</tag>`、`<br/>`，标签名小写、属性忽略，开/闭标签数量都参与比较，报 `MARKUP_MISMATCH`）。默认族：Qt = `qt, brace, dollar, html`（**不启用 printf**：Qt 中 `%1s` 应读作 `%1` + 字面量 `s`；需要时显式加入）；JSON/Gettext = `printf, brace, dollar, html`。已知误报：货币 `$1`、代码里的 `{...}`/`<x>`、Qt `%n` 合法省略；用 `--placeholder-families` 关闭对应族。宁可显式关闭，也不静默放过会导致运行时崩溃的占位符缺失。

**复数规则**：Qt 与 Gettext 分开维护（`src/hanhua/languages.py`），部分语言定义不同（如土耳其语/匈牙利语：Qt 6 为 1 种，gettext 为 2 种）。Qt 表取自 Qt 6 `numerus.cpp`：中文/日文/韩文等 = 1；英文/德文/西班牙文等 = 2；法文/巴西葡萄牙文 = 2（`n <= 1`）；俄文/波兰文/捷克文等 = 3；斯洛文尼亚文/马耳他文 = 4；阿拉伯文 = 6。未知语言：`extract` 回退 2 槽并提示，`compile` 不写 NumerusRules，QA 报 `PLURAL_RULES_UNKNOWN`（info）并跳过数量检查。Gettext 常见：中文/日文/韩文等 = 1；英文/德文等 = 2（`n != 1`）；法文/巴西葡萄牙文 = 2（`n > 1`）；俄文族/波兰文/捷克文等 = 3；斯洛文尼亚文 = 4；阿拉伯文 = 6；爱尔兰文 = 5；冰岛文单独规则。未知语言回退 `nplurals=2; plural=(n != 1);` 并提示；QA 以表头 `Plural-Forms` 的 `nplurals` 为准。Qt 单形式语言不写 NumerusRules；多形式写 `0x88` 段。

## 适配器接入

核心不绑定软件格式；新格式实现 `FormatAdapter` 并注册。完整接口、数据模型、最小示例骨架、`discover` 探测器扩展与测试清单见 **[docs/ADAPTERS.md](docs/ADAPTERS.md)**。

1. **接口**（`src/hanhua/adapters/base.py`）：设置 `name`、`label`、`source_suffixes`、`template_suffix`、`compiled_suffix`；实现 `extract`（源→空模板）、`load`（模板/已译→`Catalog`）、`load_overlay`（已有译文→`Overlay`）、`write`、`compile`；按需覆盖 `load_source` 与 `compile_options`。
2. **注册**：在 `src/hanhua/adapters/__init__.py` 的 `_ensure_builtins()` 中 `register_adapter(YourAdapter(), aliases={...})`；扩展名加入 `source_suffixes` 后 `tm build --input` 才能自动识别。
3. **discover**：在 `src/hanhua/discover.py`（或扫描前会 import 的模块）调用 `register_detector(suffix, format, detect)`；`detect(path, relative_path)` 返回含 `kind`/`language`/`role`/`hint` 的字典或 `None`。只注册适配器不会让 `discover` 识别新格式。
4. **测试与示例**：新增解析/错误、`extract`、TM/overlay 应用、`compile` 产物独立校验、CLI 冒烟、防覆盖与 discover 测试；在 `examples/` 加原创语料并接入 `scripts/run_examples.py`；更新 README、`docs/ADAPTERS.md` 与必要的 NOTICE。
5. **现状限制**：`service.py` 对 JSON 的“原生目标不含源文/工作表”有特判；`qa.py` 的复数数量检查只覆盖 Qt/Gettext；CLI 只对 JSON 传 `--style`/`--missing`；GUI 下拉只列内置三种。新格式需要这些能力时要同步扩展核心/CLI/GUI 并补测试，详见 [docs/ADAPTERS.md](docs/ADAPTERS.md)。

约定：`uid` 必须稳定并包含格式查找键；不要把某产品的路径、版本、语言槽、服务重启逻辑放进适配器或核心；`compile` 产物尽量用真实目标运行时验收，并如实记录未验证项。

## 安全与备份/回滚

**引擎的安全保证**：不原地修改输入——`extract`/`apply`/`tm apply`/`compile`/`qa --output` 都拒绝输出与任一输入同路径，`discover --output` 也拒绝覆盖候选资源；`--overwrite` 只覆盖模板中的译文槽位，产物仍写新文件。所有产物先写同目录临时文件再 `os.replace`（原子写），父目录自动创建。不写注册表、不碰系统目录、不需要管理员权限、**不联网、无遥测**。默认只填空译文；覆盖需 `--overwrite`；冲突/形式不符/fuzzy 只记录不猜测；JSON 缺失默认回退源文，可选 `empty`/`omit`。**QA 是质量检查，不是安全消毒器**：不校验 HTML/富文本安全性、printf 参数类型，也不做语义审核；来源不明的译文不要直接编译进要交付的软件。

**推荐落地流程**

1. **备份原始文件（pristine）**：第一次修改前，把要替换的原始资源复制到独立目录并留哈希（如 `backups\<product>-<version>-pristine\`）；只从原始副本生成补丁。
   ```powershell
   Copy-Item -Recurse -LiteralPath "C:\Path\To\App\locales" -Destination "backups\app-pristine\locales"
   Get-FileHash -Algorithm SHA256 "backups\app-pristine\locales\app.qm"
   ```
2. **独立目录构建**：全流程在 `out\` 或 `build\` 完成，保留模板、TM、`*_report.json`、`qa.json` 作为审计证据。
3. **先验证再安装**：QA 通过（默认 error 非零退出）；检查 `--report` 的冲突/跳过；核对产物哈希、大小、文件数；有条件时用真实运行时加载（QTranslator / `gettext` / 应用自身）。
4. **通过产品适配器/安装器安装**：本工具不写安装目录；安装脚本做版本检测、带时间戳备份、复制与关键字段校验，需要时正常提权。
5. **真实界面验收**：重启应用；有后台服务/缓存的还要重启对应服务或清缓存；核对关键界面词、动态名称、占位符显示；无法自动验收时标记“待人工确认”。
6. **回滚**：保留原始备份与还原入口；安装失败能停止并给出恢复路径；自动更新可能覆盖文件，更新后重新构建/安装。**本工具不自动安装、卸载或回滚目标软件。**
7. **记录来源与许可**：TM 来源（官方/开源/社区/术语库）记录 URL、版本/提交、许可证、哈希、采用/弃用原因；不要分发你无权分发的译文或原始软件资源。

发布前自检：单元测试与示例全绿、`hanhua doctor` 无 `[FAIL]`、目标项目 `qa` 通过（或记录允许的 warning）；无法验证/硬编码/被更新覆盖的限制写进项目文档。

## 版本与已知限制

当前版本 **2.0.0**（历史见 [CHANGELOG.md](CHANGELOG.md)）。

- **不是自动翻译器**：不内置机器翻译/LLM，不生成或猜测译文；TM 只做精确/规范化匹配，不做模糊/语义匹配；没有术语表强制或自动占位符修复（不一致只会被 QA 拦住）。
- **不提取源码字符串**：Qt 需先 `lupdate` 生成源 `.ts`；Gettext 需先 `xgettext` 得到 `.pot`；JSON 需已有键值源文件；不解析 C++/QML/JS/Python 源码。
- **不负责安装/回滚/授权**：安装、重启服务、真实界面验收与回滚由产品适配器/安装器负责；对加固/自校验二进制、硬编码文案、加密/专有格式仍需逐软件评估。使用本工具不改变目标软件、译文或数据的权利与许可义务；仅在你有权修改的本地副本上使用，并自行核对第三方译文/术语的许可证与署名。
- **平台**：主要在 **Windows 11**（Python 3.12/3.13）开发验证并产出 Windows x64 便携包；CI 在 **Ubuntu** 以 Python 3.12/3.13 跑单元测试、示例、wheel 构建与安装冒烟；macOS 未实机验证。首次在其他平台请先跑 `doctor` 与测试。
- **Qt/QM 未用官方运行时加载验证**：当前环境无 Qt/QTranslator、`lrelease`/`msgfmt`，QM **未在真实 QTranslator 上加载**，MO 也未用 GNU `msgfmt` 校验；已验证 QM 结构/哈希/UTF-8/NumerusRules 往返、Qt 6 复数字节码解释器、Python `gettext.GNUTranslations` 实际加载 MO。**正式发布前请在目标软件真实运行时做一次加载验收。**
- **Qt**：TS 往返保留 `context/source/comment/extracomment/translatorcomment/location/numerus/type`，不保留 `<oldsource>`、自定义 XML 属性等；obsolete 不进入模板/TM/QA/编译，只计数。`.qm` 不保存 numerus 标记与 location/注释，从 `.qm` 提取时单形式复数只能按源文 `%n` 推断。不处理 `.rcc`；未知语言无 NumerusRules（QA 跳过并 info）。
- **JSON**：仅字符串叶子 + 嵌套对象；嵌套键不能含 `.`；`a` 与 `a.b` 不能同时嵌套编译（用 `flat`）；空对象不产生条目也不在编译产物重建；`style` 识别依赖“顶层键含点且全为字符串”的启发式；原生 JSON 无复数/注释/元数据；工作表是本工具自定义格式，其他工具不识别；原生目标 JSON 单独 QA 需 `--source`。
- **Gettext**：仅 UTF-8；`.mo` 不能直接作为 `extract`/`load`/`tm build` 输入（用 `.po`）；`#~` 过期条目忽略；不解析/保留译者注释 `#` 与旧 msgid `#|`；MO 不写哈希表（合法，依赖二分查找，GNU gettext/glibc 与 Python `gettext` 支持）；不校验 `c-format` 参数类型；冷门语言 `nplurals` 表可能不完整（以表头为准可绕过）；`fuzzy` 一律不进 TM/MO（人工复核后去掉）。
- **TM**：按源文文本而非语义匹配；NFKC/空白/可选大小写之外无归一化；上下文消歧是启发式；跨格式复用可能因语境不同误用；复数形态与形式数须严格一致；同名源文跨产品语义不同（`Region`/`System`/`Light`/`Email` 等）只能提示冲突；TM 目标语言不匹配报错；不合并并发写入；未做增量/索引持久化（全量加载，超大 TM 可能变慢）。
- **占位符/HTML/CJK**：正则识别有天然误报（`$1` 金额、`{...}`、`<x>`、`%n` 省略）；用 `--placeholder-families` 关闭不适用族；`printf` 只比较种类/数量，不校验 C 类型与参数顺序；不支持 ICU MessageFormat；HTML 只比较标签名与数量，不校验嵌套/属性安全（如 `onclick`）；CJK/未翻译检查是启发式，品牌名/代码字面量会触发 warning（不阻断默认退出），阈值默认 0.3，整体比例不区分条目权重，只对中/日/韩目标启用。
- **discover**：启发式；默认深度 6 / 文件 20000；只嗅探前缀（文本 256 KiB、JSON 2 MiB）；JSON 需“像语言包”，可能漏报或误报；不跟随符号链接、跳过隐藏/常见构建目录（含 `hanhua-out`）；`counts` 只统计内置 Qt/JSON/Gettext，自定义格式只出现在 `candidates`/`by_kind`/`total`；发现结果不代表软件会加载。
- **GUI**：一次处理一个输入文件；操作同步（运行时窗口暂时无响应，有防重复点击）；不提供批量/多语言并行与逐条译文编辑；固定只填空译文、`auto` 匹配，不暴露 `--overwrite`/`--match`/`--ignore-case`/`--allow-empty`/`--fail-on`/`--placeholder-families` 等高级选项；不安装到软件、不备份/回滚、不重启服务；格式下拉只列内置三种；需要高级选项/批处理/自定义格式请用 CLI。GUI 需 Tkinter/Tcl/Tk 与显示环境；Linux 需系统 Tk 包；无显示环境或未装 Tk 时主窗口无法启动（退出码 1），可改用 `hanhua-gui --self-check --headless` 或 CLI；GUI 自动化测试在无显示环境自动跳过，CI 不运行真实窗口。
- **便携 exe**：PyInstaller 单文件构建，首次启动需几秒自解压到临时目录；如遇 SmartScreen/安全软件提示，先核对来源与哈希；发布包内容与哈希以发布页/`dist\SHA256SUMS.txt` 为准。
- **性能**：全量内存处理、纯 Python；未对十万级条目做基准；未实现并行构建、缓存或增量 QA；大体量目录可能较慢。

## 测试

```powershell
python -m unittest discover -s tests -v
python scripts/run_examples.py
$env:PYTHONPATH = "src"; python -m hanhua doctor
```

- 全量 unittest：`python -m unittest discover -s tests -v` → **202 项全部通过**（160 项基线 + 42 项 2.0.0 新增：`test_discover` 14、`test_gui` 13、`test_product` 15；其中符号链接测试在无权限的 Windows 账户按设计跳过 1 项）。结果与验证记录见 [docs/VERIFICATION.md](docs/VERIFICATION.md)，完整真实日志见 [docs/test-output.txt](docs/test-output.txt)。
- 三格式端到端：`python scripts/run_examples.py`，逐项断言并重写 [examples/REPORT.md](examples/REPORT.md)；任一失败即非零退出。
- GUI 自检：`python -m hanhua.gui --self-check`（需显示环境）或 `--self-check --headless`（核心流水线）；GUI 测试在无 Tk/无显示环境自动跳过，CI 不运行真实窗口、也不需要 `xvfb`。
- CI（`.github/workflows/ci.yml`）：Ubuntu + Python 3.12/3.13，运行单元测试、示例、`pip wheel . --no-deps -w dist`，安装生成的 wheel 后 `hanhua --version` 冒烟；不部署、不发布、不上传产物。
- `hanhua doctor` 应无 `[FAIL]`；`hanhua`/`hanhua-gui` 不在 PATH 只显示 `[INFO]`（从仓库根运行 `dist\hanhua.exe` 实测 9 项 OK + 2 项 INFO；解压 zip 后在解压目录运行能识别同目录 exe，实测 11 项 OK + 0 项 INFO；`--version` 输出 `hanhua-everything 2.0.0`）。
- Windows 便携包实测：exe 跑通 Qt 15 条的 extract → tm build → tm apply → apply → QA（0 error / 0 warning）→ compile；`hanhua-gui.exe --self-check` 三格式全部通过；`discover examples` 在当前仓库发现 22 个候选（Qt 8 / JSON 7 / Gettext 7，含生成物）。exe 大小与哈希不在此写死，见 `dist\SHA256SUMS.txt` 或发布页。

## 仓库结构

```text
hanhua-everything/
├─ README.md · QUICKSTART.md · LICENSE · NOTICE.md · SUPPORT.md
├─ CHANGELOG.md · CONTRIBUTING.md · SECURITY.md
├─ pyproject.toml（console scripts：hanhua、hanhua-gui）
├─ .gitignore · .gitattributes · .github/workflows/ci.yml
├─ packaging/（build_windows.ps1、pyinstaller/ 入口脚本）
├─ src/hanhua/
│  ├─ cli.py（含 discover）· gui.py（Tkinter GUI）· discover.py
│  ├─ doctor.py · service.py · apply.py · tm.py · corpus.py
│  ├─ qa.py · placeholders.py · languages.py
│  ├─ model.py · errors.py · io_utils.py · py.typed
│  ├─ adapters/（base.py、__init__.py、qt.py、json_i18n.py、gettext_po.py）
│  └─ vendor/qm_converter.py（本项目自有并维护的纯 Python TS↔QM）
├─ tests/（适配器、TM、QA、CLI、discover、GUI、示例、产品独立性）
├─ examples/（qt/、json/、gettext/ 原创语料；REPORT.md 与 _out/ 由脚本生成）
├─ scripts/run_examples.py
├─ docs/（ADAPTERS.md、VERIFICATION.md、test-output.txt、images/）
├─ dist/（发布产物：hanhua.exe、hanhua-gui.exe、wheel、Windows zip、SHA256SUMS.txt）
└─ build/（本地构建临时目录，不提交）
```

`examples/_out/` 与 `examples/REPORT.md` 由 `scripts/run_examples.py` 生成；`out\`、`build\`、`examples/_out\` 等临时输出不提交（见 `.gitignore`）；`dist/` 是发布交付物（wheel、zip、`SHA256SUMS.txt` 等）。

## 许可证、贡献、安全与支持

- **许可证**：**GPL-3.0-only**，见 [LICENSE](LICENSE)；第三方名称、商标与便携包组件（Python、Tcl/Tk、PyInstaller 等）归属见 [NOTICE.md](NOTICE.md)。本工具不包含也不分发任何第三方译文或数据。
- **贡献**：开发环境、测试、代码风格、适配器步骤、翻译资产许可与隐私要求见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- **安全**：**请勿公开披露漏洞**；支持版本与私密报告方式见 [SECURITY.md](SECURITY.md)；维护者不承诺响应时限。
- **支持**：免费开源，**不付费也完全可用**。若它帮到你，可了解 [SUPPORT.md](SUPPORT.md) 中的完全自愿支持方式（仅 TRON TRC-20 网络 USDT；非购买、不退款；转账前请自行核对地址与网络）；支持不附带功能、优先支持或服务承诺。
- **文档**：[QUICKSTART.md](QUICKSTART.md) · [CHANGELOG.md](CHANGELOG.md) · [docs/ADAPTERS.md](docs/ADAPTERS.md) · [docs/VERIFICATION.md](docs/VERIFICATION.md) · [examples/REPORT.md](examples/REPORT.md)。

## 生态实例

「汉化一切」的方法来自真实软件的中文化实践。社区中有一个独立维护的项目，把同类思路用于某款 VPN 桌面客户端的中文界面：[项目主页](https://github.com/mrchen881006-fourth/expressvpn-zh-assistant)。该项目有自己的补丁、资源与适配逻辑，不随本仓库分发；本工具不针对任何特定软件，也不提供该项目的汉化包。参考时请自行遵守该项目的许可证与署名要求。
