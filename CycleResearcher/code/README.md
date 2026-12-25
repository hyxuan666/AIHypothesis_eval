# 官方代码与复现入口

本机源码位于 `CycleResearcher/code/upstream/`。新机器在主仓库根目录执行以下命令即可恢复本次核对的版本。独立检出在主仓库的本地排除规则中登记。[官方固定版本](https://github.com/zhu-minjun/Researcher/tree/8c1b253092f3f41b3efc414fb189004855bb49f8)

```sh
git clone https://github.com/zhu-minjun/Researcher.git CycleResearcher/code/upstream
git -C CycleResearcher/code/upstream checkout --detach 8c1b253092f3f41b3efc414fb189004855bb49f8
```

| 本机上游文件（相对 `upstream/`） | 用途 |
| --- | --- |
| `ai_researcher/cycle_researcher.py` | `CycleResearcher.generate_paper(topic, references, n=...)` 读取主题和 BibTeX 文献，返回候选列表。默认生成器为 12B，推理使用 vLLM |
| `ai_researcher/utils.py` | 从原始输出提取 `motivation`、`idea`、`Experimental_Setup` 等字段。解析不完整时可能只返回部分字段，适配时要记录缺失 |
| `ai_researcher/cycle_reviewer.py` | `CycleReviewer.evaluate(paper_context)` 单独接收稿件。其提示要求模拟四份审稿意见及综合决定 |
| `Tutorial/tutorial_1.ipynb`、`Tutorial/cycleresearcher_references.bib` | 作者的生成示例和参考文献样例 |

本次取得的是推理源码与上游附带的示例。当前提交里未找到可直接重跑原论文迭代 SimPO 的端到端训练入口。作者的默认 12B 名称当前指向需申请访问的 Original 权重；后续运行时要记录实际权重版本。项目尚未下载权重或运行推理。[生成源码](https://github.com/zhu-minjun/Researcher/blob/8c1b253092f3f41b3efc414fb189004855bb49f8/ai_researcher/cycle_researcher.py) · [评审源码](https://github.com/zhu-minjun/Researcher/blob/8c1b253092f3f41b3efc414fb189004855bb49f8/ai_researcher/cycle_reviewer.py) · [默认 12B 权重说明](https://huggingface.co/WestlakeNLP/CycleResearcher-12B-Original)
