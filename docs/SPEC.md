# Coatdrift 业务契约

## 观测

```json
{
  "observation_id": "b77b-left",
  "batch_id": "B-77B",
  "head_id": "head-a",
  "lot_id": "lot-77",
  "position": "left",
  "inline_um": "17",
  "coupon_um": "10",
  "control_residual_um": "0",
  "revision": 1,
  "recipe_version": 4,
  "valid": true
}
```

`inline_um`、`coupon_um` 和 `control_residual_um` 使用十进制字符串。空值、`-`、`N/A`、`NULL` 和 `unknown` 视为缺失。`valid=false` 的留样不参与剖面。

## 诊断

每个批次保留 `left/center/right` 配对残差、控制片修正值、中央偏移和位置斜率。分类包括：

- `stable`
- `gauge-bias`
- `actuator-drift`
- `material-shift`
- `mixed-uncertain`

同一浆料批存在执行机构证据且其他涂布头有共同小偏移时，批次可以被标为 `mixed-uncertain`，不能直接放行。

## 批次判定

稳定批次可以生成 `release` 判定；其他批次生成 `hold` 判定。判定至少保存判定编号、批次、涂布头、浆料批、配方版本、诊断摘要和状态。

## 领取

领取请求包含 `decision_id`、`batch_id`、`head_id` 和 `lot_id`，可选携带幂等 `request_id`。只有 `release` 判定且四项身份完全匹配时才可领取。同一判定只能消费一次：携带相同 `request_id` 的重试返回原回执，新的 `request_id` 命中已消费资格时返回 `quota-consumed`。

正式领取独立校验：隔离单状态与覆盖范围、批次、涂布头、浆料批、配方版本以及当前诊断摘要。绑定旧诊断摘要的判定返回 `stale-diagnosis`，处于活动隔离单覆盖范围的身份即使持有 release 判定也返回 `quarantine-hold`。

## 事件隔离（固定策略：整浆料批留置）

系统只持久化一种隔离策略 `whole-lot-hold`，报告、事件隔离单和下游领取共用同一判定，不展示备选方案。

- 浆料批共同风险处于 `uncertain` 或 `actuator-confirmed` 时可对该浆料批签发隔离单；健康浆料批拒绝开单。
- 隔离单保存共享浆料批、配方版本、诊断摘要、纳入的涂布头集合与批次集合（三点证据编号随事件留存）。
- 风险关闭前，该浆料批下全部批次与涂布头（含已独立复验的较早批次和另一涂布头）一律留置；其他浆料批按自身诊断独立处理，不被连带封锁或误放。
- 已签发隔离单不可静默改写：新证据只追加 `revised` 事件，关闭追加 `closed` 事件并保留原单诊断摘要；按单调 `sequence_no` 排序。
- 只有有效证据使共同风险不再是 `uncertain` 时才允许关闭，关闭仅解除该浆料批；已确认执行机构漂移的批次仍受其单批 `hold` 约束。

## 配置

配置接口接收配方版本、位置顺序、测厚仪门限、斜率门限和材料门限。配方版本单调增加，旧判定、旧凭证和旧版本证据不被改写；隔离单的修订与关闭必须沿用开单配方版本，跨版本需另开新单。

