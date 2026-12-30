# 任务集构建与复核

当前默认冻结集为 [`../../data/`](../../data/) 中的 v2：19 癌种、60 药、1,140 配对。原 30 癌种、60 药完整保留在 [`../../data/releases/v1/`](../../data/releases/v1/)，原始试跑不覆盖。生成器不调用本目录的候选评分工具。

`candidate_space.py` 从已登记的 DrugCentral、FDA、Open Targets、HGNC 和 DepMap 快照构建可审查候选空间；它输出批准成分匹配、逐药靶点覆盖、未通过原因和逐癌种分数。进入这个空间只代表可计算，不能当作已经通过既有研究筛查。

新版按作者要求允许部分靶点覆盖：至少一个机制靶点有可计算的 DepMap 数据，缺测靶点不参与该指标；记录总机制靶点数、实际参与数和缺失名单。Open Targets 按自身可用记录计算，不用零替代缺失。旧版要求全部靶点覆盖的冻结记录继续保留。

```powershell
python HypoEvolve/code/curation/candidate_space.py HypoEvolve/local/audit-inputs HypoEvolve/data/releases/v1 HypoEvolve/local/curation-v2/expanded
python HypoEvolve/code/curation/screen_literature.py QUEUE.tsv OUTPUT --cache CACHE --cutoff 2026-12-25 --limit 1000
python HypoEvolve/code/curation/screen_supplementary.py QUEUE.tsv OUTPUT --cache CACHE --cutoff 2026-12-25 --reuse HypoEvolve/local
```

两库主检索、宽泛肿瘤标题补查和癌症试验登记都使用缓存与限速。查询返回量达到上限、服务失败或尚未完成时，不能宣称未检出既有研究。登记查询的旧结果仅在别名覆盖、日期、疾病范围及完整性匹配时复用。原始返回、摘要和临时人工审查材料放在本地排除目录。

本轮按外部指标检查任务区分度，属于使用评分信息构建的独立任务版本。发布材料保留选题规则、筛查漏斗、排除依据、指标分母和局限；不能把它与原始不看分数选药的版本混为同一实验条件，也不能把可计算高分当成药物疗效。

`freeze_challenge.py` 用固定的 [`curation_v2.json`](../../configs/curation_v2.json)、v1 父版本、已核清的逐条判读与原始快照生成新版本；拒绝覆盖已有冻结目录。父版本摘要值被固定，不能误传当前 v2。当本地原始材料齐备时，可写到新的输出目录复核：

```powershell
conda run -n bioverge python HypoEvolve/code/curation/freeze_challenge.py HypoEvolve/data/releases/v1 HypoEvolve/local/audit-inputs HypoEvolve/local/curation-v2 HypoEvolve/configs/curation_v2.json HypoEvolve/local/curation-v2/rebuild-check HypoEvolve/local/offline-evaluation/v2/rebuild-check.tsv
```

`prepare_scores.py` 在部分覆盖条件下逐靶点记录缺测和实际模型数；v1 的完整数据仍按原 float32 差值计算，全部 1,800 对已验证数值不变。回归入口为 `conda run -n bioverge python -m unittest HypoEvolve.code.curation.test_scores`。
