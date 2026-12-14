# miralab

科研数据五步实验室：**每一步可追溯**的分析管线。零依赖（纯 Python 标准库），CSV/TSV。

```
①收料体检 → ②清洗质控 → ③设计定案 → ④执行分析 → ⑤复现交付
 profile.py   clean.py     methods.md    (宿主工具)    report 模板
 (只画像)     (派生副本+台账)  (方法决策表)              (台账闭合)
```

## 两个脚本

| 脚本 | 一句话 | 关键约束 |
|---|---|---|
| [scripts/profile.py](scripts/profile.py) | 只读画像：类型推断、缺失 token、哨兵值提示、IQR 外点、ID 列重复警告 | 只提示不决策；ragged 行拒绝静默对齐 |
| [scripts/clean.py](scripts/clean.py) | 六原子操作（select/rename/coerce/missing/outlier/dedup）配置驱动清洗 | **强制不碰源文件**（out==源 exit 2）；逐步台账；flag 优先于 drop |

## 可跑样例与自测

30 行临床式数据埋 5 类雷（重复行、哨兵 -999、极端外点、missing token、主键重复）：

```bash
bash tests/test_pipeline.sh
# PASS=10 FAIL=0  （含：源文件 md5 不变、台账递推闭合、4 条负向路径）
```

## 文档

- [SKILL.md](SKILL.md)：五步管线与硬边界
- [references/methods.md](references/methods.md)：设计→方法匹配决策表+前提清单+常见误配
- [references/cleaning.md](references/cleaning.md)：缺失/异常/重复的处置语义与台账规范
- [templates/report.md](templates/report.md)：报告骨架（结论先行+敏感性+复现包清单）

## 硬边界

不代写论文；不伪造数据；**不按显著性挑选**任何东西；不改写原始数据；关联≠因果；缺信息按保守口径完成并以"已确认+条件性+未决影响"表达。

## License

MIT
