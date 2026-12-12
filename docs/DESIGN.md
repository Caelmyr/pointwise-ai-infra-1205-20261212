# Coatdrift 设计文档

## 1. 项目定位与核心目标

- 应用领域：AI Infra 与底层算法 - 无提示统计不变量排障
- 工程定位：保存极片涂布的三点配对厚度证据，诊断测厚仪、执行机构和浆料一致性来源，并形成可领取的批次级处置。
- 目标场景：涂布工艺工程师查看漂移剖面，质量人员签发批次留置或放行，仓库按判定领取极片。

## 2. 系统模块划分与调用入口

| 子系统模块 | 核心职责 | 对外入口 | 核心实现 | 测试套件 |
|---|---|---|---|---|
| `coating_intake` | 三点观测规范、有效性与修订去重 | `POST /v1/observations` | `src/coatdrift/coating_intake/` | `tests/test_coating_intake.py` |
| `residual_profile` | 生成批次位置残差、控制片修正和斜率 | `GET /v1/diagnosis` | `src/coatdrift/residual_profile/` | `tests/test_residual_profile.py` |
| `drift_diagnosis` | 识别稳定、测厚仪、执行机构和材料风险 | `GET /v1/diagnosis` | `src/coatdrift/drift_diagnosis/` | `tests/test_drift_diagnosis.py` |
| `recipe_registry` | 保存配方版本、位置顺序和诊断门限 | `POST /v1/configure` | `src/coatdrift/recipe_registry/` | `tests/test_recipe_registry.py` |
| `batch_ledger` | 事务保存观测、诊断、判定、隔离单和回执 | SQLite | `src/coatdrift/batch_ledger/` | `tests/test_batch_ledger.py` |
| `custody_gateway` | 批次级留置/放行判定与实际领取 | `/v1/decisions` / `/v1/claims` | `src/coatdrift/custody_gateway/` | `tests/test_custody_gateway.py` |
| `quarantine_office` | 固定整浆料批留置策略、事件隔离单、修订与关闭 | `/v1/quarantine/orders` | `src/coatdrift/quarantine_office/` | `tests/test_quarantine_office.py` |
| `diagnostic_probe` | 乱序、重送、平移对拍和线性基线 | `bench` / `fuzz` / `fault-replay` | `src/coatdrift/diagnostic_probe/` | `tests/test_diagnostic_probe.py` |

## 3. 关键边界条件与防错设计

| 边界场景 | 潜在风险 | 本项目设计策略 | 代码实现 | 验证测试 |
|---|---|---|---|---|
| 三位置直接合成均值 | 边缘斜率被总体残差掩盖 | 保留位置剖面并单独计算斜率 | `src/coatdrift/residual_profile/profile.py` | `tests/test_residual_profile.py` |
| 测厚仪整体偏置 | 被误报为材料一致性变化 | 用控制片残差先修正批次剖面 | `src/coatdrift/residual_profile/profile.py` | `tests/test_residual_profile.py` |
| 常数列或全无效留样 | 零离散度、空组污染 | 偏置诊断不依赖方差，空组不参与诊断 | `src/coatdrift/drift_diagnosis/diagnoser.py` | `tests/test_drift_diagnosis.py` |
| 同观测重送和修订冲突 | 重复证据或旧值覆盖 | 同修订同内容幂等，冲突隔离，修订单调 | `src/coatdrift/coating_intake/normalizer.py` | `tests/test_coating_intake.py` |
| 旧判定被新诊断复用 | 批次范围与当前证据不一致 | 判定固定诊断摘要和配方版本 | `src/coatdrift/batch_ledger/repository.py` | `tests/test_batch_ledger.py` |
| 错批次领取 | 同浆料批其他批次误交付 | 凭证绑定批次、涂布头、浆料批和判定编号 | `src/coatdrift/custody_gateway/service.py` | `tests/test_custody_gateway.py` |

## 4. 核心一致性与工程不变式

- 观测编号、修订、配方版本、有效标记和位置共同确定有效证据。
- 单条、乱序、不同分片和完全重送得到相同批次剖面。
- 两份配对读数整体平移同一常数不改变残差。
- 位置剖面不可压缩成仅一个批次均值。
- 诊断固定输入证据摘要、配方版本和门限。
- 稳定批次可签发批次级放行；不稳定或未闭合风险保持留置。
- 事件隔离固定使用 `whole-lot-hold` 策略并持久化，报告、隔离单和领取共用同一判定。
- 已签发隔离单不可静默改写：新证据追加 `revised`/`closed` 事件，原单诊断摘要保持不变。
- 领取独立校验隔离状态、四项身份、配方版本、诊断摘要和一次性资格。
- 判定编号、诊断摘要、隔离事件和领取状态在重开后保持可读。

## 5. 当前范围与运行边界

- 纯 Python 3.11 标准库运行，无外部中间件。
- 产品支持稳定批次放行、单批留置判定，以及整浆料批事件隔离（含修订与关闭的追加事件流）。
- 窄范围隔离属于被明确放弃的备选策略，不提供实现，避免报告与实际领取不一致。
- 设备维护动作和实物返工执行不在当前服务范围。

