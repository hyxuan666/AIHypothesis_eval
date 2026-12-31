# 修改前现状审计

统一入口已接入 direct、generate_rank、tree_of_thoughts、bioverge、moose_chem、hypoevolve、co_scientist、cycleresearcher、evodiverse 九种方法。

候选包含原始六字段及 mechanism、prediction、targets、support；没有 PRIMARY_TARGET。标准导出缺少 mechanism、prediction 和谱系，这些仍在 result.archive 与 events 中。

DepMap 癌种依赖选择性与 Open Targets 靶点–疾病关联按药物的独立数据库靶点评价，不能验证模型完整机制。多靶点取最大值可能偏向靶点较多药物；缺失分母单独报告。

events 保存请求、响应、候选、比较与选择；candidates 保存标准候选；selection 冻结首选、候选池及哈希；result 保存档案、方法细节、状态、真实用量和耗时。旧池哈希没有覆盖导出中缺失的机制文本，复用时须另记 result 与科学文本来源哈希。

日志统计模型报告的输入、输出和总 Token，以及调用次数、无用量调用与耗时。max_calls 是次数上限，单次输出上限不是总 Token 预算。没有中转定价，USD 为 unavailable。

旧 HypoEvolve/results/mechanism-pilot-20261230/legacy_runs 与 review/ 存在。原盲评材料只覆盖首选，采用旧量表，不覆盖写入新版量表。失败运行保留，不进入冻结完整池最佳质量比较。

本轮采用 gpt-5.6-luna 搜索、gpt-6-sol 事后评价。旧运行是 v1 数据与 gpt-6-luna，新运行是 v2 数据；两种条件分别报告，不混为排名。

旧运行 18 次，完成 13 次；保存候选 86 条，完成运行中的候选 81 条；记录调用 276 次、总 Token 2,579,465。
