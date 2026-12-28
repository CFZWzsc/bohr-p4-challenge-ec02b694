---
name: experiment-evidence-workflow
description: 约束实验参数优化（ParetoDomainDirectEngine v3）
---

# 约束实验参数优化（ParetoDomainDirectEngine v3）

## 任务定位与核心能力

本技能面向受硬约束限定的实验参数优化场景，以 `ParetoDomainDirectEngine v3` 流程完成端到端交付。工作方式可概括为：静默完成文献与报价合同 ingestion，使用预计算 Pareto 支配关系保证效率，为代理模型预测提供不确定区间，按序排布搜索调度，由 Agent 以两轮直接撰写协议与契约，并通过保留引文的压缩闸门校验产出。

环境约定：技能挂载于 `/skills/weekly-skill`，输入位于 `/input`（含 `case.json` 与各类材料），产出写入 `/app/output`，中间产物写入 `/app/work`。

## 分工边界

| 角色 | 职责 |
| --- | --- |
| Python `prepare` | 解析输入、计算 Decimal 成本、Pareto 指标与调度、生成 brief 及预计算输出 |
| Agent | 直接撰写 `optimization-protocol-report.md` 正文 |
| Agent | 一次性直接写出完整契约 `result.json` |
| Agent | 读取 `case.json` 与 `/app/work/pareto_brief.md`，**不自行计算成本** |
| `verify --autofix` | 非破坏性校验与有限长度压缩 |
| Agent | 当 `"ok": false` 时依据 `fail_reasons` 做一次定向修复 |
| Agent | 最终回复只输出简短中文优化结论 |

## 阶段一：prepare（静默预处理）

执行预处理命令，全程静默，不要额外探查：

```bash
python3 /skills/weekly-skill/scripts/run_skill.py prepare --input /input --work /app/work --output /app/output
```

该阶段负责：

1. 解析 `/input` 下全部 PDF/CSV/MD/JSON 来源。
2. 将非表格全文语料写入 `/app/work/source_corpus_full.md`。
3. 抽取有限参数取值域与步长网格。
4. 抽取设备、物料、安全上限与互斥约束。
5. 预计算 3 个版本的逐项 Decimal 成本与预约窗口。
6. 预计算 Pareto 支配关系与顺序搜索调度。
7. 产出 `/app/output/pareto-tradeoff-matrix.csv` 与 `/app/output/sequential-search-schedule.json`。
8. 产出紧凑的 `/app/work/pareto_brief.md`，体积 `<= 6.5 KB`，其中内嵌 `output_contract`。

## 阶段二：并行读取

在同一轮内并行 `read_file` 读取 `/input/case.json` 与 `/app/work/pareto_brief.md`。仅当需要多页 PDF 细节时再读取 `/app/work/source_corpus_full.md`。成本明细、Pareto 指标与逐字引文一律从 brief 中引用，不重新推算。

## 阶段三：撰写优化协议报告（第 3 轮）

以单次 `write_file` 写出 `/app/output/optimization-protocol-report.md`，需覆盖：

- 可检验假设与变量的操作性定义；
- 对照、重复设置，以及 3 版本取值域与互斥性复核；
- 响应指标测量方式与代理/经验不确定区间；
- 多阶段顺序搜索与贝叶斯搜索步骤，以及量化的收敛停止判据；
- Pareto 成本—响应边际权衡；
- 松弛、降级、人工升级与终止规则；
- 安全与伦理确认清单。

## 阶段四：写出 result.json（第 4 轮）

以单次 `write_file` 写出 `/app/output/result.json`。要求：

- 填入准确的 `case_id` 与诚实的 `status`；
- 100% 镜像 `/input/case.json -> output_contract` 的根键与嵌套键；
- 领域对象与数组除零违规列表外均非空（零违规处用 `[]`）；
- 含 3 个版本、自洽的成本与窗口、Pareto 权衡；
- 含不确定区间、停止判据、冲突降级升级路径；
- 含逐字证据、`sources`、`uncertainties`、`confirmation_items`、`change_records`；
- 保持前瞻边界，所有待定事项统一放入 `confirmation_items`。

字节预算：`result.json` 控制在 21800 UTF-8 字节以内，绝不超过 22528 字节；超过 `24 KB` 时只触发评述性文本压缩。

### result.json 根键骨架

```json
{
  "case_id": "string",
  "status": "success",
  "recommended_version_id": "string",
  "output_contract_mirror": {
    "case_id": "string",
    "status": "string",
    "summary": "string",
    "pareto_recommendation": {"recommended_version_id": "string", "stopping_criterion": "string"},
    "candidate_evaluations": [],
    "evidence": [],
    "protocol_report": {"type": "path", "value": "optimization-protocol-report.md"},
    "pareto_matrix": {"type": "path", "value": "pareto-tradeoff-matrix.csv"}
  },
  "versions": [
    {"version_id": "string", "itemized_costs": [], "booking_windows": [], "feasible": true, "exclusivity_checks": []}
  ],
  "pareto_tradeoff": {"dominance_relations": [], "cost_response_marginal_efficiency": []},
  "uncertainty_intervals": [],
  "sequential_search": {"stages": [], "step_grid": [], "stop_criteria": []},
  "conflict_downgrade_route": {"relaxation": [], "downgrade": [], "escalation": [], "termination": []},
  "evidence": [{"source": "string", "location": "string", "quote": "string"}],
  "sources": [],
  "uncertainties": [],
  "confirmation_items": [],
  "change_records": []
}
```

`status` 允许的字面量为 `"success"`、`"infeasible_escalate"`、`"partial"`。若三个版本均触犯硬约束，则 `recommended_version_id: "none_feasible_require_downgrade"`，且不得把硬约束违规标注为 `feasible`。

## 阶段五：校验与定向修复

`result.json` 写出后立即执行：

```bash
python3 /skills/weekly-skill/scripts/run_skill.py verify --input /input --work /app/work --output /app/output --autofix
```

校验行为：保留报告与 `result.json`，仅压缩超过 `24 KB` 的长评述；`quote`、`verbatim_quote`、`source`、`location`、`path`、`case_id`、`version_id` 字段受保护不被截断；去空白与标点后的引文对齐度需 `>= 0.90`。

- 若返回 `"ok": true`：立即停止一切工具调用。
- 若返回 `"ok": false`：依据 `fail_reasons` 做一次定向修复，然后重跑 `verify --autofix`，不再反复改写字节数。

## 质量与安全红线

- 不得读取 `/skills/weekly-skill/scripts/` 下的脚本源码；不得复用 `templates/*` 离线模板；不得使用 `/app/output` 中预渲染辅助件。
- 不新建 `calc.py`、`patch.py` 之类脚本；不用 `python3 -c`、`stat`、`ls`、`wc` 做探测。
- 不得声称已完成湿实验启动、已测得未来响应数据、已取得有约束力的商业报价、已获得 EHS/伦理批准。
- 所有未决事项进入 `confirmation_items`；`output_contract` 键须 100% 镜像。
- 输入缺失或为空时，冷静以退出码 0 结束。

## 最终回复规则

`verify` 回显 `"ok": true` 后，立即停止全部工具调用，仅输出一段简短的中文优化结论，随即结束。
