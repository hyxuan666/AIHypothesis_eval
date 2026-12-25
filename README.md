# 生物医药科学假设生成评测

这个本科毕设要回答一个问题：面对相同题目、证据和预算，哪种生成或筛选机制能让系统最终选出更好的假设？BioVerge 和 HypoEvolve 是两项主测，MOOSE-Chem 用来观察机制迁移到化学任务后的表现。结果用于设计后续生物医药 AI 科学家。

| 工作目录 | 题目与数据 | 框架与实验 |
| --- | --- | --- |
| [BioVerge](BioVerge/) · 主测 | 有向实体对 → 关系和解释。本机原始数据在 `BioVerge/data/`，题表为 `topk_test_set.csv` | [官方代码位置与启动入口](BioVerge/code/) · [首轮对照方案](BioVerge/pilot.md) |
| [HypoEvolve](HypoEvolve/) · 主测 | 给定一个癌种，从 [60 种药物](HypoEvolve/data/vocabulary.tsv) 中选一种。[30 个癌种与划分](HypoEvolve/data/cancers.tsv) · [逐题输入](HypoEvolve/data/tasks.jsonl) | [改编数据与评分说明](HypoEvolve/data/) · [筛查和评分代码](HypoEvolve/code/curation/) · [演化框架复现进度](HypoEvolve/code/) |
| [MOOSE-Chem](MOOSE-Chem/) · 辅测 | 给定研究背景和文献池，重建化学假设。[十题清单](MOOSE-Chem/data/pilot-10.tsv) · [选题规则与数据位置](MOOSE-Chem/data/) | [官方源码位置、三个运行入口与题面导出](MOOSE-Chem/code/) |

## 新工作放哪里

一篇工作占一个顶层目录。该工作的 `data/` 放题目、划分和数据说明，`code/` 放复现与适配代码。上游有公开仓库时独立检出到 `code/upstream/`。要把方法跑在另一套题上时，在**方法自己的目录**添加相应的输入输出适配，所有方法共用出题方的数据和评分规则。等到有实际实验时，再将可复跑的配置放进对应工作的目录。

[直接生成](baselines/direct/)、[生成后排名](baselines/generate_rank/)和[思维树](baselines/tree_of_thoughts/)作为通用对照归入 `baselines/`。[OpenScientist](OpenScientist/)、[Co-Scientist](Co-Scientist/) 和 [Robin](Robin/) 已留有各自的接入说明。多个框架共用的 PubMed 和 Europe PMC 接口集中在 [shared/retrieval](shared/retrieval/)。

[CycleResearcher](CycleResearcher/) 提供通用大模型的假设生成与单条评审入口。生成器可读取空库、本地文献库或冻结证据包，输出主张、机制、原理、论据和预测。两个角色可使用同一基座，供跨框架对照。[运行与配置](CycleResearcher/code/) · [原论文数据](CycleResearcher/data/)

[EvoDiverse](EvoDiverse/) 是假设卡片的双池搜索调度器，可在现有主测题上比较冷池修订、热池探索和有门槛交换。它与 CycleResearcher 共用题面和卡片，记录搜索期间的内部评审分，最终由任务独立阅卷。[运行与消融](EvoDiverse/code/)

## 换机器时

主仓库保存自建任务表、代码、固定的上游提交和获取说明。BioVerge 大数据、上游独立检出、文献缓存与每次运行的原始输出保留在本机。新机器按各工作的代码说明恢复上游。下载前将下列路径按行加入主仓库的 `.git/info/exclude`，避免误提交本地材料。

```gitignore
/BioVerge/code/upstream/
/BioVerge/data/
/BioVerge/.bioverge-download/
/BioVerge/*.pdf
/HypoEvolve/local/
/MOOSE-Chem/code/upstream/
/MOOSE-Chem/data/official/
/MOOSE-Chem/local/
/CycleResearcher/code/upstream/
/EvoDiverse/code/upstream/
/.local/
/runs/
```

项目目标、每项任务的评分口径和跨框架比较约定见 [项目记忆 AGENTS.md](AGENTS.md)。
