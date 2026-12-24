# 仅用原题面的关键词改写

固定停用词过滤、保留词序、去重。查询文件在核验复核题证据前冻结。复核集按评分落盘顺序取先前首八题之外的前六题。两组均在相同临时数据库前缀上重放原生 MCP；时间点、五条上限和词数预算不变。命中按指定直接更新原文的 source_key 判定，不等同于 Judge 打分。融合名次取能返回该原文的支持 Claim 的最佳名次；125 名之后未进候选。多条原文按表中顺序一一对应。

|样本|原查询 → 改写|更新原文|融合排名 原 → 新|最终前五位置 原 → 新|复现原前五|
|---|---|---|---|---|---|
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_001 | Has their marital status changed recently? → marital status | 3:dialogue_turn_2:2 | 123 → 166 | — → — | True |
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_002 | How did their marital status change? → marital status | 3:dialogue_turn_2:2 | 149 → 166 | — → — | True |
| formal12__p9841f645-49ad-3de3-9010-cef938781102__s3__Q_001 | Did the user's marital status change recently? → marital status | 3:dialogue_turn_1:0 | 23 → 6 | — → 5 | True |
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_003 | How did their career situation change? → career situation | 3:dialogue_turn_3:4, 3:dialogue_turn_4:6 | 141/59 → 149/54 | —/— → —/— | True |
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_004 | What changed about their company? → company | 3:dialogue_turn_3:4 | 85 → 86 | — → — | True |
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_005 | What changed about their job title? → job title | 3:dialogue_turn_4:6 | 1 → 1 | 1 → 1 | True |
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s4__Q_001 | Did the user's work status change recently? → work status | 4:dialogue_turn_1:0, 4:dialogue_turn_2:2 | 14/26 → 2/18 | —/— → 2/— | True |
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s4__Q_002 | What changed in the user's work status? → work status | 4:dialogue_turn_1:0, 4:dialogue_turn_2:2 | 2/39 → 2/18 | 2/— → 2/— | True |
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s4__Q_003 | Did the user's health status change recently? → health status | 4:dialogue_turn_1:0 | 37 → 7 | — → — | True |
| formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s4__Q_004 | What changed in the user's health status? → health status | 4:dialogue_turn_1:0 | 27 → 7 | — → — | True |
| formal12__p9841f645-49ad-3de3-9010-cef938781102__s4__Q_001 | Has the user's social status changed recently? → social status | 4:dialogue_turn_1:0 | 149 → 146 | — → — | True |
| formal12__p9841f645-49ad-3de3-9010-cef938781102__s4__Q_002 | How has the user's social status changed? → social status | 4:dialogue_turn_1:0 | 156 → 146 | — → — | True |
诊断组和复核组的指定更新原文 Top 5 题级命中各从 1/6 增至 2/6。十二题均复现原始前五。复核仅两个 Persona、三个主题，且有成对问法；不建议据此修改正式配置。
