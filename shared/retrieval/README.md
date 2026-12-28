# PubMed 和 Europe PMC 文献检索

各框架可以共用同一份检索结果。以下命令在仓库根目录运行，使用 Python 标准库。把一次实验生成的证据文件固定下来，让各方法在相同查询数、篇数和日期范围内运行。

本命令用于实验前备料。正式受控组按任务 ID 读取同一份冻结证据，闭卷组不提供文献；主动检索组可以自行选查询，但只查询指定的冻结语料，并记录每次命中。通过实时 API 重跑相同日期过滤仍可能遇到索引更新，应另存为新快照。[研究计划](../../毕设假设生成研究计划.md)

```powershell
python -m shared.retrieval.search "glioblastoma AND temozolomide" --cutoff 2026-12-25 --limit 10 --abstracts --cache .local/literature/pilot/cache --output .local/literature/pilot/evidence.json
```

`limit` 控制每库返回的篇数，适用于生成时的证据预算。排查已有配对须取得完整结果。输出保留查询、两库总命中数、检索时间、标题、标识符和原文链接。`--abstracts` 将可取得的摘要加入本地证据文件。两个来源共享大量记录，优先用 PMID 合并。对预印本及其发表版本可另行核对。

本机同一用户启动的本项目进程共用限速计时。每个服务相邻请求至少间隔 1.05 秒，相同快照重复查询读本地缓存。遇到 HTTP 429 或暂时性服务错误会退避，尊重服务返回的 `Retry-After`。共享出口 IP 的其他软件会占用同一额度。大量查询宜安排在美国东部时间周末或工作日 21:00–05:00。NCBI 无密钥额度为每秒 3 次，发布运行脚本时可通过本机环境变量 `NCBI_EMAIL` 提供联系地址。Europe PMC 使用相同的项目限速。[NCBI 使用政策](https://www.ncbi.nlm.nih.gov/home/about/policies/) · [NCBI 服务限额](https://support.nlm.nih.gov/knowledgebase/article/KA-05317/) · [Europe PMC 接口](https://europepmc.org/RestfulWebService)

摘要供本地审核，公开任务集只附文献标识、来源链接与自写判读。全文的再使用权限按文章许可判断。新快照使用独立缓存目录，同时保留旧实验的证据文件。[NCBI 版权说明](https://www.ncbi.nlm.nih.gov/home/about/policies/) · [Europe PMC 版权说明](https://europepmc.org/Copyright)
