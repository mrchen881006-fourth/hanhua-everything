# 参与贡献

感谢你愿意改进「汉化一切 · Hanhua Everything」。无论是修 bug、写文档、补测试、增加适配器，还是贡献许可清晰的译文/示例，都欢迎。

## 开发环境

- **Python 3.10+**（CI 使用 3.12 与 3.13，Ubuntu）。
- 运行时**只使用 Python 标准库**，不引入第三方运行时依赖；测试同样只用 `unittest`。
- 开发可选安装：`python -m pip install -e .`。测试和示例脚本不要求先安装，也不需要 `PYTHONPATH`（测试与 `scripts/run_examples.py` 会自行把 `src/` 加入导入路径）。
- 文档与代码以 UTF-8 保存，仓库统一使用 LF 换行（`.cmd`/`.bat` 为 CRLF，见 `.gitattributes`）。

## 常用命令

在仓库根目录运行：

```powershell
# 全量单元测试（基线 160 项 + 2.0.0 新增 discover / GUI / 产品独立性测试）
python -m unittest discover -s tests -v

# 三格式端到端示例：真实调用 python -m hanhua，断言核对并重写 examples/REPORT.md
python scripts/run_examples.py

# 环境与引擎自检（源码直接运行；已安装时直接用 hanhua doctor）
$env:PYTHONPATH = "src"
python -m hanhua doctor

# 可选：GUI 无窗口自检（需要本机 Tkinter 可用；无显示环境的 Linux 可能无法运行）
python -m hanhua.gui --self-check
```

bash 下把 `$env:PYTHONPATH = "src"` 换成 `PYTHONPATH=src`；
`python -m hanhua.gui --self-check` 失败时，请记录你的系统、Python 版本、是否安装 Tk 以及完整报错，再判断是否为环境问题。

提交 PR 前，请至少保证：

1. `python -m unittest discover -s tests -v` 全绿；
2. `python scripts/run_examples.py` 全绿（若你改了示例语料、产物或运行器，必须运行）；
3. 如改动影响安装或 CLI 入口，额外验证 `python -m pip wheel . --no-deps -w dist`、安装生成的 wheel 后 `hanhua --version` 可用。

> GUI 相关测试在无图形显示环境中应自动跳过；CI 不运行 GUI 窗口，也不需要 `xvfb`。不要在 CI 中新增依赖真实显示器的步骤。

## 代码风格与约定

- 遵循 PEP 8 的总体风格：4 空格缩进、UTF-8、`from __future__ import annotations`；公共函数与数据结构写清类型标注；模块与关键算法保留简洁中文文档字符串。
- **运行时零第三方依赖**：不要 import 标准库之外的包。构建后端（setuptools）只用于构建，不属于运行时依赖。
- **错误信息面向用户**：可预期错误继承 `HanhuaError`（`hanhua.errors`），用中文说明“哪里错了、怎么修”；CLI 统一输出 `错误: …` 到 stderr。不要用裸 `assert` 或 `SystemExit` 处理用户输入错误。
- **安全写出**：写文件统一走 `hanhua.io_utils` 的原子写与路径冲突保护；新增命令/选项时，必须拒绝输出覆盖输入（模板、TM、译文、源/目标文件），并保持 `--report`/`--output` 的防覆盖语义。
- **不联网、不遥测**：核心、CLI 与 GUI 都不得引入网络调用、自动更新、遥测或后台服务。
- **保持兼容**：既有子命令、参数、退出码（`0` 成功、`1` 可预期错误/QA 未通过、`2` argparse 用法错误、`130` 中断）与报告 schema 不要随意破坏。若必须变更 schema，请提升版本号并在 CHANGELOG 说明迁移方式。
- **确定性与可审计**：TM/QA/apply 的行为要可复现；不要引入隐式猜测、模糊匹配或未经记录的自动覆盖。涉及冲突、跳过、fuzzy 的行为必须有报告字段与测试。
- **不把产品专属逻辑放进核心**：某个软件的路径、版本号、语言槽、服务重启、资源打包等应留在产品适配器/安装器；核心与 `examples/` 不得包含特定软件的专有二进制、译文或品牌资源。
- **示例语料**：`examples/` 中的“Hanhua Demo”必须为项目原创；不要放入真实软件文件、大文件或二进制（工具生成的微型 QM/MO 除外），不要写入本机绝对路径。

## 新增一种格式（适配器）

完整接口、数据模型与示例骨架见 [docs/ADAPTERS.md](docs/ADAPTERS.md)。简要步骤：

1. 在 `src/hanhua/adapters/` 新建模块，继承 `FormatAdapter`，实现 `extract`、`load`、`load_overlay`、`write`、`compile`；按需覆盖 `load_source` 与 `compile_options`，并设置 `name`、`label`、`source_suffixes`、`template_suffix`、`compiled_suffix`。
2. 在 `src/hanhua/adapters/__init__.py` 的 `_ensure_builtins()` 中调用 `register_adapter(YourAdapter(), aliases={...})`；`tm build --input` 的自动识别依赖 `source_suffixes`。
3. 如希望 `hanhua discover` 识别该格式的候选文件，在 `src/hanhua/discover.py` 中用 `register_detector(suffix, format, detect)` 注册探测器（`detect(path, relative_path) -> dict | None`，返回 `kind`/`language`/`role`/`hint` 等）。
4. 在 `tests/` 增加测试：解析与错误信息、`extract`、TM/overlay 应用、`compile` 产物的独立读取验证、CLI 冒烟、防覆盖；如注册了 discover 探测器，也补上候选识别/误报测试。
5. 在 `examples/<format>/` 增加最小原创语料，并把它接入 `scripts/run_examples.py`（运行后自动更新 `examples/REPORT.md`，不要手改该生成文件）。
6. 更新 README 的格式表与限制、`docs/ADAPTERS.md`，必要时更新 NOTICE 中的归属说明。

## 翻译资产、许可证与隐私

- **只贡献你有权贡献的内容**：译文、术语、示例、数据集与代码都必须是你原创的，或来自许可证兼容且允许再分发的来源。
- **记录来源**：新增或整理翻译资产时，请记录来源 URL、版本/提交、许可证、作者/权利人、获取日期与是否修改。不要提交来源不明的“破解汉化包”、专有译文、未授权词典/地名数据或真实软件的安装包/二进制/品牌资源。
- **许可证兼容**：本项目为 GPL-3.0-only。不要引入与 GPL-3.0-only 不兼容的代码或数据；第三方数据（如 GPL、ODbL、Unicode License、Apache-2.0 等）如确需引入，先确认条款并在 NOTICE 中准确登记。**不要把第三方数据说成项目原创，也不要在未随附的情况下声称“本仓库包含”。**
- **隐私与凭据**：不要提交或附带任何凭据（API key、令牌、私钥、助记词、Cookie、密码）、个人信息、内网地址、客户数据或未脱敏日志；示例、测试夹具与 issue 中的报错请先脱敏。不要在构建产物或发布包中夹带本机配置、`dist/` 之外的临时文件或调试信息。
- **不要用来源不明的汉化包喂 TM**：TM 会复用已有译文；来源不明的包可能含错误、过时、侵权或被篡改的内容。TM 的来源、许可与语境需要你自行核对。
- **质量优先**：不要为了“凑覆盖率”把未经核对的大段机器翻译或来源不明的译文当作已译内容提交；示例应体现“复用已有译文 + 人工补译 + QA”的真实流程。

## 提交与 Pull Request

- 一个 PR 尽量聚焦一件事；说明动机、改动范围、用户可见变化与验证方式（附命令和结果）。修复 bug 时请附最小复现或回归测试。
- 不要提交 `out/`、`examples/_out/`、`build/`、虚拟环境、覆盖率缓存、IDE 配置或 `*.spec` 等临时产物；`examples/REPORT.md` 由脚本生成，若改动影响输出请一并提交更新后的报告。
- `dist/` 是发布交付物（wheel、Windows 便携 zip），仅在发布流程中更新；不要用本地构建随意覆盖，也不要把调试文件放进 `dist/`。
- 涉及界面/CLI 行为变化的 PR，请同步更新 README、QUICKSTART、CHANGELOG 或相关文档；涉及安全问题的，请勿公开提交，按 [SECURITY.md](SECURITY.md) 私下报告。
- 评审意见请就事论事；维护者可能要求补充测试、缩小改动范围或提供许可证依据。

## 许可证

本项目以 **GPL-3.0-only** 发布（见 [LICENSE](LICENSE)）。你提交的贡献将按相同许可证授权；请只提交你有权按 GPL-3.0-only 授权的内容。本项目不要求单独的 CLA，但你可能需要应维护者要求说明贡献内容的来源与许可。
