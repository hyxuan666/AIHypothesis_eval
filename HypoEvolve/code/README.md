# HypoEvolve 复现记录

已新增[独立遗传搜索控制器](search.py)、[任务输入输出](task.py)、[官方提示词骨干](prompts.py)和[冻结后阅卷](evaluate.py)。九种方法通过 `python -m shared.experiments.run` 共用这份癌种任务适配，现有数据整理代码仍在 `curation/`。

[直接运行与环境说明](../../shared/experiments/README.md) · [逐方法来源与复现差异](implementation.md) · [开发小配置](../configs/smoke.json) · [各方法默认配置](../configs/method_defaults.json)

[curation/](curation/) 已有本项目的癌种映射、文献筛查、输入准备和离线评分程序。[冻结版本说明](../data/)列出可执行命令。演化搜索与数据整理分开维护。

[候选协议、独立 LLM 评价、靶点对照与案例复核](EVALUATION.md)说明新版主要靶点字段、冻结核验、全候选评价、专家盲评和真实谱系报告的入口。该评价器独立于搜索，不把事后分数反馈给框架。

目标版本是 Liu 等的 arXiv:2609.15938v1。实验为 34 个癌种的药物重定位。论文给出比较式评分、父代选择、交叉、变异和保留下一代的规则，搜索结束后再用外部数据评分。[论文与附录](https://arxiv.org/html/2609.15938v1)

## 来源核对（2026-12-24）

| 材料 | 本次核对结果 |
| --- | --- |
| 论文 PDF 和投稿源包 | 已取得 v1。源包中的 `sections/3_method.tex` 描述搜索方法，`4_exp.tex` 描述任务与指标，`8_appendix.tex` 有算法和提示词，`8_statistical_details.tex` 有评分与统计细节。上述文件均位于 `sections/` 下。[PDF](https://arxiv.org/pdf/2609.15938v1) · [作者投稿源包](https://arxiv.org/src/2609.15938v1) |
| 作者相关 GitHub 地址 | 索引中的 README 描述 2 型糖尿病靶点发现。对该地址和 README 里的旧名 `DSC180A-Capstone` 查询 Git 远端均返回 Repository not found。癌种实验对应的可下载代码版本尚待确认。[仓库线索](https://github.com/JeffersonChen888/HypoEvolve) · [通讯作者论文列表](https://zhenwang9102.github.io/page_pubs.html) |
| 论文实验代码与数据 | 投稿源包包含论文、图和排版文件。仍需核对癌种运行入口、药物与靶点映射、外部数据版本及按题划分，才能报告代码级复现。 |

## 第一组可做的对照

1. 按[任务说明](../data/)先统一药物词表、输入证据和离线评分，再跑直接生成与生成后排名。用同一组已知候选核查两个外部评分的计算方向和缺失处理。
2. 如依据论文实现，标注“按论文重实现”并记录差异。论文主设置每代保留 6 个候选、生成 6 个子代、演化 3 代。先用小样本验证每代数量、父子关系和选择记录，再扩大规模。[方法和实验设置](https://arxiv.org/html/2609.15938v1)
3. 固定初始候选、模型和调用上限，比较“只重排”“随机选父代”“按比较分选父代”。逐题保存初始池、最终池和最终首选，检查进化究竟改善了候选池还是首选结果。
