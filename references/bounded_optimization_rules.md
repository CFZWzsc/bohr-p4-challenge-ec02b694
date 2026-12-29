# 有界参数优化建模、十进制算账与序贯搜索细则

## 1. 有限参数域与有效上下界合成
对于每个连续或离散控制参数 $p_i$，按如下层级合成有效可行区间：
1. **有效上限**：$U_{\text{eff}}(p_i) = \min(\text{max\_val},\ \text{equipment\_ceiling},\ \text{material\_ceiling},\ \text{safety\_ceiling})$，保留触发最小值的来源标签与物性依据（`constraint_basis`）。
2. **有效下限**：$L_{\text{eff}}(p_i) = \max(\text{min\_val},\ \text{equipment\_floor},\ \text{material\_floor},\ \text{safety\_floor})$。
3. **离散步进网格**：若声明步进 $\Delta_i > 0$，利用精确 `Decimal` 余数检验 $(v_i - \text{min\_val}) \bmod \Delta_i = 0$，偏离网格的点必须标记 `OFF_STEP_GRID` 并报告最近合法网格点。
4. **离散枚举域**：若声明 `allowed_values`，参数取值须大小写不敏感严格落入集合内。

## 2. 耦合互斥约束（双语法统一求解）
同时支持两类组织方约束表达：
- **等值映射式（`when`）**：当 `when` 中全部键值同时匹配候选参数取值（数值按精确 `Decimal` 判等，列表按成员命中）时触发互斥违例。
- **算符条件式（`conditions`）**：当条件列表中全部 `{parameter, op, value}` 子句同时成立（支持 `>=`, `>`, `<=`, `<`, `==`, `!=`, `in`, `not_in`, `between`）时触发互斥违例。

## 3. 前瞻资源、费用与预约窗口十进制账本
所有费用与时间严禁使用二进制浮点估算，统一按 `Decimal` 与 `ROUND_HALF_UP` 两位小数汇总：
- **预约窗口数**：$W = \lceil N_{\text{samples}} / C_{\text{per\_window}} \rceil$，硬门禁 $W \le W_{\max}$。
- **运行总机时**：优先采用显式工时或 $N_{\text{samples}} \times h_{\text{per\_sample}} + H_{\text{items}}$（若未给出单样工时则采用 $W \times h_{\text{per\_window}}$），硬门禁 $T_{\text{total}} \le T_{\max}$。
- **总费用合成**：
  $$C_{\text{total}} = T_{\text{total}} \cdot r_{\text{hour}} + W \cdot f_{\text{window}} + N \cdot (c_{\text{reagent}} + c_{\text{consumable}} + c_{\text{analysis}}) + f_{\text{setup}} + \sum c_{\text{line\_items}} - D_{\text{tier}}$$
  硬门禁 $C_{\text{total}} \le B_{\max}$。
- **设备就绪状态**：若方案依赖仪器标记为 `awaiting_calibration`、`offline`、`maintenance`、`unavailable`、`fault` 或 `uncalibrated`，记为硬阻塞 `EQUIPMENT_BLOCKED` 并登记设备工程师确认项。

## 4. Pareto 权衡、逐版差异与有界序贯搜索
- **零捏造原则**：绝不为源材料未给出的候选点伪造未来湿实验产率。当输入自带先验响应分值时，以（最小化总费用，最大化先验分值）判定非支配前沿并标注先验口径；无先验分值时，以（可行性、对照覆盖度、最小安全裕度、总费用与机时）综合排序。
- **逐版修订差异表**：按版本顺序输出 `v1 -> v2 -> v3` 的参数变动、样品/窗口/机时/费用差额以及消除与新增违例编码集合。
- **两阶段有界搜索与定量停机**：阶段一在推荐锚点与合法步进邻域内开展中心点重复与有界单因子探查（OFAT）；阶段二仅在合法子网格内局部精化，满足任一条件即停机：① 连续两轮相对提升 `< 2.0%` 或落入重复样 95% 置信区间重叠；② 触及预算、机时或预约窗口上限；③ 触发安全联锁或对照质控漂移。
- **全不可行降级**：当所有候选方案均触发硬违例（可行数 `= 0`），强制输出 `status="infeasible_escalate"`、`recommended_version_id="none_feasible_require_downgrade"`，并给出钳位至有效上限和步进网格的最小降级提案供人工审批。
