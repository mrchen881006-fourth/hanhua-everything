# 第三方归属与许可说明（NOTICE）

「汉化一切 · Hanhua Everything」（以下简称“本项目”）以 **GPL-3.0-only** 发布，详见 [LICENSE](LICENSE) 与 [README.md](README.md)。本文件说明与本项目及“汉化一切”生态相关的第三方名称、许可与归属，不改变任何第三方许可证的条款；如本文件与相关许可证原文有出入，以许可证原文为准。

## 1. 本仓库与分发包不包含第三方译文或数据

本仓库和随附分发包（Python wheel 与 Windows 便携 zip）**不包含**下列第三方项目的译文、数据、词典或代码，也不把它们作为运行时依赖。这些来源**未随**本仓库或分发包提供。示例语料“Hanhua Demo”为项目原创的微型演示数据。

“汉化一切”生态中的其他独立项目，可能单独使用、引用或再分发下列来源。它们由各自项目独立维护，相关权利归各自作者或权利人所有；本项目不对这些来源的取得、许可合规或后续使用作保证。**如果你在自己的项目或汉化包中使用它们，请自行核对并遵守对应许可证、署名与共享要求。**

## 2. 「汉化一切」生态中可能被单独使用/引用的来源

| 来源 | 在生态中的可能用途 | 许可（以来源项目官方发布为准） | 相关链接 |
|---|---|---|---|
| **Hiddify Next 中文** | Hiddify Next 的简体中文语言资源，可能被生态项目复用、对照或整理 | GPL-3.0 | 项目名：Hiddify Next。其具体仓库位置与维护状态请以官方发布为准，本文件不提供链接。 |
| **Qt 官方中文翻译** | Qt 官方发布的中文翻译资源，可能被参考或复用 | LGPL-3.0 / GPL-3.0 | [Qt 官网](https://www.qt.io/) |
| **Unicode CLDR** | 语言、地区、数字、日期等通用本地化数据 | Unicode License v3 | [unicode.org](https://unicode.org/) |
| **world-cities 数据** | 城市、地名词条数据，可能被单独引用 | ODbL-1.0 | 相关地名数据上游参考：[countries-states-cities-database](https://github.com/dr5hn/countries-states-cities-database) |
| **OpenCC** | 简繁转换、地区用词转换等 | Apache-2.0 | [BYVoid/OpenCC](https://github.com/BYVoid/OpenCC) |

说明：

- 上表列的是“**可能被生态单独使用/引用**”的来源，**不是**本仓库或本分发包的组成部分。本仓库没有打包、内嵌或附带这些项目的译文、数据、词典或程序文件。
- 如果某个来源采用 GPL-3.0 等具有共享要求的许可证，你将其译文或数据并入自己的分发物时，需要遵守该许可证并保留相应署名；使用 ODbL 数据时需遵守其署名与共享要求；使用 Unicode CLDR 时需遵守 Unicode License v3。
- 本文件不提供任何第三方译文/数据的下载；请从各项目官方渠道获取，并以其官方许可证与 NOTICE 为准。

## 3. 本项目自有代码与 Qt 参考说明

- **`src/hanhua/vendor/qm_converter.py`** 是本项目自行维护的纯 Python TS↔QM 工具，按 **GPL-3.0-only** 授权，不是 Qt 源代码的一部分，也不包含从 Qt 复制的代码。它的行为参考了 Qt 源码所体现的 QM 文件格式与 NumerusRules 等格式规则；Qt 名称及相关商标归 **The Qt Company** 所有。本项目与 The Qt Company 没有隶属、赞助或背书关系。
- **`src/hanhua/languages.py`** 中 Qt 的复数形式数量、语言分组与 NumerusRules 字节码，参考了 Qt 6 源码所体现的格式行为；相关规则数据仅作为互操作性事实参考。Qt 运行时、`lupdate`、`lrelease` 等工具不随本项目分发。
- 本项目不包含 Qt 官方中文翻译，也不包含 Hiddify Next、Unicode CLDR、world-cities、OpenCC 的数据或程序文件。

## 4. Windows 便携包的组成

Windows 便携包（`dist/hanhua-everything-2.0.0-windows-x64.zip`，如随发布提供）中的 `hanhua.exe` 与 `hanhua-gui.exe` 使用 **PyInstaller** 构建为单文件可执行程序，其中包含：

- **Python 运行时**：采用 PSF License，版权归 Python Software Foundation 所有，详见 [python.org](https://www.python.org/)；
- **Tcl/Tk**（GUI 使用的 Tk 运行时）：采用 BSD 风格许可，版权归 Tcl/Tk 各作者所有；
- **PyInstaller** 的引导程序（bootloader）：PyInstaller 本身采用 GPL-2.0-or-later，并带有 bootloader 例外；详见 [pyinstaller.org](https://pyinstaller.org/)。

上述组件只在便携 exe 中存在，不改变本项目代码的 GPL-3.0-only 许可；源码安装与 wheel 不捆绑 Python 运行时、Tcl/Tk 或 PyInstaller。相关第三方许可证文本与版权声明以其上游发布为准。

## 5. 许可证文本与联系

- 本项目许可证：GNU General Public License v3.0 only，见 [LICENSE](LICENSE)；GPL-3.0 许可证全文亦可从 [gnu.org](https://www.gnu.org/licenses/gpl-3.0.txt) 获取。本文件不替代许可证全文，也不大段粘贴许可证文本。
- 如你认为本文件中的归属、署名或许可说明有遗漏或错误，请通过仓库所在平台的 issue 或私密渠道联系维护者补充更正（安全问题请按 [SECURITY.md](SECURITY.md) 私下报告，不要公开披露）。
- 本文件仅为归属与许可说明，不构成法律意见；涉及具体分发场景时，请咨询专业人士。
