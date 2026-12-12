# Coatdrift 极片涂布漂移诊断

## 本地测试与探测

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m coatdrift demo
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

## HTTP 入口

| 动作 | 地址 |
|---|---|
| 读取诊断 | `GET /v1/diagnosis` |
| 导入观测 | `POST /v1/observations` |
| 单批判定 | `POST /v1/batches/{id}/decide` |
| 读取判定 | `GET /v1/decisions` |
| 领取批次 | `POST /v1/claims` |

## 数据与重开

默认命令行数据库为内存库。服务可传入 SQLite 文件路径，观测、诊断、批次判定和领取回执均在事务内保存。重开后按判定编号和批次编号读回。

## 可选容器部署

```bash
docker compose up --build
```

