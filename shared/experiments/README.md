# 跨框架受控运行

目前接通 HypoEvolve 的 9 种方法：`direct`、`generate_rank`、`tree_of_thoughts`、`bioverge`、`moose_chem`、`hypoevolve`、`co_scientist`、`cycleresearcher`、`evodiverse`。各方法的搜索代码放在自己的工作目录，`adapters/hypoevolve.py` 绑定同一份任务输入、提示词公共部分和输出校验。[实现来源与适配差异](../../HypoEvolve/code/implementation.md)

## 先检查流程

在仓库根目录运行。复用本机已有的 `bioverge` conda 环境；新增代码只使用 Python 标准库，不依赖 LangChain、PyTorch、vLLM 或 Docker。此处的环境名称只是复用已有环境，并不限定运行哪个框架。

```powershell
conda run -n bioverge python -m shared.experiments.run --method all --ids C003 C020 --knowledge HypoEvolve/local/evidence-by-task --config HypoEvolve/configs/smoke.json --fixture --output-dir runs/hypoevolve-protocol-check
```

`C003` 是乳腺癌，`C020` 是胰腺癌，均为开发题。`--fixture` 使用确定性的协议模拟器，输出写有 `PROTOCOL FIXTURE`，`execution_mode` 为 `fixture`，不产生有效科学假设，也不能进入正式评分。它只检查各方法能否完成角色调用、候选记录、搜索和冻结首选。

新机器若缺少冻结的摘要包，先按 [HypoEvolve 数据说明](../../HypoEvolve/data/README.md)运行 `materialize_evidence.py`。缺文件会报错，不会联网临时补文献或偷偷改成闭卷。

## 调用真实模型

先填任务根目录的 [HypoEvolve/model_requests.json](../../HypoEvolve/model_requests.json) 和本地 `.env` 中的 `HYPOEVOLVE_API_KEY`。[模型配置说明](../../MODEL_CONFIGURATION.md)给出逐角色覆盖、论文依据和两个 API 格式的区别。未指定旧版 `--model` 时，默认使用这一请求文件。用 `--check` 可先检查任务、证据、请求配置和密钥存在性，不联网、不消耗 API，也不创建结果目录。

```powershell
conda run -n bioverge python -m shared.experiments.run --method hypoevolve --ids C003 --knowledge HypoEvolve/local/evidence-by-task --config HypoEvolve/configs/smoke.json --requests HypoEvolve/model_requests.json --check
conda run -n bioverge python -m shared.experiments.run --method hypoevolve --ids C003 --knowledge HypoEvolve/local/evidence-by-task --config HypoEvolve/configs/smoke.json --requests HypoEvolve/model_requests.json --output-dir runs/hypoevolve-live-pilot
```

`smoke.json` 缩小了种群、轮数和分支数，供开发检查；`method_defaults.json` 保留各方法的开发默认配置，其中 HypoEvolve 为论文的 6/6/3。**这两份配置都不是等 token 成本的正式对照配置。** 总调用次数与单次完成 token 上限是硬限制；没有声称限制总输入加输出 token。每次返回的真实 token 另行统计，服务未报告时记缺失，绝不把缺失当零成本。

默认所有角色使用同一模型和请求设置。任务请求文件中的 `comparison_mode` 检查该条件；需要不同角色模型时改为 `heterogeneous_system` 并填写角色覆盖。配置文件控制温度、长度、训练截止、Chat/Responses API、附加参数等，不与旧 CLI 请求覆盖混用。记录逐角色请求配置及返回模型名、实际用量和结束原因；截断、非法 JSON、非法药名等会留下失败记录，不会悄悄换模型或付费重试。`--seed` 仅固定搜索调度和展示顺序，不保证远端模型可复现。

旧版显式 `--model` 入口继续使用 `OPENAI_API_KEY`、`OPENAI_BASE_URL` 和旧 CLI 参数；新实验优先使用可保存的请求 JSON。`--fixture` 仍是纯协议模拟，不要求密钥，不代表已经验证接口连通或模型可用。

闭卷须显式传 `--closed-book` 并去掉 `--knowledge`。MOOSE-Chem 依赖启发文献，当前不提供其闭卷变体；该条件下需要从 `--method` 中排除它。

## 一次运行会保存什么

每个 `任务ID/方法名/` 下独立保存：

| 文件 | 内容 |
| --- | --- |
| `inputs.json` | 白名单题面、冻结文献、配置、公共提示词、模型与代码版本、输入摘要值 |
| `events.jsonl` | 每次实际发送的完整提示词和输入、模型返回、用量、工具动作、比较、谱系和选择过程 |
| `candidates.jsonl` | 所有通过结构与引文定位校验的候选、药物标准 ID、声称的靶点、六字段原生提交 |
| `selection.json` | 冻结的首选 ID、答案和候选池摘要值；只要已经有明确首选，就保留其状态 |
| `result.json` | 方法内部状态、全部候选、最终首选、调用用量和完成/中断/失败状态 |

已有目录不会被覆盖。`budget_exhausted`、`failed`、`interrupted` 即使保留了阶段性首选，也不会被当作完成实验评分。日志和结果默认写在已被本地排除的 `runs/`，不加入 Git；正式可复跑配置保留在工作目录中。

## 冻结后评分

搜索入口不导入阅卷器，也不读取靶点映射、评分覆盖率或外部数值。真实运行完成后单独执行：

```powershell
conda run -n bioverge python -m HypoEvolve.code.evaluate runs/hypoevolve-live-pilot/C003/hypoevolve --scores HypoEvolve/local/offline-evaluation/verified_scores.tsv --output runs/hypoevolve-live-pilot/C003/hypoevolve/evaluation.json
```

阅卷器先检查首选和候选池摘要值，再打开外部分数。使用冻结的药物标准 ID 匹配已有评分表；模型声称的靶点单独保留，不替换阅卷端的映射。分别给出三列指标、各列可评分候选数、首选分、档案中最好分和选择损失。首选缺分时损失也缺失；Open Targets 缺记录不补零。`Generate-Rank` 和 `CycleResearcher-inspired` 同时提供同池第一条的分数。随机期望仅在整池该指标完整覆盖时提供，另列可评分部分的均值与分母。

这里“池内最好”指该方法**全程产生且通过格式校验的候选档案**，包含修订中间版本和未进入最终工作池的候选；主结果仍取方法自行冻结的首选。解释结果时结合谱系、有效候选数和用量，不将事后最好分当作系统成绩。

## 回归检查

```powershell
conda run -n bioverge python -m unittest shared.experiments.test_models shared.experiments.test_adapters CycleResearcher.code.test_workflow EvoDiverse.code.test_search
```

覆盖输入白名单、角色间任务信息一致、无证据/无引用处理、非法药物与引文、比较顺序与评语对应、Bradley–Terry 与锦标赛分布、空变异回退、跨启发组合、六种进化操作、预算和失败计费、冻结与离线缺分处理。科学质量仍需真实模型试跑和独立阅卷。
