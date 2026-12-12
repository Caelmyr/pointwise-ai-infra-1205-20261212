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

领取请求包含 `decision_id`、`batch_id`、`head_id` 和 `lot_id`。只有 `release` 判定且四项身份完全匹配时才可领取。同一判定只能消费一次。

## 配置

配置接口接收配方版本、位置顺序、测厚仪门限、斜率门限和材料门限。配方版本单调增加，旧判定和旧凭证不被改写。

