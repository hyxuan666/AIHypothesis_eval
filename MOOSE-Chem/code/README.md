# MOOSE-Chem 代码

面向 HypoEvolve 的[通用搜索流程](search.py)与[任务绑定](adapters/hypoevolve.py)已接通：筛选启发、分支变异/修订、分支内与跨启发重组、评分及 beam 均独立于具体提交字段。该入口是固定证据下的任务迁移版，上游化学实验仍按下文运行。[统一入口](../../shared/experiments/) · [来源和差异](../../HypoEvolve/code/implementation.md)

官方代码与数据已独立检出到本机 `MOOSE-Chem/code/upstream/`。新机器从主仓库根目录执行下列命令，可恢复同一版本。[上游代码、依赖和使用说明](https://github.com/ZonglinY/MOOSE-Chem/tree/f8cda98a3bed30b0f0d85fba625e343d688461ab)

```sh
git clone https://github.com/ZonglinY/MOOSE-Chem.git MOOSE-Chem/code/upstream
git -C MOOSE-Chem/code/upstream checkout --detach f8cda98a3bed30b0f0d85fba625e343d688461ab
```

## 准备模型可见题面

Python 环境需要 `openpyxl`。在主仓库根目录执行以下命令，可由官方 Excel 和已固定的十题清单生成 `MOOSE-Chem/local/pilot-inputs.jsonl`。每行只含 `task_id`、`question`、`survey`。各框架再读取共同的 `code/upstream/Data/Inspiration_Corpus_300.json` 作为候选文献库。[准备程序](prepare_pilot.py) · [十题清单](../data/pilot-10.tsv)

```sh
python MOOSE-Chem/code/prepare_pilot.py
```

## 官方框架入口

从 `MOOSE-Chem/code/upstream/` 启动，按上游 `requirements.txt` 配置模型环境。`Method/inspiration_screening.py` 根据问题和背景从候选库挑文献，`Method/hypothesis_generation.py` 生成、组合并修订假设，`Method/evaluate.py` 排序并按参考答案评价。`Analysis/` 提供结果分析，`Expert_Evaluation/` 提供专家评估材料。[官方脚本](https://github.com/ZonglinY/MOOSE-Chem/blob/f8cda98a3bed30b0f0d85fba625e343d688461ab/main.sh)

上游 `main.sh` 的三个阶段示例都使用 150 篇语料，前两个阶段均指定第 0 题。运行本项目辅助集时，三个阶段统一设 `--corpus_size 300`，前两阶段逐题传清单中的 `background_question_id`，启用严格问题和背景短述。每题单独设置并衔接检索、生成、评估文件路径，把模型和调用预算记入运行配置。十题输入准备可以离线完成。
