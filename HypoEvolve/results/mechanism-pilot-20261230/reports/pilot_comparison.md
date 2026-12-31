# 小规模开发试跑

Pool Best 仅在全部有效候选完成 LLM 评价后报告。数据库分和机制分含义不同。
没有价格表，USD unavailable。不同数据和模型条件不合并做方法排名。

| 条件 | 题目 | 方法 | 状态 | 候选数 | LLM覆盖率 | Selected | Pool Best | Loss |
|---|---|---|---|---:|---:|---:|---:|---:|
| legacy_v1_gpt6luna | C003 | bioverge | complete | 2 | 1 | 2.6 | 2.6 | 0 |
| legacy_v1_gpt6luna | C003 | co_scientist | complete | 5 | 1 | 2.6 | 2.6 | 0 |
| legacy_v1_gpt6luna | C003 | cycleresearcher | complete | 3 | 1 | 3 | 3 | 0 |
| legacy_v1_gpt6luna | C003 | direct | complete | 1 | 1 | 2.6 | 2.6 | 0 |
| legacy_v1_gpt6luna | C003 | evodiverse | complete | 12 | 1 | 2.6 | 3.2 | 0.6 |
| legacy_v1_gpt6luna | C003 | generate_rank | failed | 2 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 |
| legacy_v1_gpt6luna | C003 | hypoevolve | complete | 7 | 1 | 2.6 | 3 | 0.4 |
| legacy_v1_gpt6luna | C003 | moose_chem | complete | 22 | 1 | 3 | 3.2 | 0.2 |
| legacy_v1_gpt6luna | C003 | tree_of_thoughts | failed | 1 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 |
| legacy_v1_gpt6luna | C020 | bioverge | complete | 2 | 1 | 2.6 | 2.6 | 0 |
| legacy_v1_gpt6luna | C020 | co_scientist | complete | 5 | 1 | 2.6 | 2.6 | 0 |
| legacy_v1_gpt6luna | C020 | cycleresearcher | failed | 1 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 |
| legacy_v1_gpt6luna | C020 | direct | complete | 1 | 1 | 2.4 | 2.4 | 0 |
| legacy_v1_gpt6luna | C020 | evodiverse | complete | 11 | 1 | 2.8 | 3 | 0.2 |
| legacy_v1_gpt6luna | C020 | generate_rank | complete | 3 | 1 | 2.6 | 2.8 | 0.2 |
| legacy_v1_gpt6luna | C020 | hypoevolve | complete | 7 | 1 | 2.6 | 3 | 0.4 |
| legacy_v1_gpt6luna | C020 | moose_chem | failed | 0 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 |
| legacy_v1_gpt6luna | C020 | tree_of_thoughts | failed | 1 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 |
| new_v2_gpt5.6luna | C003 | direct | complete | 1 | 1 | 2.6 | 2.6 | 0 |
| new_v2_gpt5.6luna | C003 | generate_rank | complete | 3 | 1 | 2.6 | 2.8 | 0.2 |
| new_v2_initial_failure | C003 | bioverge | failed | 0 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 |
| new_v2_initial_failure | C003 | hypoevolve | failed | 0 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 |
| new_v2_initial_failure | C003 | evodiverse | failed | 4 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 | 未完成/不可用 |
| new_v2_gpt5.6luna | C020 | direct | complete | 1 | 1 | 2.6 | 2.6 | 0 |
| new_v2_gpt5.6luna | C020 | generate_rank | complete | 3 | 1 | 2.8 | 2.8 | 0 |
| new_v2_gpt5.6luna | C020 | bioverge | complete | 1 | 1 | 2.6 | 2.6 | 0 |
| new_v2_gpt5.6luna | C020 | hypoevolve | complete | 7 | 1 | 3.2 | 3.2 | 0 |
| new_v2_gpt5.6luna | C020 | evodiverse | complete | 10 | 1 | 3 | 3 | 0 |
| new_v2_gpt5.6luna | C003 | bioverge | complete | 1 | 1 | 2.6 | 2.6 | 0 |
| new_v2_gpt5.6luna | C003 | hypoevolve | complete | 7 | 1 | 3.2 | 3.2 | 0 |
| new_v2_gpt5.6luna | C003 | evodiverse | complete | 7 | 1 | 3 | 3.2 | 0.2 |

靶点匹配是分类与覆盖率，不是额外药效分。数据库多靶点最大值口径保留，可能偏向靶点较多药物。
机制低分及引文支持不足来自独立评价器的判断，仍须逐条阅读理由、引文和原文核对。没有专家分数时不报告人机一致性。