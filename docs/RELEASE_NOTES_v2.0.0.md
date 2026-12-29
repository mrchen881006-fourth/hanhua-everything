# 汉化一切 v2.0.0 · 通用软件本地化引擎

独立发布的「汉化一切 / Hanhua Everything」：不再以某一款软件为标的，面向 **任何使用 Qt、JSON i18n 或 Gettext 资源的软件**。

> 三个独立产品：本仓库为通用本地化产品；通用分流见 [smart-network](https://github.com/mrchen881006-fourth/smart-network)；ExpressVPN 中文助手是使用本产品能力完成的独立实例 [expressvpn-zh-assistant](https://github.com/mrchen881006-fourth/expressvpn-zh-assistant)。

## 下载资产

| 资产 | 说明 |
|---|---|
| `hanhua-everything-2.0.0-windows-x64.zip` | Windows 10/11 x64 便携包：`hanhua-gui.exe`（图形工作台）+ `hanhua.exe`（CLI）+ 文档/示例/源码，免安装 Python |
| `hanhua.exe` | 单文件 CLI（PyInstaller 构建） |
| `hanhua-gui.exe` | 单文件 Tkinter 图形工作台（发现/提取/应用 TM/QA/编译） |
| `hanhua_everything-2.0.0-py3-none-any.whl` | Python 3.10+ 安装包，`pip install` 后提供 `hanhua` 与 `hanhua-gui` 命令 |
| `SHA256SUMS.txt` | 校验清单（请与 Release 同页核对） |
| `RELEASE_NOTES_v2.0.0.md` | 本说明 |

## 本版亮点

- **通用本地化流水线**：Qt TS/QM、JSON i18n（嵌套/扁平/双语工作表）、Gettext PO/MO；`extract` / `apply` / `tm build` / `tm apply` / `qa` / `compile`。
- **翻译记忆**：上下文优先，精确/规范化匹配，冲突记录；不拿不相关语境的译文硬套。
- **QA**：空译文、占位符多重集合（Qt/printf/花括号/`${name}`/HTML 标签）、复数形式、未翻译、CJK 比例、Gettext fuzzy。
- **软件资源发现**：`hanhua discover <软件目录>` 自动列出 Qt / JSON / Gettext 候选文件与下一步提示（只读、限深、忽略缓存/构建目录）。
- **图形工作台**：选择软件目录或文件、查看发现列表、提取模板、建立/应用 TM、执行 QA、编译并打开输出目录；全部本地完成。
- **适配器可扩展**：核心不绑定软件；新增格式通过适配器注册；软件专属安装/补丁/回滚由独立实例产品负责（见 `docs/ADAPTERS.md`）。
- **202 项自动化测试**（160 项基线 + discover / GUI / 产品测试 42 项）；三格式端到端示例 34 项核对通过。
- **零第三方运行时依赖**：Qt `.qm`、Gettext `.mo` 均由 Python 标准库/仓库代码处理；不联网、无遥测。

## 快速开始

### 普通用户（Windows 便携包）

1. 下载并解压 `hanhua-everything-2.0.0-windows-x64.zip`。
2. 运行 `hanhua-gui.exe`；选择软件目录或资源文件，按界面步骤提取/应用/QA/编译。
3. 或在 PowerShell 使用 `hanhua.exe`：

```powershell
.\hanhua.exe discover "D:\Apps\MyApp"
.\hanhua.exe doctor
```

> GUI 仅隐藏窗口自检与单元测试，尚未做真实用户视觉/DPI 观感验收；如遇界面问题请用 CLI 或反馈 Issue。

### 开发者

```powershell
python -m pip install hanhua_everything-2.0.0-py3-none-any.whl
hanhua doctor
hanhua discover "D:\Apps\MyApp\locales"
# 例：Qt
hanhua extract --format qt --input examples\qt\app_en.ts --output out\template.ts
hanhua tm build --input examples\qt\legacy_zh_CN.ts --output out\tm.json
hanhua apply --format qt --template out\template.ts --tm out\tm.json --output out\zh_CN.ts
hanhua qa --format qt --source examples\qt\app_en.ts --target out\zh_CN.ts --output out\qa.json
hanhua compile --format qt --input out\zh_CN.ts --output out\zh_CN.qm
```

## 能力边界（诚实说明）

- 不是自动翻译器：不调用机器翻译/大模型；译文来源需你提供或人工补齐。TM 只做精确/规范化匹配。
- 只处理你指定的资源文件并输出结果；不直接修改任意软件二进制，不自行安装到系统。软件专属的二进制补丁、安装与回滚逻辑放在软件自己的适配器/实例仓库。
- 加固/自校验二进制、硬编码字符串、未知资源格式需逐软件分析；新格式需编写适配器。
- 本环境无 Qt `lrelease`/`msgfmt`；QM/MO 以结构、往返、复数规则与 Python `gettext` 实际加载验证；未在真实目标软件里做 QTranslator 加载验收（ExpressVPN 实例另行用 Qt 工具链与真实客户端验收）。
- 仅 Windows 11 实机验证；Linux/macOS 未实机。PyInstaller 构建未签名，SmartScreen 可能提示，请核对 SHA256。

## 生态

- [智能分流网络](https://github.com/mrchen881006-fourth/smart-network)：VPN 无关的路由/VPN 租约引擎，CLI、DSH 插件、本地代理/PAC。
- [ExpressVPN 中文助手](https://github.com/mrchen881006-fourth/expressvpn-zh-assistant)：使用通用能力的 ExpressVPN 14.4 落地实例（安装器、汉化资产、Split Tunnel）。

## 自愿支持

所有功能免费开源，不设付费墙。若愿意支持维护，可自愿发送 **10 USDT（建议金额）** 到 **TRON（TRC-20）**：

```text
TVi9di5dPZQySo37uLqEpRuABu13Cia2Ww
```

仅限 TRON（TRC-20）网络上的 USDT；不要使用 ERC-20、BEP-20 或其他资产。链上转账不可撤销；支持不支持退款，不构成购买、投资或服务承诺。详见 [SUPPORT.md](https://github.com/mrchen881006-fourth/hanhua-everything/blob/main/SUPPORT.md)。

## 许可证与归属

GPL-3.0-only；第三方（Hiddify / Qt 官方翻译 / CLDR / ODbL 世界城市数据 / OpenCC）归属见 [NOTICE.md](https://github.com/mrchen881006-fourth/hanhua-everything/blob/main/NOTICE.md)。本产品不含 ExpressVPN 专属源码、资产或安装器。
