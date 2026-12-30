# 价格行为研究模块（离线合成数据）

本模块独立实现通用价格行为（Price Action）研究概念，灵感来自 [PA_Agent 项目说明](https://github.com/Duliy/PA_Agent) 的多周期诊断、决策树、逐K增量与案例复盘。未复制外部项目代码、策略提示词、经验库或界面素材。原项目历史授权为 AGPL-3.0；使用其源码需另行核对许可证及兼容性。

## 使用

环境：Python 3.11+，仅标准库，不需联网、API Key 或任何付费调用。新入口：

```sh
python -m unittest discover -s tests -p test_paper_price_action.py -v
python -m scripts.paper_price_action /path/to/synthetic.json
```

可在本地生成示例（测试使用不存在的合成证券标识，不是用户股票池）：

```sh
PYTHONPATH=tests:. python -c 'import json; from test_paper_price_action import fixture; print(json.dumps(fixture()))' > synthetic-pa.json
python -m scripts.paper_price_action synthetic-pa.json
```

输入需明确标记 `data_kind: SYNTHETIC` 和 `price_basis: UNADJUSTED_CENTS`。时间统一使用 YYYY-MM-DDTHH:MM:SS，可带 1–6 位小数秒，末尾须为 Z 或 ±HH:MM。超出微秒精度或时区分钟数超过 59 的输入会被拒绝。输入还应提供以下字段。

- 标的 `symbol`（SH/SZ 格式），合成来源标识 `source_id`，带时区的冻结截止时间 `cutoff`。
- `frames`：每周期一组（5m、15m、1h、1d），包含调用方提供的 6–250 个预期完整 K 线结束时点 `expected_ends` 及 `bars`。
- 每根 K 线：带时区的结束时间 `end`、首次观察到完成版本的时间 `captured_at`、整数分单位 open/high/low/close、成交股数 `volume_shares`。

输入仅支持合成数据；预期时间窗口由调用方声明，**尚未核验交易日历、交易时段、价格和来源**。不能用当天收盘数据回填盘前计划，不接受未经验证的真实行情。

## 输出与边界

1. 先按实际首次可见时间裁切。恰在截止点结束但首次捕获晚一秒的 K 线不可用于当次研究；后发修订不得改变旧输入键。
2. 只接受预期完整窗口；及时版本冲突、缺失窗口返回证据不足，重复内容合并，输入顺序不改变分析键。
3. 用前五根完整 K 线的最高/最低作为局部价格区间。取这五根中的后四根，按时间分为两个相邻的两根区间，比较两组的高低点，计算上涨/下跌/混合结构。最后一根收盘对前区间比较，附整数分振幅、实体和成交量/前五根平均量的有理数比例（零基准返回 null）。
4. 参与判断的周期至少有两个，所有周期的历史结构同向，至少一个周期收盘同向突破，且其余周期均未反向突破，才输出对应的上涨或下跌结构假设。若一个周期向上突破，另一个向下跌破，即使此前结构一致，也归为混合或整理。单周期和证据不足仍单独标记。它不是买卖建议、预测概率或策略得分。
5. `analysis_key` 绑定规则版本（本次为 `price_action_research_v2`，旧键不复用）、标的、来源标识、价格口径及完整窗口的及时证据，供未来私有缓存判断是否真正出现新输入；未实现缓存落盘、消息推送、案例学习和历史有效性认证。
6. `calendar_verified`、`market_data_verified`、`can_score`、`can_execute` 始终为 false。绝不接入券商、撮合、候选或组合仓位，不改变现有 09:00 / 09:45 / 17:00 任务。成交量不是机构身份。

## 下阶段（不得跳过验收）

- 接到既有行情验收适配器之前，先核对未复权 OHLC、股/手口径、时间标签、完整同周期窗口、停牌、交易所日历、独立源和复权/公司行动。历史现在才取得的数据不能假装当时就已捕获。
- 以已验证截点冻结案例、记录未来实际走势、对照仅价格基线和新闻+价格模型做分期样本外评估，保留失败案例；验证扣费后收益、回撤、样本数，不准以合成测试作为收益。
- 只在既有审核通过后添加私有研究看板的结构标签、证据链和可视化；仅发布获准信息。真实数据模拟开仓仍服从原账本、独立验收与审批门槛。
