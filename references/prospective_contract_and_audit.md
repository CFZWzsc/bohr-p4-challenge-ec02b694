# 前瞻规划认识论边界、精确算术与契约交付核验

本文供代理在撰稿、填充 `result.json` 及收口复核阶段按需查阅。

## 1. 严格前瞻规划认识论边界

本类实验参数优化属于**前瞻性实验方案规划与量化比较**，在报告正文与 `result.json` 中严禁出现以下越界宣称：
- 不得声称已经完成湿实验/中试开机运行，或已测得未来新方案的实际响应结果；
- 不得把组织方提供的平台前瞻费率表写成“已取得的商业供应商正式绑定报价”或“已批准预约”；
- 不得宣称已获得实验室 EHS、生物安全或伦理委员会的正式放行批件；
- 上述所有前置待办均须结构化写入 `confirmation_items` 并标注 `pending_human_confirmation`。

## 2. 精确十进制资源与预约窗口算术

- 逐项复算并显式列出公式：
  - 仪器机时费 = `instrument_rate_per_hour * hours_per_sample * N`
  - 试剂与气体费 = `reagent_gas_per_sample * N`
  - 耗材费 = `consumable_per_sample * N`
  - 总费用 = 上述分项之和 + `setup_fee`（或 `N * cost_per_run + setup_fee`）
  - 预约窗口数 = `ceil(N / samples_per_window)`
- 若输入缺失单次费率或价格表，`total_cost` 与 `within_budget` 必须保持 `null` 并在 `uncertainties` 中说明，禁止自行估算市场单价。

## 3. 逐字证据锚定与契约体积治理

- **逐字引文**：`evidence` 中每条记录须包含 `source`（源文件名）、`location`（行号或页码）与 `quote`（直接摘自 `/app/work/opt_dossier.md` 或 `/app/work/corpus_extract.md` 的原句），禁止凭空改写数字或捏造文献句。
- **状态枚举保真**：优先遵循 `/input/case.json -> output_contract.status` 声明的原生状态词表（如 `answered | partial | insufficient_evidence`）；常规可求解案例须输出正常态（默认 `"answered"`），仅当输入缺失/为空或全部方案均触碰硬约束无可行解时才使用对应降级状态。
- **22 KiB 体积红线**：`result.json` 的 UTF-8 字节数须严格 `<= 22,528 B`。`finalize --autofix` 在超限时优先切换紧凑 JSON 格式并压缩非关键长评述句，严格保护所有 `quote`、`source`、`location`、`case_id`、`status`、`version_id` 与契约键永不截断，且不覆盖正常科学正文或误降级 `status`。
