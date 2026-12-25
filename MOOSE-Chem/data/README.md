# MOOSE-Chem 辅助任务集

[固定十题](pilot-10.tsv)的题号与作者脚本的 `background_question_id` 相同，从 0 开始。中文主题供人工浏览。正式题面来自官方 Excel 的 `Overall` 工作表，使用严格版研究问题与背景短述，遇到上游缺项时按字段回退到普通版。参考假设、推理过程、启发文献标注和要点仅供评分端使用。[官方数据目录](https://github.com/ZonglinY/MOOSE-Chem/tree/f8cda98a3bed30b0f0d85fba625e343d688461ab/Data)

| 本机文件 | 用途 |
| --- | --- |
| `MOOSE-Chem/data/official/chem_research_2024.xlsx` | 完整 51 题和评审标注 |
| `MOOSE-Chem/data/official/Inspiration_Corpus_300.json` | 辅助测试统一开放的 300 篇标题、摘要。上游另有 150、1,000 和 3,000 篇版本 |
| `MOOSE-Chem/local/pilot-inputs.jsonl` | [题面导出程序](../code/)生成的十行模型输入 |

本机的 `data/official/` 指向同一工作下的 `code/upstream/Data/`。新机器按[代码说明](../code/)检出即可使用真实数据。如需同样的浏览入口，在主仓库根目录用 PowerShell 执行 `New-Item -ItemType Junction -Path MOOSE-Chem/data/official -Target (Resolve-Path MOOSE-Chem/code/upstream/Data).Path`，Linux 用 `ln -s ../code/upstream/Data MOOSE-Chem/data/official`。

## 十题如何选出

1. 逐题读取作者标注的启发论文，以 Unicode NFKC、忽略大小写、空白折叠后的标题与固定 300 篇库精确对齐。51 题中有 48 题的全部标注启发可对齐，可核查检索过程究竟漏了哪篇。
2. 按标注启发篇数分层，合格题中只需一篇、两篇、三篇启发的题目各有 1、33、14 道。分别取 1、6、3 道，让小样本涵盖单篇启发和多篇组合。
3. 每层将字符串 `moose-chem-pilot-v1:<十进制题号>` 的 UTF-8 字节取 SHA-256，按摘要从小到大取足配额，最终按题号升序保存。题号为 0、4、6、16、20、32、35、38、49、50。选题在运行模型之前完成。这十题适合逐题比较，代表范围仅限所选的化学任务。

固定版本的原表 SHA-256 为 `6ebd5c313319e9819c590db26fb9c35a721ede8b5736a3537cb4a6865f999e99`，300 篇语料为 `82330f52261cd61cc6da234f4ea122d09ef293b583b08acc7c7c4557a6bf3108`。[原版论文](https://arxiv.org/html/2410.07076)
