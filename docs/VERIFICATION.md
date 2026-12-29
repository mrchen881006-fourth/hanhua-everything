# 验证记录 · 汉化一切（Hanhua Everything）2.0.0

> 本文件记录 2.0.0 发布前在本机的实际验证结果。所有数字都来自真实命令输出；完整单元测试日志见 [test-output.txt](test-output.txt)，三格式端到端真实输出见 [../examples/REPORT.md](../examples/REPORT.md)。
> 发布产物（exe / zip / wheel）的**最终大小与 SHA256** 以 `dist/SHA256SUMS.txt` 与发布页为准（PyInstaller 每次构建可能因嵌入信息不同而变化，因此不在本文硬编码哈希）。

- 验证日期：2026-12-29
- 环境：Windows 11（10.0.26300），Python 3.13.2（`D:\deekseep Harness\.venv`），PyInstaller 6.22.3，Tk 8.6
- 版本：`hanhua-everything 2.0.0`（导入包 `hanhua`；分发名更名历史见 CHANGELOG 的 1.0.0 条目）

---

## 1. 自动化测试

```powershell
python -m unittest discover -s tests -v
```

结果：**202 项测试全部通过（其中 1 项按环境跳过）**：

```text
Ran 202 tests in 10.0s
OK (skipped=1)
```

- 跳过项：`test_discover.DiscoverBuiltinTests.test_does_not_follow_symlinks_when_supported` —— 当前 Windows 账户没有创建符号链接的权限（`os.symlink` 抛 `OSError`），测试按设计 `skipTest`；符号链接不跟随逻辑仍由代码审查与其他平台 CI 覆盖。
- 基线 **160 项**：行为断言全部保留；仅把 `--version` / 报告标题等版本标识断言更新为 2.0.0，并移除了示例里旧实例品牌的字面断言（改由 `test_product.py` 统一审计）。
- 新增 **42 项**：

| 测试模块 | 数量 | 覆盖 |
|---|---:|---|
| `test_discover.py` | 14 | 三格式 + `.pot`/`.qm`/`.mo` 候选识别与角色/语言/提示；空模板（含空复数）不误判为译文；JSON 工作表 schema 识别；损坏 JSON warning 不中断；数组/数字叶子提示；伪造 QM/MO 魔数忽略；深度/文件数上限与 `truncated`；隐藏/噪声目录跳过；符号链接不跟随（按权限跳过）；`--no-json`；非法目录参数；自定义 `register_detector`/`unregister_detector`；CLI 人类/JSON/`--output`/不覆盖候选/错误/帮助；真实 `examples/` 发现 |
| `test_gui.py` | 13 | `base_stem`、目标语言规范化、三格式输出命名、QA 文本排版；`GuiPipeline` 三格式端到端（Qt/Gettext 用 TM + manual，JSON 用 TM + overlay，真实 examples）；应用前/缺 TM/缺模板/缺译文等错误；无译文模板 QA；headless 自检；`--self-check`/`--self-check-output`/`--version`/参数错误；隐藏 Tk 窗口构建并驱动真实按钮流程（无 Tk/无显示时自动跳过） |
| `test_product.py` | 15 | 版本 2.0.0 / 包名 / 两个 console script / 零运行时依赖；CLI 身份与 7 个子命令；发布文件清单；GPL-3.0 许可证；源码零旧包名、零本机绝对路径、零网络库导入；实例品牌引用审计（README 仅生态实例 1 次，src/tests/examples/scripts/pyproject 零命中，动态从 README 链接取词）；治理文档（SUPPORT 自愿声明/地址/卡片，NOTICE 归属，CHANGELOG，CI 3.12/3.13 + wheel 且无部署，.gitignore/.gitattributes）；文档相对链接全部可解析；示例原创性与体积 |

基线 160 项分布：`test_placeholders` 19、`test_languages` 14、`test_qm_converter` 13、`test_qt_adapter` 17、`test_json_adapter` 15、`test_gettext_adapter` 20、`test_tm` 18、`test_qa` 25、`test_cli` 17、`test_examples` 2。合计 202 项。

另外验证过：

- `python scripts/run_examples.py` → **34 项核对全部通过**；Qt 15 条 / JSON 12 条 / Gettext 10 条，三套 QA 均 `errors=0 warnings=0 infos=0`，CJK 比例 1.0。
- CI 配置（`.github/workflows/ci.yml`）把同样的测试、示例、`python -m pip wheel . --no-deps -w dist` 与安装后的 `hanhua --version` 放在 Ubuntu × Python 3.12/3.13 上；**本次未在 GitHub 上实际触发**，本地等价步骤均已通过。

---

## 2. 便携 exe 实测（PyInstaller 单文件）

构建命令见 `packaging/build_windows.ps1`，产物在 `dist/`：`hanhua.exe`（CLI，控制台）、`hanhua-gui.exe`（GUI，窗口程序）。

| 检查 | 结果 |
|---|---|
| `dist\hanhua.exe --version` | 输出 `hanhua-everything 2.0.0`，退出码 0 |
| `dist\hanhua.exe doctor` | **9 项 `[ OK ]`、0 项 `[FAIL]`、2 项 `[INFO]`**，退出码 0。OK 项：Python 版本、包可导入、适配器、**discover 自检**、Qt QM 往返、Gettext MO、JSON 往返、占位符/HTML、CJK；INFO 项：当前 PATH 未找到 `hanhua`/`hanhua-gui` 控制台脚本（便携 exe 在 `dist\`，不在 PATH，属于预期） |
| `dist\hanhua.exe discover examples`（以及 `--json`） | 发现 **22 个候选**：Qt 8 / JSON 7 / Gettext 7（含 `examples/_out` 里的生成产物）；`schema=hanhua.discover/1`；退出码 0 |
| `dist\hanhua-gui.exe --self-check --self-check-output <json>` | 退出码 0；报告 `"ok": true`、`"ui_built": true`、`"ui_mode": "tk"`、`"tk_version": "8.6"`、`errors: []`；Qt / JSON / Gettext 三套各自的 7 项检查全部为 `true`（`discovered`、`qa_widget_shows_passed`、`template_exists`、`applied_exists`、`compile_exists`、`qa_report_passed`、`log_has_compile`），每套 QA 均 `passed=true`、`errors=0`，编译产物分别为 `app_en.zh-CN.qm`（124 字节）、`en.zh-CN.json`（104 字节）、`app.zh-CN.mo`（457 字节） |
| 真实 `extract → qa → compile`（Qt 示例，经 `dist\hanhua.exe`） | 全部退出码 0；`extract` 15 条（复数 1）；`tm build` 12 条源文 / 13 次出现 / 冲突 1；`tm apply` 填充 13、仍空 2；`apply --translation` 补 2；`qa` **15 条、errors 0 / warnings 0 / infos 0、CJK 1.0、issues []**；`compile` 写 15 条到 904 字节 QM |

**GUI 验证方式与边界**：`hanhua-gui.exe` 的窗口程序在测试中创建真实 Tk 根窗口、调用 `withdraw()` 隐藏，然后创建全部控件，并通过按钮处理器依次执行「扫描发现 → 选择候选/输入 → 提取模板 → 构建 TM → 应用 TM → 运行 QA → 编译」，检查日志区出现“已编译”、QA 结果区出现“QA 结果：通过”、产物文件真实存在。**未对可见窗口截图**；主窗口的视觉排版、字体与不同 DPI 下的观感属于人工验收项，若需要截图验收请在本机双击 `hanhua-gui.exe` 确认。GUI 自动化测试在无 Tk 或无显示环境（如无 xvfb 的 CI）会自动跳过。

**便携 zip 解压演练**（最终 zip 解压到独立目录后实测）：

- 压缩包 97 个条目，顶层含两个 exe、README/QUICKSTART/LICENSE/NOTICE/SUPPORT/CHANGELOG/CONTRIBUTING/SECURITY、`docs/`、`src/`、`tests/`、`scripts/`、`examples/`、`packaging/`；**不含** `*.egg-info`、`__pycache__`、`*.pyc`。
- 解压目录内：`hanhua.exe --version` → `hanhua-everything 2.0.0`；`hanhua.exe doctor` → **11 项 OK、0 项 FAIL、0 项 INFO**（两个 exe 就在当前目录，`console_script`/`gui_script` 两项也被识别为 OK）；`hanhua.exe discover examples` → 22 个候选；`hanhua-gui.exe --self-check --self-check-output gui-selfcheck.json` → 退出码 0、`ok: true`、`ui_built: true`、三格式全部 `passed: true`。
- 解压目录内 README、QUICKSTART、SUPPORT、NOTICE、CHANGELOG、CONTRIBUTING、SECURITY、docs/ADAPTERS.md、docs/VERIFICATION.md 的所有本地链接/图片均解析成功（0 个断链）；压缩包内文本文件的品牌关键词仅 README 生态实例链接 1 次。

---

## 3. wheel 实测

- 构建：`python -m pip wheel . --no-deps -w dist` → `dist/hanhua_everything-2.0.0-py3-none-any.whl`（约 140 KB）。
- 在全新临时 venv 中 `pip install --no-index --no-deps dist\hanhua_everything-2.0.0-py3-none-any.whl` 成功；没有安装任何第三方运行时依赖。
- 安装后：
  - `hanhua --version` → `hanhua-everything 2.0.0`；
  - `hanhua doctor` → 9 项 OK、0 项 FAIL、2 项 INFO（同样因为 venv 的 `Scripts` 不在 PATH；脚本实际存在且可执行）；
  - `hanhua discover examples --json` → 22 个候选（Qt 8 / JSON 7 / Gettext 7）；
  - `hanhua-gui --self-check --headless --self-check-output <json>` → 退出码 0、`ok: true`、`ui_mode: headless`。
- wheel 内容确认包含 `hanhua/gui.py`、`hanhua/discover.py`、`hanhua/py.typed`、全部适配器与 `vendor/qm_converter.py`，以及 `hanhua` / `hanhua-gui` 两个入口点。

---

## 4. 引用与资产审计

审计范围：`src/`、`tests/`、`pyproject.toml`、`scripts/`、`examples/`、`docs/`、顶层 Markdown/CI 文件（排除 `build/`、`dist/`、`__pycache__/` 与二进制）。关键词为 README「生态实例」一节所链接独立项目的品牌名及其常见简写变体（大小写不敏感）。

| 范围 | 命中 |
|---|---|
| `src/`（源码与 `vendor/`） | **0** |
| `tests/` | **0**（测试从 README 的生态实例链接动态取词做审计，不写字面品牌） |
| `pyproject.toml` / `scripts/` / `examples/` / `docs/` / CI / 其他顶层文档 | **0** |
| `README.md` | **1**（仅「生态实例」一节的独立实例仓库链接；无该实例版本号、路径、资产、条目数或语言槽） |

- `hanhua --help` / `--version` / `doctor` 与 CLI 子命令描述只出现 `hanhua-everything`、`hanhua` 与三格式名称；无旧品牌、无该实例专属逻辑。
- `pyproject.toml` 仅声明 `hanhua` 与 `hanhua-gui` 两个入口；`src/hanhua` 内无旧 `packages/` 层级路径、无旧分发名、无本机绝对路径；`tests/test_product.py` 对此做了静态断言。
- 示例语料均为原创 “Hanhua Demo”，三格式共 37 条消息；不含专有二进制、译文或地名数据。
- 图片资产：`docs/images/tron-support-qr.png`（通用收款地址二维码）与 `docs/images/support-card.png`（由 `scripts/build_support_card.py` 生成的「汉化一切 · 自愿支持」通用卡片，已人工查看确认无实例品牌字样）；支持地址与 SUPPORT.md 一致。
- 旧实例的品牌图片/旧 README/旧验证文档已移除或替换；`examples/REPORT.md` 与 `docs/test-output.txt` 为本次重新生成。

`tests/test_product.py::SourceHygieneTests::test_no_legacy_brand_in_src_or_tests_or_examples` 会在每次测试时重复这项审计（从 README 动态取品牌词），防止回归。

---

## 5. 构建与发布产物

构建脚本：`packaging/build_windows.ps1`（需要 Python 3.10+ 与已安装的 PyInstaller；不执行 git/gh、不部署）。步骤：

1. `python -m PyInstaller --onefile ...` 构建 `dist\hanhua.exe`（`--console`）与 `dist\hanhua-gui.exe`（`--windowed`），入口为 `packaging/pyinstaller/entry_*.py`，`--collect-submodules hanhua` 确保 `discover`/`gui`/`vendor` 全部进入。
2. 冒烟：`--version`、`doctor`、`discover examples --json`（断言候选 ≥ 3）、`hanhua-gui.exe --self-check --self-check-output`（断言 `ok=true`）。
3. `python -m pip wheel . --no-deps -w dist`。
4. 暂存 `hanhua.exe`、`hanhua-gui.exe` 与完整仓库文档/源码/测试/脚本/示例/docs（不含缓存）→ `Compress-Archive` 生成 `dist\hanhua-everything-2.0.0-windows-x64.zip`。
5. 生成 `dist\SHA256SUMS.txt`（exe、zip、wheel 的 SHA256）。

最终产物（大小与 SHA256 以 `dist/SHA256SUMS.txt` 为准）：

| 产物 | 说明 |
|---|---|
| `dist/hanhua.exe` | Windows x64 CLI 便携程序，PyInstaller 单文件 |
| `dist/hanhua-gui.exe` | Windows x64 GUI 窗口程序，PyInstaller 单文件（Tkinter/Tcl/Tk 内置） |
| `dist/hanhua-everything-2.0.0-windows-x64.zip` | 便携包：两个 exe + 完整 README/QUICKSTART/LICENSE/NOTICE/SUPPORT/CHANGELOG/CONTRIBUTING/SECURITY + `docs/`（含本文件、ADAPTERS、test-output、支持二维码）+ `src/` + `tests/` + `scripts/` + `examples/` |
| `dist/hanhua_everything-2.0.0-py3-none-any.whl` | 纯 Python wheel，无第三方依赖；安装后提供 `hanhua` 与 `hanhua-gui` |

> zip 内的 `docs/VERIFICATION.md` 是打包前落盘的版本；由于本文不记录 zip 自身的哈希，打包后无需再改本文。最终 zip 哈希见 zip 外部的 `dist/SHA256SUMS.txt`。

---

## 6. 未验证项与诚实限制

- **QM 未在真实 QTranslator 中加载**：本机没有 Qt 运行时、`lrelease` 或 `msgfmt`。QM 通过纯 Python 解析往返、哈希/UTF-8 编码测试、NumerusRules 段与 Qt 6 复数字节码解释器校验；MO 由 Python 标准库 `gettext.GNUTranslations` 实际加载（单数、复数、`msgctxt`）验证。正式交付给目标软件前，仍应在该软件的真实运行时做一次加载验收。
- **GUI 只做了隐藏窗口自检**：真实控件构建与按钮流程已自动验证；**没有可见窗口截图**，视觉/DPI/字体观感待人工确认。
- **CI 未在 GitHub 远端运行**：workflow 已按 Python 3.12/3.13 + 示例 + wheel 构建 + 安装冒烟编写；本次只在本地 Windows/Python 3.13.2 执行了等价步骤。Linux 上 Tk 缺失/无显示时 GUI 测试自动跳过；Linux 实机 GUI 未运行。
- **PyInstaller 产物未签名**：SmartScreen 可能显示“未知发布者”；请以发布页与 `SHA256SUMS.txt` 核对。首次启动自解压需要数秒。
- **discover 是启发式**：识别范围限于内置 Qt/Gettext/JSON(i18n) 规则；限深 6、限 20000 文件、文本嗅探 256 KiB、JSON ≤ 2 MiB；可能漏报/误报。发现结果不代表软件会加载这些资源。
- **平台**：Windows 11 实测；macOS 未验证；Linux 仅由代码路径与可选跳过设计覆盖，未实机执行。
- 其它能力边界（不是自动翻译器、不装软件、不处理 `.rcc`/加固二进制/硬编码等）见 README「版本与已知限制」。

---

## 7. 一键复现

```powershell
# 在仓库根目录
python -m unittest discover -s tests -v
python scripts/run_examples.py
python -m hanhua.gui --self-check
python -m hanhua.gui --self-check --headless

# 重新构建 exe + zip + wheel + SHA256SUMS（需要 PyInstaller）
python -m pip install pyinstaller
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Python <你的python.exe>
```
