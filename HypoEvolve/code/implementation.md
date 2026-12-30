# HypoEvolve 任务的框架实现与提示词适配

这组实现用于比较相同基座、任务信息和固定证据下的搜索机制。它们都有可执行控制流程，但不能整体称作“官方系统完整复现”：任务、工具和部分原系统的模型训练条件已经改变。标签与差异随运行保存。OpenScientist、Robin 按研究计划继续保留为扩展，本次不接入。

## 共用输入与提示词

`task.py` 只投影题面里的公开任务字段，读取药表的名称与标准 ID，并从证据包中取文献 ID、标题和摘要。不会把 `cancers.tsv` 的评分覆盖列、审计结果、药物—靶点映射或外部分数交给模型。

`prompts.py` 从用户本机已存的论文作者 TeX `sections/8_appendix.tex` 转录 HypoEvolve 的生成、比较、组合交叉、out-of-box 变异模板，统一排版后保留其核心文字。[arXiv:2609.15938v1 附录](https://arxiv.org/html/2609.15938v1)

2026-12-29 重新检查后，癌症实验官方代码仍未取得，已知 Git 远端返回不存在。本次按作者公开正文和附录对齐九种方法的指导，版本为 `hypoevolve-author-guidance-v2`。[任务指导清单、角色范围与后续任务步骤](prompt_guidance.md)列出原文、未公开内容和适配区别。

适配时做以下有记录的调整：

1. 将原任务 61 药的约束替换为本项目冻结的完整 60 药词表，保留每题癌种和目标。
2. 官方生成模板的 `preferences`、`articles_with_reasoning` 是占位符，论文未给出完整运行时取值。本项目用论文比较提示词的癌种特异性、靶点证据、可证伪性落实偏好；直接提供冻结标题和摘要，**不额外给 HypoEvolve 一份预先分析好的综述**。
3. 所有角色都收到同一份中性的任务说明、候选定义、完整药表、完整科学比较标准和完整冻结文献。生成身份与返回完整卡片的命令只给生成角色，其他角色按职责取得任务指引与输出契约。各方法保留内部反馈、父代或部分提案等自身搜索状态；已知角色在模型调用前检查输入字段，单条评审不额外获得池别或父代。筛选角色的文献窗口是动作范围，完整证据仍保留在共同上下文中。
4. 六个原生字段 `TITLE/SUMMARY/HYPOTHESIS/RATIONALE/FINAL DRUG/CANCER TYPE` 改为 JSON 键；比较的 `WINNER/CONFIDENCE/REASONING` 改为对应 JSON 值。增加机制、可反驳预测、声称的靶点和可定位引文，供全体方法共用。`CANCER TYPE` 使用 TCGA 代码。
5. 附录只给出组合交叉和 out-of-box 两个进化模板。inspiration crossover 与 drug substitution 按正文机制补写，并明确不是官方逐字提示词。冷热池、启发筛选、六角色演化和各评分维度的任务含义也由同一适配层依据这些来源映射，不补入特定药物、靶点或癌种机制提示，不伪称官方原文。保留现有评分尺度、汇总方式和搜索配置。

“相同信息”不等于取消算法自身的信息流：进化器可以看父代，反思器可以看被评候选，单条评审只看当前一条。新文献和外部分数不会因角色而增加。不同方法的内部评分机制保留原义，F/M/T/E、BioVerge 的新颖性门槛、MOOSE 的四项排序与两两裁决都不是任务外部成绩。

## 实现来源与范围

| 方法与代码 | 核对材料 | 已实现机制与边界 |
| --- | --- | --- |
| [Direct](../../baselines/direct/search.py) | 研究计划的单次基线 | 一次生成，直接冻结 |
| [Generate-Rank](../../baselines/generate_rank/search.py) | 研究计划的同池对照 | K 次独立生成；隐藏生成位置后排序；同时保存第一条与均匀随机分布 |
| [ToT](../../baselines/tree_of_thoughts/search.py) | [官方 `bfs.py`，提交 `8050e67`](https://github.com/princeton-nlp/tree-of-thought-llm/blob/8050e67d0e3a0fddc424d7fa5801538722a4c4cc/src/tot/methods/bfs.py)；[论文](https://arxiv.org/html/2305.10601v2) | 依官方 sample/value/greedy BFS 流程改编；节点先存部分科学提案、逐层评价剪枝，末层生成完整卡。不是用完整候选反复改写冒充部分状态树；当前未做 DFS 或回溯变体 |
| [BioVerge](../../BioVerge/code/search.py) | [官方 `double_agent.py`，提交 `8f28752`](https://github.com/Fuyi-Yang/BioVerge/blob/8f28752451b89fcefb418ba3405b35d0af440069/agents/double_agent.py)；同版 single agent 和角色模板；[论文 §3](https://arxiv.org/html/2511.08866v1) | 生成/评价阶段、固定文献 search/read、观察记录、0–100 自评、新颖性检查、阈值停止与修订。分别提供分离和共享记忆。原生实体图谱、PubTator 关系工具不适用于癌种选药，因此迁移控制流程并替换工具边界；没有运行上游的任意代码执行、vLLM 或 Unix 信号入口 |
| [MOOSE-Chem](../../MOOSE-Chem/code/search.py) | [官方 `HypothesisGenerationEA`，提交 `f8cda98`](https://github.com/ZonglinY/MOOSE-Chem/blob/f8cda98a3bed30b0f0d85fba625e343d688461ab/Method/hypothesis_generation.py)；同版 Screening；[论文 §4.2](https://arxiv.org/html/2410.07076v1) | 窗口筛文献、多个变异分支、反馈后修订、同启发分支重组、跨启发最佳假设重组、四维自评和 beam。后两轮从尚未使用的启发及其独立发展假设中选组合对象。以共享癌种文献替换化学语料；不启用额外自发知识搜索分支或参考答案过滤，平分按稳定顺序裁定；全程已完成分支中自评分最高者为首选 |
| [HypoEvolve](search.py) | 作者 TeX `3_method.tex`、`8_appendix.tex`；[论文](https://arxiv.org/html/2609.15938v1) | 全体无序对比较、平局、Bradley–Terry、初始标度与后续锚定、二元锦标赛、两类交叉和两类变异、强制变异、空操作复制、`μ+λ` 筛选、最终种群最优。默认 `μ=6, λ=6, G=3, pc=.6, pm=.15`。目前仍未取得癌症实验的可下载官方代码；[同名仓库线索](https://github.com/JeffersonChen888/HypoEvolve)的索引描述糖尿病任务，`git ls-remote` 返回不存在，不能当癌症实验实现复用 |
| [Co-Scientist](../../Co-Scientist/code/search.py) | [论文 §3.3](https://arxiv.org/html/2502.18864v1)；[Nature 代码可用性说明](https://www.nature.com/articles/s41586-026-10644-y) | 生成、反思、接近度、Elo 竞赛、六类演化与元评审；监督器分配轮次及调用。接近度、新候选和高排名影响比赛抽取。原工作完整源码依赖内部设施，使用确定性的有界调度替代其分布式监督器，不包含主动网络搜索、完整多轮辩论、湿实验或 Google 内部服务 |
| [CycleResearcher-inspired](../../CycleResearcher/code/search.py) | [固定上游 `8c1b253`](https://github.com/zhu-minjun/Researcher/tree/8c1b253092f3f41b3efc414fb189004855bb49f8)；本仓库已有 `workflow.py` | 复用已有单条评审实现和校验器，独立生成 K 条，逐条盲评并选优。按研究计划保持通用基座版本，不加载作者训练权重，也不把推理循环称作 SimPO 训练复现 |
| [EvoDiverse-inspired](../../EvoDiverse/code/controlled.py) | [固定上游 `cab004f`](https://github.com/zoom-wang112358/EvoDiverse/tree/cab004f32a71f129f189eaa3b745187d8435ea2e)；本仓库已有 `Search` | 直接复用已有冷热池、能量抽样、精英保留、重启和带门槛交换实现，注入新任务校验和提示词；生成调用显式带操作名以绑定相应的任务指引，单条裁判不接收该状态。逐条引文核对和全档案选优保留。仍是结构化假设改编版，不宣称经典平行回火的平稳分布保证 |

BioVerge、MOOSE-Chem 的上游入口把任务字段、文件格式、全局模型客户端和运行环境绑在一起。本次读取固定版本后迁移其控制流程，保留独立检出的上游供对照，没有直接导入这些有副作用的完整入口。已有 CycleResearcher 评审和 EvoDiverse 搜索则直接复用，新增依赖注入点保持旧入口兼容。这一区别需要在论文的方法表中保留。

## HypoEvolve 中论文没有完全指定的细节

Bradley–Terry 使用标准 MM 迭代，平局各计半胜。完全胜负分离时无正则解会发散，因此每对加入对称 `bt_prior=0.5` 伪比较，迭代容差为 `1e-10`，最多 10,000 次；该平滑不是论文报告过的具体估计器设置。初始“spread=60”在本实现中定义为最大值减最小值，均值置 50；全平局时固定缩放为 1。后续沿用同一缩放，用上一代保留成员的平均分差确定偏移。原文未把 spread 的统计定义和求解器写明，正式实验前应固定并报告此约定。

锦标赛均匀抽两个不同候选，优者胜出，平分均匀随机；第二父代用相同分布条件于不等于第一父代来抽样，等价于论文的拒绝重抽，也避免无界循环。要求种群至少 3；不能对两个严格排名候选反复抽取“不同胜者”。每个空操作复制都获得新 ID。交叉后还要变异时，交叉产物保留在档案中作为中间版本，只有最后产物计入该代 `λ` 个子代。

比较顺序打乱并记录映射。未实施双向重复比较；这会额外花费调用，应作为正式配置选项独立比较，不能混入当前成本。

## 验收与下一步

[统一运行说明](../../shared/experiments/README.md)给出环境、真实模型调用、冻结后评分和测试命令。离线模拟覆盖 `C003/BRCA`、`C020/PAAD` 的 18 个方法—题目组合，不使用隐藏分数选候选。所有模拟结果只在本地 `runs/` 保存。

`hypoevolve-author-guidance-v2` 已通过 44 项回归检查及上述 18 个离线模拟组合。另检查了 350 次实际构造的模拟请求：同题九种方法的共同提示词摘要值一致，题面与证据一致；单条评审仅含本题、证据和当前候选。该检查验证信息分配与协议，不代表真实模型已完成语义操作或得到科学成绩。

2026-12-29 已用中转站 `gpt-6-luna`、Responses 和 `smoke.json` 在 C003/BRCA、C020/PAAD 各跑九种方法一次，26 个角色共享请求设置。18 次运行中 13 次完整完成、5 次因输出/评审合同校验中断，共 276 次调用；首选与候选池冻结后才离线评分。本机阅读报告在 `runs/hypoevolve-live-pilot-20261229/review/`，原始失败同样保留。该批次使用 `exact-quote-title-first-v1` 引用格式补充，不提供额外科学事实。

正式实验的主模型和预算仍需作者冻结。`method_defaults.json` 与本次 smoke 配置体现不同搜索规模，不是等成本成绩表。先核对结构化输出、无引用时的证据评分、动作范围和人工证据判断，再扩大规模。此次小样本不构成方法胜负结论。
