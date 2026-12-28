# Tree of Thoughts

已有[面向假设任务的 BFS 树搜索](search.py)。节点存放部分科学提案，每轮提出扩展、评价后保留 beam，末层形成完整候选并逐条评审。扩展数、保留宽度、深度及调用上限随配置保存。[HypoEvolve 适配](adapters/hypoevolve.py) · [运行入口](../../shared/experiments/) · [原论文](https://arxiv.org/abs/2305.10601)

用同样的证据和总预算与独立采样后排名比较。额外报告有多少分支产生了不同的实体关系或候选药物。
