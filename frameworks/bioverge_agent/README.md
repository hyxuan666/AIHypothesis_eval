# BioVerge Agent

本目录用于本项目的调用适配。上游源码单独检出到主仓库根目录的 `BioVerge/`，固定提交为 `8f28752451b89fcefb418ba3405b35d0af440069`。[上游代码与环境说明](https://github.com/Fuyi-Yang/BioVerge/tree/8f28752451b89fcefb418ba3405b35d0af440069)

已有检出的机器用 `git -C BioVerge rev-parse HEAD` 核对版本。新机器从主仓库根目录执行：

```sh
git clone https://github.com/Fuyi-Yang/BioVerge.git BioVerge
git -C BioVerge checkout --detach 8f28752451b89fcefb418ba3405b35d0af440069
```

独立检出目录可在主仓库的 `.git/info/exclude` 登记为 `/BioVerge/`。数据放在上游约定的 `BioVerge/data/`；知识图谱、图索引、文章表和实体映射就绪后，按上游 `environment.yml` 创建独立环境。原版脚本使用 Unix 信号 `SIGALRM`，Windows 用户可在 WSL/Linux 中运行。

在上游的 `agents/` 下，`single_agent.py`、`double_agent.py` 分别对应单、双 Agent，`generation_only_agent.py` 可用来对照自评机制。上游评估入口是 `evaluation/eval.py`。受控实验另存最终冻结的选择，适配时核对上游评估脚本实际选取的候选与此是否一致。[固定版本评估代码](https://github.com/Fuyi-Yang/BioVerge/blob/8f28752451b89fcefb418ba3405b35d0af440069/evaluation/eval.py)

若为固定证据实验替换工具接口，在结果中标为“BioVerge 受控适配”；同时记录上游版本、Agent 类型、阈值和循环上限。
