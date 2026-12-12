# Coatdrift 极片涂布漂移诊断

## 本地测试与探测

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m coatdrift demo
PYTHONPATH=src python3 -m coatdrift incident
PYTHONPATH=src python3 -m coatdrift fault-replay
PYTHONPATH=src python3 -m coatdrift bench --observations 1500 --runs 3
PYTHONPATH=src python3 -m coatdrift fuzz --rounds 12 --seed 23
```

本地服务：

```bash
PYTHONPATH=src python3 -m coatdrift --db /tmp/coatdrift.db serve --port 24423
curl http://127.0.0.1:24423/healthz
curl http://127.0.0.1:24423/routes
```

## 业务说明

涂布操作员导入在线测厚仪和离线极片留样的三点配对读数。系统按观测编号和修订保存证据，排除无效留样，使用控制片分离测厚仪偏置，再根据左、中、右位置形状诊断批次是否稳定。

稳定批次可以由现有放行动作签发批次级凭证。存在执行机构漂移或材料风险证据不足的批次保持留置。凭证绑定批次、涂布头、浆料批、配方版本和诊断摘要，领取时重新核验。

## 事件隔离策略

服务固定并持久化单一策略 `whole-lot-hold`（整浆料批留置）：共享浆料批的共同风险未关闭前，该浆料批下全部批次与涂布头（含已独立复验的较早批次）一律留置，其他浆料批按自身诊断独立处理。策略同时作用于诊断报告、事件隔离单和实际领取，不展示窄范围备选方案。

事件隔离单绑定诊断摘要、配方版本、涂布头、浆料批和纳入的批次集合。新证据不静默改写旧单，只追加可解释的 `revised`/`closed` 事件；共同风险被有效证据关闭后才解除该浆料批留置，已确认执行机构漂移的批次仍保持单批留置。

## HTTP 入口

| 动作 | 地址 |
|---|---|
| 读取诊断 | `GET /v1/diagnosis` |
| 导入观测 | `POST /v1/observations` |
| 单批判定 | `POST /v1/batches/{id}/decide` |
| 读取判定 | `GET /v1/decisions` |
| 领取批次 | `POST /v1/claims` |
| 读取隔离策略 | `GET /v1/quarantine/policy` |
| 读取隔离单 | `GET /v1/quarantine/orders` |
| 开立整批留置 | `POST /v1/quarantine/orders` |
| 追加修订 | `POST /v1/quarantine/orders/{id}/revise` |
| 关闭共同风险 | `POST /v1/quarantine/orders/{id}/close` |

## 数据与重开

默认命令行数据库为内存库。服务可传入 SQLite 文件路径，观测、诊断、批次判定、隔离策略、隔离单事件和领取回执均在事务内保存。重开后按判定编号、批次编号和隔离单编号读回。

## 可选容器部署

```bash
docker compose up --build
```

