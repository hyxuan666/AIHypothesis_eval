# 模型请求配置与单题启动

**先填 [HypoEvolve/model_requests.json](HypoEvolve/model_requests.json) 和仓库根目录本地 `.env`，再做预检，就可以启动一个 HypoEvolve 开发癌种。** 本机已有冻结文献包，使用现有 `bioverge` conda 环境即可。模型配置、搜索规模和 API 密钥分开维护。

## 在哪里填

| 文件 | 填写内容 | 当前状态 |
| --- | --- | --- |
| [HypoEvolve/model_requests.json](HypoEvolve/model_requests.json) | `defaults.model`、`base_url`、API 类型和请求参数 | 九种方法均已接通；可直接运行 |
| [BioVerge/model_requests.json](BioVerge/model_requests.json) | 可获得的历史模型、已知训练截止和来源、请求参数 | 配置模板先保留；九框架在 BioVerge 任务上的适配尚未接入统一入口 |
| [MOOSE-Chem/model_requests.json](MOOSE-Chem/model_requests.json) | 可获得的历史模型、已知训练截止和来源、请求参数 | 配置模板先保留；九框架在化学任务上的适配尚未接入统一入口 |
| 根目录 `.env`（仅本地） | `HYPOEVOLVE_API_KEY`、`BIOVERGE_API_KEY`、`MOOSE_CHEM_API_KEY` | 按本次任务填写对应一项即可；新机器从 [.env.example](.env.example) 复制 |
| [HypoEvolve/configs/smoke.json](HypoEvolve/configs/smoke.json) | 小规模开发用的候选数、轮数、分支数、总调用上限 | 初次真实试跑使用这一份 |
| [HypoEvolve/configs/method_defaults.json](HypoEvolve/configs/method_defaults.json) | 各方法默认搜索规模，HypoEvolve 为 6/6/3 | 不是等 token 成本的正式对照配置 |

密钥只放 `.env` 或同名环境变量；JSON 中的 `api_key_env` 填的是**变量名**，不要填密钥本身。本地 `.env` 已由 `.git/info/exclude` 排除，不会随代码提交。已有非空环境变量优先于 `.env`，修改文件后若看不到变化，检查终端是否已经设置了同名变量。`.env` 支持单行引号值，不执行脚本、不展开变量。

HypoEvolve 的 `model` 按你的候选名预填为 `gpt-6luna`。目前没有核实这是官方 API 的标准型号或可用部署名；请以你实际服务商给出的 `model` ID 为准，并填其 API 根地址。预填不代表已经测通该模型。

## 同任务用同模型，还是给角色分配不同模型

**建议主对照统一：同一任务集内，所有参评框架及其内部角色用相同模型、请求设置和冻结证据。不同任务集可以使用不同模型。** 这样主要比较搜索与选择机制。给某个框架或裁判换更强模型后，效果同时包含模型变化，应另列系统组或敏感性实验。

本次核对的论文与实现给出以下依据：

| 工作 | 原文中的模型设置 | 本项目的处理 |
| --- | --- | --- |
| [HypoEvolve §4.1](https://arxiv.org/html/2609.15938v1) | 明确所有智能体使用 `gpt-5.4-mini`，对照共享基座 | 不要求角色使用不同模型。主对照可统一改用作者指定的强模型，并记录为任务与基座替换的论文重实现 |
| [BioVerge §4.1](https://arxiv.org/html/2511.08866v1) | 智能体和基线统一 `gpt-4o-mini`；ReAct/基线温度 0.7，抽取温度 0.2 | 原文有采样设置差异，不能推断为模型不同。当前受控版直接解析结构输出，不增加原版抽取角色 |
| [MOOSE-Chem §6](https://arxiv.org/html/2410.07076v1) | 实验统一 GPT-4o，文中说明训练数据截止 2023 年 10 月 | 筛选、组合、反馈和内部排序无须各配一种模型 |
| [Co-Scientist §3](https://arxiv.org/html/2502.18864v1) | 基于 Gemini 2.0 系列；公开说明没有完整列出逐角色的精确部署 ID 映射 | 不猜测原系统逐角色版本；当前六角色机制组统一基座，保留改编标签 |
| [CycleResearcher §3](https://arxiv.org/html/2411.00816) | 原版有分别训练的生成器与评审器；生成器有 12B/72B/123B 版本，评审器基于 Mistral-Large-2 | 这是需要区分的例外。现有 `inspired/general-llm` 组按研究计划统一基座；将来接作者生成/评审权重时另列完整系统条件，不能称为同模型机制对照 |
| [EvoDiverse §4.2](https://arxiv.org/html/2606.10587v1) | 方程任务分别用 DeepSeek-V3.2、GPT-5 基座作对照；原任务的评价器是相应的任务目标 | 没有据此要求冷热池使用不同 LLM。当前通用假设与 LLM 评审属于 `inspired` 改编，默认共享模型 |

## 时间截止如何设置

HypoEvolve 当前主张是“在相同癌种、药表和可见证据下，哪种搜索方法能选出外部靶点支持更强的药”。可以使用新模型，配置不设训练截止上限；仍记录精确模型版本和已知训练截止。冻结文献的日期与模型训练截止是两回事。隐藏外部分数能防止搜索直接读取答案数值，但不能证明模型没有记住药物—靶点—癌种知识；结论应保持在靶点支持和任务表现范围内。

BioVerge 的 2024 年未来文章预测，以及 MOOSE-Chem 的 2024 年论文再发现，主对照要求影响搜索的**所有内部角色**采用已知截止于 2023 年的模型。不能让生成器用旧模型、排序器用可能知道答案的新模型。模板要求填写 `known_training_cutoff`（`YYYY-MM-DD`）并拒绝晚于 `2023-12-31` 的声明；建议同时填写 `training_cutoff_source`。程序检查的是你登记的截止信息，不能证明实际训练集或后训练数据无污染。

这不等于“模型必须在 2024 年前发布”或“只能用便宜模型”。BioVerge 原文的 GPT-4o mini 在 2024 年发布，官方登记的知识截止是 2023 年 10 月。当前官方模型页已将它标为弃用，需先确认所用服务仍提供哪个固定版本，不预设旧型号可调用。[OpenAI 发布说明](https://openai.com/index/gpt-4o-mini-advancing-cost-efficient-intelligence/) · [当前模型页](https://developers.openai.com/api/docs/models/gpt-4o-mini)

只在生成结束后用于外部阅卷、且不把结果反馈给搜索的评审模型，属于独立评估配置；不要与搜索内部的 `review`、`ranking` 混淆。HypoEvolve 的数据库阅卷器本身不调用 LLM。

## JSON 如何继承和覆盖

读取顺序为：`defaults` → `methods.<方法名>.defaults` → `methods.<方法名>.roles.<角色名>`。空对象继承上层。`extra_body` 作为整个对象替换，不暗中混合旧参数。角色名称已列在各任务文件中。

默认 `comparison_mode: "shared_backbone"` 会检查九种方法的有效模型、API、温度、输出长度、其他请求参数是否一致，防止只改了一处裁判模型却继续当作主对照。密钥变量名可不同。若明确做异构系统实验，将它改为 `"heterogeneous_system"` 后覆盖，例如：

```json
{
  "defaults": {"model": "生成用的实际型号"},
  "comparison_mode": "heterogeneous_system",
  "methods": {
    "hypoevolve": {
      "roles": {"comparison": {"model": "比较用的实际型号"}}
    }
  }
}
```

以上是覆盖位置示意，实际编辑已有文件，保留其他必需字段。时间截止策略依然适用于所有角色。每次运行保存解析后的逐角色配置、配置摘要值、实际返回模型和用量；异构条件也进入冻结答案与阅卷输出，便于分组报告。

常用请求字段：

| 字段 | 如何填 |
| --- | --- |
| `api` | 兼容 Chat Completions 填 `chat_completions`；Responses API 填 `responses` |
| `base_url` | API 根地址，通常以 `/v1` 结束；不要包含 `/chat/completions` 或 `/responses` |
| `api_key_env` | `.env` 或环境变量中的密钥变量名；无认证本地服务可显式填 null |
| `model` | 服务提供的精确 model ID；可用时优先固定快照版本 |
| `temperature` | null 表示不发送；需要时再按该模型支持范围填写 |
| `max_completion_tokens` | 单次完成 token 上限。推理模型的推理 token 也可能占用它，过小会导致 JSON 尚未输出就截断 |
| `token_parameter` | Chat 接口选 `max_completion_tokens` 或旧兼容接口的 `max_tokens`；Responses 自动用 `max_output_tokens` |
| `json_mode` | 默认 true；服务不支持对应 JSON 模式时可改 false，但仍要求回答为合法 JSON |
| `timeout_seconds` | 单次网络请求超时，默认 180 秒 |
| `extra_body` | 服务支持的附加参数。Chat 的推理强度示例是 `{"reasoning_effort":"medium"}`；Responses 对应 `{"reasoning":{"effort":"medium"}}`；仅在该模型确实支持时填写 |

搜索 JSON 主要管候选规模和 `max_calls`；单次长度在任务根目录的请求文件里改。若自定义搜索配置还显式设置了 `budget.max_completion_tokens`，它是额外的硬上限，实际取较小值，预检会显示生效上限。默认不自动重试失败请求、不换模型。Chat 与 Responses 的参数并不相同，不能直接互换附加字段。[Chat API 参数](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

## 填好后先跑一题

在仓库根目录执行。先检查乳腺癌 `C003`（胰腺癌为 `C020`）：

```powershell
conda run -n bioverge python -m shared.experiments.run --method hypoevolve --ids C003 --knowledge HypoEvolve/local/evidence-by-task --config HypoEvolve/configs/smoke.json --requests HypoEvolve/model_requests.json --check
```

这一步只查本地任务、文献、配置和所需密钥是否存在，不联网、不收费、不创建运行目录。它不确认远端模型是否可用、余额或接口兼容性。通过后即可启动小规模 HypoEvolve：

```powershell
conda run -n bioverge python -m shared.experiments.run --method hypoevolve --ids C003 --knowledge HypoEvolve/local/evidence-by-task --config HypoEvolve/configs/smoke.json --requests HypoEvolve/model_requests.json --output-dir runs/hypoevolve-C003-pilot-01
```

如果想先用一次真实生成核对网络、型号和 JSON 输出，把 `--method hypoevolve` 改为 `--method direct`，并使用另一个新输出目录。`--method all` 是九种方法；同一题会分别执行九次实验。

一题并不等于一次 API 调用：小配置的 HypoEvolve 约需几十次；6/6/3 设置仅全对比较就有 `15 + 3×66 = 213` 次，另加生成和变异。先用小配置检查，再决定正式预算。

本机的 `C003` 已有 14 条冻结文献；新机器须先按[数据说明](HypoEvolve/data/README.md)物化证据包。首选保存在输出目录的 `C003/hypoevolve/selection.json`，候选和日志在同目录。生成完成后再独立阅卷：

```powershell
conda run -n bioverge python -m HypoEvolve.code.evaluate runs/hypoevolve-C003-pilot-01/C003/hypoevolve --scores HypoEvolve/local/offline-evaluation/verified_scores.tsv --output runs/hypoevolve-C003-pilot-01/C003/hypoevolve/evaluation.json
```

本次未发出真实付费模型请求；已用模拟响应检查九种方法的配置选择、输出、冻结和离线评分隔离。接口或模型不兼容时，会保留失败类型和服务返回的用量，不把失败当作完成成绩。
