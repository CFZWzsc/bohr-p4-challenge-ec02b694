---
name: bounded-param-opt-contract-studio
description: 面向有界科研实验参数优化任务的确定性网格求解、多版本方案十进制核算与前瞻合规核验工坊。解析真实文献与前瞻预约价目契约，精确枚举可执行离散网格基数、计算逐方案修复路线并按领域匹配实验严谨性规范，交付全契约结构化成果与高深度优化协议。
---

# 有界实验参数优化契约工坊（Bounded Param Opt Studio）

## 一、输入输出契约与严禁探查红线
- **输入目录**：`/input/case.json`、`/input/task.md` 及全部真实科研材料（支持 `.pdf/.xlsx/.docx/.csv/.tsv/.md/.txt/.json/.yaml`）。
- **中间简报**：`/app/work/opt_intake_brief.md`（内含精确网格基数、十进制费用与违例账本、逐方案修复路线、逐字引文库及原样 `output_contract`）、`/app/work/opt_facts.json`、`/app/work/source_extracts.md`。
- **核心结构交付**：`/app/output/result.json`（推荐 `<= 20,500 B`，硬上限 `<= 21,500 B`，必填精确 `case_id`、`status`、`sources`、`uncertainties`、`change_records`、`confirmation_items`、`evidence` 及 `output_contract` 100% 根键与嵌套键）。
- **路径型与伴随交付**：凡 `output_contract` 声明的路径型文件（`.md`/`.csv`/`.json`）均须实体落盘至 `/app/output/` 且 JSON 对应字段填相对路径（严禁 `null`）；同步保留复现伴随件 `sequential-search-schedule.json` 与 `optimization-audit-summary.json`。
- **严禁浪费轮次**：**严禁**执行 `python3 -c`、`list_dir /skills/weekly-skill/`、读取 `/skills/weekly-skill/scripts/*.py` 源码或编写临时一次性脚本；所有文件提取、网格枚举、十进制核算与门禁核验均由统一入口脚本完成。

## 二、标准五轮 `intake` 先行执行闭环（消除草稿早停）
1. **第 1 轮（预计算与伴随表落盘 `intake`）**：立刻执行：
   ```bash
   python3 /skills/weekly-skill/scripts/run_skill.py intake --input /input --work /app/work --output /app/output
   ```
   静默解析全部源材料并建立正文与表格行逐字索引，精确计算有界离散网格基数（`raw_grid_points -> excluded_by_mutual_exclusion -> admissible_grid_points`）、各版本十进制分项费用与去重违例参数数、逐方案网格钳位修复路线，在 `/app/output/` 预生成 `pareto-tradeoff-matrix.csv`（或契约声明 `.csv`）与 `sequential-search-schedule.json`，**绝不提前写入 `/app/output/result.json`**，防止评估早停打断主代理深度撰写。
2. **第 2 轮（单轮并行读取）**：同轮并行 `read_file` 读取 `/input/case.json`、`/input/task.md` 与 `/app/work/opt_intake_brief.md`（仅当多页 PDF 需补查原文细节时追加读取 `/app/work/source_extracts.md`）。
3. **第 3 轮（一次直写 14–18 KB 深度协议报告）**：调用 `write_file` 一次写完 `/app/output/<declared_md>`（默认 `optimization-protocol-report.md`），严格使用连续编号 `## 1.` 至 `## 9.`（严禁跳号或单词截断）：
   - **第 1 节**：基于真实响应指标提出 **H1–H3 可证伪科学假设**、操作化计量读出口径与定量否证判据；
   - **第 2–3 节**：完整列出有效天花板、精确可执行离散网格基数、分轴点数与耦合互斥剔除机理；
   - **第 4–5 节**：完整呈现多版本十进制费用账本（并列报告 `hard_violation_count` 与 `distinct_violated_parameters` 避免重合天花板误读）、逐版修订差异（`v1 -> v2 -> v3`）及 Pareto 边际效率权衡；
   - **第 6 节**：给出两阶段有界序贯排程（阶段一拉丁/析因筛选与中心点纯误差重复 + 阶段二可执行网格内受约束 EI/LCB 补点、代理不确定度披露及定量停机判据）；
   - **第 7 节**：为**每一套被拒绝候选方案**给出具体参数钳位修复路线（调整量、新十进制费用/机时/窗口与确认责任人），并附全不可行冲突停机升级协议；
   - **第 8–9 节**：按领域匹配严谨性规范、SAMPL 五元组分析计划、止损安全边界、逐字证据表与分类确认清单。
4. **第 4 轮（一次直写全契约 `result.json`）**：调用 `write_file` 一次写完 `/app/output/result.json`（目标 `<= 20,500 B`），完整涵盖 `output_contract` 全部根键与嵌套键、精确网格基数、多版本审核与修复路线、逐字 `evidence` 及待确认清单。
5. **第 5 轮（非破坏核验并立即收口 `audit --autofix`）**：执行：
   ```bash
   python3 /skills/weekly-skill/scripts/run_skill.py audit --autofix --input /input --work /app/work --output /app/output
   ```
   绝不覆盖你撰写的报告与分析结论，自动执行 `>= 0.90` 引文逐字对齐、声明路径落盘校验、前瞻诚实审查、伴随件 `optimization-audit-summary.json` 输出及词安全无损压缩。回显 `"audit_passed": true` 后**立刻停止调用工具并输出简明中文总结**；若 `"audit_passed": false`，仅针对 `issues` 一次修复并复跑。

## 三、领域自适应严谨性与状态枚举决策表
- **严禁跨领域套用医学术语**：
  - 物理/材料/电池/化工/催化等工程案例默认采用 **Engineering DoE / ISO-17025 / Metrology Rigor**（空白基片、标准参比、中心点纯误差 $\sigma_e$ 重复、按窗口区组随机化、盲码计量、机构 EHS 联锁审批），**严禁出现 ARRIVE、CONSORT、IRB、IACUC 字样**；
  - 仅当输入明确涉及动物体内实验时启用 ARRIVE 2.0，仅当涉及临床人体试验时启用 CONSORT 2025。

| 输入与可行性状态 | 必填 `status` | `recommended_version_id` | 刚性门禁 |
|---|---|---|---|
| 至少 1 套方案满足全部硬约束 | `"success"` | 可行 Pareto 非支配前沿版本 ID | 严禁在可解案例上误标 `"partial"` |
| 全部候选方案均触碰硬约束 | `"infeasible_escalate"` | `"none_feasible_require_downgrade"` | 严禁推荐越界方案；输出网格钳位降级与升级路径 |
| 输入目录或 `case.json` 缺失 | `"missing_input"` | `"none"` | 平稳退出（exit 0）并诚实说明缺失项 |
| `case.json` 为空且无有效材料 | `"empty_input"` | `"none"` | 平稳退出（exit 0）并诚实说明空输入状态 |

## 四、前瞻诚实铁律与交付前六项硬门禁
- **前瞻边界**：绝不宣称已完成湿实验开机、已测得未来响应数值、已锁定供应商绑定商业报价或已获正式安全许可；所有待决仪器校准、安全联锁、实时核价与计量复核均登记入 `confirmation_items`。
- **交付前六项硬门禁**：
  1. `case_id` 与 `/input/case.json` 完全一致，`output_contract` 全部根键与嵌套键 100% 覆盖非空；
  2. 声明路径文件（`.md`/`.csv`/`.json`）均落盘于 `/app/output/`，JSON 对应字段为相对路径（严禁 `null`）；
  3. 伴随复现文件 `sequential-search-schedule.json` 与 `optimization-audit-summary.json` 同步存在且字段自洽；
  4. `/app/output/result.json` 严格控制在 `<= 20,500 B`（硬限 `<= 21,500 B`），逐字引文与定位锚点无截断；
  5. 协议报告章节严格连续 `## 1.` 至 `## 9.`，具备可证伪假设 H1–H3、逐方案修复路线、零英文单词腰斩、零跨领域医学术语污染；
  6. CLI 标准输出 `<= 2 KB`、标准错误恒为 `0 B`。

## 五、离线模式速查与专题参考
- **常用模式**：
  - `intake`：静默解析并预计算网格基数、十进制账本与伴随表（严禁早写 `result.json`）；
  - `audit`：只读核验契约、路径、前瞻诚实与字节上限；
  - `audit --autofix` / `finalize`：非破坏引文对齐、伴随总结生成与词安全无损压缩收口；
  - `oneshot`：独立离线全链路运行（供三态冒烟与离线复现）；
  - `--selftest`：运行六场景离线对抗自检套件。
- **专题参考文档**：
  - `references/bounded_optimization_rules.md`（有限域网格基数、双语法互斥、十进制账本、修复路线与序贯停机）
  - `references/prospective_honesty_and_controls.md`（领域自适应 DoE / ISO-17025 严谨性、SAMPL 五元组与前瞻护栏）
