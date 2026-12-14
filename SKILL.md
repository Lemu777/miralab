---
name: miralab
description: 科研数据五步实验室：收料体检（profile 结构+质量画像）→清洗质控（配置驱动、派生副本、全量台账）→设计定案（分析单位/假设/最小充分方法）→执行分析（前提诊断+敏感性）→复现交付（结果+不确定性+局限）。零依赖标准库脚本，CSV/TSV。硬边界：不改原始数据、不按显著性挑选、关联≠因果、不代写论文。触发词：分析数据、清洗数据、统计检验、回归、科研数据、跑个分析、显著性、数据质量。
display_name: miralab
visibility: public
author: Lemu777
homepage: https://github.com/Lemu777/miralab
repository: https://github.com/Lemu777/miralab
version: 0.1.0
---

# miralab：科研数据五步实验室

**第一性原理**：分析的可信度不来自方法复杂度，来自**每一步可追溯**。画像只提示不决策；清洗只执行显式配置；方法选择服从研究设计；结论区分证据与假设。

## 五步管线

### ① 收料体检
```bash
python3 scripts/profile.py data.csv --json profile.json
```
- 结构：行列数、分隔符、完全重复行、逐列类型推断（int/float/bool/date/text/constant/id_like）。
- 质量：缺失计数+token 分布（NA/空/-/未知/缺失…）、负哨兵值提示（-999/-99/-9999 → **只提示是否当缺失由研究者决定**）、IQR 外点计数（n<4 不适用）、ID 列重复值警告（合并事故信号）、疑似千分位数字提示。
- 常见坑：ID 列勿做统计变量；常数列无信息；ragged 行（列数不齐）直接报错拒绝静默对齐。

### ② 清洗质控
```bash
python3 scripts/clean.py data.csv clean-plan.json cleaned.csv clean-log.json
```
- **永不改源文件**（强制校验，out==源直接拒绝）；输出派生副本+逐步台账（rows_in/out、affected、note）。
- 六个原子操作按序执行：`select`（保列重排）/`rename`/`coerce`（类型解析，失败可 flag/drop/keep）/`missing`（drop_rows/fill:<v>/flag，token 显式指定）/`outlier`（iqr/zscore/values 规则 × drop/flag/clip 动作）/`dedup`（整行或按键，保首现）。
- flag 动作生成 `<col>__flag` 布尔列——**默认 flag 不 drop**：删除是决策，标记是事实；跑敏感性分析时 flag 行进出各算一遍。
- 规则手册见 [references/cleaning.md](references/cleaning.md)。

### ③ 设计定案（先答三问，再选方法）
1. **分析单位**是什么？（人/细胞/批次/地区——单位错则一切标准误错）
2. **研究问题**是描述、关联、比较还是预测？
3. **关键变量的角色**：结局、暴露/分组、协变量、时间零点——不从字段名擅自确定，证据不足列为候选并声明。
方法匹配决策表见 [references/methods.md](references/methods.md)。原则：**最小充分方法**；简单问题不堆模型。

### ④ 执行分析
- 用例工具（pandas/scipy/statsmodels/R 均可，宿主有什么用什么）；本 skill 脚本只覆盖①②。
- 前提诊断先行（正态性/方差齐/独立性/事件数），前提不满足换方法而不是硬跑。
- 敏感性分析：清洗 flag 行进出各跑一遍；关键结论在两种口径下都成立才报告主口径。
- 多重比较：检验族预先声明，校正方法跟着声明走。

### ⑤ 复现交付
- 报告结构（模板 [templates/report.md](templates/report.md)）：结论先行 → 关键数字带区间与样本量 → 不确定性 → 局限与下一步。
- 区分四类陈述：观测数据事实 / 计算结果 / 外部证据 / 假设与判断。
- 可复现包：profile.json + clean-plan.json + clean-log.json + 分析代码 + 环境，**台账-配置-数据三者对得上**才算交付。

## 硬边界
- 不代写论文/综述；不伪造数据；不承诺显著或发表。
- **不按显著性挑选**样本、变量、模型、结局、亚组或图表——挑选即造假。
- 不改写原始数据；一切修正在派生副本且可追溯。
- 不把关联解释为因果；不把群体结果直接推给个体决策。
- 缺信息时按保守口径完成能完成的，用"已确认+条件性+未决影响"表达，不以"请确认后继续"收尾。

## 脚本索引
| 脚本 | 用途 | 退出码 |
|---|---|---|
| [scripts/profile.py](scripts/profile.py) | 只读画像：结构+质量+可疑值提示 | 0 ok / 2 用法或数据错 |
| [scripts/clean.py](scripts/clean.py) | 配置驱动清洗：派生副本+台账，强制不碰源 | 0 ok / 2 用法或配置错 |

可跑样例：[examples/](examples/) —— 30 行临床式数据埋 5 类雷（重复行、哨兵 -999、IQR 外点、missing token、ID 重复），profile 6 条警告全捕获，清洗 30→27 行、源文件 md5 不变。
