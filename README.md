# 生物医药科学假设生成评测

这个本科毕设要回答一个问题：面对相同题目、证据和预算，哪种生成或筛选机制能让系统最终选出更好的假设？BioVerge 和 HypoEvolve 是两项主测，MOOSE-Chem 用来观察机制迁移到化学任务后的表现。结果用于设计后续生物医药 AI 科学家。

**填写模型与启动一题：[模型配置说明](MODEL_CONFIGURATION.md)。** 各任务根目录的 `model_requests.json` 放模型、接口和角色覆盖，密钥填本地 `.env`。当前 HypoEvolve 的九种方法可先做不消耗 API 的 `--check`，再运行开发癌种。

仓库中的请求文件是公共模板；实际服务地址与私有请求头映射放 `HypoEvolve/local/model_requests.private.json`，运行时通过 `--requests` 指定。该本地副本、`.env` 和原始日志不提交。

当前 HypoEvolve 开发增加了[主要靶点协议、独立 LLM 评价与候选案例展示](HypoEvolve/code/EVALUATION.md)。数据库分数继续保留，机制评价在候选池冻结后单独运行；专家表空白等待真实评分。新试跑使用 `gpt-5.6-luna`，独立评价使用 `gpt-6-sol`，两个模型的成本分开记录。

**最新公开进展：[2026-12-30 开发试跑结果、图表、候选与脱敏日志](HypoEvolve/results/mechanism-pilot-20261230/README.md)。** 两个开发癌种、五种代表方法已完成 10 次完整新运行，41 条新候选全部独立评价；旧 v1 对照分开展示。这是开发案例，不是正式方法排名。

[毕设研究计划原文](毕设假设生成研究计划.md)给出研究范围、比较对象和时间安排。本项目评到“提出候选并锁定一个首选”为止。三项任务各用自己的外部指标，分别报告结果。

| 工作目录 | 题目与数据 | 框架与实验 |
| --- | --- | --- |
| [BioVerge](BioVerge/) · 主测 | 有向实体对 → 关系和解释。本机原始数据在 `BioVerge/data/`，题表为 `topk_test_set.csv` | [官方代码位置与启动入口](BioVerge/code/) · [首轮对照方案](BioVerge/pilot.md) |
| [HypoEvolve](HypoEvolve/) · 主测 | 给定一个癌种，从 [60 种药物](HypoEvolve/data/vocabulary.tsv) 中选一种。[v2 的 19 个癌种与划分](HypoEvolve/data/cancers.tsv) · [逐题输入](HypoEvolve/data/tasks.jsonl) | [改编数据与评分说明](HypoEvolve/data/) · [筛查和评分代码](HypoEvolve/code/curation/) · [演化框架复现进度](HypoEvolve/code/) |
| [MOOSE-Chem](MOOSE-Chem/) · 辅测 | 给定研究背景和文献池，重建化学假设。[十题清单](MOOSE-Chem/data/pilot-10.tsv) · [选题规则与数据位置](MOOSE-Chem/data/) | [官方源码位置、三个运行入口与题面导出](MOOSE-Chem/code/) |

## 接下来先开发什么

**当前先接好框架和 HypoEvolve 适配，再在一两个开发癌种上试跑。** 九种方法已有统一入口，搜索机制与任务输入输出分开；各角色共用癌种、60 药、冻结证据和任务判定标准。优先使用 `C003/BRCA`、`C020/PAAD`，先检查真实模型输出，再冻结正式预算。同池“第一条与排序首选”仍是首组对照。[运行说明](shared/experiments/) · [实现来源与提示词差异](HypoEvolve/code/implementation.md) · [BioVerge 开发题方案](BioVerge/pilot.md)

| 计划阶段 | 开发工作与验收 |
| --- | --- |
| 第 1 周 · 核对入口 | 各取一题验证 BioVerge、MOOSE-Chem 官方输入、输出和评分链路。以开发癌种验证 HypoEvolve 自建任务与离线阅卷，另行核实作者的癌种实验实现。记录能独立运行的组件、工具条件与接入范围 |
| 第 2–3 周 · 接适配和基线 | 接通 Direct、Generate-Rank 和公共运行记录，再接树搜索、生成后单条评审和双池搜索。系统组接 BioVerge 自评修订与 MOOSE-Chem 启发组合，按计划推进 HypoEvolve、Co-Scientist 机制复现。用约 10 道开发题走查，至少 4 种方法能从题面生成候选、保存首选并离线重算外部分数。冻结题面、划分和日志格式 |
| 第 4 周 · 校准并冻结实验 | 在开发题比较闭卷、固定证据单次生成、相同证据下的完整框架。校准内部裁判、人工盲评量表和预算。先确定主要比较、提示词、失败与缺失处理，再锁定测试配置 |
| 第 5–6 周 · 主实验 | 按冻结配置，每题每方法计划重复 3 次。两项主测分别报告首选成绩、池内最好成绩、实际成本与失败。MOOSE-Chem 固定十题单列。BioVerge 留出规模及是否在预算不足时预抽子集，须在查看正式成绩前确定 |
| 第 7–8 周 · 人工与统计 | 计划抽 15–20 题盲评证据支持、可检验性和新颖性，并分析选错、重复、引文不支持等案例。同题重复先汇总，BioVerge 按 PMID、HypoEvolve 按癌种做配对统计，报告 95% 区间、实际分母和多重比较处理 |
| 第 9–10 周及以后 | 对主要机制做单因素消融。模型强弱敏感性、训练截止后小样本按资源选做。第 11 周起整理“机制—效果—成本”表、论文和可复现配置，再据结果决定自研组件 |

**两层比较分别出表。** 系统级保留各系统的角色和决策流程，记录上游版本与适配差异。机制级复用题面、卡片、基座、证据和预算，比较直接生成、同池排序、树搜索、CycleResearcher 式单条评审、EvoDiverse 双池搜索。等成本对照允许简单方法在同一预算内追加独立采样。原框架主动检索与计划中的通用检索智能体对照共用冻结语料和查询额度，结果与固定证据包实验分列。PubMed 和 Europe PMC 用于预先准备快照。[共用检索入口](shared/retrieval/)

**当前进度。** HypoEvolve 的九种方法已有可执行适配、批量入口、首选冻结和独立离线阅卷。乳腺癌与胰腺癌已在 v1 上完成一轮真实小规模试跑；[输出阅读与人工核对说明](shared/experiments/README.md#怎么阅读输出和人工核对)。机制字段格式、无引用计分和 MOOSE 筛选范围已有温和修复。当前默认题库为 [v2 的 19 癌种、60 药](HypoEvolve/data/README.md)，构建时检查了外部指标的区分度，允许部分靶点覆盖；原 30 癌种 v1 及旧试跑不覆盖、不混报。v2 已完成两道开发题、五种代表方法的真实试跑，候选、机制评价、失败恢复和用量见[公开结果](HypoEvolve/results/mechanism-pilot-20261230/README.md)，仍不足以形成正式方法排名。BioVerge 官方数据、MOOSE-Chem 十题清单继续保留；完整官方系统、受控适配和论文重实现按各自标签区分。

主模型、每题预算、盲评人手和最终测试规模仍待确定。数字化预算可先用开发题的实测用量估算；计划中的可选扩展不占第一轮开发名额。

## 仓库组织与框架入口

一篇工作占一个顶层目录。该工作的 `data/` 放题目、划分和数据说明，`code/` 放复现与适配代码。上游有公开仓库时独立检出到 `code/upstream/`。要把方法跑在另一套题上时，在**方法自己的目录**添加相应的输入输出适配，所有方法共用出题方的数据和评分规则。等到有实际实验时，再将可复跑的配置放进对应工作的目录。

[直接生成](baselines/direct/)、[生成后排名](baselines/generate_rank/)和[思维树](baselines/tree_of_thoughts/)归入 `baselines/`。[Co-Scientist](Co-Scientist/) 已提供生成、反思、接近度、两两竞争、演化与元评审的有界机制实现，复现范围单独记录。[OpenScientist](OpenScientist/) 与 [Robin](Robin/) 属于可选扩展，先保留案例与接入资料。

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
.env
.env.*
!.env.example
```

项目目标、每项任务的评分口径和跨框架比较约定见 [项目记忆 AGENTS.md](AGENTS.md)。
