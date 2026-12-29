# 适配器开发指南

本文面向想为「汉化一切 · Hanhua Everything」增加新格式、或维护内置适配器的开发者。普通用户请先阅读 [README](../README.md)；使用问题、备份与回滚流程不在本文范围内。

> 本文以当前仓库源码为准，主要依据：`src/hanhua/adapters/base.py`、`src/hanhua/adapters/__init__.py`、`src/hanhua/model.py`、`src/hanhua/discover.py`、`src/hanhua/service.py` 与三个内置适配器。若本文与代码不一致，以代码与测试为准；欢迎同步修正文档。

## 1. 设计概览

核心不绑定具体软件或格式。适配器负责“格式 ↔ Catalog”的转换以及格式相关的编译/校验提示；TM 匹配、译文应用（overlay/TM）、占位符/复数/CJK QA、报告与 CLI 通用流程由核心完成。

```text
源资源 ──extract──▶ 目标语言空模板（Catalog） ──tm apply / apply──▶ 已填充 Catalog ──compile──▶ 运行时产物
                          ▲                              ▲
                          │                              │
                    已有译文文件 ──load_overlay──▶ Overlay（按 uid 精确覆盖）
                    已译资源 ──load──▶ Catalog ──build TM──▶ TM ──lookup（精确/规范化 + 上下文）──┘
```

| 位置 | 职责 |
|---|---|
| `src/hanhua/model.py` | `Unit`、`Catalog`、`Overlay`、`ExtractResult`、`CompileResult` 与各报告 schema 常量 |
| `src/hanhua/adapters/base.py` | `FormatAdapter` 抽象接口 |
| `src/hanhua/adapters/__init__.py` | 适配器注册表、格式别名、`get_adapter` / `adapter_for_path` |
| `src/hanhua/adapters/*.py` | 内置 `qt`、`json`、`gettext` 适配器 |
| `src/hanhua/tm.py`、`apply.py` | TM 构建/匹配与译文应用（按 `Unit` 通用处理） |
| `src/hanhua/qa.py`、`placeholders.py`、`languages.py` | QA 规则、占位符/HTML 抽取、CJK 与复数规则 |
| `src/hanhua/service.py` | QA 文件对齐、TM 构建等跨格式高层服务（含 JSON 特判，见 §8） |
| `src/hanhua/discover.py` | 目录发现：内置探测器 + `register_detector` 扩展点 |
| `src/hanhua/cli.py`、`gui.py` | 命令行与 GUI 入口（均以适配器注册表为格式来源） |
| `src/hanhua/io_utils.py` | UTF-8 读取、原子写、输出/输入同路径保护 |
| `src/hanhua/errors.py` | `HanhuaError`、`FormatError`、`UsageError`、`NotFoundError` |

## 2. 数据模型（`src/hanhua/model.py`）

### 2.1 `Unit`：一个翻译单元

| 字段 | 类型 | 说明 |
|---|---|---|
| `uid` | `str` | **格式内稳定身份**。`--translation` / overlay 按 `uid` 精确匹配；`extract`、`load`、`load_overlay`、`write` 必须使用同一套规则。 |
| `key` | `str` | 给人看的名称（报告、日志、JSON 键等）。不要求唯一于 UI，但应可读。 |
| `source` | `str` | 单数源文；JSON 中即源文值。 |
| `forms` | `list[str]` | 译文槽位。单数消息恒为 1 个元素；复数消息按目标语言形式数量排列；空译文用 `""`。 |
| `plural` | `bool` | 是否复数消息。 |
| `plural_source` | `str` | Gettext 的 `msgid_plural`；非复数时为空串。 |
| `context` | `str` | 上下文/消歧键（Qt context、Gettext `msgctxt`；JSON 无）。 |
| `comment` | `str` | 消歧 comment（Qt `<comment>`、Gettext `#.` 注释；JSON 无）。 |
| `extra` | `dict` | 格式相关元数据。核心只约定：`extra["fuzzy"]` 为真表示 fuzzy（不进入 TM、不参与 overlay 覆盖、不编译进 MO）；其余字段由适配器与 `write` 自行解释。 |

辅助方法：`is_empty()`（所有槽位为空白）、`has_translation()`（任一槽位非空）、`is_complete()`（至少一个槽位且全部非空）、`source_forms()`（源文形式：单数只有 `source`，复数还包括 `plural_source`，供占位符/HTML 检查）、`clone()`。

**内置格式的 `uid` 约定**（新格式请设计自己的稳定规则，并在适配器模块文档中写清）：

| 格式 | `uid` | `key` 示例 |
|---|---|---|
| Qt | `context + "\x1f" + source + "\x1f" + comment`（`comment` 是消歧 `<comment>`，不含 `<extracomment>`） | `SettingsPage::Light` |
| Gettext | `msgctxt + "\x1f" + msgid + "\x1f" + msgid_plural` | `menu::Open` |
| JSON | 点路径（工作表 `entries[].key`） | `common.open` |

### 2.2 `Catalog`、`Overlay` 与结果类型

- **`Catalog`**：`format`、`target_language`、`source_language`、`units`、`meta`、`warnings`、`path`。`meta` 用于保存格式级信息（JSON 的 `style`、Gettext 的 `po_header`/`nplurals`、Qt 的 `ts_version`/`skipped_obsolete` 等）；`load()` 写入、`write()`/`compile()` 读取。`target_language` 使用规范化语言标签（`normalize_language_tag`，如 `zh-CN`、`zh_CN` 归一为 `zh-CN`）。
- **`Overlay`**：`format`、`path`、`units: dict[uid, Unit]`、`fuzzy_uids: set[str]`、`warnings`。它表示“一份已有译文”，由 `load_overlay()` 读取；核心按 `uid` 精确查找并跳过空译文/fuzzy。
- **`ExtractResult`**：`format`、`input`、`output`、`target_language`、`entries`、`plural_entries`、`skipped_obsolete`、`warnings`；CLI 用 `entries`/`plural_entries`/`skipped_obsolete`/`warnings` 输出摘要。
- **`CompileResult`**：`format`、`input`、`output`、`kind`、`compiled`、`skipped_empty`、`skipped_fuzzy`、`skipped_obsolete`、`fallback_source`、`omitted`、`warnings`、`bytes_written`。`kind` 用于 CLI 选择摘要文案（内置值：`qm`、`mo`、`po`、`json`；其他值走通用分支 `已编译: N 条`）。新格式建议让 `compiled` 表示真正写入运行时产物的条目数，并正确填写 `skipped_*` 与 `warnings`。

不变量：

- 同一 `Catalog` 内 `uid` 必须唯一；`load_overlay()` 返回的 `units` 以 `uid` 为键。
- 复数消息的 `forms` 数量应等于目标语言期望的槽位数；`extract()` 生成模板时就要按目标语言算好（参见 `languages.py` 的 Qt/Gettext 复数表与 `to_posix_locale`）。
- `source` 为空的消息无法进入 TM（`tm build` 会跳过并统计）；不要让关键消息的 `source` 为空。
- 不要把某个产品的路径、版本号、语言槽、服务重启、安装逻辑放进适配器或核心；这些属于产品适配器/安装器。

## 3. `FormatAdapter` 接口

定义见 `src/hanhua/adapters/base.py`。所有方法同步执行；适配器应只做本地文件 I/O，不联网、不启动目标软件。

### 3.1 类属性

| 属性 | 说明 | 内置示例 |
|---|---|---|
| `name` | 规范格式名（`--format` 的值、注册键；也用于 `parse_families` 的默认占位符族与产品独立性检查）。 | `qt`、`json`、`gettext` |
| `label` | 人类可读名称，出现在 `--help` 与错误提示中。 | `Qt TS/QM` |
| `source_suffixes` | 参与 `tm build --input`/`--source` 自动识别的扩展名元组（小写、带点）。`adapter_for_path()` 精确匹配文件后缀。 | Qt `(".ts", ".qm")`；JSON `(".json",)`；Gettext `(".po", ".pot", ".mo")` |
| `template_suffix` | 模板扩展名，供 GUI/文档等推导命名。 | `.ts`、`.worksheet.json`、`.po` |
| `compiled_suffix` | 编译产物扩展名，供 GUI/文档等推导命名。 | `.qm`、`.json`、`.mo` |

### 3.2 方法契约

```python
class FormatAdapter(ABC):
    def extract(self, source_path, output_path, *, target_language, source_language="") -> ExtractResult: ...
    def load(self, path) -> Catalog: ...
    def load_source(self, path) -> Catalog: ...          # 默认调用 load()
    def load_overlay(self, path) -> Overlay: ...
    def write(self, catalog, path, **options) -> None: ...
    def compile(self, catalog, output_path, **options) -> CompileResult: ...
    def compile_options(self) -> dict[str, Any]: ...     # 默认 {}
```

**`extract(source_path, output_path, *, target_language, source_language="") -> ExtractResult`**

- 读取**源资源**（源 `.ts`、`.pot`、源 JSON 等），写出目标语言的**空模板**（保留上下文、消歧注释、location、复数槽位、占位符与 HTML 标签等；不复制源条目的译文/fuzzy）。
- 目标语言由参数传入（已由 CLI 归一化；仍建议 `normalize_language_tag(target_language) or DEFAULT_TARGET_LANGUAGE`）。Qt/Gettext 的复数槽位数由目标语言决定；未知语言按各自回退策略处理并在 `warnings` 中说明。
- 输出必须写到 `output_path`（用 `io_utils.atomic_write_text/bytes`），不得原地修改输入。CLI 已做同路径保护，但适配器仍应只写输出路径。
- 返回的 `entries` 为模板条目数，`plural_entries` 为其中复数条目数，`skipped_obsolete` 为被忽略的过期条目数，`warnings` 为面向用户的提示（CLI 打印到 stderr）。
- 内置示例：Qt 只接受 `.ts`/`.qm`，不扫描源码；Gettext 只接受文本 PO/POT，`.mo` 作为输入在 `load` 时明确拒绝；JSON 输出双语工作表（`schema=hanhua.json-i18n-worksheet/1`）。

**`load(path) -> Catalog`**

- 读取**双语模板或已译目录**，产出 `Unit` 列表。模板与译文都走这个方法。
- 设置 `format`、`target_language`（文件元数据优先，其次文件名猜语言；没有则留空，由调用方补充）、`source_language`、`meta`、`warnings`、`path`。
- 空译文槽位保留为空串（不要丢弃条目），因为 QA 与 TM 需要知道“条目存在但为空”；只有 obsolete 条目可跳过并计数。
- 读不了或结构不合法时抛 `FormatError` / `UsageError`（如 JSON 适配器对原生目标 JSON 调用 `load()` 时会提示“请用工作表或 `--source` 配对”）。

**`load_source(path) -> Catalog`**

- 读取**源文资源**，用于 QA `--source` 配对与 TM 配对；默认与 `load()` 相同。
- JSON 覆盖了它：原生 JSON 不含源文，`load_source()` 接受原生 JSON/工作表并只返回 `source`；`load()` 只接受工作表。
- 新格式若“目标译文文件不含源文”（如纯键值译文），需要覆盖 `load_source()`，并注意 `service.py` 的对齐逻辑可能需要像 JSON 一样特判（见 §8）。

**`load_overlay(path) -> Overlay`**

- 读取一份“已有译文”，按 `uid` 建立 `units` 映射；空译文条目可以保留（核心会跳过空译文），fuzzy 等不确定条目的 `uid` 放入 `fuzzy_uids`。
- 核心按 `uid` 精确覆盖模板；`--translation` 优先于 TM；fuzzy、形式数量不符、未匹配 `uid` 都会跳过并记录在 apply 报告中。
- Gettext 的 `load_overlay()` 会把 `#, fuzzy` 的条目加入 `fuzzy_uids`；Qt/JSON 目前没有 fuzzy 概念，返回空集合。

**`write(catalog, path, **options) -> None`**

- 把 `Catalog` 写回本格式（模板或已填充的目录）。保留当前格式能表达的上下文、注释、复数、location、元数据（`catalog.meta`）；无法表达的信息丢失时应在文档/`warnings` 中说明。
- 使用原子写。`apply` / `tm apply` 的 CLI 已保证输出与所有输入不同；适配器不要自行覆盖输入。
- 内置 `apply`/`tm apply` 调用 `adapter.write(outcome.catalog, output_path)`；`extract` 自己写模板，不经过 `write`。

**`compile(catalog, output_path, **options) -> CompileResult`**

- 输出目标 **运行时产物**（QM / MO / 原生目标 JSON 等），只包含结构完整、可以安全加载的条目；格式的空译文/fuzzy/不完整规则由适配器决定（Qt/Gettext 跳过空译文与未完成消息，Gettext 跳过 fuzzy；JSON 由 `--missing` 决定缺键回退）。
- 对结构性错误必须**拒绝编译**并抛 `FormatError`，消息中列出前几条问题并告诉用户先跑 `hanhua qa`（如复数形式数量不符、单数消息有多个形式）。不要静默截断或猜测。
- 返回 `CompileResult`，其中 `compiled` 为写入运行时产物的消息数、`skipped_empty`/`skipped_fuzzy`/`skipped_obsolete` 与 CLI 摘要一致、`bytes_written` 为写出字节数、`warnings` 为面向用户的提示。
- `--output` 的默认文件名由 `cli._cmd_compile` 按格式决定（Qt→`.qm`、Gettext→`.mo`、JSON→`.compiled.json`）；适配器应尊重传入的 `output_path`。Gettext 在 `--output` 以 `.po`/`.pot` 结尾时输出规范化 PO（`kind="po"`），这是格式级特例，可在自己的适配器中按需支持类似开关。

**`compile_options() -> dict[str, Any]`**

- 声明该适配器 `compile()` 支持的额外关键字选项及默认值（接口注释：“供 CLI 选择是否传入”）。
- **现状**：内置 CLI 目前只对 JSON 显式传入 `style` 与 `missing`（见 `cli._cmd_compile`），尚未通用消费 `compile_options()`。新增格式若需要 CLI 选项，请在 `cli.py` 中接线并补充测试，不要假设返回这个字典就自动生效。

### 3.3 错误与写出约定

- 面向用户的错误必须抛 `HanhuaError` 的子类（格式问题用 `FormatError`、参数/用法问题用 `UsageError`）；CLI 会打印 `错误: …` 并以退出码 1 结束。禁止用裸 `assert`、`SystemExit` 或未包装的解析异常处理用户输入。
- 错误消息用中文、说明“哪里错了 + 怎么修”，尽量带文件路径、行号、键名；不要让用户只看到 `KeyError`/`IndexError`。
- 文本读写用 `io_utils.read_text` / `atomic_write_text`（UTF-8，原子替换，自动创建父目录）；二进制用 `atomic_write_bytes`。不要直接 `open(..., "w")` 写产物。
- 输出与输入的防覆盖由 CLI 统一做（`refuse_same_path` / `refuse_output_collision`）；适配器应只写 `output_path`，不要写其它路径。`discover` 是只读的，适配器不得在 import 或探测时修改文件。
- 不联网、不调用外部可执行文件（`lupdate`/`msgfmt` 等由用户准备源资源，本项目编译不依赖它们）、不启动目标软件。

## 4. 注册与按扩展名识别

内置适配器在 `src/hanhua/adapters/__init__.py` 的 `_ensure_builtins()` 中延迟导入并注册（首次调用 `get_adapter` / `available_formats` / `adapter_for_path` / `format_help` 时执行一次）：

```python
register_adapter(QtAdapter(), aliases={"ts": "qt", "qm": "qt", "qt-ts": "qt"})
register_adapter(JsonAdapter(), aliases={"json-i18n": "json", "i18n-json": "json"})
register_adapter(GettextAdapter(), aliases={"po": "gettext", "pot": "gettext", "mo": "gettext", "gettext-po": "gettext"})
```

- `register_adapter(adapter, aliases={...})`：`adapter.name` 不能为空；同名重复注册会覆盖（便于测试/扩展）。别名与格式名都按小写解析（`resolve_format` 会 `strip().lower()`）。
- 新增格式：在自己的模块中实现 `FormatAdapter`，在 `_ensure_builtins()` 中 `register_adapter(YourAdapter(), aliases={...})`。**不要忘了把扩展名加入 `source_suffixes`**，否则 `tm build --input` 无法按扩展名自动识别。
- `adapter_for_path(path)`：取 `Path(path).suffix.lower()`，按注册顺序在 `_REGISTRY` 中查找 `suffix in adapter.source_suffixes`；找不到时抛 `UsageError` 并列出可用格式与别名。`.pot` 也在 Gettext 的 `source_suffixes` 中。注意 `.worksheet.json` 的后缀是 `.json`，由 JSON 适配器按内容 `schema` 识别，而不是靠文件名。
- `--format` 会先经 `resolve_format` 解析别名再取适配器：`extract`、`apply`、`tm apply`、`compile`、`qa` 都要求显式 `--format`；`tm build` 的 `--format` 可选，不传时对每个 `--input` 用 `adapter_for_path` 自动识别（因此可以混合 TS + PO + JSON 工作表 + 语料），传了则**所有** `--input` 共用同一适配器。
- 自动识别只按扩展名，不看内容/MIME。若新格式与既有格式共用扩展名（例如另一种 `.json`），无法靠 `adapter_for_path` 区分，请改用独立扩展名，或要求用户显式 `--format`（并在文档中说明）。扩展名大小写不敏感（`.TS` 也可识别）。
- `format_help()` 会列出已注册格式与别名，供 `--help` 与错误提示使用；注册后无需改 CLI 参数解析（`--format` 的帮助文本在 `build_parser` 时生成）。

## 5. 扩展 `discover` 的候选识别

`hanhua discover <DIR>` 的候选识别在 `src/hanhua/discover.py` 中独立于适配器注册表：

- 内置探测器（模块 import 时由 `_register_builtins()` 注册）：`.ts`（内容含 `<TS>` 根元素才视为候选，按是否存在非空译文分 `qt-ts` 的 `source`/`translation` 角色）、`.qm`（校验 Qt QM 魔数）、`.po`/`.pot`（含 `msgid`；按 `Language`、`X-Source-Language`、文件名猜语言，按是否有非空 `msgstr` 分 `translation`/`template`）、`.mo`（校验 GNU MO 魔数）、`.json`（按文件名语言码/名称提示/`locales` 等目录/双语工作表 `schema` 判断语言包形状，解析并统计字符串叶子；跳过 `package.json`、`tsconfig.json` 等配置与带其他 `schema` 的 JSON；超过 2 MiB 不解析）。
- 扩展点：

```python
from hanhua.discover import register_detector

register_detector(suffix, format, detect)
```

  - `suffix`：形如 `".xlf"`（必须带点且长度 ≥ 2；小写归一）；`format`：候选报告里的格式名（建议与适配器 `name` 一致）；`detect(path: Path, relative_path: str) -> dict | None`：可调用对象。
  - `detect` 收到文件绝对路径与相对扫描根目录的 POSIX 路径（如 `locales/zh-CN/app.json`）。返回包含 `kind`、`language`、`role`、`hint` 的字典（缺省值：`kind=""`、`language=""`、`role="candidate"`、`hint=""`；`language` 会再经 `normalize_language_tag` 归一），返回 `None` 表示不是候选。对“看起来像候选但内容损坏”的文件可抛 `ValueError`（扫描器会写入 `warnings` 并忽略该文件）；读取失败/`OSError` 也会被捕获并记录。
  - `register_detector` 可覆盖内置探测器；`unregister_detector(suffix)` 可移除（测试用）。探测器必须**只读、快速、容错**：文件可能任意大、编码任意，建议只读取文件前缀做嗅探，不要全量解析无关文件，不要修改任何文件，也不要执行文件内容。
  - 与适配器一样，新格式需要**同时**注册 `FormatAdapter` 与探测器；只注册适配器不会让 `discover` 发现该格式。内置/同仓库扩展可在 `discover.py` 的 `_register_builtins()` 中加一行 `register_detector(...)`；独立扩展请确保在调用 `discover_resources` 前 import 你的注册模块。

候选报告的 JSON schema 为 `hanhua.discover/1`，顶层字段：

| 字段 | 说明 |
|---|---|
| `schema` | `"hanhua.discover/1"` |
| `root` | 解析后的扫描根目录绝对路径 |
| `options` | `{max_depth, max_files, include_json}`；`--no-json` 等价于 `include_json=false`，只跳过 `format == "json"` 的探测器 |
| `scanned` | `{directories, files, skipped_dirs, ignored_files, symlinks_skipped, truncated}`；`files` 含被忽略的普通文件；达到 `max_files` 或 `max_depth` 时 `truncated=true` |
| `counts` | `{qt, json, gettext, total}`；`total = len(candidates)` |
| `by_kind` | 按 `kind` 计数 |
| `candidates[]` | `{path, relative_path, name, format, kind, language, role, size, hint}` |
| `warnings[]` | 读取失败、疑似候选解析失败、截断提示等 |

注意：

- 扫描规则：不跟随符号链接（符号链接计入 `symlinks_skipped` 与 `ignored_files`），跳过隐藏目录（以 `.` 开头）与 `SKIP_DIRS` 中的目录（`node_modules`、`__pycache__`、`.git`、`.venv`、`site-packages`、`hanhua-out` 等）；`max_depth` 默认 6（0 表示只看根目录），`max_files` 默认 20000（按检查的普通文件数计，含被忽略文件）。
- 当前 `counts` 只提供 `qt`/`json`/`gettext` 三个内置格式键；自定义格式的候选会出现在 `candidates`、`by_kind` 并计入 `counts.total`，但不会自动新增 `counts` 键。若你需要独立计数，请在保留既有字段兼容性的前提下扩展（并同步文档与测试）。
- 内置 JSON 探测器的细节（文件名/目录提示、`package.json` 等跳过清单、非字符串叶子统计）见 `src/hanhua/discover.py`；这些规则是启发式的，发现结果只是线索，是否能用于汉化仍取决于软件实际加载机制。

扩展示例：

```python
from pathlib import Path
from typing import Any

from hanhua.discover import register_detector


def detect_xlf(path: Path, relative_path: str) -> dict[str, Any] | None:
    try:
        with path.open("rb") as handle:
            head = handle.read(64 * 1024)
    except OSError:
        return None
    if b"<xliff" not in head.lower():
        return None
    return {
        "kind": "xlf",
        "language": "",
        "role": "candidate",
        "hint": "疑似 XLIFF 本地化文件；当前没有 xlf 适配器，需先实现适配器再使用 extract。",
    }


register_detector(".xlf", "xlf", detect_xlf)
```

## 6. 示例骨架：三列键值对格式（`.kv`）

下面的骨架演示一个最小、完整可用的适配器：UTF-8 文本，每行 `key<TAB>source<TAB>translation`；`# language: zh-CN` / `# source-language: en` 为可选元数据头；不支持复数、上下文与 fuzzy。它**不是**内置格式，仅用于说明接口；复制到新模块时请按真实格式替换解析/写出/编译逻辑，并补测试。

```python
"""示例适配器：三列键值对格式（key<TAB>source<TAB>translation）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import FormatError, UsageError
from ..io_utils import atomic_write_text, read_text
from ..languages import DEFAULT_TARGET_LANGUAGE, guess_language_from_filename, normalize_language_tag
from ..model import Catalog, CompileResult, ExtractResult, Overlay, Unit
from .base import FormatAdapter


def _parse_rows(path: Path) -> tuple[str, str, list[tuple[str, str, str]]]:
    text = read_text(path, label="KV 语言文件")
    language = ""
    source_language = ""
    rows: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            name, sep, value = line[1:].strip().partition(":")
            if sep and name.strip().lower() == "language":
                language = normalize_language_tag(value)
            elif sep and name.strip().lower() == "source-language":
                source_language = normalize_language_tag(value)
            continue
        parts = raw.split("\t")
        if len(parts) != 3:
            raise FormatError(
                f"{path} 第 {lineno} 行：需要 3 列（key<TAB>source<TAB>translation），"
                f"实际 {len(parts)} 列。请检查 Tab 分隔与空行。"
            )
        key, source, translation = (part.strip() for part in parts)
        if not key:
            raise FormatError(f"{path} 第 {lineno} 行：key 不能为空。")
        if key in seen:
            raise FormatError(f"{path} 第 {lineno} 行：键 {key!r} 重复；key 必须唯一。")
        seen.add(key)
        rows.append((key, source, translation))
    return language, source_language, rows


def _render_rows(language: str, source_language: str, rows: list[tuple[str, str, str]]) -> str:
    lines: list[str] = []
    if language:
        lines.append(f"# language: {language}")
    if source_language:
        lines.append(f"# source-language: {source_language}")
    lines.extend(f"{key}\t{source}\t{translation}" for key, source, translation in rows)
    return "\n".join(lines) + "\n"


class KvAdapter(FormatAdapter):
    name = "kv"
    label = "示例 KV（key<TAB>source<TAB>translation）"
    source_suffixes = (".kv",)
    template_suffix = ".kv"
    compiled_suffix = ".lang"

    def extract(self, source_path: Path, output_path: Path, *, target_language: str, source_language: str = "") -> ExtractResult:
        source_path, output_path = Path(source_path), Path(output_path)
        if source_path.suffix.lower() != ".kv":
            raise UsageError(f"KV 适配器只接受 .kv 输入，收到：{source_path}。")
        _language, src_lang, rows = _parse_rows(source_path)
        target = normalize_language_tag(target_language) or DEFAULT_TARGET_LANGUAGE
        src = normalize_language_tag(source_language) or src_lang
        template = [(key, source, "") for key, source, _translation in rows]
        atomic_write_text(output_path, _render_rows(target, src, template))
        return ExtractResult(
            format=self.name,
            input=str(source_path),
            output=str(output_path),
            target_language=target,
            entries=len(template),
            plural_entries=0,
            skipped_obsolete=0,
            warnings=[],
        )

    def load(self, path: Path) -> Catalog:
        path = Path(path)
        language, source_language, rows = _parse_rows(path)
        target = language or guess_language_from_filename(path)
        units = [
            Unit(uid=key, key=key, source=source, forms=[translation])
            for key, source, translation in rows
        ]
        return Catalog(
            format=self.name,
            target_language=target,
            source_language=source_language,
            units=units,
            meta={},
            path=str(path),
        )

    def load_overlay(self, path: Path) -> Overlay:
        catalog = self.load(Path(path))
        return Overlay(
            format=self.name,
            path=str(path),
            units={unit.uid: unit for unit in catalog.units},
            fuzzy_uids=set(),
            warnings=list(catalog.warnings),
        )

    def write(self, catalog: Catalog, path: Path, **options: Any) -> None:
        rows = [
            (unit.key, unit.source, unit.forms[0] if unit.forms else "")
            for unit in catalog.units
        ]
        atomic_write_text(
            Path(path),
            _render_rows(catalog.target_language, catalog.source_language, rows),
        )

    def compile(self, catalog: Catalog, output_path: Path, **options: Any) -> CompileResult:
        output_path = Path(output_path)
        invalid = [unit.key for unit in catalog.units if len(unit.forms) != 1]
        if invalid:
            raise FormatError(
                "无法编译 KV 目录：以下消息的译文槽位不是 1 个："
                + "、".join(map(repr, invalid[:5]))
                + "。KV 不支持复数；请检查输入或适配器实现。"
            )
        lines: list[str] = []
        skipped_empty = 0
        for unit in catalog.units:
            if not unit.is_complete():
                skipped_empty += 1
                continue
            lines.append(f"{unit.key}\t{unit.forms[0]}")
        text = "\n".join(lines) + ("\n" if lines else "")
        atomic_write_text(output_path, text)
        return CompileResult(
            format=self.name,
            input=catalog.path,
            output=str(output_path),
            kind="lang",
            compiled=len(lines),
            skipped_empty=skipped_empty,
            bytes_written=len(text.encode("utf-8")),
        )
```

注册适配器（`src/hanhua/adapters/__init__.py` 的 `_ensure_builtins()`）：

```python
from .kv import KvAdapter
register_adapter(KvAdapter(), aliases={"keyvalue": "kv"})
```

注册 discover 探测器（直接加在 `src/hanhua/discover.py` 的 `_register_builtins()` 中；或放在确保扫描前会 import 的独立模块里，此时写 `from hanhua.discover import register_detector`）：

```python
# 独立模块中：from hanhua.discover import register_detector
# 直接写在 discover.py 内时无需 import，直接调用 register_detector(...) 即可。


def _detect_kv(path: Path, relative_path: str) -> dict[str, Any] | None:
    try:
        with path.open("rb") as handle:
            head = handle.read(64 * 1024)
    except OSError:
        return None
    text = head.decode("utf-8-sig", errors="ignore")
    lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not any(line.count("\t") == 2 for line in lines):
        return None
    return {
        "kind": "kv",
        "language": "",
        "role": "candidate",
        "hint": "疑似 KV 语言文件（key<TAB>source<TAB>translation）：可 `hanhua tm build --input <此文件>` 或作为 `--translation` 使用。",
    }


register_detector(".kv", "kv", _detect_kv)
```

使用骨架后，CLI 的既有命令无需改动即可工作：`extract --format kv`、`tm build --input x.kv`、`tm apply --format kv`、`apply --format kv --translation`、`qa --format kv`、`compile --format kv --output x.lang`（`compile` 默认输出名按通用规则可能不是 `.lang`，请显式传 `--output`）。`discover` 的 `counts.qt/json/gettext` 不包含 `kv`，但候选与 `by_kind`/`counts.total` 可见。

## 7. 测试清单

新增/修改适配器时，至少覆盖以下内容（现有测试位于 `tests/`，无第三方测试依赖；运行 `python -m unittest discover -s tests -v`）：

1. **解析与写出**：正常样例、空行/注释/转义/多行（若格式支持）、重复键、缺字段、非法编码；错误消息包含文件/行号/原因。`load()` → `write()` → `load()` 往返后 `uid`、`forms`、上下文、复数槽位与关键元数据不丢失。
2. **`extract`**：条目数、复数条目数、空模板（译文全空、无源译文泄漏）、目标语言元数据、obsolete 跳过与未知语言提示；输出与输入同路径时被拒绝（CLI 层）。
3. **`load_overlay` / apply**：按 `uid` 精确覆盖；空译文不覆盖；fuzzy 不覆盖（若支持）；未匹配 `uid` 进入 `overlay_unmatched`；形式数量不符跳过并警告；默认保留已有译文、`--overwrite` 才覆盖且不清空无来源项。
4. **TM**：`tm build --input` 能自动识别新扩展名（或在 `--format` 下工作）；混入多个目标语言时报错；`tm apply` 精确/规范化/上下文消歧/冲突不猜测与你的 `context`/`plural` 语义一致。
5. **`compile`**：产物用**独立于本适配器的读取方式**验证（如目标运行时、标准库或独立解析器）；空译文/fuzzy/不完整条目的跳过规则；复数数量不符时拒绝并给出可操作错误；产物计数与 `CompileResult` 一致。
6. **QA**：用 `--source`/`--target` 配对时源有而目标缺失 → `MISSING_IN_TARGET`、目标多出 → `EXTRA_TARGET_ENTRY`；空译文/占位符/HTML/CJK 等通用 QA 正常；若格式有复数，确认 `run_qa` 能否校验（见 §8）。
7. **CLI / GUI 入口**：`--format` 与别名可用、帮助文本包含新格式、`--help` 不崩溃；当前 GUI 的格式下拉只列内置三种（`qt`/`json`/`gettext`），如要让新格式出现在 GUI 中需同步扩展 `gui.py`（否则请用 CLI 与 `--format`）。
8. **discover**：注册探测器后能识别候选并填对 `kind`/`language`/`role`/`hint`；普通/损坏/非候选文件不误报、不抛未捕获异常；`--no-json` 不影响自定义格式；`--output` 不覆盖候选。
9. **安全与产品独立性**：不联网、不执行目标软件、不写输入；测试中不出现真实产品路径/版本/专有资源；示例语料为原创。
10. **端到端**：在 `examples/` 增加最小样例并接入 `scripts/run_examples.py`，运行 `python scripts/run_examples.py` 全绿并更新 `examples/REPORT.md`；`hanhua doctor` 通过。

## 8. 当前核心的格式特判与常见坑

- **JSON 有专门分支**：`service.prepare_qa_catalog()`、`build_tm_from_inputs()`（`_json_catalog_for_tm`）对 JSON 的“原生目标不含源文/工作表按 schema 识别/源译配对方向”做了特判；`cli._cmd_compile()` 只对 JSON 传入 `--style`/`--missing` 并处理其默认输出名。新格式若同样是“原生译文不含源文”，仅实现 `load_source()` 还不够，需要在 `service.py` 增加通用机制或特判，并补 QA/TM 测试。
- **QA 的复数数量检查只认识 Qt/Gettext**：`qa.run_qa()` 只对 `fmt == "qt"`（`QT_PLURAL_FORM_COUNT`）与 `fmt == "gettext"`（`GETTEXT_PLURAL_FORM_COUNT`）做形式数量校验；其他 `fmt` 不做复数数量检查。新格式若支持复数，需在适配器 `compile()` 中校验，或在 `qa.py` 中扩展（同步更新 README 的 QA 表与测试）。
- **默认占位符族**：`placeholders.parse_families("auto", fmt)` 对未知格式回退为 `printf, brace, dollar, html`；Qt 专属的 `qt` 族（`%1`/`%L1`/`%n` 等）不会自动启用。新格式若使用 Qt 风格占位符，请在 QA 调用处/适配器约定中显式处理（或扩展默认族映射）。
- **`load_source()` 的默认行为**：默认调用 `load()`；所以“译文文件可被 `load()` 读取”的格式天然支持 QA `--source` 与 TM（`tm build --input` 用 `load`，JSON 除外）。若 `load()` 只接受模板、拒绝已译文件，`--source`/TM 也会失败——请区分清楚 `load` 与 `load_overlay` 的职责。
- **TM 的 `--source` 只用于 JSON 配对**：`build_tm_from_inputs()` 只在 JSON 分支使用 `source_path`；其他格式的 `--source` 目前不会生效。新格式需要“源/译两份文件配对”时，应走 `--format` 特判并在 `service.py` 接入，或让 `load()` 能从译文文件读出来源。
- **`compile_options()` 尚未通用接线**（见 §3.2）。
- **`adapter_for_path()` 只按后缀**：不支持内容嗅探；同扩展名多格式请用不同后缀或显式 `--format`。
- **`discover` 与 `FormatAdapter` 是两套注册**：别只加一边；自定义格式的 `counts` 键也需另行扩展（见 §5）。
- **GUI 的格式列表/输出命名**：当前 GUI 只枚举内置格式（`qt`/`json`/`gettext`）；新增格式后若需在 GUI 中使用，要同步扩展 `gui.py`（`output_paths` 已为自定义适配器预留按 `template_suffix`/`compiled_suffix` 推导的分支，但下拉项与流程仍以内置三种为主）；`template_suffix`/`compiled_suffix` 参与输出命名，别让模板与编译产物同名。
- **不要伪造运行时验证**：Qt QM 目前未在真实 QTranslator 上加载验证（见 README 已知限制）；新格式的 `compile()` 产物应尽可能用真实目标运行时验收，并在文档/验证记录里如实说明哪些未验证。
- **性能**：核心与示例均为全量内存处理、纯 Python；大文件/十万级条目请自行做基准，不要在主流程里加入隐式网络或阻塞操作。

## 9. 提交前检查清单

- [ ] 新增 `FormatAdapter` 并注册（含别名）；`source_suffixes` 正确。
- [ ] 如需 `discover` 识别，已用 `register_detector` 注册并测试。
- [ ] `tests/` 覆盖 §7 的适用项，且 `python -m unittest discover -s tests -v` 全绿。
- [ ] `python scripts/run_examples.py` 全绿（如新增/修改示例）。
- [ ] 更新 README 的格式表/已知限制、本文件，以及必要时的 NOTICE 归属说明。
- [ ] 不引入第三方运行时依赖、不联网、不写输入、不包含产品专属逻辑或来源不明资产。
- [ ] 有安全问题时按 [SECURITY.md](../SECURITY.md) 私下报告，不公开细节。
