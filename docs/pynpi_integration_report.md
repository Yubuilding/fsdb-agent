> **Status: Historical document (2025-06-09)**
> The pynpi API signatures recorded in this document (Section 2.4) contain errors.
> The actual waveform API on Verdi V-2023.12-SP2 uses the file-handle pattern:
> `waveform.sig_value_at(fh, signal_name, time)`, `waveform.sig_value_between(fh, name, begin, end)`, etc.
> See `tools/pynpi_wave_dump.py` for the correct API usage and `tools/pynpi_capability_probe.py`
> for runtime API discovery. KDB loading limitations (Section 4.1) conclusions remain valid.

# fsdb-agent pynpi 集成调研报告

**生成时间**: 2025-06-09
**作者**: fsdb-agent 开发组
**版本**: v1.0

---

## 目录

1. [pynpi 库发现与定位](#1-pynpi-库发现与定位)
2. [pynpi 库完整结构](#2-pynpi-库完整结构)
3. [已实现的改动](#3-已实现的改动)
4. [未修复的关键问题](#4-未修复的关键问题)
5. [后续方案建议](#5-后续方案建议)
6. [文件清单](#6-文件清单)

---

## 1. pynpi 库发现与定位

### 1.1 发现背景

在探索如何让 fsdb-agent 实现 ntrace（信号追踪）功能时，通过以下路径发现了 Verdi 官方的 Python NPI 绑定库：

1. 访问千问分享链接，了解到 NPI (nTrace Programming Interface) 是 Synopsys Verdi 的底层编程接口
2. 同学提示存在"npi 的 .py 文件"
3. 在远程服务器 yiandisk 上搜索 Verdi 安装目录，最终定位到官方 pynpi 库

### 1.2 库位置

```
VERDI_HOME=/home/yian/Synopsys/verdi/V-2023.12-SP2
PYNPI_ROOT=$VERDI_HOME/share/NPI/python/pynpi/
```

### 1.3 核心能力

pynpi 是 Synopsys 通过 SWIG 自动生成的 Python 绑定，封装了底层 C 库 `libNPI.so` 和 `libnpiL1.so`，提供：

- **设计数据库访问**: 加载 KDB (Knowledge Database)，查询设计层次
- **信号追踪**: driver/load/fan-in/fan-out 追踪
- **波形读取**: 打开 FSDB 文件，查询信号值变化
- **网表分析**: 获取信号连接关系、寄存器扇入扇出

---

## 2. pynpi 库完整结构

### 2.1 Python 模块

| 模块文件 | 功能 |
|---------|------|
| `npisys.py` | NPI 系统初始化/关闭: `init()`, `load_design()`, `end()` |
| `netlist.py` | 网表查询: `get_net()`, `get_scope()`, `NetHdl` 类 |
| `waveform.py` | FSDB 波形: `open()`, `sig_by_name()`, 值查询 |
| `lang.py` | Verilog/VHDL 语言结构访问 |
| `text.py` | 源码文本访问 |
| `cov.py` | 覆盖率数据访问 |
| `upf.py` | UPF 功耗意图访问 |
| `usn.py` | USN (User-Defined Signal Naming) 访问 |
| `netlist_l1.py` | L1 层封装: `trace_driver()`, `trace_load()`, `fan_in_reg_conn()`, `fan_out_reg_conn()` |

### 2.2 底层共享库

```
$VERDI_HOME/share/NPI/lib/linux64/
├── libNPI.so        # NPI 核心库
└── libnpiL1.so      # NPI L1 高级封装库
```

### 2.3 Tcl L1 层

```
$VERDI_HOME/share/NPI/L1/TCL/npi_L1.tcl
```

提供更高级的 Tcl 命令：
- `npi_nl_trace_driver` — 追踪信号驱动源
- `npi_nl_ut_dump_hdl_vec_info` — 导出向量信息
- 其他封装命令

### 2.4 核心 API 签名

```python
# 初始化
npisys.init(argv: list[str])      # 传入 Verdi 命令行参数
npisys.load_design(argv: list[str])  # 加载设计
npisys.end()                       # 清理

# 网表查询 (netlist.py)
net_hdl = netlist.get_net(signal_path: str) -> NetHdl

# NetHdl 方法
net_hdl.full_name() -> str
net_hdl.name() -> str
net_hdl.type(get_enum=False) -> int/str
net_hdl.size() -> int
net_hdl.driver_list() -> list[NetHdl]        # 直接驱动源
net_hdl.load_list() -> list[NetHdl]          # 负载列表
net_hdl.fan_in_reg_list(                     # 扇入寄存器
    stop_at_pin=False,
    report_primary_port=False,
    top_scope_name=None
) -> list[NetHdl]
net_hdl.fan_out_reg_list(                    # 扇出寄存器
    stop_at_pin=False,
    report_primary_port=False,
    top_scope_name=None
) -> list[NetHdl]

# 波形 (waveform.py)
wave_file = waveform.open(fsdb_path: str)
sig = wave_file.sig_by_name(name: str)
sig.transitions(start_ps: int, end_ps: int) -> list
waveform.close(wave_file)
```

### 2.5 在 yiandisk 上的验证

在 yiandisk (Python 3.6.8) 上成功导入所有 pynpi 模块，无报错：

```bash
$ python3 -c "
import sys
sys.path.insert(0, '/home/yian/Synopsys/verdi/V-2023.12-SP2/share/NPI/python')
from pynpi import npisys, netlist, waveform, lang, text, cov, upf, usn
print('All pynpi modules loaded successfully')
"
# 输出: All pynpi modules loaded successfully
```

---

## 3. 已实现的改动

### 3.1 新建文件: `tools/npi_trace.py` (510 行)

**路径**: `/Users/gary/EDA_agent/fsdb-agent/tools/npi_trace.py`

**目的**: 完全基于 pynpi 的 Python trace 脚本，替代 `trace_topology.tcl` 和 `trace_contributors.tcl`

**核心功能**:

```python
def trace_topology(npisys, netlist_mod, signal, depth):
    """
    替代 trace_topology.tcl 的 KDB 探测逻辑
    使用 pynpi netlist 模块:
      - driver_list(): 获取信号驱动源
      - load_list(): 获取信号负载
      - fan_in_reg_list(): 获取扇入寄存器链
      - fan_out_reg_list(): 获取扇出寄存器链
      - 递归 driver trace (最多 depth 层)
    """
    # 返回: {status, signals, drivers, loads, fan_in_regs, fan_out_regs}

def trace_contributors(npisys, netlist_mod, waveform_mod, signal, cursor, depth):
    """
    替代 trace_contributors.tcl 的 OneTrace 贡献者探测
    结合 pynpi 网表分析 + 波形值检测:
      - 用 driver_list + fan_in_reg_list 收集所有贡献者
      - 用 waveform.transitions() 在 cursor 时间窗口检测信号活动
      - 分类: active (值变化) / inactive (值稳定) / generic (无波形数据)
    """
    # 返回: {status, active_contributors, inactive_contributors, generic_contributors}
```

**环境变量接口**:

| 变量 | 说明 | 示例 |
|------|------|------|
| `VERDI_HOME` | Verdi 安装根目录 | `/home/yian/Synopsys/verdi/V-2023.12-SP2` |
| `KDB_DIR` | VCS -kdb 数据库目录 | `simv.daidir` |
| `TRACE_SIGNAL` | 目标信号路径 (点分隔) | `tb_top.u_dut.data` |
| `TRACE_DEPTH` | 追踪深度 | `3` |
| `TRACE_TIME` | 光标时间 (contributors 模式) | `125430ns` |
| `TRACE_OUT` | 输出 JSON 文件路径 | `trace_result.json` |
| `TRACE_MODE` | 运行模式 | `topology` / `contributors` / `both` |

**输出格式**: 结构化 JSON，同时写入文件和 stdout

### 3.2 修改文件: `fsdb_agent/pipeline.py`

**路径**: `/Users/gary/EDA_agent/fsdb-agent/fsdb_agent/pipeline.py`

#### 3.2.1 新增常量 (行 435-438)

```python
NPI_TRACE_PY = TOOLS_DIR / "npi_trace.py"
# Legacy Tcl scripts kept as fallback reference only; pynpi is the primary path.
TRACE_TOPOLOGY_TCL = TOOLS_DIR / "trace_topology.tcl"
TRACE_CONTRIBUTORS_TCL = TOOLS_DIR / "trace_contributors.tcl"
```

#### 3.2.2 新增解析函数 (行 652-660)

```python
def _parse_npi_trace_json(text: str) -> dict:
    """Parse JSON output from npi_trace.py.

    Returns the parsed dict, or a minimal error dict on parse failure.
    """
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return {"status": "JSON_PARSE_ERROR", "raw": text[:400]}
```

#### 3.2.3 重写 `verdi_topology()` (行 663-773)

**原实现**: 通过 SSH 部署 Tcl 脚本，使用 `verdi -batch -kdb -play trace_topology.tcl`

**新实现**: 通过 SSH 部署 npi_trace.py，直接运行 `python3 npi_trace.py`

```python
# 命令构建示例
body = (
    f"cd {paths['out']} && "
    f"VERDI_HOME={shlex_quote(os.environ.get('VERDI_HOME', '...'))} "
    f"KDB_DIR={shlex_quote(remote_kdb_path)} "
    f"TRACE_SIGNAL={shlex_quote(fail_signal)} "
    f"TRACE_DEPTH={depth} "
    f"TRACE_MODE=topology "
    f"TRACE_OUT={remote_trace_out} "
    f"timeout 120s python3 {remote_py}"
)
```

**返回数据结构** (新增字段):
```python
{
    "status": "OK_PYNPI_KDB",
    "drivers": [...],        # 驱动源信号列表
    "loads": [...],          # 负载信号列表
    "fan_in_regs": [...],    # 扇入寄存器列表
    "fan_out_regs": [...],   # 扇出寄存器列表
    "npi_raw": {...},        # 完整 NPI JSON 响应
}
```

#### 3.2.4 重写 `verdi_contributors()` (行 776-897)

**原实现**: 通过 SSH 部署 Tcl 脚本，使用 `verdi -batch -kdb -ssf -play trace_contributors.tcl`

**新实现**: 通过 SSH 部署 npi_trace.py，直接运行 `python3 npi_trace.py`

```python
body = (
    f"cd {paths['out']} && "
    f"VERDI_HOME=... "
    f"KDB_DIR=... "
    f"FSDB_PATH=... "
    f"TRACE_SIGNAL=... "
    f"TRACE_TIME={shlex_quote(cursor)} "
    f"TRACE_DEPTH={depth} "
    f"TRACE_MODE=contributors "
    f"TRACE_OUT={remote_trace_out} "
    f"timeout 120s python3 {remote_py}"
)
```

**返回数据结构** (新增字段):
```python
{
    "status": "OK_PYNPI_CONTRIBUTORS",
    "active_contributors": [...],    # 活跃贡献者 (值变化)
    "inactive_contributors": [...],  # 非活跃贡献者 (值稳定)
    "generic_contributors": [...],   # 通用贡献者 (无波形数据)
    "npi_raw": {...},                # 完整 NPI JSON 响应
}
```

#### 3.2.5 报告渲染更新

更新报告渲染部分支持新的状态码和数据字段：
- 识别 `OK_PYNPI_KDB` 和 `OK_PYNPI_CONTRIBUTORS` 状态码
- 渲染 drivers/loads/fan_in_regs/fan_out_regs 新字段
- 兼容旧 Tcl 输出格式

---

## 4. 未修复的关键问题

### 4.1 核心问题: pynpi 无法从独立 Python 进程加载 KDB

**严重程度**: 🔴 Critical — 阻塞端到端执行

**现象**:

```bash
$ VERDI_HOME=/home/yian/Synopsys/verdi/V-2023.12-SP2 \
  KDB_DIR=/home/yian/Desktop/test_ubus/examples/simv.daidir \
  TRACE_SIGNAL=ubus_tb_top.dut.addr \
  TRACE_DEPTH=3 \
  TRACE_MODE=topology \
  TRACE_OUT=test.json \
  python3 npi_trace.py
```

输出:
```json
{
  "status": "NPI_INIT_FAILED",
  "error": "...",
  "traceback": "...",
  "npi_compiler_log": [
    "*Warning* Unknown argument -kdb",
    "*Error* source file '/home/yian/Desktop/test_ubus/examples/simv.daidir' is a directory",
    "Failed to import design!"
  ]
}
```

**根因分析**:

pynpi 的 `npisys.init()` 和 `npisys.load_design()` 接受一个 argv 列表，该列表被转发给底层 NPI C API。但 NPI C API 不理解 Verdi 特有的 `-kdb` 命令行参数——这是 Verdi 应用层（而非 NPI 库层）的选项。

**架构层面的限制**:

```
┌─────────────────────────────────────────────────────────────┐
│ Verdi 进程 (verdi -batch -kdb <dir> -play <tcl>)           │
│                                                             │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐  │
│  │ Verdi Core   │───▶│ KDB Loader   │───▶│ NPI Runtime  │  │
│  │ (加载 -kdb)  │    │ (解析 simv.  │    │ (已绑定 KDB) │  │
│  │              │    │  daidir)     │    │              │  │
│  └──────────────┘    └──────────────┘    └──────────────┘  │
│                                              ▲              │
│                                              │              │
│  ┌──────────────────────────────────────────┴──────────┐  │
│  │ Tcl/NPI 命令可直接访问已加载的 KDB                  │  │
│  │ (npiSchTraceFanIn, npiSchTraceDriver, etc.)         │  │
│  └─────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│ 独立 Python 进程 (python3 npi_trace.py)                    │
│                                                             │
│  ┌──────────────┐    ┌──────────────────────────────────┐  │
│  │ pynpi        │───▶│ NPI C API (libNPI.so)            │  │
│  │ (npisys.init)│    │ 不理解 -kdb 参数                 │  │
│  │              │    │ 无法加载 KDB                      │  │
│  └──────────────┘    └──────────────────────────────────┘  │
│                         ❌ 设计加载失败                      │
└─────────────────────────────────────────────────────────────┘
```

### 4.2 Verdi batch 中 Tcl NPI 命令测试不完整

**严重程度**: 🟡 Medium — 需要进一步调试

**现象**:

在 `verdi -batch -kdb <dir> -play <tcl>` 环境中测试 NPI Tcl 命令时：

```tcl
# 可用命令已确认存在
npiSchTraceFanIn
npiSchTraceDriver/Start/Next
npiSchTraceLoad
npiSchTraceConnectivity
npiSchTraceFanOut
npi_nl_handle_by_name
```

但命令返回空结果，可能原因：
1. **信号名不匹配**: 测试用的 `ubus_tb_top.dut.addr` 可能与实际设计层次不一致
2. **npi_nl_handle_by_name 语法**: 需要 `-name NAME -type TYPE` 格式
3. **xvfb display 错误**: 最后一次测试遇到 "Can't open display: :99"

### 4.3 NPI L1 层集成未完成

**严重程度**: 🟢 Low — 功能增强项

`$VERDI_HOME/share/NPI/L1/TCL/npi_L1.tcl` 提供更高级的命令封装，但当前实现未完全集成：

```tcl
# L1 层命令 (需要 source npi_L1.tcl)
npi_nl_trace_driver
npi_nl_ut_dump_hdl_vec_info
npi_nl_fan_in_reg_conn
npi_nl_fan_out_reg_conn
```

---

## 5. 后续方案建议

### 5.1 方案 A: Tcl 封装器 + JSON 输出 (推荐)

**思路**: 创建增强版 Tcl 脚本在 `verdi -batch` 中运行，利用 Verdi 已加载的 KDB 执行 NPI Tcl 命令，输出 JSON 供 Python 解析。

**优势**:
- KDB 由 Verdi 本身加载，绕过 pynpi 限制
- Tcl NPI 命令在 Verdi 进程中完全可用
- 输出 JSON 格式便于 Python 解析
- 保留现有 pipeline.py 架构

**实现步骤**:

1. 创建 `tools/npi_trace.tcl`:

```tcl
# 在 verdi -batch -kdb <dir> -play npi_trace.tcl 中运行
# source $env(VERDI_HOME)/share/NPI/L1/TCL/npi_L1.tcl  ;# 加载 L1 层

# 1. 获取信号句柄
set sig_hdl [npi_nl_handle_by_name -name $trace_signal -type net]

# 2. Trace driver/load/fan-in/fan-out
set drivers [npiSchTraceDriver $trace_signal]
set loads [npiSchTraceLoad $trace_signal]
set fan_in [npiSchTraceFanIn $trace_signal $trace_depth]

# 3. 输出 JSON
puts $fp "{\"status\":\"OK\", \"drivers\":\[...\]}"
```

2. 更新 `pipeline.py`:
   - `verdi_topology()`: 使用 `verdi -batch -kdb <dir> -play npi_trace.tcl`
   - `verdi_contributors()`: 同上，加 `-ssf <fsdb>` 参数

3. 保留 `_parse_npi_trace_json()` 解析逻辑

### 5.2 方案 B: 混合方案 (Tcl + Python 后处理)

**思路**: Tcl 做 Verdi 交互层 (trace driver/load/fan-in)，Python 做后处理和智能分析。

**优势**:
- Tcl 专注于 Verdi 交互
- Python 专注于数据分析和报告生成
- 分工明确，易于维护

**实现步骤**:

1. Tcl 脚本输出原始 trace 数据 (信号列表 + 元数据)
2. Python 脚本读取 Tcl 输出，执行：
   - 信号路径归一化
   - 去重和排序
   - 波形分析 (如果可用)
   - 生成结构化 JSON 报告

### 5.3 方案 C: 恢复改进版 Tcl 脚本

**思路**: 保留 `trace_topology.tcl` 和 `trace_contributors.tcl`，增强其功能，将 `pipeline.py` 回退到使用 Tcl。

**优势**:
- 最小改动量
- 已验证 Tcl 脚本在 Verdi batch 中可运行
- 避免 pynpi 架构问题

**劣势**:
- 放弃 pynpi 更丰富的 API (driver_list, fan_in_reg_list 等)
- Tcl 脚本维护成本较高

---

## 6. 文件清单

### 6.1 新建文件

| 文件 | 行数 | 说明 |
|------|------|------|
| `fsdb-agent/tools/npi_trace.py` | 510 | pynpi Python trace 脚本 (存在 KDB 加载问题) |

### 6.2 修改文件

| 文件 | 修改范围 | 说明 |
|------|---------|------|
| `fsdb-agent/fsdb_agent/pipeline.py` | 行 435-897 | 重写 `verdi_topology()` 和 `verdi_contributors()` 使用 npi_trace.py |

### 6.3 保留文件 (作为 fallback)

| 文件 | 行数 | 说明 |
|------|------|------|
| `fsdb-agent/tools/trace_topology.tcl` | 104 | 原 KDB fan-in 探测 Tcl 脚本 |
| `fsdb-agent/tools/trace_contributors.tcl` | 281 | 原 OneTrace 贡献者探测 Tcl 脚本 |

### 6.4 Verdi 安装目录关键文件 (yiandisk)

| 文件路径 | 说明 |
|---------|------|
| `$VERDI_HOME/share/NPI/python/pynpi/__init__.py` | 空文件 (包标识) |
| `$VERDI_HOME/share/NPI/python/pynpi/npisys.py` | SWIG 封装: init(), load_design(), end() |
| `$VERDI_HOME/share/NPI/python/pynpi/netlist.py` | NetHdl 类: driver_list(), load_list(), fan_in_reg_list(), fan_out_reg_list() |
| `$VERDI_HOME/share/NPI/python/pynpi/waveform.py` | FSDB 波形: open(), sig_by_name() |
| `$VERDI_HOME/share/NPI/python/pynpi/netlist_l1.py` | L1 层: trace_driver(), trace_load() |
| `$VERDI_HOME/share/NPI/lib/linux64/libNPI.so` | NPI 核心共享库 |
| `$VERDI_HOME/share/NPI/lib/linux64/libnpiL1.so` | NPI L1 共享库 |
| `$VERDI_HOME/share/NPI/L1/TCL/npi_L1.tcl` | Tcl L1 封装脚本 |

---

## 7. 测试记录

### 7.1 pynpi 模块加载测试 (通过)

```bash
$ python3 -c "
import sys
sys.path.insert(0, '/home/yian/Synopsys/verdi/V-2023.12-SP2/share/NPI/python')
from pynpi import npisys, netlist, waveform, lang, text, cov, upf, usn
print('✓ All pynpi modules loaded successfully')
"
```

### 7.2 KDB 加载测试 (失败)

```bash
$ VERDI_HOME=... KDB_DIR=simv.daidir python3 npi_trace.py
# 输出: *Warning* Unknown argument -kdb
#       *Error* source file 'simv.daidir' is a directory
#       Failed to import design!
```

### 7.3 Verdi batch Tcl 命令测试 (部分通过)

```bash
$ xvfb-run -a verdi -batch -kdb simv.daidir -play test.tcl
# 可用命令: npiSchTraceFanIn, npiSchTraceDriver, etc.
# 问题: 信号名不匹配导致返回空结果
```

---

## 8. 结论

pynpi 库是 Verdi 官方提供的功能完整的 Python NPI 绑定，具有强大的信号追踪和分析能力。但由于 **KDB 必须由 Verdi 进程本身加载** 这一架构限制，pynpi 无法从独立 Python 进程直接使用 KDB。

**推荐方案**: 采用方案 A (Tcl 封装器 + JSON 输出)，在 `verdi -batch` 环境中运行增强版 Tcl 脚本，利用 NPI Tcl 命令完成 trace，输出 JSON 供 Python 解析。这样既能绕过 pynpi 的 KDB 加载限制，又能保留 Python pipeline 的数据处理优势。

---

*报告完成*
