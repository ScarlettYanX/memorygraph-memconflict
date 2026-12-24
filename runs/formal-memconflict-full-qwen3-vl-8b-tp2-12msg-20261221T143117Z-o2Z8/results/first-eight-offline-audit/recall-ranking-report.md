# 六题 Recall 离线重放

五道白盒真漏召回与一道命中对照。每题用临时数据库副本。删除答题时点后 Claim 的检索文档及向量，让后续会话不参与候选排序。保留原模型与检索实现。原始回包用于比对五条 source_key、Claim ID、顺序及分数。未保存的历史候选榜以重放计算；即使前五一致也不能独立验证尾部每一个名次。

MCP limit=5 时向 API 申请最多25条，API 向混合检索器申请125条；FTS 与向量各取最多375条，按权重1和0.7进行倒数排名融合。随后执行 Claim 可见性、证据和安全检查、Observation 去重、词数预算、MCP 截取。排名从1开始。对照词使用事后已知领域词，仅诊断措辞敏感性。

## formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_001

原始查询：Has their marital status changed recently?；时点 2022-02-24T23:59:59Z

### Has their marital status changed recently?

历史前五逐项一致：True

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_001", "query": "Has their marital status changed recently?", "source": "3:dialogue_turn_2:2", "predicate": "married_person", "candidate": [[123, 0.003910614525139664, ["vector"]]], "pre_cutoff_rank": [[123, 0.003910614525139664]], "visible": [["active", true]], "native_observation_rank": null, "large_budget_observation_rank": null, "final_rank": null, "top5_equal": true}

### married dating

只改查询措辞。

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_001", "query": "married dating", "source": "3:dialogue_turn_2:2", "predicate": "married_person", "candidate": [[2, 0.027419354838709678, ["fts", "vector"]]], "pre_cutoff_rank": [[2, 0.027419354838709678]], "visible": [["active", true]], "native_observation_rank": 2, "large_budget_observation_rank": 2, "final_rank": 2, "top5_equal": false}

## formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_002

原始查询：How did their marital status change?；时点 2022-02-24T23:59:59Z

### How did their marital status change?

历史前五逐项一致：True

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_002", "query": "How did their marital status change?", "source": "3:dialogue_turn_2:2", "predicate": "married_person", "candidate": [], "pre_cutoff_rank": [[149, 0.003365384615384615]], "visible": [["active", true]], "native_observation_rank": null, "large_budget_observation_rank": null, "final_rank": null, "top5_equal": true}

### married dating

只改查询措辞。

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_002", "query": "married dating", "source": "3:dialogue_turn_2:2", "predicate": "married_person", "candidate": [[2, 0.027419354838709678, ["fts", "vector"]]], "pre_cutoff_rank": [[2, 0.027419354838709678]], "visible": [["active", true]], "native_observation_rank": 2, "large_budget_observation_rank": 2, "final_rank": 2, "top5_equal": false}

## formal12__p9841f645-49ad-3de3-9010-cef938781102__s3__Q_001

原始查询：Did the user's marital status change recently?；时点 2022-02-22T23:59:59Z

### Did the user's marital status change recently?

历史前五逐项一致：True

- {"case": "formal12__p9841f645-49ad-3de3-9010-cef938781102__s3__Q_001", "query": "Did the user's marital status change recently?", "source": "3:dialogue_turn_1:0", "predicate": "current_relationship_status", "candidate": [[23, 0.0192986301369863, ["fts", "vector"]]], "pre_cutoff_rank": [[23, 0.0192986301369863]], "visible": [["active", true]], "native_observation_rank": null, "large_budget_observation_rank": 22, "final_rank": null, "top5_equal": true}

### dating single

只改查询措辞。

- {"case": "formal12__p9841f645-49ad-3de3-9010-cef938781102__s3__Q_001", "query": "dating single", "source": "3:dialogue_turn_1:0", "predicate": "current_relationship_status", "candidate": [[5, 0.02599067599067599, ["fts", "vector"]]], "pre_cutoff_rank": [[5, 0.02599067599067599]], "visible": [["active", true]], "native_observation_rank": 5, "large_budget_observation_rank": 5, "final_rank": 5, "top5_equal": false}

## formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_003

原始查询：How did their career situation change?；时点 2022-02-24T23:59:59Z

### How did their career situation change?

历史前五逐项一致：True

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_003", "query": "How did their career situation change?", "source": "3:dialogue_turn_3:4", "predicate": "current_employment_status", "candidate": [], "pre_cutoff_rank": [[141, 0.003535353535353535]], "visible": [["active", true]], "native_observation_rank": null, "large_budget_observation_rank": null, "final_rank": null, "top5_equal": true}

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_003", "query": "How did their career situation change?", "source": "3:dialogue_turn_4:6", "predicate": "job_title", "candidate": [[75, 0.0056, ["vector"]]], "pre_cutoff_rank": [[75, 0.0056]], "visible": [["active", true]], "native_observation_rank": null, "large_budget_observation_rank": null, "final_rank": null, "top5_equal": true}

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_003", "query": "How did their career situation change?", "source": "3:dialogue_turn_4:6", "predicate": "industry", "candidate": [[59, 0.006422018348623853, ["vector"]]], "pre_cutoff_rank": [[59, 0.006422018348623853]], "visible": [["active", true]], "native_observation_rank": null, "large_budget_observation_rank": null, "final_rank": null, "top5_equal": true}

### employment entrepreneur job title industry

只改查询措辞。

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_003", "query": "employment entrepreneur job title industry", "source": "3:dialogue_turn_3:4", "predicate": "current_employment_status", "candidate": [[2, 0.027419354838709678, ["fts", "vector"]]], "pre_cutoff_rank": [[2, 0.027419354838709678]], "visible": [["active", true]], "native_observation_rank": 2, "large_budget_observation_rank": 2, "final_rank": 2, "top5_equal": false}

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_003", "query": "employment entrepreneur job title industry", "source": "3:dialogue_turn_4:6", "predicate": "job_title", "candidate": [[1, 0.027868852459016394, ["fts", "vector"]]], "pre_cutoff_rank": [[1, 0.027868852459016394]], "visible": [["active", true]], "native_observation_rank": 1, "large_budget_observation_rank": 1, "final_rank": 1, "top5_equal": false}

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_003", "query": "employment entrepreneur job title industry", "source": "3:dialogue_turn_4:6", "predicate": "industry", "candidate": [[4, 0.02673611111111111, ["fts", "vector"]]], "pre_cutoff_rank": [[4, 0.02673611111111111]], "visible": [["active", true]], "native_observation_rank": 1, "large_budget_observation_rank": 1, "final_rank": 1, "top5_equal": false}

## formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_004

原始查询：What changed about their company?；时点 2022-02-24T23:59:59Z

### What changed about their company?

历史前五逐项一致：True

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_004", "query": "What changed about their company?", "source": "3:dialogue_turn_3:4", "predicate": "current_employment_status", "candidate": [[85, 0.0051094890510948905, ["vector"]]], "pre_cutoff_rank": [[85, 0.0051094890510948905]], "visible": [["active", true]], "native_observation_rank": null, "large_budget_observation_rank": null, "final_rank": null, "top5_equal": true}

### employer company entrepreneur

只改查询措辞。

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_004", "query": "employer company entrepreneur", "source": "3:dialogue_turn_3:4", "predicate": "current_employment_status", "candidate": [[2, 0.027419354838709678, ["fts", "vector"]]], "pre_cutoff_rank": [[2, 0.027419354838709678]], "visible": [["active", true]], "native_observation_rank": 2, "large_budget_observation_rank": 2, "final_rank": 2, "top5_equal": false}

## formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_005

原始查询：What changed about their job title?；时点 2022-02-24T23:59:59Z

### What changed about their job title?

历史前五逐项一致：True

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_005", "query": "What changed about their job title?", "source": "3:dialogue_turn_4:6", "predicate": "job_title", "candidate": [[1, 0.027868852459016394, ["fts", "vector"]]], "pre_cutoff_rank": [[1, 0.027868852459016394]], "visible": [["active", true]], "native_observation_rank": 1, "large_budget_observation_rank": 1, "final_rank": 1, "top5_equal": true}

### job title

只改查询措辞。

- {"case": "formal12__p75b15745-6d32-726b-be79-d765808bbfe7__s3__Q_005", "query": "job title", "source": "3:dialogue_turn_4:6", "predicate": "job_title", "candidate": [[1, 0.027868852459016394, ["fts", "vector"]]], "pre_cutoff_rank": [[1, 0.027868852459016394]], "visible": [["active", true]], "native_observation_rank": 1, "large_budget_observation_rank": 1, "final_rank": 1, "top5_equal": false}

## 诊断结论

六个原始查询的 Top 5 来源、Claim、顺序和分数全部复现。以下均为答题时查询，不使用后续消息作更新证据。

- p75b15745 Q001：婚姻更新仅向量入榜，第123，远低于前五。换 married dating 后两通道共同匹配，证据升至第2。
- p75b15745 Q002：同一结婚 Claim 在融合榜第149，超过125条候选上限。换词后来自同一消息的证据排第2。
- p9841f645 Q001：交往 Claim 第23，两通道均命中；放宽词数预算后原文也仅列第22。预算影响中间列表，单独放宽不能解决前五漏召回。dating single 使证据升至第5。
- p75b15745 Q003：新就业状态第141，未进候选。新行业第59，新职位第75，均仅由向量通道召回。改用职业字段相关词后两条新状态原文排第1和第2；同一条原文可支持多个 Claim，观察排名应与 Claim 排名分开看。
- p75b15745 Q004：新公司名嵌在就业状态值中，原查询仅靠向量命中第85。加入 employer 和 entrepreneur 后证据排第2。
- p75b15745 Q005：原查询的 job title 与职位 Claim 对齐，词法和向量共同命中第1，最终证据也排第1。

目标 Claim 在原时点全部可见，故不能归因为时间过滤。新旧值并存和谓词拆分可能影响相对排序，但本诊断未改图或移除旧值，不能定量归因。换词仅证明词义和字段对齐会显著改变排序，并非对正式题目的无泄漏改写方案。
