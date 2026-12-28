# 运行双池搜索

HypoEvolve 的新受控适配由 [controlled.py](controlled.py) 直接复用现有 `Search`，注入共用题面、原生六字段校验、提示词和提交转换；冷热池与交换规则保留。[统一入口](../../shared/experiments/) · [任务绑定](adapters/hypoevolve.py) · [实现差异](../../HypoEvolve/code/implementation.md)。以下旧入口继续兼容，实验标签与新提示词版本分开记录。

从主仓库根目录运行。Python 3.10+ 标准库即可。通用模型接口复用 [CycleResearcher 适配层](../../CycleResearcher/code/)，使用 `OPENAI_API_KEY` 与可选的 `OPENAI_BASE_URL`，服务须支持 Chat Completions 的 JSON 对象模式和 `max_completion_tokens`。默认评审与生成同基座，也可单独传 `--judge-model`。原版三类任务的依赖只在运行作者程序时使用。

## 运行一个开发题

```powershell
$env:CYCLE_MODEL = "替换为已开通的模型名"
python -m EvoDiverse.code.run --task hypoevolve --id C003 --knowledge HypoEvolve/local/evidence-by-task --output-dir runs/evo-C003-mh
```

这里使用乳腺癌开发题的冻结文献。BioVerge 可传 `--task bioverge --id BV-0001`；准备文献库时遵循该任务的历史截点。开放题可传 `--task open --task-file questions.jsonl --id Q1`，每行至少包含 `task_id`、`question`。`--knowledge` 可以省略，表示空库。每次运行使用新目录，原有实验保留。要比较消融，在相同题面和知识库上运行以下两组，其中只有交换模式与输出位置改变。

```powershell
python -m EvoDiverse.code.run --task hypoevolve --id C003 --knowledge HypoEvolve/local/evidence-by-task --mode none --output-dir runs/evo-C003-none
python -m EvoDiverse.code.run --task hypoevolve --id C003 --knowledge HypoEvolve/local/evidence-by-task --mode always --output-dir runs/evo-C003-always
```

| 可调项 | 默认值 | 作用 |
| --- | --- | --- |
| `--slots`、`--capacity` | 48、4 | 每题总提案数（≥4 的偶数），每池存活卡数 |
| `--beta-cold`、`--beta-hot` | 6、1 | 选父母、选存活卡和交换所用的逆温 |
| `--restart-every` | 4 | 热池每多少个演化轮无父代起草 |
| `--swap-every`、`--swap-pairs` | 5、2 | 交换间隔及每次最多提名的对数 |
| `--xi`、`--fixed-xi` | 1、默认自适应 | 交换的能量差倍率，可冻结 |
| `--target-rate`、`--rate-tolerance`、`--swap-window` | 0.30、0.10、4 | 交换接受率的目标、半宽、统计的最近提案对数 |
| `--seed`、`--max-tokens` | 42、2,048 | 调度种子，每次模型调用的补全上限 |

## 文件和字段

- `inputs.json` 记录题面、实际提供的文献、两个模型部署名、预算和参数。知识库只在开始时读取一次。
- `events.jsonl` 逐行写入每次提案及父卡 ID、请求、返回的原始 JSON 和用量、卡片或失败、每次交换的概率与抽数、每轮最终池成员。中断后可检查最后一次已发请求；重新运行需使用新目录。
- `result.json` 含所有成功卡片及逐项评语、失败与重复提案、最终池、首选和去重辅助清单。调用总数、耗时与服务报告的 token 汇总均在本文件；如服务漏报，`calls_without_total_tokens` 给出缺总数的调用次数。原始输出仅留在本机。

归档卡的结构示意如下。数值用于说明格式。具有证据的卡在 `evidence_checks` 中按原顺序逐一关联 `idea.support` 的条目。

```json
{
  "candidate_id": "H0007",
  "slot": 7,
  "birth_pool": "cold",
  "parents": ["H0001", "H0003"],
  "idea": {
    "title": "示例标题", "choice": null, "idea": "一个有方向的主张",
    "mechanism": "解释观察的因果步骤", "principle": "所依赖的原理",
    "rationale": "理由与假设前提", "prediction": "可推翻主张的预测",
    "support": [{"source_id": "DOC-1", "claim": "支持的前提", "quote": "文献中的原句"}]
  },
  "scores": {"task_fit": 4, "mechanistic_coherence": 3, "testability": 3, "evidence_support": 4},
  "evidence_checks": [{"index": 0, "source_id": "DOC-1", "verdict": "partial", "reason": "仅支持部分前提"}],
  "quality": 0.75,
  "energy": 0.25
}
```

## 验证与上游版本

运行 `python -m unittest -v EvoDiverse.code.test_search CycleResearcher.code.test_workflow`。离线测试用可控输出检查预算、分值、交换概率和数据协议，并通过本机 HTTP 服务执行一次真实 CLI 流程。[调度实现](search.py) · [裁判与证据判定](scoring.py) · [测试](test_search.py)

作者源码在本机 `EvoDiverse/code/upstream/`。新机器从主仓库根目录执行以下命令即可取得同一版本。[上游固定提交](https://github.com/zoom-wang112358/EvoDiverse/tree/cab004f32a71f129f189eaa3b745187d8435ea2e)

```sh
git clone https://github.com/zoom-wang112358/EvoDiverse.git EvoDiverse/code/upstream
git -C EvoDiverse/code/upstream checkout --detach cab004f32a71f129f189eaa3b745187d8435ea2e
```
