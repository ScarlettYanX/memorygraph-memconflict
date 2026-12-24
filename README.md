# MemoryGraph + MemConflict
MemoryGraph 图记忆与 MemConflict 评测的实验项目：用 Qwen3-VL-8B 做 Dream 抽取/更新，DSH 作答，官方评分器打分，并分析 Recall 与 bad case。

## 目录
- `src/`：适配器（日期归一化、证据片段、示例 ID 防护、重放包装）、流水线（Dream、断点续跑、原生 Recall、DSH、Judge）、CPU 查询扩展、只读审计脚本。
- `configs/`：JSON 语法的 YAML profile（基线 / 1-shot / 查询扩展）。
- `prompts/`：版本化抽取指令、示例与主题扩展词表。
- `scripts/`：初始化运行、启动 vLLM、断点续跑脚本。
- `tests/`：单元测试与 fixture。
- `vendor/memorygraph/`：上游固定版本源码（commit 见 `vendor/memorygraph.commit`，只读）；`vendor/official_scoring/`：官方评分代码与 tenacity 依赖。
- `docs/`：`active-deployment.diff`（旧部署对 dream_service 的拒绝追踪补丁）与 CPU 验证日志。
- `runs/`：实验运行产物。SQLite 在 db，请求证据在 traces，汇总在 reports；Dream/DSH/Judge 尝试名按实验、Persona、Session、目标、阶段、请求、UTC 排列。当前保留 `formal-*` 正式运行以及 `pilot-session3-q001`、`phase5-fp8-nothink`、`phase5-fp8-judge-repair` 三个被其引用的目录。
- `old/`：已归档、不再参与当前运行的旧实验记录（`old/runs/` 18 个旧 run、`old/cpu-runs/`、`old/bad-case-analysis__20261222T071902Z/`、`old/sources/`）。
- `local/`：个人本地文档与配置（AGENTS.md、PROGRESS.md、dsh.yaml、server-file-list.txt），不随仓库发布。

`old/` 与 `local/` 已在 `.gitignore` 中排除；`runs/` 中只有正式运行的汇总报告与代码快照入库，大体积产物（units、traces/wire、sample-records、数据集副本、SQLite）不入库。

## Policies and comparison
The baseline uses the native zero-shot provider and native challenge policy. The 1-shot profile uses the frozen neutral example, rehydrates unique excerpts, preserves the original validation and uses scoped Claim IDs. Date normalization maps an explicit date or partial month/year to the first UTC instant of that calendar period. This convention is recorded as normalization, not as precision from the source. Unparseable dates and invalid intervals quarantine the individual candidate with an audit record. They do not split the batch. Truncation and context errors can split. Time-normalized outputs and old outputs should be analyzed as separate variants.

## Entry points on 125
1. Use the existing VLM serving Python as MG_PYTHON and its vllm binary as VLLM_BIN if absent from PATH. Source scripts/env.sh before running Python module commands.
2. Initialize with: python scripts/new_run.py demo dream_1shot_fix --dataset /absolute/Step4_4.jsonl.gz --dsh /absolute/dsh
3. For an isolated probe, include --probe 4 1 48 on initialization and run: bash scripts/run_stage2_probes.sh RUN --persona FULL_PERSONA_ID
4. For a new or resumed evaluation, run: bash scripts/serve_vllm_tp2.sh RUN in a separate terminal, then bash scripts/run_resume_blocked.sh RUN --persona FULL_PERSONA_ID. Repeat --persona for multiple Personae. Select a run under this project's runs directory. A serving process already started for this run can be reused. New endpoints 18668 and 18669 are separate from the active run. The serving entry checks that selected GPUs are unused.
5. Expansion A is CPU-only: initialize with python scripts/new_run.py expansion-a eval_expansion_a, then python -m compare_expansion DB BANK AS_OF QUESTION --run RUN. It reuses a temporary SQLite copy. This command compares Recall and does not run answer generation or Judge.
6. For archived first-eight audits, run src/analysis/audit_cases.py or replay_recall.py from the archived experiment root with MG_AUDIT_OUT pointing to a new output directory.

Tests: source scripts/env.sh, then python -B -m unittest discover -s tests -v. docs/ holds the CPU-only verification logs. Full online new-layout execution was not performed while the existing experiment was active.
