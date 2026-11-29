# RCC Manager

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

```sh
rcc-manager summary examples/input_pair.dspf --top 10
rcc-manager net examples/input_pair.dspf INP --json
rcc-manager compare examples/input_pair.dspf INP INN
rcc-manager resistance examples/input_pair.dspf INP M1:G
```

前四种分析都支持 `--json` 和 `--top N`。汇总值基于全部元件，行数上限只作用于排名表。`report` 可重复指定 `--net`，也可选择附加一组差分比较及一组电阻探针。支持 `.dspf.gz`。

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

- 读取一个扁平提取块内的 `*|NET`、`*|P/I/S`、`*|GROUND_NET`、数值型 R/C、SPICE 的加号续行，以及元件尾随的提取器注释。标识符按输入大小写匹配。
- 裸电容以 F、裸电阻以 Ω 为单位；支持科学计数和 SPICE 倍率，如 `10f`、`0.02pF`、`3kOhm`、`1meg`。单字母 M 表示毫，MEG 表示兆。解析器以实际 C 元件重新汇总，忽略 NET 标头的声明总量。
- 电容端点可前向引用；其归属须由网名、节点声明或同网电阻确定。两个名称不同的物理电容会分别计入。输入需为每个物理元件一条记录。
- 使用显式 `* Instance Section` 或 `*Instance Section` 分隔有意设计的器件。参数表达式、多子电路、电感、层次展开、SPEF、GDS 叠图及波形分析属于后续范围。大型设计需要结合实际 DSPF 做内存与性能验证；当前实现逐行读入并在内存保存解析结果。

## 已有开源项目

| 项目 | 与模拟后仿排查的关系 |
| --- | --- |
| [chwa/dspf-parse](https://github.com/chwa/dspf-parse) | 本次调研中最接近的项目。MIT 许可；文档展示 DSPF 受扰网、耦合来源、金属层对和实验性路径电阻。README 将项目标为早期开发。[分析器文档](https://github.com/chwa/dspf-parse/blob/master/dspf_analyzer.md) |
| [KLayout-PEX](https://iic-jku.github.io/klayout-pex-website/) | 从版图提取寄生，包含耦合电容和分布式 RC，适合作为研究提取流程及后续版图定位的参考。 |
| [OpenSTA](https://github.com/The-OpenROAD-Project/OpenSTA) | 读 SPEF 并进行静态时序分析，可参考其数字时序工作流。 |

产品参照为 [Diakopto ParagonX](https://diakopto.marsdm.com/paragonX/)。RCC Manager 的解析、计算和报告均在本仓库实现。当前首版的验收依据是合成网表与可手算电路。

## 开发与协作

解析器在 `rcc_manager/dspf.py`，返回带行号的元件和节点归属。数值分析位于 `analysis.py`，输出可序列化的结果。CLI 与 HTML 渲染分别位于 `cli.py`、`report.py`。可以按模块开分支，通过 PR 协作。GitHub Actions 执行单元测试并生成示例报告。

```sh
python -m unittest discover -s tests -v
```

适合拆分的后续工作包括增加不同提取器的脱敏样本、实现 SPEF 的名称映射与镜像耦合去重，以及将坐标映射到 KLayout 标记。提交解析器或计算改动时，附一个最小可公开网表与期望数值，便于其他贡献者复现。项目采用 [MIT License](LICENSE)。
