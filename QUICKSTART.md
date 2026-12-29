# 汉化一切 · 快速开始

> **汉化一切（Hanhua Everything）2.0.0** 是一个离线的本地化流水线：把你**已有的译文、翻译记忆或人工补译**，安全地变成 Qt / JSON i18n / Gettext 软件的中文资源。
> 它**不是自动翻译器**：不调用机器翻译、不生成译文、不扫描源码，也不会把产物安装进软件。

更完整的说明、命令参数、适配器开发与限制见 [README.md](README.md)；许可证见 [LICENSE](LICENSE)；自愿支持见 [SUPPORT.md](SUPPORT.md)。

---

## 一、Windows 便携版（推荐，解压即用）

1. 从发布页或 `dist\hanhua-everything-2.0.0-windows-x64.zip` 取得压缩包。
2. **解压到有写权限的普通目录**（例如 `D:\Tools\hanhua-everything`），不要在压缩包预览窗口里直接运行。
3. 打开解压后的目录，可见 `hanhua.exe`（命令行）与 `hanhua-gui.exe`（图形界面）；`examples\` 里是三套可直接试的原创小样例。
4. 先验证（在解压目录打开 PowerShell）：

```powershell
.\hanhua.exe --version                 # 应输出 hanhua-everything 2.0.0
.\hanhua.exe doctor                    # 关键检查应全部 [ OK ]
.\hanhua.exe discover examples         # 只读扫描：便携包含 examples/_out，当前发现 22 个候选（Qt 8 / JSON 7 / Gettext 7）；仅源码语料时为 10 个
.\hanhua-gui.exe --self-check --self-check-output out-gui-selfcheck.json
# 自检报告 JSON 中 "ok": true、"ui_built": true；三格式流程全部通过
```

5. 双击 `hanhua-gui.exe` 即可使用中文界面。

> 便携 exe 用 PyInstaller 打成单文件，**首次启动需要几秒**自解压到系统临时目录，属正常现象。若 SmartScreen / 安全软件提示“未知发布者”，请先对照发布页给出的 SHA256 核对文件来源；不要从来源不明的网盘或“破解汉化包”运行。

### 图形界面怎么用（5 步）

1. **选择软件目录或资源文件**：点「浏览目录…」选择软件目录 → 点「扫描发现」，在左侧候选列表里点击一个（例如 `examples\qt\app_en.ts`）；或者直接点「浏览文件…」手动选择。格式、语言、输出目录会自动填好，也可手动修改。
   - 也可在「软件目录」填入 `examples` 再点「扫描发现」。
2. 点 **① 提取模板**：生成 `*.template.*` 空模板（不修改原文件）。
3. 在「已有译文」选择旧的中文文件（如 `examples\qt\legacy_zh_CN.ts`），点 **构建 TM**（自动把新 TM 填入「TM 文件」）；再点 **② 应用 TM**。也可以跳过「构建 TM」，直接保留「已有译文」后点「应用 TM」。
4. 点 **③ 运行 QA**：下方显示摘要与问题明细；有错误就根据提示补译（把补充译文放进“已有译文”文件，或在外部编辑器改好后重新应用），再跑一次。**QA 未通过不要安装产物。**
5. 点 **④ 编译**：生成 `.qm` / `.mo` / 目标 `.json`；点 **打开输出目录** 查看全部产物（模板、TM、应用报告、QA 报告、编译产物）。

输出默认在「资源文件所在目录\hanhua-out」。GUI 只填空译文、不覆盖已有译文、不做逐条编辑；需要 `--overwrite`、`--match`、`--ignore-case`、`--allow-empty`、`--fail-on` 等高级选项或批处理时请用命令行。

### 命令行三分钟示例（Qt，15 条）

在解压目录（或仓库根目录；已安装时把 `.\hanhua.exe` 换成 `hanhua`）执行：

```powershell
# 1) 提取目标语言空模板
.\hanhua.exe extract --format qt --input examples\qt\app_en.ts --output out\template.ts
# 2) 从旧版中文译文构建翻译记忆（Light 有“细体/浅色”两种上下文）
.\hanhua.exe tm build --input examples\qt\legacy_zh_CN.ts --output out\tm.json
# 3) 应用 TM：按上下文填充 13 条（FontPage=细体、SettingsPage=浅色），剩 2 条为空
.\hanhua.exe tm apply --format qt --template out\template.ts --tm out\tm.json --output out\zh_CN.after_tm.ts --report out\tm_apply.json
# 4) 用人工补齐的译文再补 2 条
.\hanhua.exe apply --format qt --template out\zh_CN.after_tm.ts --translation examples\qt\manual_zh_CN.ts --output out\zh_CN.ts --report out\apply.json
# 5) QA：15 条全部通过（0 error / 0 warning / 0 info）
.\hanhua.exe qa --format qt --source examples\qt\app_en.ts --target out\zh_CN.ts --output out\qa.json
# 6) 编译成 QM：15 条消息
.\hanhua.exe compile --format qt --input out\zh_CN.ts --output out\zh_CN.qm
```

JSON 与 Gettext 的完整示例（各 12 / 10 条）见 [README.md](README.md#三格式真实示例)；一键跑三套并生成真实验证记录：`python scripts\run_examples.py`（需本机 Python 与源码，便携包已带源码）。真实运行输出见 [examples/REPORT.md](examples/REPORT.md)。

---

## 二、pip 安装

需要 **Python 3.10+**（Windows 官方 Python 自带 Tkinter）。运行时**零第三方依赖**。

```powershell
python -m pip install dist\hanhua_everything-2.0.0-py3-none-any.whl
hanhua --version            # hanhua-everything 2.0.0
hanhua doctor
hanhua-gui                  # 打开图形界面（需显示环境；Linux 需 python3-tk）
```

源码方式：在仓库根目录 `python -m pip install -e .`；或不安装，直接 `$env:PYTHONPATH="src"; python -m hanhua ...` / `python -m hanhua.gui`。Linux/macOS 把示例中的 `\` 换为 `/`。

---

## 三、用在你自己的软件上

1. **先备份（pristine）**：把要替换的原始语言资源复制到独立目录并记下 SHA256，例如
   `Copy-Item -Recurse "C:\Program Files\SomeApp\locales" backups\someapp-pristine\locales`。
   只从原始副本生成补丁，不要在已改过的安装目录上反推。
2. **先发现**：`hanhua discover "C:\Program Files\SomeApp"` —— 只读列出可能的 `.ts/.qm`、`.po/.pot/.mo`、JSON 语言包并给出下一步提示。结果是线索，不代表软件一定会加载。
3. **在独立输出目录构建**：`extract → tm build → tm apply / apply → qa → compile`，保留模板、TM、`--report` 与 `qa.json`。
4. **QA 通过后再安装**：引擎不写安装目录、不写注册表、不重启服务。把编译产物装进软件（复制到对应语言资源路径、重启应用/后台服务、真实界面验收）由你或产品适配器/安装器完成。
5. **保留回滚**：备份原文件与哈希，安装失败可原样还原；软件自动更新可能覆盖语言文件，更新后按流程重做。无法截图或自动验收时，请人工确认关键界面，并如实记录未验证项。

**边界提醒**：加密/自校验二进制、硬编码在程序里的文案、`.rcc` 等专有打包格式、或本工具尚不支持的格式，需要逐软件分析并编写适配器，不能保证自动处理。第三方译文/数据有各自许可证，复用前请核对；不要使用来源不明的“破解汉化包”。

---

## 四、常见问题

| 现象 | 原因与处理 |
|---|---|
| `hanhua.exe` 首次启动慢 | PyInstaller 单文件每次启动自解压到临时目录，稍等几秒；长期高频使用建议 `pip install` wheel。 |
| QA 报 `EMPTY_TRANSLATION` / 大量 error | 还有空译文。选择/补齐“已有译文”后重新「应用 TM」；若需覆盖模板已有译文，CLI 加 `--overwrite`。 |
| TM 提示冲突、条目没被填充 | 同名源文有多种译法（如 JSON 的 `Open` 无上下文，或 `Light` 在不同页面语义不同）。这是安全设计：请人工按上下文补齐到已有译文，或改用带上下文的格式。 |
| JSON 原生译文单独 QA 报错 | 原生 JSON 没有源文。用 `--source en.json --target zh-CN.json` 配对做 QA，或直接 QA 双语工作表。 |
| 把 `.mo` 当输入报错 | `.mo` 是编译产物，不能直接读取；请保留/提供对应的 `.po`。`discover` 发现 `.mo` 只是提示你去找 `.po`。Qt 的 `.qm` 可以作为 TM 输入。 |
| `discover` 没找到东西 | 可能格式不在内置三种、文件是加密/专有格式、超过深度/文件数上限，或 JSON 不像语言包。看 `warnings` 与 `--max-depth`/`--max-files`；其他格式需适配器，见 [docs/ADAPTERS.md](docs/ADAPTERS.md)。 |
| GUI 无法启动（Linux） | 安装 Tk（Debian/Ubuntu：`sudo apt install python3-tk`）并确保有图形显示；无显示环境用 CLI 或 `python -m hanhua.gui --self-check --headless`。 |
| 编译成功但软件界面没变 | 本工具只生成语言资源，不负责安装。确认文件名/语言槽/加载路径正确，并重启应用（有后台服务缓存的也要重启）；详见 README 的「安全与备份/回滚」。 |
| 想确认工具本身是否正常 | `hanhua doctor`；`hanhua-gui --self-check`；`python -m unittest discover -s tests`（源码方式）。 |

---

## 五、自愿支持

本工具免费开源（GPL-3.0-only），**不付费也完全可用**。如果它节省了你的时间，可以在完全自愿的前提下支持维护：**仅限 TRON（TRC-20）网络 USDT，建议 10 USDT**，地址 `TVi9di5dPQZQySo37uLqEpRuABu13Cia2Ww`。这不是购买、订阅或付费服务，**不退款**，也不附带功能、优先支持或定制承诺；转账前请自行核对网络、币种与地址，链上转账不可撤销、风险自担。二维码与完整说明见 [SUPPORT.md](SUPPORT.md)。
