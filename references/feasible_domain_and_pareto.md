# 有限参数域、硬边界与 Pareto 前沿权衡规范

本文供代理在处理复杂约束交集、多版本方案对比或全不可行冲突时按需查阅。

## 1. 有限参数域与有效安全交集

- **离散步进对齐**：所有候选数值必须采用精确十进制算术校核 `offset = (x - domain_min) mod step_size == 0`（或显式属于 `values/levels` 枚举集）；偏离步进档位的数值不可直接推荐开机。
- **四重上下限取交集**：
  - 有效下限 `eff_min = max(domain_min, hardware_floor, material_floor, safety_floor)`
  - 有效上限 `eff_max = min(domain_max, hardware_ceiling, material_ceiling, safety_ceiling)`
  - 必须显式标出哪一条物理/安全来源成为紧约束（例如材料热分解上限低于设备上限时，须标明 `material_ceiling` 生效）。
- **互斥规则与耦合不等式**：
  - 互斥规则在全部条件同时成立时触发，必须给出对应失效机理及降级方向；
  - 耦合约束（如累积热负荷 `T * t <= C`、配比和上限）须在网格展开与候选方案审查阶段同步拦截；
  - 无法映射到已知参数域的约束不得静默丢弃，须记入 `unapplied_constraints` 并交代缺失字段。

## 2. 多版本候选方案的 Pareto 支配与边际权衡

- **可行性优先原则**：仅在严格满足全部硬参数边界、互斥规则、耦合约束、预算上限、机时上限、预约窗口上限及设备可用性的方案之间划分 Pareto 前沿；任何触碰硬约束的方案一律归为 `infeasible_*` 并排除出推荐池。
- **非支配排序（Pareto Rank）**：在可行方案集合内按“优化目标更优且总费用/机时不更差，且至少一项严格更优”划分第 1 层非支配前沿与后续被支配层。
- **边际权衡指标**：
  - 单位响应成本 `cost_per_response_unit = total_cost / expected_response`；
  - 前沿相邻方案增量比 `Δcost / Δresponse`、`Δhours` 与 `Δbooking_windows`；
  - 在多可行前沿方案中，综合单位响应成本、对照完整度、安全前置项与预算/窗口余量（留足确认实验空间）给出清晰取舍理由。

## 3. 全不可行与约束冲突降级升级协议

当全部候选方案均违反硬约束，或可行参数网格交集为空（`feasible_grid_count == 0`）时：
1. **严禁**把越界方案标注为 `feasible` 或强行推荐；`recommended_version_id` 置为 `"none_feasible_require_downgrade"`，状态使用契约对应的降级/冲突枚举（如 `partial` 或 `infeasible_escalate`）。
2. **首选降级**：将越界参数回退至有效安全交集中心档位，拆解触发互斥的参数对，或削减首轮样品数以回到预算/窗口上限内。
3. **最小松弛清单**：逐条列出阻塞约束与最小松弛量，明确标注 `requires_owner_approval: true`，由课题与 EHS 负责人签字后方可调整。
4. **终止判据**：若仅松弛非安全类资源约束仍无可行解，或唯一路径突破材料/EHS 安全红线，则立即终止实验执行。
