# 本地构建数据

构建需要原 V1.0.9.1 交付包中 `data/` 目录下的两个文件。

| 文件 | 用途 |
| --- | --- |
| `dataset.json` | 基础负载、评价点、补测矩阵、历史事实和规则 |
| `legacy_cases.json` | 从既有执行配置提取的历史用例 |

通过 `python build.py --data-dir "<原工程包的 data 目录>"` 直接读取原文件，也可以将两个文件放在本目录后运行 `python build.py`。生成的页面会嵌入这两份数据。Git 忽略本目录的本地数据和构建产物 `dist/`。

指标定义以 `src/workflow.js` 的 `METRICS8` 为准。原包的指标字典和 CSV 是辅助导出。
