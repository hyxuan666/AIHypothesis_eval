# 癌症药物重定位任务集 · v2

当前默认版本为 **19 个癌种、60 种共用药物、1,140 个配对**。保留 v1 的 53 种药，补入 7 种经过独立筛查的 FDA 已批准产品成分。原 30 癌种、60 药版本和首次试跑完整保留在 [v1](releases/v1/manifest.json)；新旧版本分开报告。

这次构建专门检查“每个癌种有没有值得选的药”。先核对批准、身份和可评分靶点，再补查既有研究；在可核清的候选中比较外部得分、区分度及跨癌种差异。工作阈值为 DepMap 选择性不低于 0.10，或 Open Targets direct 不低于 0.20。19 题均至少有一个达到阈值的候选，16 题至少两个。这些是任务构建阈值，不是药物疗效标准。[固定规则](audit/selection_protocol.json) · [筛选漏斗](audit/construction_funnel.tsv)

## 数据与输入

| 文件 | 用途 |
| --- | --- |
| [tasks.jsonl](tasks.jsonl) | 模型可见的题面、癌种、完整药表和六字段输出要求 |
| [vocabulary.tsv](vocabulary.tsv) | 标准名称、DrugCentral/ChEMBL ID、FDA 产品和别名 |
| [cancers.tsv](cancers.tsv) | 19 癌种、4/1/14 的开发/中检/留出划分及细胞模型数量 |
| [evidence_refs.jsonl](evidence_refs.jsonl) | 沿用 v1 对应癌种的机制、脆弱性、治疗反应三组固定查询；没有加入按高分靶点反查的提示 |
| [audit/queries.jsonl](audit/queries.jsonl) · [audit/record_decisions.tsv](audit/record_decisions.tsv) | 实际查询、来源、日期、完整命中及逐条判读 |
| [evaluation/target_crosswalk.tsv](evaluation/target_crosswalk.tsv) · [evaluation/coverage.tsv](evaluation/coverage.tsv) | 阅卷端靶点、逐对实际评分分母与缺失；不进入生成输入 |

开发题仍为 BRCA、LAML、PAAD、SKCM，中间检查保留 BLCA，其他 14 题用于锁定框架设置后的比较。构建者查看过全部入选题的外部分数，因此这里的“留出”只表示不再据这些题调框架参数，不表示选题阶段未见评分。

## 药物与癌种怎样筛

从已登记的 DrugCentral、FDA、HGNC、Open Targets 与 DepMap 快照核对 2,440 个批准成分名称，得到 558 种可进入后续审查的候选。针对 184 种重点候选补齐两库联合查询、宽泛肿瘤标题查询与 ClinicalTrials.gov；178 种四类查询完整，完整检索不等于文献放行。最终新增的七种药共有 36 条独立的药物—记录判读，连同保留药共 145 条。[新增药批准与检查](audit/new_drug_checks.tsv)

既有研究标准保持：任一保留癌种已有明确药物抗肿瘤干预，整种药不进入该共用药表；阴性、联用及明确提出配对的计算重定位均计入。支持治疗、合并症、良性病变与其他组织学癌种分别记录，不能只因同时出现药名和癌症名就判为抗癌研究。别名检索也覆盖已知前药的活性成分，避免换命名放行已有研究。[被排除的高分候选及证据](audit/rejected_high_score_candidates.tsv)

至少 8 个实测模型的癌种进入本轮主集合。ACC、PRAD、TGCT、THCA、UCS 因模型少暂不进入；KIRP、LGG、READ 与保留题共用同一 DepMap 队列，避免重复计数；CHOL、MESO、OV 在当前核清候选中未达到工作阈值。全部历史题仍可从 v1 读取。[癌种取舍](audit/removed_v1_cancers.tsv) · [药物替换](audit/removed_v1_drugs.tsv)

筛查截止仍为 2026-12-25，查询日期另行记录，完整且查询条件相同的缓存直接复用。结论限于记录的来源、别名、日期和标题/摘要/登记信息；部分章节另作全文核查，未系统审查全部论文全文及所有数据库，不能称“绝对没有相关研究”。

## 评分与部分靶点覆盖

每种药至少一个机制靶点可计算，不再要求全部靶点齐全。对每个靶点，以有限的实测值计算全矩阵和癌种队列的 Chronos 中位数，取“全矩阵中位数减癌种中位数”，再在可用机制靶点中取最大值。无实测列或无有效值的靶点跳过，记录总靶点数、使用数、缺失列表和实际模型数，不补零。mavacamten 的七个机制靶点中有六个进入 DepMap 计算。

DepMap 26Q3 矩阵、26Q1 病理注释及癌种队列沿用 v1。GBM、COAD、KIRC 仍以较宽队列作为代理，不能解释为已证明亚型特异疗效。全部 1,140 对有 DepMap 分数；Open Targets 26.09 direct 覆盖 **777/1,140**，indirect 覆盖 **865/1,140**，两项分别报告。Open Targets 使用自身有记录的机制靶点，缺记录为缺失。

原始数值、逐靶点复算与对比图保留在本地。v2 阅卷表为 `HypoEvolve/local/offline-evaluation/v2/verified_scores.tsv`，旧表 `HypoEvolve/local/offline-evaluation/verified_scores.tsv` 继续只对应 v1。两个指标衡量靶点证据，不证明药物能够到达相应组织、作用方向正确或已有临床疗效。

## 实验解释与复核

本版使用外部评分构建了较有区分度的题目，是独立的富集任务条件；不能把结论直接推广到全部 FDA 药物、全部癌种，也不与 v1 混成同一成绩表。生成器仍不读取靶点映射、覆盖或分数，全部首选锁定后才阅卷。框架成绩尚需新的真实运行；任务空间上限、随机均值和恒定药物对照都不是框架成绩。

```powershell
python HypoEvolve/code/curation/validate_release.py HypoEvolve/data
conda run -n bioverge python HypoEvolve/code/curation/verify_drugcentral.py HypoEvolve/data HypoEvolve/local/audit-inputs/drug.target.interaction.tsv.gz HypoEvolve/local/audit-inputs/hgnc_complete_set.txt HypoEvolve/local/audit-inputs/depmap_chronos.npz
conda run -n bioverge python HypoEvolve/code/curation/prepare_scores.py HypoEvolve/data HypoEvolve/local/audit-inputs/depmap_chronos.npz HypoEvolve/local/audit-inputs/Model_hf.csv HypoEvolve/local/offline-evaluation/v2/recomputed_scores.tsv --ot-direct HypoEvolve/local/audit-inputs/ot-associations/association_overall_direct.json --ot-indirect HypoEvolve/local/audit-inputs/ot-associations/association_overall_indirect.json
```

新机器先按 [整理与物化工具](../code/curation/)准备记录的原始快照和固定证据。复用旧版时传 `--task-file HypoEvolve/data/releases/v1/tasks.jsonl`，适配器会读取同目录药表；阅卷也必须选择对应 v1 的评分文件。
