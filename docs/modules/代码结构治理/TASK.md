# TASK：代码结构治理与可维护性重构

> **基线：** `main@bd5821d`\
> **分支：** `ygysf/refactor-structure`（本地提交，不推送；提交 SHA 见执行回执）\
> **执行指导：** [代码结构治理与可维护性重构_执行指导.md](代码结构治理与可维护性重构_执行指导.md)

## 目标

把 `app/` 下过长、职责混杂的模块按职责拆开，并把静态元数据外置到 `app/configs/*.yaml`。不改变业务行为、外部 API、A2A 协议字段与数据库持久化语义。

## 批次与进度

| 批次 | 范围 | 状态 |
| --- | --- | --- |
| 第 1 批 | YAML 配置加载底座、`agent_card.yaml`、`app/a2a/` 全部超标与定义混杂模块 | 已完成（本地提交） |
| 第 2 批 | `app/leaf_splitter.py`、`app/l2/*`、`app/keyword_modes/*` | 未开始 |
| 第 3 批 | `app/question_pipeline.py`、`app/query.py`、`app/retrieval.py`、`app/main.py` | 未开始 |
| 第 4 批 | 全量回归 + 1 次跨 Agent 独立只读审查 | 未开始 |

## 第 1 批结果

- 新增 `app/configs/loader.py`（91 行）、`app/configs/agent_card.yaml`、`app/configs/__init__.py`；`app/a2a/card.py` 从 YAML 组装名片。
- `app/a2a/` 与 `app/configs/` 共 38 个 `.py` 文件，最大 199 行（`app/a2a/client.py`），全部 ≤ 220 行。
- 新增 `tests/test_config_loader.py`（8 项）。
- 全量脱机单测：424 通过、16 跳过、0 失败（基线为 416 通过、16 跳过）。
- 名片输出与重构前逐字段一致（默认、带前缀、空地址、带令牌四种设置）。

## 边界

- 第 1 批不修改 `app/query.py`、`app/retrieval.py`、`app/question_pipeline.py`、`app/leaf_splitter.py`、`app/l2/*`、`app/keyword_modes/*`、`Dockerfile`、`pyproject.toml`、`uv.lock`。
- 不修改运行中数据库，不 `git push`。
- 不删改断言让测试通过。

## 接手须知

- 行数按总行数（含空行）统计。派工说明里的 248、255、791 等数字是不含空行的计数，`main@bd5821d` 的总行数是 `machine.py` 310、`models.py` 357、`store.py` 885、`service.py` 452、`adapter.py` 363、`router.py` 310、`client.py` 302。
- `app.a2a.store` 与 `app.a2a.models` 已改为同名包，原导入路径不变。
- 单测依赖的符号必须保留：`app.a2a.store._POSTGRES_SCHEMA`、`app.a2a.service._worker_data_with_l1`、`app.a2a.adapter._accepts_l2_settings`、`app.a2a.adapter.inspect`、`app.a2a.router.PostgresTaskStore`、`app.a2a.card.CARD_CACHE_CONTROL`。
- `build_store` 仍在 `app/a2a/router.py`：单测 patch `app.a2a.router.PostgresTaskStore`，单独建 `store/factory.py` 只会多一层转发。
- 后续批次沿用同一模式：同名包 + `__init__.py` 兼容导出；真实逻辑拆到职责模块，不加透传包装。
- `app/configs/*.yaml` 靠 `Dockerfile` 的 `COPY app ./app` 进入镜像。若改为 wheel 安装，需要在 `pyproject.toml` 声明 package data；本次不改 `pyproject.toml`。

## 验收命令

在目标工作树根目录执行：

```powershell
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider -q --ignore=tests/test_g1_data_contract.py
```

行数门禁见 [README.md](README.md)。
