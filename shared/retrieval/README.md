# PubMed 和 Europe PMC 文献检索

各框架可以共用同一份检索结果。以下命令在仓库根目录运行，使用 Python 标准库。把一次实验生成的证据文件固定下来，让各方法在相同查询数、篇数和日期范围内运行。

本命令用于实验前备料。正式受控组按任务 ID 读取同一份冻结证据，闭卷组不提供文献；主动检索组可以自行选查询，但只查询指定的冻结语料，并记录每次命中。通过实时 API 重跑相同日期过滤仍可能遇到索引更新，应另存为新快照。[研究计划](../../毕设假设生成研究计划.md)

HypoEvolve 本机已有 30 个癌种的冻结标题和摘要包，来源为 PubMed 与 Europe PMC，沿用事先固定的文献标识符。原论文使用 Tavily，当前受控实验使用的是本项目准备的证据包。`shared.experiments.run --knowledge HypoEvolve/local/evidence-by-task` 只读本地文件；BioVerge 的 search/read 也只操作这份已给定文献，运行九种方法不会因此重新向 PubMed 发请求。

```powershell
python -m shared.retrieval.search "glioblastoma AND temozolomide" --cutoff 2026-12-25 --limit 10 --abstracts --cache .local/literature/pilot/cache --output .local/literature/pilot/evidence.json
```

`limit` 控制每库返回的篇数，适用于生成时的证据预算。排查已有配对须取得完整结果。输出保留查询、两库总命中数、检索时间、标题、标识符和原文链接。`--abstracts` 将可取得的摘要加入本地证据文件。两个来源共享大量记录，优先用 PMID 合并。对预印本及其发表版本可另行核对。

本机同一用户启动的本项目进程共用限速计时。每个服务相邻请求至少间隔 1.05 秒，相同快照重复查询读本地缓存。遇到 HTTP 429 或暂时性服务错误会退避，尊重服务返回的 `Retry-After`。共享出口 IP 的其他软件会占用同一额度。大量查询宜安排在美国东部时间周末或工作日 21:00–05:00。NCBI 无密钥额度为每秒 3 次，发布运行脚本时可通过本机环境变量 `NCBI_EMAIL` 提供联系地址。Europe PMC 使用相同的项目限速。[NCBI 使用政策](https://www.ncbi.nlm.nih.gov/home/about/policies/) · [NCBI 服务限额](https://support.nlm.nih.gov/knowledgebase/article/KA-05317/) · [Europe PMC 接口](https://europepmc.org/RestfulWebService)

2026-12-29 重新核对 NCBI 说明：无 NCBI key 时按出口 IP 合计限制为每秒 3 次；使用 NCBI key 的默认额度为每秒 10 次，按该 key 的请求总量计算。当前文献客户端不发送 NCBI key，继续按无 key 条件保守运行，约每秒 0.95 次；模型中转站的 `HYPOEVOLVE_API_KEY` 不会发送给文献服务。Europe PMC 当前公开文档未核实到明确的新数字上限，保留同样的 1.05 秒间隔，不按较高的历史额度提速。[NCBI 对 key、IP 和合计限速的说明](https://ncbiinsights.ncbi.nlm.nih.gov/2017/11/02/new-api-keys-for-the-e-utilities/)

PubMed 的检索与摘要获取共用一个服务计时，Europe PMC 单独计时；不同缓存目录和不同本项目进程仍共用当前用户的 SQLite 计时文件。连接在每次事务后显式关闭。下列检查只使用模拟网络和时钟，不向文献服务发送请求：

```powershell
conda run -n bioverge python -m unittest shared.retrieval.test_literature
```

摘要供本地审核，公开任务集只附文献标识、来源链接与自写判读。全文的再使用权限按文章许可判断。新快照使用独立缓存目录，同时保留旧实验的证据文件。[NCBI 版权说明](https://www.ncbi.nlm.nih.gov/home/about/policies/) · [Europe PMC 版权说明](https://europepmc.org/Copyright)
