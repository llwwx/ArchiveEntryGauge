<div align="center">

<img src="assets/banner.zh-CN.svg" alt="ArchiveEntryGauge · 同一个五字节文件超出四字节上限，路径还多出一层" width="100%">

**解压前核对 ZIP 每个成员的大小、路径层级与文件名冲突。**

[English](README.md) · 简体中文

[为什么需要](#为什么需要-archiveentrygauge) · [快速开始](#快速开始) · [工作原理](#工作原理) · [集成示例](#集成示例) · [输入契约](#输入契约) · [输出契约](#输出契约) · [CLI 参考](#cli-参考) · [范围与限制](#范围与限制) · [开发与验证](#开发与验证)

</div>

ZIP 总大小能放进暂存目录，平铺导入仍可能失败。解压前应按接收系统的规则逐个检查归档成员。

## 一分钟上手 · 总量合格，单个成员仍可能超限

若导入器只接受根目录下不超过 4 字节的文件，[good.zip](examples/good.zip) 中 5 字节的 `docs/readme.txt` 虽通过总量检查，却会同时触发 `max_member_bytes: 4` 与 `max_path_depth: 1`。

在仓库根目录使用 Python 3.11+，无需安装。

```bash
python archiveentrygauge.py examples/member_limits.json --json
```

[完整输入](examples/member_limits.json) · [完整报告](examples/member_limits.report.json) · 退出码 `1` · `details.violations`

```json
[
  {
    "entry": "docs/readme.txt",
    "reason": "member_size_limit"
  },
  {
    "entry": "docs/readme.txt",
    "reason": "path_depth_limit"
  }
]
```

两个可选整数上限都允许等于边界。`max_member_bytes`（0 至 10¹²）检查各成员声明的解压后大小。`max_path_depth`（1 至 65535）按路径分量计数，含文件名，末尾斜杠不另计。显式目录和文件推断出的父目录无论先后都检查拼写冲突。工具仅读元数据，不解压，无法验证实际内容。

<img src="assets/demo.zh-CN.svg" alt="member_limits.json 的终端结果及退出码 1" width="100%">

## 为什么需要 ArchiveEntryGauge

把未经校验或跨平台打包的 ZIP 归档直接解压到磁盘，往往在业务校验器运行之前就会触发路径与配额故障：

- **路径穿越与 Windows 文件名陷阱。** `../outside.txt`、前导斜杠、反斜杠、末尾空格或句点，以及 Windows 保留设备名（`CON`、`NUL.txt`、`COM1`、`LPT¹`）会在解压时跳出目标目录或导致跨平台 I/O 异常。
- **大小写折叠与 Unicode 规范化覆盖。** 在区分大小写的 Linux 文件系统上打包的归档可以同时包含 `A.txt` 与 `a.txt`、`Docs/a.txt` 与 `docs/b.txt`，或同名文件的两种 Unicode 编码形式（如分解形式 `e\u0301.txt` 和预组形式 `é.txt`）；一旦在 Windows 或 macOS 上解压，后写入的条目会静默覆盖先前文件或合并目录。
- **文件与目录同名冲突及 Unix 特殊文件。** 同时声明普通文件 `app` 与目录 `app/`（或子文件 `app/main.py`）会导致解压中途失败；而 `external_attr` 中编码的 Unix 符号链接（`0o120000`）、命名管道（FIFO）、套接字或设备节点可能将后续写入重定向到受控目录之外。
- **声明式压缩炸弹与加密条目。** 极高的单文件膨胀率（`file_size / compress_size`）、压缩大小为 0 但声明展开大小非零的条目、超出上限的累计展开字节数，或设置了加密标志位（`flag_bits & 1`）的成员，会耗尽磁盘配额或阻塞无人值守流水线。

ArchiveEntryGauge 仅读取 ZIP 中央目录（Central Directory），不解压任何文件内容字节，并以确定性的 JSON 报告与清晰的退出码列出全部结构或配额违规。

<img src="assets/concept.zh-CN.svg" alt="同一个五字节文件超出四字节上限，路径还多出一层" width="100%">

`docs/readme.txt` 的路径深度为 **2**。去掉目录只能解决层级违规，文件仍比大小上限多一个字节。

### 只改一处，验证判定边界

在内存中修改通过检查的样例，观察判定如何改变。原文件保持不变。

```python
import json
from pathlib import Path
from archiveentrygauge import analyze

path = Path("examples/clean.json")
payload = json.loads(path.read_text(encoding="utf-8"))
assert analyze(payload, path.parent)["ok"]
payload["max_total_bytes"] = 4
report = analyze(payload, path.parent)
assert not report["ok"]
print(report["summary"])
```

预期摘要

```json
{
  "entries": 1,
  "expanded_bytes": 5,
  "violations": 1
}
```

## 快速开始

需要 Python 3.11+，零运行时第三方依赖，无需网络、GPU 或 API 密钥。

```bash
python -m pip install .
archiveentrygauge examples/clean.json
archiveentrygauge examples/flagged.json --json
```

也可以不安装，直接在源码目录中运行：

```bash
python archiveentrygauge.py examples/clean.json
python -m archiveentrygauge examples/flagged.json
```

## 工作原理

给定 JSON 策略清单及其所在父目录（`base_dir`），`analyze(data, base_dir)` 先执行路径边界约束，再按中央目录顺序扫描 `zipfile.ZipFile.infolist()`：

1. **约束归档文件位置。** `archive` 必须是干净的相对 POSIX 路径（不含 `\`、`:`、空路径段、`.` 或 `..`），解析后的真实文件路径必须位于 `base_dir.resolve()` 内部，且磁盘文件大小不超过 `100,000,000` 字节（100 MB）。
2. **规范化条目路径。** 每个条目的 `orig_filename`（先去除末尾 `/` 再按 `/` 切分）逐段执行 `unicodedata.normalize("NFC", segment).casefold()`，生成跨平台归一化路径元组。
3. **逐项执行成员与全局规则。** 累计声明的 `file_size`（总条目数受 `max_entries` 限制），跟踪父目录前缀以识别大小写/编码漂移及文件-目录冲突，并按触发顺序记录违规项：

| 违规 `reason` | 作用范围 | 触发条件 |
| --- | --- | --- |
| `unsafe_path` | 单条目 | 任意路径段为空、`.`、`..`，以空格或 `.` 结尾，匹配 Windows 保留设备名（`CON`、`PRN`、`AUX`、`NUL`、`COM1`–`COM9`、`COM¹²³`、`LPT1`–`LPT9`、`LPT¹²³`，无论是否带扩展名），或包含控制字符（`ord < 32`）及 `<>:"\|?*\` |
| `special_file` | 单条目 | `create_system == 3`（Unix）且 `stat.S_IFMT(external_attr >> 16)` 不属于 `0`、`S_IFREG`、`S_IFDIR`（例如符号链接、FIFO、套接字或设备节点） |
| `encrypted` | 单条目 | ZIP 通用位标志第 0 位（`flag_bits & 1`）被置位 |
| `ratio_limit` | 单条目 | `file_size > 0` 且满足 `compress_size == 0` 或 `file_size / compress_size > max_ratio` |
| `member_size_limit` | 单条目 | 设置上限时，`file_size > max_member_bytes` |
| `path_depth_limit` | 单条目 | 路径分量数超过 `max_path_depth`，计入文件名，忽略末尾斜杠 |
| `duplicate_or_alias` | 单条目 | 条目的 NFC + `casefold()` 归一化路径与归档内先前的条目重复 |
| `directory_alias` | 单条目 | 祖先目录前缀的归一化形式与先前出现的前缀相同，但原始拼写不同（例如 `Docs/a.txt` 与 `docs/b.txt`） |
| `total_size_limit` | 整个归档 | 所有条目声明的 `file_size` 总和超过 `max_total_bytes` |
| `file_directory_conflict` | 单条目 | 同一归一化路径既作为普通文件出现，又作为显式或隐式目录出现 |

## 集成示例

### Python 库调用

`analyze(data, base_dir)` 接收已解析的策略字典与 `pathlib.Path` 基准目录，返回可 JSON 序列化的报告字典。清单字段非法、文件缺失、非 ZIP 文件或条目数超过 `max_entries` 时会抛出 `ValueError`、`KeyError` 或 `OSError`。

```python
import json
from pathlib import Path

from archiveentrygauge import analyze

manifest = Path("examples/flagged.json")
report = analyze(json.loads(manifest.read_text(encoding="utf-8")), manifest.parent)

print(report["ok"], report["summary"])
for item in report["details"]["violations"]:
    target = item.get("entry", "<archive>")
    print(f"{target}: {item['reason']}")
```

### CI 门禁

直接利用进程退出码作为发布或数据入库流水线门禁（`0` = 通过，`1` = 检出策略违规，`2` = 输入或文件错误）：

```yaml
- name: Preflight release archive metadata
  run: |
    python -m pip install "git+https://github.com/llwwx/ArchiveEntryGauge.git"
    archiveentrygauge examples/clean.json --json > archive-preflight.json
```

在 shell 脚本中，可直接串联解压守卫：`archiveentrygauge policy.json && unzip -q release.zip -d out/`。

## 输入契约

CLI 读取单个 UTF-8 JSON 对象。重复键、`NaN` / `Infinity` 常量以及非对象根节点都会被拒绝并返回退出码 `2`。

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| `archive` | 字符串 | 必填；非空相对 POSIX 路径（使用 `/` 分隔，禁止 `\`、`:`、空段、`.`、`..`）；解析后必须位于 `base_dir` 内且磁盘大小 `<= 100,000,000` 字节 |
| `max_total_bytes` | 整数 | 必填；`1 <= max_total_bytes <= 1,000,000,000,000`（`10^12`，拒绝布尔值） |
| `max_ratio` | 数值 | 必填；有限 `int` 或 `float` 且 `max_ratio > 0`（拒绝布尔值） |
| `max_entries` | 整数 | 可选；`1 <= max_entries <= 100,000`，默认 `10000`（拒绝布尔值）；超出时抛出 `entry limit` |
| `max_member_bytes` | 整数 | 可选，按各成员声明的解压字节数检查，范围为 0 至 10¹²，含端点。 |
| `max_path_depth` | 整数 | 可选，每个成员的路径分量数上限，范围为 1 至 65535，含端点。 |

输入示例（[examples/clean.json](examples/clean.json)）：

```json
{
  "archive": "good.zip",
  "max_total_bytes": 1000,
  "max_ratio": 100
}
```

## 输出契约

报告具有完全确定性且仅含 ASCII 字符（`ensure_ascii=True`）。仓库中已提交黄金报告供回归比对：[clean.report.json](examples/clean.report.json) 与 [flagged.report.json](examples/flagged.report.json)。

| 字段 | 含义 |
| --- | --- |
| `schema_version` | 整数版本号，当前为 `1` |
| `ok` | 仅当 `details.violations` 为空列表时为 `true` |
| `summary.entries` | 检查的中央目录条目总数 |
| `summary.expanded_bytes` | 所有条目声明的 `file_size` 累加字节数 |
| `summary.violations` | `details.violations` 中的违规记录总数 |
| `details.violations` | 按序排列的 `{"entry": ..., "reason": ...}` 列表（`total_size_limit` 为全局项，不含 `entry` 键） |

来自 [examples/flagged.report.json](examples/flagged.report.json) 的真实输出：

```json
{
  "schema_version": 1,
  "ok": false,
  "summary": {
    "entries": 3,
    "expanded_bytes": 3,
    "violations": 2
  },
  "details": {
    "violations": [
      {
        "entry": "../outside.txt",
        "reason": "unsafe_path"
      },
      {
        "entry": "a.txt",
        "reason": "duplicate_or_alias"
      }
    ]
  }
}
```

## CLI 参考

```text
archiveentrygauge [-h] [--version] [--json] input
```

| 参数 | 说明 |
| --- | --- |
| `input` | UTF-8 JSON 策略清单文件路径 |
| `--json` | 输出完整机器可读 JSON 报告，而非终端摘要 |
| `--version` | 打印版本号（`0.1.0`）并退出 |

| 退出码 | 含义 |
| --- | --- |
| `0` | 归档元数据通过全部策略门禁（`ok: true`） |
| `1` | 清单与 ZIP 结构合法可读，但检出至少一项策略违规（`ok: false`） |
| `2` | JSON 语法或字段类型错误、路径越界、归档过大或损坏、超出 `max_entries` 或命令行参数错误 |

## 范围与限制

- **仅做元数据预检，不做解压或病毒查杀。** ArchiveEntryGauge 绝不解压成员数据流、不校验内容 CRC，也不扫描恶意代码载荷。
- **ZIP 头部可能伪造。** `file_size`、`compress_size` 与 `external_attr` 均来自中央目录声明；恶意构造的归档可能谎报展开大小，因此下游实际解压器在落盘时仍须独立执行流式字节限额与目标路径隔离。
- **仅限 ZIP 容器与固定安全上限。** 仅支持 Python `zipfile.ZipFile` 可解析的 ZIP 归档；`.tar`、`.gz` 或截断损坏文件均以 `invalid ZIP`（退出码 `2`）拒绝。磁盘归档文件硬上限为 `100,000,000` 字节（100 MB），`max_entries` 硬上限为 `100,000`。
- **清单目录隔离。** `archive` 不能跳出 `base_dir`，即便通过 `base_dir` 内部的符号链接指向外部文件也会被拒绝。
- **适合版本控制的确定性输出。** 报告不含时间戳、宿主机绝对路径或环境变量信息，可直接用于 diff 与黄金测试。

## 开发与验证

<img src="assets/badges.zh-CN.svg" alt="python 3.11+, dependencies 0, version 0.1.0, ruff 0.17.8, license 0BSD" height="22">

CI 工作流（[.github/workflows/ci.yml](.github/workflows/ci.yml)）在 Linux、Windows 和 macOS 上覆盖 Python 3.11 与 3.12：

```bash
python -m pip install build "ruff==0.17.8"
ruff check .
ruff format --check .
python -m build
python -m pip install dist/*.whl
python -m unittest discover -s tests -v
python tools/check_release.py
```

`tools/check_release.py` 会在仓库外部的临时目录中调用已安装的 `archiveentrygauge` 可执行文件，并与 [clean.report.json](examples/clean.report.json) 和 [flagged.report.json](examples/flagged.report.json) 做精确一致性比对。参见 [CONTRIBUTING](CONTRIBUTING.md) 与 [CHANGELOG](CHANGELOG.md)。

## 许可证

采用 [0BSD](LICENSE) 许可证发布（等同公共领域，无需保留署名）。
