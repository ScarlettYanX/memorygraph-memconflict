# Trace 命名和检索

按实验、Persona、Session、题号或消息区间定位。作答请求用 dsh-answer__request-序号__UTC时间，官方评审用 official-llm-judge__request-序号__UTC时间。Dream 批次使用消息区间，批内目录使用 attempt-序号__UTC时间。

旧目录名的 32 位十六进制后缀是随机 UUID，只用于区分请求。traces/trace-name-index.csv 记录旧路径与可读入口的映射。traces/by-case 内的入口指向原始记录。

修复后的作答 trace 同时保留收到的 DSH 请求、实际发给模型的请求、模型原始响应、返回给 DSH 的结构化 Recall 调用及请求汇总。DSH 仍通过原生 MCP Recall 执行检索，官方评分仍使用原有评测函数。服务端模型、硬件和 Dream 配方沿用同一配置。
