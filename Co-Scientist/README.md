# Co-Scientist 机制复现

原工作说明完整源码依赖内部基础设施。本目录已有[有界的六角色机制实现](code/search.py)：生成、反思、接近度、Elo 两两竞争、演化和元评审，由确定性的监督器分配轮次。HypoEvolve 的输入输出通过[独立适配层](code/adapters/hypoevolve.py)接入，角色共享任务事实和冻结文献。[统一运行说明](../shared/experiments/) · [实现范围与差异](../HypoEvolve/code/implementation.md) · [论文与代码可用性说明](https://www.nature.com/articles/s41586-026-10644-y)

实验标签为 `Co-Scientist/six-role-mechanism-v1`；不称为 Google 完整官方系统复现。配置 `evolve=false` 可在相同初始候选和 seed 下关闭进化作对照。完整分布式调度、主动网络检索、多轮辩论及内部服务不在该固定证据实现中。
