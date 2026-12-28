# 通用大模型生成器与评审器

HypoEvolve 的新一轮对照使用[独立搜索入口](search.py)与[任务适配](adapters/hypoevolve.py)，共享 HypoEvolve 官方提示词的任务骨干、完整药表和冻结证据，并复用下述单条评审实现。[统一批量运行](../../shared/experiments/) · [适配差异](../../HypoEvolve/code/implementation.md)。以下旧入口继续兼容，但其旧提示词配置不与新适配版混为同一实验。

从仓库根目录启动，只用 Python 3.10+ 标准库。两个角色都走兼容 OpenAI Chat Completions 的接口，需要服务支持 JSON 对象输出和 `max_completion_tokens`。`--model` 或 `CYCLE_MODEL` 指定已开通的模型，`OPENAI_API_KEY` 使用对应服务的密钥。其他兼容服务通过 `OPENAI_BASE_URL` 指定含 API 版本的根地址。两个角色可以分别传 `--model`，不加载官方权重。

## 生成和评审一条假设

以下 PowerShell 示例运行 HypoEvolve 开发题 C003（乳腺癌），每条命令各调用一次模型。输出保存在本机的 `runs/`。

```powershell
$env:CYCLE_MODEL = "换成你的模型名称"
python -m CycleResearcher.code.run generate --task hypoevolve --id C003 --output runs/cycle/C003-idea.json
python -m CycleResearcher.code.run review runs/cycle/C003-idea.json --output runs/cycle/C003-review.json
```

| 入口 | 输入 | 输出 |
| --- | --- | --- |
| `generate` | 公开题面及检索结果。BioVerge 用 `--task bioverge --id BV-0001`，编号从原始题表第 1 条数据行起算，按原顺序保留实体方向；HypoEvolve 用冻结题号和 60 药词表 | `idea` 包含 `title`、核心主张 `idea`、`mechanism`、`principle`、`rationale`、可证伪的 `prediction`、选中的 `choice` 及 `support`。每条论据有来源 ID、所支持的前提和原文短摘。另存任务要求的 `submission`、原始可见证据与候选 ID |
| `review` | 一次一条想法、题面和同一份证据。读取生成文件时自动复用其中的证据快照，生成方模型名和已有评分对评审隐藏 | 任务契合度、机制连贯性、可检验性和证据支持度四项各 0–4 分，附逐项理由、优点、主要不足与建议的核验方式。均分只计可评价项。记录候选 ID、模型、耗时及接口返回的 token 用量 |

想评自己写的一句话，可保存为 UTF-8 的 `idea.txt`，运行 `python -m CycleResearcher.code.run review idea.txt --task hypoevolve --id C003`。评审就现有主张指出缺少的机制、预测或证据。想让其他框架的论据也接受逐条核查，可将上表的 `idea` 对象单独保存为 JSON，再传同一 `--knowledge`。自定义开放题可传 `--task open --task-file questions.jsonl --id Q1`，每行含 `task_id`、`question` 和可选的 `survey`，输出 `choice` 为 `null`。

## 知识库怎么接

- **空库（默认）** 记录按题得到的查询，检索结果与支持引文为空。生成器可以提出带有假设前提的解释。评审的证据分为 `null`，其他三项照常评价。
- **已冻结的证据** 在生成命令加 `--knowledge HypoEvolve/local/evidence-by-task`，按任务号读取已经检索并补齐正文摘要的题包。同一 PMID 在多次查询里出现时保留最先出现的文本版本。只有标识符的审计文件不能提供可引用的文本。
- **自备本地文献库** 传 `--knowledge corpus.jsonl`，每行含唯一的 `id`、`title`、可选 `abstract`。两种主测都需要 ISO 格式的 `publication_date`（如 `2023-05-01`）。按癌种名称和缩写、按有向实体对、或按开放题题面查询，返回命中词数最多的五篇，平分按 ID 排序。BioVerge 只取 2024 年之前的记录，HypoEvolve 以冻结日 2026-12-25 为截止。后续新增检索服务可接入 [retrieve](tasks.py)。

生成器只接受题目词表内的选择。引文 ID 和短摘必须能在该次检索结果中定位，论据与结论间的推断由评审另作判断。有可见文献却未引用论据时，证据分为 0。跨方法比较应固定同一证据条件。实际运行只在收到有效结果后写出 JSON，命令失败会以非零状态退出。

离线接口检查可用 `python -m unittest CycleResearcher.code.test_workflow`。测试使用本地模拟模型服务，验证数据协议与命令流程。

## 官方代码与复现入口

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
