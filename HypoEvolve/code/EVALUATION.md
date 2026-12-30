# HypoEvolve 冻结后的评价与案例复核

搜索仍用 `python -m shared.experiments.run`。以下模块是事后阅卷，不给搜索提供反馈，也不改变已冻结的首选。两个开发癌种的试跑不能当作正式方法排名。

## 候选协议 v2

所有九种方法共用 `prompts.CARD_SCHEMA` 与 `HypoEvolveTask.validate()`。原来的六字段 `submission` 不变；标准候选增加 `candidate_schema_version=2`、`primary_target`、`primary_target_status`、`targets`、`mechanism`、`prediction`、`rationale`、`parents`、`operator`，保留 `claimed_targets` 和 `support`。

`PRIMARY_TARGET` 是模型声称的最重要直接药物靶点。确实不可区分的共同主要靶点写 `MULTI_TARGET`，并在 `TARGETS` 中完整列出；不能确定时写 `UNSPECIFIED`。程序不会从第一项或最高数据库分替模型挑选。主靶点与列表的字面差异只记警告，不直接判无效。原始响应保留在完整事件日志。

交付格式允许无损整理：文本列表连接为机制/预测字符串；`CANCER TYPE` 若恰好等于当前题面给出的癌种全名，可明确转成该题 TCGA 编码，记录原值和转换。其他癌种名称仍拒绝，不做模糊疾病匹配，也不改机制内容。EvoDiverse 的生成操作同时写入候选，历史缺失只从真实 attempt 事件恢复。

内部四维评审若完整给出了 task_fit、mechanistic_coherence、testability、evidence_support，却放在顶层而没有 scores 容器，可原样装入 scores；不补缺项、不改分、不改理由，之后仍执行原来的类型和范围校验。原始响应与调整记录均保留。本次发现该问题时，已有真实运行已经冻结，因此只修复后续行为，不回写历史池子或改写首选。

旧候选没有此字段时，读取器标为 `legacy_missing_primary_target`。旧标准导出遗漏的机制、预测从未修改的 `result.archive` 读取；旧池哈希没有覆盖这些内容，不能倒称已经冻结。评价清单另存来源文件、公开输入及科学文本的哈希，记录这项历史限制，不改旧文件。

## 独立 LLM 评价

从 [evaluator_requests.example.json](../evaluator_requests.example.json) 复制到本地排除的 `HypoEvolve/local/evaluator_requests.private.json`。填具体模型、接口和认证环境变量名；密钥在 `.env`。当前开发搜索模型为 `gpt-5.6-luna`，评价器为 `gpt-6-sol`，默认温度0。中转不支持某设置时停止报告，不自动换模型或参数。

```powershell
conda run -n bioverge python -m HypoEvolve.code.llm_evaluate runs/<pilot>/C003/direct --requests HypoEvolve/local/evaluator_requests.private.json --output-dir runs/<pilot>/C003/direct --scope all --max-calls 2
```

`--max-calls` 含失败与一次格式修复；不是总 Token 上限。默认 `--scope all`；`selected` 只评首选，除非池内只有一个候选，否则不报告完整池最佳。每条假设单独调用，只传公开题面、同题完整冻结文献、科学内容和不带方法信息的评价编号。白名单不会传框架、父代、内部评语、首选标志、数据库靶点表或分数。

评价前检查完成状态、首选哈希和候选池哈希；新版同时检查公开输入哈希。评价后再次检查来源未变化。重复执行只复用同一来源、配置、代码及提示词版本的已保存评价；失败明确保留，不静默重试或补零。

五个机制维度均为0–5整数，并要求具体理由、允许文献 ID 与缺失环节：

| 维度 | 主要判断 |
|---|---|
| D1 drug_target_grounding | 药物对主要靶点的直接作用依据及方向 |
| D2 target_pathway_coherence | 靶点到通路的联系、方向和中间环节 |
| D3 pathway_cancer_relevance | 通路与具体癌种的分子背景和依赖 |
| D4 causal_reasoning_discipline | 因果跳跃、过度断言、替代解释和不确定性 |
| D5 testability_falsifiability | 预测条件、比较组、方向和推翻条件 |

机制均分由程序等权平均 D1–D5。另存 `evidence_support`、`conditional_scientific_value`、`experimental_feasibility`：分别评价支持程度、假设成立后的贡献、实际验证的可行性；不混进机制均分，也不把它们相乘当“真实价值”。完整锚点在生成的量表文件中。

分数类型、范围、字段、理由和文献 ID 均校验。语义上引用了包外文献不会补一个合法引用；失败单独报告。JSON或结构错误最多有一次仅修复格式的机会，原始返回、错误与额外调用全部保留。

已知的无歧义层级嵌套错误由程序展开，不改原始分数、理由、引文或缺失环节，不再调用模型。模型格式修复若有可比较的原始 JSON，必须保留原评分内容；分数或理由被改写则拒绝，不能当作格式修复通过。本批有一次修复模型保留分数但改写理由，最终改用原始响应的确定性展开，并在 audit/evaluator_format_repair_check.json 记录，未增加调用。

每次评价输出：

| 文件 | 用途 |
|---|---|
| `llm_evaluation_manifest.json` | 来源、提示词、请求与代码哈希，脱敏请求配置 |
| `llm_evaluation_prompt.txt` | 完整固定量表与返回协议 |
| `llm_evaluation_calls.jsonl` | 单条盲化输入、原始评分响应、用量、模型、失败及修复 |
| `llm_judgments.jsonl` | 各候选评价状态、逐项分数、理由、引文与缺失环节 |
| `llm_evaluation_summary.json` | 覆盖率、首选、完整池最佳、选择损失、独立评价用量 |

池中有候选未完成时，`pool_complete=false`、完整池 `pool_best=null`；`best_observed` 仅表示已完成部分，不能充当完整池最佳。

## 数据库评价和主要靶点对照

原 DepMap 和 Open Targets 公式、缺失处理、多靶点最大值保持不变。它们评价独立药物靶点资料，而非模型主要靶点或完整机制。取最大值可能偏向靶点多的药物，报告时同时列数量与可用覆盖，不能直接说改用中位数就更正确。

```powershell
conda run -n bioverge python -m HypoEvolve.code.target_alignment runs/<pilot>/C003/direct --crosswalk HypoEvolve/data/evaluation/target_crosswalk.tsv --hgnc HypoEvolve/local/audit-inputs/hgnc_complete_set.txt --output runs/<pilot>/C003/direct/target_alignment.json
```

映射使用标准符号、Ensembl、Entrez、HGNC ID；有 HGNC 文件时才接受其中可溯源的别名。精确标识优先，别名多义记录 ambiguous，不做模糊匹配。分类为 Open Targets MOA、仅 DrugCentral MOA、仅人类相互作用、unmapped、明确通路，以及 MULTI_TARGET/UNSPECIFIED/旧协议缺失状态。共同主要靶点逐个报告。没有映射不等于假设错误；不会生成未经验证的“靶点综合分”。旧 v1 运行必须使用 v1 crosswalk 和评分文件。

如果 MULTI_TARGET 的 TARGETS 混有基因、通路或未识别对象，记录 `primary_set_ambiguous=true`，保留完整条目及逐项匹配，但共同主靶点数量、匹配比例留空，不能把能查到的基因自动升级为主靶点。后续协议可另设共同主靶点列表；本轮固定提示词不在批次中途改变。

## 小规模开发试跑与报告

`mechanism_pilot` 先登记旧运行，再安排 C003、C020 各五种代表方法，逐次检查输出目录与预算。默认读取本地独立的搜索/评价配置；结果不覆盖旧目录。

```powershell
conda run -n bioverge python -m HypoEvolve.code.mechanism_pilot preflight --output-dir runs/<new_pilot>
conda run -n bioverge python -m HypoEvolve.code.mechanism_pilot search --output-dir runs/<new_pilot>
conda run -n bioverge python -m HypoEvolve.code.mechanism_pilot evaluate --output-dir runs/<new_pilot>
conda run -n bioverge python -m HypoEvolve.code.mechanism_pilot report --output-dir runs/<new_pilot>
```

开始真实调用前先读 `audit/budget_preflight.json`。Token 是按历史用量和输入字符数估算的范围，不是承诺。没有真实价格表时 USD 一律 unavailable；代码的 `usage_summary(..., prices=...)` 接受按模型列出的 `input_per_million`、`output_per_million` 和可选 `cached_input_per_million` 明确单价，不猜测缓存价格。实际搜索和评价用量分开统计，模型不报告的用量记缺失。

本机曾出现系统代理对中转 TLS 连接提前断开的情况，同一端点直连正常。明确确认这种原因后，可给上述入口加 `--bypass-system-proxy`，只在当前进程对配置中的中转主机走直连，仍校验证书；不改系统代理或服务地址。失败后恢复必须保留原目录，另存恢复目录及来源记录；复用成功评价时校验原来源、配置和提示词，不把失败评价当低分。搜索失败重跑与失败调用也纳入批次总开销。

后续拿到真实价格表后，可用 `python -m shared.experiments.cost_report <result.json或llm_evaluation_calls.jsonl> --prices <价格文件.json> --output <新成本文件.json>` 重算，无需重新请求模型。价格文件格式为 `{"schema_version":1,"models":{"具体模型ID":{"input_per_million":null,"output_per_million":null}}}`，使用时将 null 换成真实数值，单价单位 USD/百万 Token；缓存单价另填 `cached_input_per_million`。模型别名找不到价格或用量不完整时仍记 unavailable。

`reports/case_dashboard.html` 可直接在浏览器打开，切换运行、点击谱系节点和候选查看全文及评分理由。`case_study.md` 保留实际事件过程；单个 `.mmd` 与汇总 `candidate_lineage.mmd` 可复制到支持 Mermaid 的编辑器。没有日志事件的操作不补写；未选中不自动等于某轮被淘汰。

`evaluation/` 的 `candidate_scores.csv` 保留所有有效候选和分项理由；`method_summary.csv` 分开列首选、池最佳与损失；`target_alignment.csv` 为靶点对照；`cost_summary.csv` 按阶段和角色列用量；`failure_cases.csv` 保留运行、结构化输出、评价与选择问题。文本机制不同不自动等于生物学机制不同，通路和机制的区别需要读原文核对。

## 专家盲评

报告程序从完整候选中按癌种、方法、运行条件、分数及不确定性取样，默认24条；只合并完全相同的科学内容，近似但不确定的重复保留待人工判断。不会为了凑数量制造候选。

交给专家的是 `human_blind_review.tsv`、`human_review_rubric.md` 和 `human_evidence.json`；**不要交 `blind_key.json` 或案例报告**。两位专家各自独立填写一份 TSV；分数0–5，不能判断留空并说明，不用0替代缺失。表中分数和理由栏初始为空，无方法、LLM/数据库分数、首选或谱系。

```powershell
conda run -n bioverge python -m HypoEvolve.code.human_review --key runs/<pilot>/human_review/blind_key.json --ratings expert_a.tsv expert_b.tsv --output runs/<pilot>/human_review/agreement.json
```

有两位独立评分才计算 LLM 与人类均分的主对照；逐项报告 Spearman、MAE、二次加权 Kappa、专家间一致性和差异至少2分的案例。均分保留半分，不四舍五入后算 Kappa；恒定分布导致统计量无定义时返回 null。小样本结果定位探索性分析。没有专家文件时只有 awaiting_human_scores，不会生成评分或一致性结论。

## 离线验证与日志

```powershell
conda run -n bioverge python -m unittest HypoEvolve.code.test_evaluation shared.experiments.test_adapters shared.experiments.test_models CycleResearcher.code.test_workflow EvoDiverse.code.test_search HypoEvolve.code.curation.test_scores shared.retrieval.test_literature
```

先用统一入口 `--fixture` 生成模拟运行，再用评价入口 `--fixture` 验证评价协议。模拟评价器只接受模拟搜索，不能给真实候选写模拟分数。

统一搜索入口新增 `--log-level full|summary`，默认 full。summary 保留候选、谱系、比较、选择、用量与请求/响应哈希，省略每次完整 prompt、输入和 raw response；full 用于导师案例展示。新请求摘要不保存中转地址和认证配置，只记录端点哈希及认证是否配置。旧日志不删除、不强制迁移，原始本地文件仍按本地排除规则管理。
