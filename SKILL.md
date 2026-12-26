---
name: exp-bounded-pareto-optimizer
description: 面向受约束实验参数优化建议任务，静默解析真实科研源材料、有限参数域、设备/材料/安全硬边界、互斥与耦合规则、历史观测数据及前瞻费用预约契约，完成精确十进制预算与窗口核算、QR-Ridge 代理不确定度评估、多版本方案 Pareto 前沿排序与序贯搜索排程，产出可独立复核的优化协议报告与全量契约 result.json。
---

# 受约束实验参数优化与 Pareto 权衡工作流

本技能用于存在有限参数域、设备/材料/安全硬限值、资源预算与预约窗口约束的实验方案参数优化。
**强制执行纪律**：全程禁止运行 `ls`、`cat`、`wc`、`stat`、`python3 -c` 或自写临时计算脚本，严禁读取 `/skills/weekly-skill/scripts/*.py` 与 `exp_opt_engine/*.py` 源码；所有源文档解析、网格展开、Pareto 权衡与契约核验均经下述固定 4 步完成。

## 1. 勘察源材料并预计算可行域、Pareto 权衡与代理模型（`inspect`）

```bash
python3 /skills/weekly-skill/scripts/opt_cli.py inspect --input /input --work /app/work --output /app/output
```

- 静默读取 `/input/` 下全部真实文件（JSON/MD/TXT/CSV/TSV/PDF/DOCX/XLSX），完整原文写入 `/app/work/corpus_extract.md`。
- 生成紧凑高信噪比预计算简报 `/app/work/opt_dossier.md`，内嵌原样 `output_contract`、有限参数域交集、互斥与耦合审查、多版本方案精确 `Decimal` 费用/机时/预约窗口表、Pareto 支配与边际成本权衡、QR-Ridge 代理指标及逐字引文。
- 预生成非 `result.json` 的辅助表格与排程文件（如 `pareto-frontier.csv`、`search-schedule.json`、`observations.csv`），**绝不在第 1 轮预写空 `result.json`**。

## 2. 并行读取契约与简报，按需渐进加载参考规范

同一轮并行 `read_file` 读取 `/input/case.json` 与 `/app/work/opt_dossier.md`（仅需补查多页原文细节时再读 `/app/work/corpus_extract.md`）。遇到下列专项情形时，再按需读取对应参考文档（无需一次全读）：

- 步进网格交集、互斥/耦合拦截、Pareto 边际权衡或全不可行冲突降级：`references/feasible_domain_and_pareto.md`
- 历史观测代理拟合、`LOOCV`/95% 预测区间、观测盒外推警戒或无观测锚点策略：`references/surrogate_and_sequential_search.md`
- 前瞻规划认识论边界、逐字证据锚定、原生状态枚举与 22 KB 体积治理：`references/prospective_contract_and_audit.md`

## 3. 核心科学约束与诚实边界

1. **有限域与硬边界**：所有建议参数须严格落在名义域与设备/材料/安全四重上限交集及步进网格内，未映射约束如实记入 `unapplied_constraints`。
2. **互斥与全不可行拦截**：触发互斥或耦合不等式的方案严禁标为可行；若全部候选方案越界或可行网格为空，必须置 `recommended_version_id = "none_feasible_require_downgrade"` 并给出最小松弛审批项、降级参数与终止判据。
3. **代理不确定度与外推警戒**：明确区分 QR-Ridge 代理预测（附 `R²`、`sigma`、`LOOCV_RMSE`、95% 预测区间）与实测值；落出历史观测边界盒的推荐须标为待验证外推假设；无可用观测时仅给探索锚点，绝不编造预测最优。
4. **精确资源算术**：逐项复算机时、试剂、耗材、固定启动费及预约窗口 `ceil(N / samples_per_window)`；单次费率缺失时预算比较保持 `null`。
5. **严格前瞻口径**：绝不宣称已完成湿实验开机、测得未来响应、取得商业正式报价或已获 EHS/伦理批准，所有待确认门槛写入 `confirmation_items`。

## 4. 分两轮直写交付物并执行非阻塞核验收口（`finalize --autofix`）

1. **写入协议报告**（按 `output_contract` 声明的 Markdown 路径，默认 `/app/output/optimization-protocol-report.md`）：一次完整交代可检验假设、变量与对照重复、有限域与约束审查、响应口径与预测不确定度、Pareto 成本-响应边际权衡、多阶段序贯搜索与定量停止判据、风险降级升级及确认清单。
2. **写入 `/app/output/result.json`**：
   - 包含精确 `case_id`、`output_contract` 全部顶层与嵌套键、逐字 `evidence`（`source`+`location`+`quote`）、`uncertainties` 与 `confirmation_items`；
   - 遵循 `output_contract.status` 原生枚举：常规可求解案例填写正常态（默认 `"answered"`，**严禁对正常案例降级为 `"partial"`**）；仅在全不可行或输入缺失/为空时分别使用对应降级或 `insufficient_evidence` 状态。
3. **运行非阻塞契约核验与无损压缩**：

```bash
python3 /skills/weekly-skill/scripts/opt_cli.py finalize --input /input --work /app/work --output /app/output --autofix
```

- 恒定退出码 `0`：**绝不覆盖有效科学正文、绝不误将正常案例降级为 `"partial"`**；自动补齐偶发遗漏的契约键或路径文件，核查引文与前瞻边界，超 `22,528 B` 时在保护全部引文与契约键前提下无损压缩。
- 回显 `"ok": true` 且 `result_json_bytes <= 22528` 后**立刻停止工具调用**，输出简明中文优化结论并结束。

## 异常与边界速查

| 情形 | 规范处置 |
|---|---|
| 输入目录缺失或 `case.json` 为空 | 诚实输出 `insufficient_evidence`（或契约对应缺失态），零编造，退出码 0 |
| 全部候选方案触碰硬边界/互斥/预算 | 禁止强推；置 `none_feasible_require_downgrade`，给降级参数与负责人审批项 |
| 观测不足或共线无法拟合代理 | 如实披露模型状态；有可行观测则取已观测最优，否则仅给探索锚点 |
| 推荐点落出观测边界盒 | 明确标注外推轴与待验证假设，要求首轮补做确认实验 |
| `result.json` 超过 22,528 B | 由 `finalize --autofix` 切换紧凑序列化并压缩长评述句，严格保留逐字引文 |
