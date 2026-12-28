# BioVerge 官方实现

本项目另有[固定证据下的搜索适配](search.py)及 [HypoEvolve 绑定](adapters/hypoevolve.py)，支持分离记忆、共享记忆和单智能体分阶段运行。它将上游实体/图谱工具替换为共同冻结文献的搜索与读取，实验标签为 `BioVerge/frozen-evidence-adaptation-v1`。[统一运行说明](../../shared/experiments/) · [与官方实现的差异](../../HypoEvolve/code/implementation.md)

本机源码在 `BioVerge/code/upstream/`，原始数据在 `BioVerge/data/`。上游 `data` 入口已连接到这份数据，两条路径读取同一份题表和图谱。[固定版本与上游环境说明](https://github.com/Fuyi-Yang/BioVerge/tree/8f28752451b89fcefb418ba3405b35d0af440069)

换机器时，从主仓库根目录执行以下命令，再按上游 README 下载并解包数据到 `BioVerge/data/`。下载与独立检出的本地排除规则见[主仓库说明](../../README.md)。

```sh
git clone https://github.com/Fuyi-Yang/BioVerge.git BioVerge/code/upstream
git -C BioVerge/code/upstream checkout --detach 8f28752451b89fcefb418ba3405b35d0af440069
```

为上游脚本建立数据入口。Windows PowerShell 用下列命令，Linux 用 `ln -s ../../data BioVerge/code/upstream/data`。已有入口的机器可直接使用。

```powershell
New-Item -ItemType Junction -Path BioVerge/code/upstream/data -Target (Resolve-Path BioVerge/data).Path
```

在上游目录按 `environment.yml` 建环境。原脚本使用 Unix 信号 `SIGALRM`，运行环境宜用 Linux 或 WSL。数据包括制表符分隔的 `topk_test_set.csv`、`data_kg.csv`、`data_graph.pickle`、`pubmed_articles.csv` 和实体映射。上游单智能体和双智能体分别从 `agents/single_agent.py` 和 `agents/double_agent.py` 进入，`agents/generation_only_agent.py` 提供仅生成的对照。工作目录按上游说明切换。

上游评估入口为 `evaluation/eval.py`。在本项目的受控比较中另存外部评分前的最终首选，记录代理类型、自评阈值、最大轮数和工具权限。用固定证据替换主动查询时，实验名称注明“受控适配”。[固定版本评估代码](https://github.com/Fuyi-Yang/BioVerge/blob/8f28752451b89fcefb418ba3405b35d0af440069/evaluation/eval.py) · [首轮对照方案](../pilot.md)
