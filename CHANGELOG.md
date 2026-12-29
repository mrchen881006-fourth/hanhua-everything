# 更新日志

本文件记录「汉化一切 · Hanhua Everything」的版本变更。版本号遵循语义化版本；`hanhua --version` 输出 `<分发名> <版本>`。

## [2.0.0] - 2026-12-29

从通用引擎重构为独立、面向普通用户的本地化产品「汉化一切 · Hanhua Everything」。

### 新增

- **`hanhua discover <目录>`**：只读扫描软件目录，发现 Qt（`.ts`/`.qm`）、Gettext（`.po`/`.pot`/`.mo`）与 JSON i18n 候选，输出格式、角色、检测到的语言与下一步命令提示；支持 `--json`、`--output`、`--max-depth`、`--max-files`、`--no-json`。人类可读输出为中文，JSON 报告 schema 为 `hanhua.discover/1`。
- **Tkinter GUI**：新增 `hanhua-gui` 入口（`python -m hanhua.gui` 等价），纯标准库、不联网；支持选择软件目录或文件、自动发现候选、选择格式与语言、指定 TM/已有译文/输出目录，以及提取模板、应用 TM、QA、编译、打开输出目录等操作；提供 `--self-check` 无窗口自检与 `--version`。
- **Windows 便携包**：新增由 PyInstaller 构建的 `dist/hanhua-everything-2.0.0-windows-x64.zip`，内含 `hanhua.exe`（CLI）、`hanhua-gui.exe`（窗口程序）、README、QUICKSTART、LICENSE、NOTICE、SUPPORT、CHANGELOG、CONTRIBUTING、SECURITY、`docs/`、`packaging/`、完整 `src/`、`tests/`、`scripts/` 与 `examples/`（README 的相对链接在解压目录内均可打开）；解压即用，无需安装 Python。
- **wheel 分发包**：新增 `dist/hanhua_everything-2.0.0-py3-none-any.whl`，安装后提供 `hanhua` 与 `hanhua-gui` 两个命令。
- **面向用户与贡献者的文档**：重写 README，新增 QUICKSTART、NOTICE、CHANGELOG、CONTRIBUTING、SECURITY、SUPPORT 与 `docs/ADAPTERS.md`；新增 GitHub Actions CI（单元测试、示例、wheel 构建与安装冒烟）。
- **测试扩充**：在 1.0.0 的 160 项基线之上，新增 discover、GUI 与产品独立性相关测试；最终数量与验证记录见 `docs/VERIFICATION.md`。

### 变更

- **更名与版本**：分发名由 `hanhua-core` 改为 `hanhua-everything`，版本由 `1.0.0` 升至 `2.0.0`；`hanhua --version` 的输出由 `hanhua-core 1.0.0` 改为 `hanhua-everything 2.0.0`。
- **独立仓库布局**：`pyproject.toml`、`src/`、`tests/`、`examples/`、`scripts/`、`docs/` 位于仓库根；不再有 `packages/` 层级。构建、测试、示例与文档中的命令均在仓库根执行。
- **产品定位**：README 等顶层文档重写为面向普通用户的说明（它是什么、能做什么/不能做什么、快速开始、真实示例、GUI、备份回滚与限制），工程细节移入 `docs/ADAPTERS.md` 等专门文档。

### 兼容性

- **不兼容点**：分发名与 `hanhua --version` 的版本字符串发生变化；依赖旧字符串的脚本、打包脚本或文档需同步调整。
- **保持不变**：Python 导入包仍为 `hanhua`（`src/hanhua`）；`hanhua` 命令、`python -m hanhua` 以及既有 `doctor`、`extract`、`apply`、`tm build`、`tm apply`、`compile`、`qa` 子命令及其参数、产物格式与 schema 均保持不变；运行时仍为零第三方依赖的 Python 3.10+ 标准库实现；许可证仍为 GPL-3.0-only。

## [1.0.0] - 2026-12-29

首个基线版本（原分发名 `hanhua-core`），把“提取模板 → 复用翻译记忆 → 应用/补齐 → 校验 → 编译 → QA”做成可复现、可测试的本地化流水线。

### 初始能力

- **三种格式**：Qt TS/QM（上下文、消歧 comment、location、numerus、纯 Python 编译 QM）、JSON i18n（嵌套/扁平、双语工作表、缺键回退策略）、Gettext PO/MO（`msgctxt`、复数、fuzzy、纯 Python 编译 MO）。
- **翻译记忆（TM）**：从已译 TS/QM/PO/JSON 工作表、JSON 源译配对与平行语料构建 TM；精确/规范化匹配、上下文消歧、冲突记录且不猜测；支持多个 TM 合并、`--overwrite`、逐条 apply 报告。
- **QA**：空译文/部分复数、占位符多重集合、HTML 标签、Qt/Gettext 复数形式数量、fuzzy、疑似未翻译、低 CJK 比例、缺失/多余条目；支持 `--allow-empty`、`--fail-on`、`--min-cjk-ratio`、`--placeholder-families`。
- **其他**：`hanhua doctor` 环境自检；命令行中文摘要与 JSON 报告；原子写出、拒绝覆盖输入；原创“Hanhua Demo”三格式示例与 `scripts/run_examples.py` 端到端运行器。
- **测试基线**：160 项 `unittest` 用例全部通过（详见当时记录的 `docs/VERIFICATION.md` 与 `docs/test-output.txt`）。
