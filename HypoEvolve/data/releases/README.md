# 冻结版本

| 版本 | 内容 | 使用方式 |
| --- | --- | --- |
| [v1](v1/manifest.json) | 30 癌种、60 药、1,800 配对，首次真实试跑使用的版本 | `--task-file HypoEvolve/data/releases/v1/tasks.jsonl`；旧评分表不变 |
| [v2](v2/manifest.json) | 19 癌种、60 药、1,140 配对，允许部分靶点覆盖并检查区分度 | 当前默认；评分表位于 `HypoEvolve/local/offline-evaluation/v2/` |

每份存档保存原始内容及摘要值。当前入口和说明见[数据首页](../README.md)，代码见[整理与评分实现](../../code/curation/)。历史 README 内跨目录链接保留原版写法，以当前首页的入口为准。
