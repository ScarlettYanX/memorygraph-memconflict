# MemConflict 全量评测失败分类
统计时点 2026-12-22T03:11:58.056603+00:00。阶段计数彼此独立。失败按尝试计数，拆批按拆分记录计数，阻塞按 Persona 计数。
## 进度
|指标|数值|
|---|---:|
|batches|2583|
|messages|28316|
|empty|417|
|raw_claims|24476|
|selected_observations|28316|
|extracted_entities|5308|
|extracted_claims|23149|
|proposals_total|21773|
|auto_eligible|14893|
|review_required|0|
|rejected|6880|
|stale|0|
|committed|14893|
|replayed|0|
|provider_calls|2828|
|offset_rejects|1116|
|reference_rejects|211|
|nonempty_zero_commit|181|
|Persona blocked|21|
|Persona running|4|
|Persona not_started|5|
## 失败、拆批与阻塞
|原因|失败尝试|拆批|阻塞 Persona|
|---|---:|---:|---:|
|缺时区|348|131|18|
|输出截断|46|7|0|
|谓词名非法|9|2|0|
|日期格式解析失败|18|6|3|
|示例 ID 泄漏|1|0|0|
|布尔值类型非法|6|3|0|
## 成功批次中的候选拒绝
同一提案可同时命中多个原因。以下仅对最终成功落盘的批次统计，避免失败重试重复计数。
|原因代码|次数|
|---|---:|
|confidence_below_review_floor|6880|
## 官方评分
评分方式：llm_judge=481
|官方指标|零分|适用题数|
|---|---:|---:|
|dynamic_answer_accuracy|276|421|
|update_awareness_and_order_consistency_score|276|421|
|updated_evidence_hit_at_5|320|421|
|updated_evidence_log_rank_score_at_5|320|421|
|conditional_answer_accuracy|11|30|
|correct_condition_evidence_hit_at_5|11|30|
|correct_condition_evidence_log_rank_score_at_5|11|30|
|static_answer_accuracy|23|30|
|conflict_recognition_score|29|30|
|truth_evidence_hit_at_5|26|30|
|truth_evidence_log_rank_score_at_5|26|30|
## 分类总结

- 时间字段是阻塞主因。366/428 次失败和 137/149 次拆批属于缺时区或日期解析错误，21 个阻塞 Persona 全部属于这两类。纯日期和短年份经整批重试与递归拆分放大成本。
- 成功批次中，417 批原始 Claim 为空，另有 181 批生成过 Claim 但最终零提交。空抽取不自动等于漏抽，需核对原文。适配层有 1,116 条偏移/摘录拒绝及 211 条实体引用拒绝；形成提案后还有 6,880 条因未达到最低审核置信度被拒。
- 已落盘的 481 道题均为官方 LLM Judge。310 道答案准确度为零，357 道对应证据前五命中为零。这是评测结果，需从原文、图谱与 Recall 进一步核验，不能直接当作 Judge 故障或全部归为漏抽。启动时的 DSH HTTP 400 已单独记录在旧作答 trace，勿并入 Dream 失败。
