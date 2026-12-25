# 癌症药物重定位任务集 · 2026-12-25

本版本冻结 30 个癌种和共用的 60 种美国 FDA 已批准产品成分，供各框架在相同候选空间中各选一药。原论文使用 34 个癌种、61 种药物与 Tavily。本项目按公开任务形式自行选药，并额外筛查已有直接研究。[HypoEvolve 实验与附录](https://arxiv.org/html/2609.15938v1)

## 实验入口

| 文件 | 用途 |
| --- | --- |
| [tasks.jsonl](tasks.jsonl) | 每行一题，含研究目标、癌种、完整药单和论文的六个输出字段。配合事先固定的支持文献交给生成框架 |
| [evidence_refs.jsonl](evidence_refs.jsonl) | 按题固定的文献顺序及标识符。每个癌种使用机制、脆弱性、治疗反应三条查询，各库各取最多 3 篇，按 PMID 合并重合记录 |
| [vocabulary.tsv](vocabulary.tsv) | 保留药物的标准名称、DrugCentral ID、ChEMBL ID、美国批准文号及检索别名。正式输入统一用标准名称 |
| [cancers.tsv](cancers.tsv) | 划分、疾病 ID、细胞模型数和两种 Open Targets 覆盖情况 |
| [audit/pair_screen.tsv](audit/pair_screen.tsv) | 1,800 行组合，每行指向四个实际查询记录 |
| [audit/queries.jsonl](audit/queries.jsonl) · [audit/record_decisions.tsv](audit/record_decisions.tsv) | 实际查询、时间、总数、原始命中标识、服务警告和逐药逐条判读 |
| [evaluation/target_crosswalk.tsv](evaluation/target_crosswalk.tsv) · [evaluation/coverage.tsv](evaluation/coverage.tsv) | 阅卷端使用的靶点、DepMap 原列名和逐对评分可用性 |
| [audit/sources.json](audit/sources.json) · [manifest.json](manifest.json) | 来源、版本、原材料与交付文件的校验值 |

每种方法对每题提交一个首选。取出最终药物后再访问评分目录。开发集为 BRCA、LAML、PAAD、SKCM，中间检查集为 ACC、BLCA、LGG，余下 23 种留作测试。先在癌种内汇总重复运行，再对框架做配对比较。小分子、生物制剂以及只在复方产品中查到的成分均可入选。后者共有 4 种，词表单列标识。

## 如何选药与筛查

1. 核实工作簿确有 30 × 60 个不重复组合。按 DrugCentral 成分 ID 展开人源靶点和复合物亚基，经 HGNC 映射为 Entrez ID，与 26Q3 实测基因列精确比对。放行条件是每条人源相互作用均可映射、与 Open Targets 作用机制靶点有交集，且最终纳入药物的全部 Open Targets 机制靶点也有实测列。评分使用 Open Targets 机制靶点，另保留全部 DrugCentral 人源相互作用供敏感性分析。
2. 逐项核对美国 FDA 产品有效成分和申请号。原表保留 vibegron、eluxadoline、umeclidinium。两种原成分未通过靶点或实体核验，31 种有已确认的直接配对，24 种在本次审核中未获放行。对后者不能推断已有抗癌研究。先保留审核通过的原药，再从满足靶点条件的 FDA 成分中补足。优先审核证据可逐条检查的候选，因此该词表偏向文献较少的药物。[原药去留](audit/workbook_drugs.tsv) · [排除证据例](audit/prior_examples.tsv)
3. 在 PubMed 和 Europe PMC 分别检索每种药的通用名、登记别名、商品名和开发代号，与 30 个癌种词组的并集相交。词组含组织学名称、常用缩写、多个 MeSH 名称和代表性细胞系。一次并集查询覆盖该药的 30 个配对，返回的每条记录都需判断。任一目标癌种有直接治疗研究，整种药退出。实验结果为阴性、与其他药联用、或明确提出该配对的计算重定位研究，均可触发排除。[癌种检索词](../../curation/disease_search_terms.tsv)
4. 额外在 PubMed 以药名出现在标题为条件联查宽泛的肿瘤术语，在 ClinicalTrials.gov 以药物干预和肿瘤疾病检索登记试验。四类检索共保留 240 条查询记录。主检索两库各返回 71 条药物—记录命中，补查分别返回 55 和 15 条。按药物与记录标识合并后，逐条判读 125 项。四篇已知直接配对文献在两库均成功找回。[阳性对照](audit/positive_controls.tsv) · [逐药命中数](audit/screening_counts.tsv)

文献筛查结论限于 **在记录的检索日、字段、别名及来源范围内，未检出明确将该药用于目标癌种抗肿瘤干预的证据**。没有系统检索所有文章全文、补充材料、其他注册平台或新闻。两库收录重叠，且可能后补索引。查询快照用于复核这一历史结论。支持治疗、毒性、诊断、药物相互作用与治疗其他疾病分别记录判定理由。

## 实测覆盖与分析口径

**DepMap 的基因效应矩阵是 26Q3，模型的病理分类来自 26Q1。** 采用已核验摘要值的 26Q3 Chronos 转换矩阵（1,361 个模型、18,434 个基因）。正式队列只接纳两个快照中 ACH 编号相同且组织谱系一致的模型。1,228 个编号重合，1,227 个谱系一致，按冻结规则有 767 个不同模型进入至少一个癌种队列。在这些队列里已逐对检查，1,800 个组合的全部评分靶点都有有限的实测值。该队列可固定使用；如改用官方 26Q3 病理元数据，须另建版本并报告成员差异。ACC 只有一个模型，TGCT 和 THCA 各有三个。[队列规则](../../curation/cohort_rules.tsv) · [DepMap 数据说明](https://depmap.org/portal/data_page/)

沿用论文公开说明，LGG/GBM、COAD/READ、KIRC/KIRP 分别共用一个较宽的 DepMap 队列；这些配对在 DepMap 上无法区分亚型。其他癌种按登记谱系与明确的 OncoTree 组织学编码或原发疾病筛选。对每个靶点计算“全矩阵的 Chronos 中位数减去癌种队列中位数”，在药物机制靶点中取最大值。更负的 Chronos 值表示敲除该基因后生长受损更多。

Open Targets 26.09 按固定疾病 ID 检查。直接关联覆盖 **991/1,800** 对，包含疾病下位概念的关联覆盖 **1,145/1,800** 对。两列独立报告，同一药的多个靶点取有记录的最大关联分。全部 30 个癌种都有可评分候选，但覆盖程度差异大，OV 的下位概念口径也只有 6/60。LGG 使用的低级别胶质瘤疾病项与 TCGA 的 lower-grade glioma 存在范围差异。主比较宜使用完整覆盖的 DepMap 指标，Open Targets 同时报出最终选药的覆盖率、共同可比较癌种数及配对结果。缺记录记为缺失。各方法固定首选后再评分。[Open Targets 26.09](https://blog.opentargets.org/open-targets-platform-26-09-has-been-released/)

## 复核

从仓库根目录运行以下命令。第一条校验交付物和所有配对，第二条重跑两库的主检索。重跑时数据库可能已增补历史记录，使用独立缓存和输出目录。

```powershell
python tasks/hypoevolve/curation/validate_release.py tasks/hypoevolve/datasets/repurposing-2026-12-25
python tasks/hypoevolve/curation/screen_literature.py tasks/hypoevolve/datasets/repurposing-2026-12-25/vocabulary.tsv .local/literature/rescreen --cache .local/literature/rescreen-cache --cutoff 2026-12-25 --limit 500
```

按已经冻结的标识符在本地准备证据，可让所有方法读取相同的每题 JSON。保留实验当时的本地文件，以便重现摘要的具体版本。

```powershell
$release = "tasks/hypoevolve/datasets/repurposing-2026-12-25"
python tasks/hypoevolve/curation/materialize_evidence.py "$release/evidence_refs.jsonl" .local/hypoevolve/evidence-by-task --cache .local/hypoevolve/evidence-by-id-cache
```

离线复算需要 NumPy、已登记的转换矩阵和 26Q1 模型注释。以下命令中的文件由评估者按来源清单取得；若使用 DuckDB，可直接从清单里固定的 Open Targets 分片读取。也可用 `--ot-direct` 与 `--ot-indirect` 指定各自的本地分片目录。评分程序复核模型成员摘要值和逐对靶点数。

```powershell
python tasks/hypoevolve/curation/verify_drugcentral.py $release drug.target.interaction.tsv.gz hgnc_complete_set.txt depmap_chronos.npz
python tasks/hypoevolve/curation/prepare_scores.py $release depmap_chronos.npz Model_26Q1.csv .local/hypoevolve/offline-evaluation/scores.tsv
```

冻结目录分发标识符、覆盖情况和自写判读。原始摘要、矩阵、逐模型数据与个别论文全文按来源许可使用。原始数值留在本地离线评分。[文献检索使用说明](../../../../shared/retrieval/) · [DepMap 项目](https://depmap.org/portal/)
