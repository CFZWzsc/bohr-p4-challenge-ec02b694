# 有界实验参数优化契约工坊（Bounded Param Opt Studio）提交说明

## 好任务

科研一线在制定实验参数优化方案时，常面临工艺目标、设备物理上限、多因子耦合禁区以及机时经费预算四重张力。通用对话流程容易暴露四类缺陷：一是忽略材料耐受上限或步进网格精度，难以给出精确可执行离散空间基数；二是遗漏双因子互斥或仪器待校准阻塞，对被拒绝的候选方案也缺乏可执行的网格钳位修复路线；三是估算样品费、窗口费与机时总账时出现浮点偏差，或在工科材料案例中生硬套用临床/动物医学术语；四是混淆前瞻方案与实测事实，把拟定参数写成已完成的湿实验结论或已获批的商业报价。

本课题聚焦“受约束实验参数优化建议”核心痛点，要求立足真实输入科研材料、显式有限参数域、耦合互斥约束与前瞻资源预约契约，对多版本候选工艺方案开展精确离散空间核算、逐方案修复推演、领域自适应严谨性审核及两阶段有界序贯搜索规划，交付可独立复核的深度协议与全契约结构化成果。

## 好作品

本作品以 100% 干净室架构构建了 5 模块解耦的 `scripts/param_opt_forge/` 领域引擎与薄型 `scripts/run_skill.py` 命令行入口，并配套专题参考文档（`references/bounded_optimization_rules.md`、`references/prospective_honesty_and_controls.md`）与独立的 ZSM-5 分子筛焙烧除模板剂工艺优化示例（`examples/zeolite_calcination_opt/`）：

1. **多格式静默摄取与逐字索引器（`bundle_reader.py`）**：
   - 支持 `.pdf/.xlsx/.docx/.csv/.tsv/.md/.txt/.json/.yaml` 全格式读取，所有可选依赖（`fitz`/`pdfplumber`/`pypdf`/`openpyxl`/`docx`/`yaml`）均封装在 `warnings.catch_warnings()` 与 `try/except ImportError` 内并配备纯标准库回退解析器，确保 `stderr = 0 B`；
   - 提供词边界安全截断 `truncate_word_safe`，杜绝英文单词腰斩，并将含精确网格基数、十进制账本、修复路线与逐字引文库的简报写入 `/app/work/opt_intake_brief.md`。
2. **精确离散网格枚举与十进制求解器（`bounded_grid_solver.py`）**：
   - 全程采用 `Decimal` 精确算术，显式枚举并区分天花板钳位后总点数（`raw_grid_points`）、耦合互斥剔除点数（`excluded_by_mutual_exclusion`）及最终可执行离散网格点数（`admissible_grid_points`），同时同步报告硬违例条款数与去重违例参数数（`distinct_violated_parameters`）；
   - 统一求解 `when` 等值型与 `conditions` 算符型双语法互斥、设备阻塞状态与分项/阶梯费用窗口账本，为每一套被拒绝候选方案自动计算最小网格钳位修复路线（含新参数、费用/机时/窗口变动与确认责任人），并生成阶段一拉丁/析因筛选 + 阶段二可执行网格内 EI/LCB 补点排程。
3. **领域自适应 DoE 严谨性与前瞻诚实审查器（`design_honesty_auditor.py`）**：
   - 自动识别工程材料/化工/电池领域并启用 **Engineering DoE / ISO-17025 / Metrology Rigor**（空白基片、标准参比、中心点纯误差 $\sigma_e$ 重复、按窗口区组随机化、盲码计量与 SAMPL 五元组），将 ARRIVE 2.0 与 CONSORT 2025 严格门控于动物体内与临床人体案例；
   - 通过句级否定感知护栏拦截伪造湿实验实测、虚假商业报价、虚假安全审批及可解案例误标 `"partial"`。
4. **五轮 `intake` 先行门禁与无损压缩打包器（`deliverable_packager.py`）**：
   - `intake` 阶段仅预渲染 `/app/output/pareto-tradeoff-matrix.csv` 与 `sequential-search-schedule.json` 而不写 `result.json`，彻底避免运行期早停覆盖主代理深度撰写；
   - `audit --autofix` / `finalize` 非破坏保留主代理报告与结论，生成连续 `## 1.`–`## 9.` 章节、H1–H3 可证伪假设与 `optimization-audit-summary.json`，执行 `>= 0.90` 引文对齐与词安全无损外置压缩（严格 `<= 20,500 B`，硬上限 `21,500 B`）。
5. **六场景对抗自检套件（`forge_selftest.py`）**：全面验证 `intake` 不早写 `result.json`、精确网格基数与修复路线、双语法互斥与全不可行升级、前瞻诚实陷阱、缺失/空输入、自定义路径门禁与 `>45 KB` 极端负载无损压至 `<= 20.5 KB`。

## 好效果

| 评估维度 | 无工具基础对话常见风险 | 本工坊确定性能力提升 | 适用边界声明 |
|---|---|---|---|
| 可执行网格与去重核算 | 缺乏精确离散点数核算，重合天花板易重复计数 | 精确枚举 `raw -> excluded -> admissible` 基数并并行输出去重违例参数 | 约束边界完全来源于输入文档，不臆测未披露物性极限 |
| 拒绝方案修复与全冲突降级 | 仅给“不可行”结论，缺乏可执行参数修复路径 | 为每套拒绝方案给出精确网格钳位修复、成本变动及全冲突停机升级协议 | 最终松弛或降级执行须经工艺工程师与安全主管签批 |
| 领域严谨性与统计规划 | 易在工科材料任务中误套动物/临床医学术语 | 按领域自动切换 ISO-17025 工程 DoE / ARRIVE / CONSORT 并配 SAMPL 五元组 | 样本量须由课题组依据阶段一纯误差 $\sigma_e$ 实测确认 |
| 前瞻诚实与交付合规 | 易发早停残缺草稿、越界实测或 JSON 超限 | 五轮 `intake` 先行 + 非破坏 `audit --autofix` + 词安全无损压缩 `<=20.5 KB` | 不替代真实实验室运行或机构 EHS 正式审批 |

- 离线 6/6 对抗自检、静态规范校验、三态冒烟测试及跨案例留出测试均零告警通过，`stdout < 2 KB`、`stderr = 0 B`。
