# 智能体开发手册

先读 [项目口径](project.md)，按 [模块地图](module.md) 定位入口和定向测试。
涉及 v4.0 切片、知识库建表或检索映射的任务，必须先读[v4.0切片接入开发方案](docs/modules/知识库/v4.0切片接入开发方案.md)，并严格按其边界与步骤执行。

## 保护工作区

- 在仓库根目录执行 PowerShell 命令，先确认分支、基线和已有改动。

```powershell
git branch --show-current
git rev-parse --short HEAD
git status --short
git diff --cached --stat
```

- 只改本仓智能体侧。严禁修改 `G:\实习工作\大脑` 代码。
- 改接口、A2A 或任务状态前，只读对照 [大脑与智能体交互协议](docs/契约/大脑与智能体交互协议/) 的新版标准。
- 不覆盖他人改动，不删除未跟踪材料，不合并范围不清的分支。
- 不输出、提交或截图暴露 `.env` 密钥、令牌、内网地址和凭据。
- 网页和工作台调试只用 Ego Browser Lite，使用脱敏数据。

## Python 与脱机快测

使用仓库虚拟环境，以下命令不写字节码和 pytest 缓存。

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -B -X utf8 -m pytest -p no:cacheprovider -q -rs tests/test_g1_data_contract.py tests/test_dbeaver_examples.py
```

检查跳过原因。缺少本地数据时，跳过的用例不能计作通过。

## 恢复泄漏细则用例

新工作树缺少被忽略的 `处理文件lng_kb/泄漏细则测试用例.jsonl` 时，在根目录执行下行。
从历史对象读取原始字节，使用独占创建保护已有文件。需要本地包含该提交的父提交。

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; import subprocess; data=subprocess.check_output(['git','show','180677a^:处理文件/泄漏细则测试用例.jsonl']); p=Path('处理文件lng_kb/泄漏细则测试用例.jsonl'); p.parent.mkdir(exist_ok=True); p.open('xb').write(data)"
```

重跑上面的快测，确认数据契约用例实际执行。恢复文件仅供本地使用。

## 代码红线

- `app/**/*.py` 每个 Python 文件严格 ≤ 230 行，含空行和注释。
- 禁止复制粘贴重复逻辑。先查已有实现，必要时先抽取公共 helper，再复用。
- 函数保持单一职责，用提前返回减少嵌套，按职责拆文件。
- 易变规则和词表放入 `app/configs/`，用 YAML 管理、Pydantic 校验。
- 强类型枚举和固定协议常量留在 Python。
- 改 SQL 或 Schema 必须同步核对应用读写、启动校验和相关测试。
- Milvus 向量召回后必须按 `leaf_id` 回查 openGauss 原文，核验后才能引用。

## 提交与交付

1. 运行受影响模块的测试，分别记录脱机验证、真实模型和真实大脑联调结果。
2. 检查 `git diff` 和 `git diff --check`，按明确路径暂存，禁止整仓暂存。
3. 对照任务范围检查 `git diff --cached --stat` 和 `git diff --cached --check`。
4. 提交后复核 `git status --short`，确认无关改动仍保留。
5. 未经授权不推远端。公司仓本地同步与远端推送分开授权。
6. 公司推送只能在 `ExpertAgent` 仓库执行。
