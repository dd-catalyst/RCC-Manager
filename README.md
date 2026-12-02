# RCC Manager

**[ParagonX feature-by-feature coverage](docs/paragonx-coverage.md)** · **[Worked case: equal pin resistance, unequal settling](examples/parasitic_review/README.md)** · **[Offline case report](https://github.com/dd-catalyst/RCC-Manager/releases/download/v0.3.0/parasitic-review.html)**

v0.3 新增多接触点电阻、分层耦合预算、分布式传输与阶跃、器件引脚匹配及偏斜灵敏度、提取版本比较、提取质量与拓扑检查。六个入口均支持 JSON 和离线 HTML。公开案例用两只等接入电阻的输入管演示如何从 0.917 ps 偏斜追到一只时钟耦合电容。

Open-source layout parasitic debugging for analog and mixed-signal ICs. Trace a clock glitch or a resistive bottleneck to DSPF elements, measure the drawing in KLayout, try local edits on the distributed RC network, and check a revised netlist against electrical budgets. Linux CLI, structured JSON for agents, and offline HTML for design reviews.

**[Case study · The quieter input that failed matching](examples/clock_lane/README.md)** — Moving a clock route reduces a receiver peak from 99.11 to 9.06 mV but leaves 21.82 fF of differential coupling mismatch. A centred route meets both budgets. Includes three MIT-licensed synthetic GDS/DSPF pairs, the generating model and a one-command review.

![Clock route revisions and their electrical trade-offs](examples/clock_lane/case-study.png)

面向模拟 IC 设计工程师的开源寄生 RC 诊断工具。输入提取器生成的扁平 DSPF，按网络查看对地电容、网间耦合和差分失配，也可以从两个端点的等效电阻追到具体电阻段。结果保留元件名、端点、网表行号以及输入中提供的坐标和注释。

## 跑通一个案例

需要 Python 3.9 或更高版本。在仓库根目录执行：

```sh
python -m pip install .
rcc-manager report examples/input_pair.dspf --net INP --net INN --compare INP INN --between INP M1:G -o reports/input_pair.html
```

用浏览器打开生成的 `reports/input_pair.html`。报告可离线阅读。开发时也可以用 `python -m rcc_manager` 代替已安装的 `rcc-manager`。

**从时钟耦合追到网表。** 合成案例中，两侧对地电容都是 10 fF。CLK 到 INP 的耦合为 15 fF，到 INN 为 3 fF。打开 INP 的电容表，两个时钟电容分别为 12 fF 和 3 fF。先回查第 14 行的 C_PK1，以及端点 INP:via 和 CLK:1 的坐标。INP 与 INN 之间还有 2 fF 互容，比较页将其单列。

**从端点电阻追到布线段。** INP 到 M1:G 有 20 Ω 和 60 Ω 两条并联路径，等效电阻为 15 Ω。单位电流下，12 Ω 的 R_P1 承担 0.75 A，对等效电阻贡献 6.75 Ω，占 45%。按单段阻值排序会优先看到两只 30 Ω 电阻，各自贡献却只有 12.5%。

## 命令

### 从诊断走到改版验收

`rcc-manager eco BEFORE --brief BRIEF --after AFTER --html review.html --json` 以同一接收点和激励比较两版。它在分布式网络中逐个改变入选寄生元件的实际数值，对电阻按耗散贡献初筛，对时钟电容按互容初筛，再依据重新求解的收益指出优先检查的元件。默认单项试减 50%，每类取前三项，可用 `--reduction`、`--top` 调整。使用空的 `limits` 可只分析灵敏度。物理改线的收益以重新提取的 AFTER 网表为准。

版图经验写成了可核查的条件。同层耦合先看并行段长度与间距，跨层耦合复核投影重叠，过孔瓶颈检查切孔阵列、着陆金属和镜像支路。提供层映射、坐标单位和 GDS/OASIS 后，工具可以测量唯一矩形端点的面对边长、间距和落区内的切孔数。复杂多边形或端点歧义会标记为待人工核对。示例命令和全部参数见[公开改版案例](examples/clock_lane/README.md)。

在 Linux 设计服务器上运行 `rcc-manager`，输入文件、数值求解和报告都留在服务器。工程师可通过远程桌面打开离线报告和 KLayout 标记。自动化和 agent 通过相同的 CLI 使用服务器文件路径。SOS 可管理验证库，所有分析命令均可在普通目录使用。

```sh
rcc-manager summary examples/input_pair.dspf --top 10
rcc-manager net examples/input_pair.dspf INP --json
rcc-manager compare examples/input_pair.dspf INP INN
rcc-manager resistance examples/input_pair.dspf INP M1:G
```

前四种分析都支持 `--json` 和 `--top N`。汇总值基于全部元件，行数上限只作用于排名表。`report` 可重复指定 `--net`，也可选择附加一组差分比较及一组电阻探针。支持 `.dspf.gz`。

### Linux 后端与 agent 接口

```sh
rcc-manager backends --json
rcc-manager verify examples --json
rcc-manager layers examples/layer_pair.dspf A B --json
rcc-manager spef examples/mapped_pair.spef --json
rcc-manager report examples/input_pair.dspf --net INP -o reports/inp.html --json
```

`backends` 显示当前环境能找到的软件；`verify` 实际执行四个后端，用合成参考值检查端口电阻、标记坐标读回、两个方向的层对和 SPEF 记录。`--json` 成功时 stdout 输出一个 JSON 对象，`schema_version` 为 1。分析结果包含 `metrics`、`tables`，生成的文件在 `artifacts` 中返回。退出码 0 表示成功，1 表示验证有失败，2 表示参数、输入或后端错误。运行时错误以 JSON 写 stderr，参数用法错误由 argparse 写 stderr。调用方应先检查退出码。

| 后端 | RCC Manager 的调用方式与边界 |
| --- | --- |
| SciPy | `resistance` 求解分布式电阻网，需要两个实际存在且连通的端点。 |
| KLayout Python | `net/resistance --markers` 生成原生标记。`--layout design.gds` 可以从指定 cell 的唯一同名标签补充缺失端点，标记中注明坐标来源。标签位置代表网络端点。 |
| chwa/dspf-parse | `layers FILE VICTIM PARTNER` 调用 Rust 后端。输入需要上游支持的 DSPF 方言及层映射；与 RCC 解析器对照全文件元件数量与所选网对电容，不一致即返回错误。 |
| OpenTimer Parser-SPEF | `spef FILE` 调用 C++ 后端，展开名称映射并列出声明电容、单位和各网的 RC 记录数。跨网镜像记录会分别计数；暂只提供 SPEF 清单。 |

在项目目录放置 `cases.json` 后，`rcc-manager verify 项目目录 --json` 会实际重跑该项目的检查，并返回各项期望值和观测值。输入路径相对于该目录。最小示例：

```json
{"schema_version":1,"cases":[{"name":"port resistance","command":"resistance","file":"layer_pair.dspf","from":"A","to":"A1","expect":{"effective_ohm":15}}]}
```

在有 C++17 编译器和 Cargo 的 Linux 构建机上，使用下面的命令构建可选的两个后端。将可执行文件部署至运行服务器的 PATH。日常运行使用已编译的二进制。

```sh
git clone https://github.com/OpenTimer/Parser-SPEF.git
git -C Parser-SPEF checkout ae991525d6a98aad2369fb13ad94d8c9eea6801f
c++ -std=c++17 -O2 -IParser-SPEF/parser-spef backends/spef.cpp -o rcc-spef
cargo build --release --locked --manifest-path backends/layers/Cargo.toml
install -d "$HOME/.local/bin"
install -m 755 rcc-spef backends/layers/target/release/rcc-dspf-layers "$HOME/.local/bin/"
export PATH="$HOME/.local/bin:$PATH"
```

### 在 KLayout 中回查端点

```sh
python -m pip install ".[markers]"
rcc-manager net examples/input_pair.dspf INP --top 1 --markers reports/inp_caps.lyrdb --cell input_pair --coord-unit um
rcc-manager resistance examples/input_pair.dspf INP M1:G --markers reports/inp_res.lyrdb --cell input_pair --coord-unit um
```

有对应的 GDS/OASIS 时，可用 `rcc-manager locate design.gds reports/inp_caps.lyrdb -o reports/layout.html`。KLayout 在服务器渲染实际图形并叠加编号端点。通过远程桌面的浏览器打开离线 HTML，在 Finding 下拉框切换元件，即可查看局部版图、端点坐标和 DSPF 行号。

在 KLayout 中打开对应版图，在 Marker Browser 载入生成的 `.lyrdb`。每个标记对应排名表的一行，含元件名、DSPF 行号、数值以及有坐标的端点标签。两端都缺坐标的元件会计入跳过数。请根据提取设置指定坐标所在的版图 cell 和原始单位（`um` 或 `nm`），确保该 cell 的原点和方向与提取坐标一致。示例使用合成坐标。

## 如何解释结果

| 输出 | 计算口径 |
| --- | --- |
| ground_fF | 精确端点为 0 或显式 GROUND_NET 参考节点的电容。分布式电源轨子节点保留独立身份。 |
| coupling_fF | 接在该网与其他网之间的物理电容之和。每条网对计一次，每一侧的网络表都显示这份耦合。 |
| internal_fF | 同一逻辑网两个子节点之间的电容，单独汇总。 |
| delta_fF | 左网减右网，按各个外部网络分别计算。按差值绝对值降序。 |
| effective_ohm | 合并零欧短路后，在源节点注入 1 A、汇节点接参考电位，求解该连通分量的稀疏电导方程。其他端口开路。 |
| contribution_ohm | 单段耗散功率除以端口电流平方，即 (I段/I端口)² × R段。所有段的贡献之和等于端口等效电阻。电流和压降按原始 a → b 取符号。 |

耦合值可用于安排排查顺序。判断实际串扰电压或电路性能，需要结合激励、驱动阻抗和瞬态或交流仿真。1 A 是归一化测试电流。坐标沿用提取器原始单位。

## 输入范围

### 时钟耦合诊断

`diagnose` 按时钟角色扫描完整耦合图。具名受扰网分别按互容和负载占比排序，编号内部网另列，避免遗漏高阻小节点。默认筛查条件为互容至少 0.25 fF 且占受扰网提取负载至少 2%，或互容至少 5 fF。三个门槛分别由 `--min-ff`、`--min-pct`、`--large-ff` 控制。分母使用对地电容加所有跨网互容。输出保留最大单个寄生元件的来源，差分检查逐条比较同一个时钟在两侧的暴露程度。

```sh
rcc-manager diagnose examples/input_pair.dspf --roles examples/input_roles.json --json --html clock.html
rcc-manager clock-probe examples/input_pair.dspf CLK INP --driver INP --observe M1:G --edge-ps 20 --swing-v 0.8 --rdrive-ohm 100 --rdrive-ohm 10000 --hold-top 1 --json
```

角色文件接受精确网名。指定 `clocks` 后只扫描列出的时钟。其他可选字段包括 `rails`、`ignore`、`signals`（显式覆盖名称推断）和 `differential_pairs`。缺少设计意图时会按网名推断，匿名时钟和经缓冲重命名的分支需要补充映射。提取后端还可以提供完整的 `rcc.coupling-inventory.v1` JSON，包含 `source`、按网名索引的 `nets`（含 `ground_fF`、`coupling_fF`）以及每个物理网对一条的 `pairs`，行格式为 `[a,b,cc_fF]`，可追加包含 `line` 的元件证据对象。诊断会校验各网 incident coupling 总量。

`clock-probe` 在受扰网真实分布电阻和电容上施加指定的均匀时钟斜坡，在指定位置经驱动电阻接静态参考，观测接收节点。对照实验仅将最大的若干耦合元件的时钟端固定为静止，保持电容负载。输出同一接收点两次峰值及时间步减半的差异。观测窗为五个边沿时长。MOS 器件动态及实际驱动波形需要在晶体管级后仿中验证。

- 读取一个扁平提取块内的 `*|NET`、`*|P/I/S`、`*|GROUND_NET`、数值型 R/C、SPICE 的加号续行，以及元件尾随的提取器注释。标识符按输入大小写匹配。
- 裸电容以 F、裸电阻以 Ω 为单位；支持科学计数和 SPICE 倍率，如 `10f`、`0.02pF`、`3kOhm`、`1meg`。单字母 M 表示毫，MEG 表示兆。解析器以实际 C 元件重新汇总，忽略 NET 标头的声明总量。
- 电容端点可前向引用；其归属须由网名、节点声明或同网电阻确定。两个名称不同的物理电容会分别计入。输入需为每个物理元件一条记录。
- 使用显式 `* Instance Section` 或 `*Instance Section` 分隔有意设计的器件。参数表达式、多子电路、电感、层次展开及波形分析属于后续范围。当前实现逐行读入并在内存保存解析结果，大型设计需要结合实际 DSPF 做内存与性能验证。

## 已有开源项目

| 项目 | 与模拟后仿排查的关系 |
| --- | --- |
| [chwa/dspf-parse](https://github.com/chwa/dspf-parse) | 本次调研中最接近的项目。MIT 许可；文档展示 DSPF 受扰网、耦合来源、金属层对和实验性路径电阻。README 将项目标为早期开发。[分析器文档](https://github.com/chwa/dspf-parse/blob/master/dspf_analyzer.md) |
| [KLayout-PEX](https://iic-jku.github.io/klayout-pex-website/) | 从版图提取寄生，包含耦合电容和分布式 RC，适合作为研究提取流程及后续版图定位的参考。 |
| [OpenSTA](https://github.com/The-OpenROAD-Project/OpenSTA) | 读 SPEF 并进行静态时序分析，可参考其数字时序工作流。 |

**已接入的模块。** 电阻网络使用 SciPy 的并查集合并短路端点并识别连通分量，继续用稀疏求解器解节点电压。可选的 KLayout Python 包负责写入原生标记数据库，桌面 Marker Browser 负责版图浏览。SciPy 使用 BSD-3-Clause，可选 KLayout Python 包标注 GPL-3.0-or-later。[SciPy DisjointSet](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.DisjointSet.html) · [KLayout ReportDatabase](https://www.klayout.de/doc/code/class_ReportDatabase.html) · [KLayout Python 包](https://pypi.org/project/klayout/)

**原生后端。** 层对统计调用 chwa/dspf-parse 的 `get_layer_capacitors`，层号的端点语义需要按提取器确认。SPEF 清单调用 OpenTimer 的 `read` 和 `expand_name`。两者均为 MIT 许可。[DSPF 分析源码](https://github.com/chwa/dspf-parse/blob/7b6915fcc27af6e38077cc6d29beaad677619eae/src/dspf/netlist.rs) · [OpenTimer Parser-SPEF](https://github.com/OpenTimer/Parser-SPEF)

产品参照为 [Diakopto ParagonX](https://diakopto.marsdm.com/paragonX/)。本地验收使用合成网表和可手算电路。

## 开发与协作

解析器在 `rcc_manager/dspf.py`，返回带行号的元件和节点归属。数值分析位于 `analysis.py`，输出可序列化的结果。CLI 与 HTML 渲染分别位于 `cli.py`、`report.py`。可以按模块开分支，通过 PR 协作。GitHub Actions 执行单元测试并生成示例报告。

```sh
python -m unittest discover -s tests -v
```

适合拆分的后续工作包括增加不同提取器的脱敏样本和实现保留源行号的 SPEF 元件级诊断。提交解析器或计算改动时，附一个最小可公开网表与期望数值，便于其他贡献者复现。项目采用 [MIT License](LICENSE)。
