# LNG-047 · openGauss 7.0.0 场站迁移

关联 item 27，基线 02f6ed427e334c9676098a37aca9ef995ca7d18d。

- app/db_schema.py 校验模式名并渲染旧 DDL 模板。保留 sql/kb_leaf.sql、keyword_modes.sql 和原迁移文件。
- app/db_driver.py 统一两种驱动的连接、事务退出、游标、字典行、JSON 和异常。检索、分层关键词、批量导入、授权与隔离检查使用同一入口。
- sql/opengauss_safeqa.sql 为 agents 创建知识库三表、zh 和 BM25 三表、A2A 三表、视图、外键和索引，并授权 agents_user。LNG-054 统一 OPENGAUSS_*，app/db_connection.py 共享凭据、超时和 A2A 空 DSN 组装。kb_reader 由 DBA 按需单独配置。
- 导入与 A2A 写入前校验必填文本。LNG-053 保留生产库默认保护，显式传入 --allow-baseline 后可用 load_eval_documents.py 批量重装 agents.safeqa 的 10 份资料、903 条标准叶子，操作见 [现场部署指引](README.md)。
- tests/test_opengauss.py 以替身驱动和独立进程验证，不访问数据库。

## 脱机验收

在子工作树根目录，使用已装项目依赖的 Python。若新签出的工作树缺少 G1 原始占位题，用以下命令从本仓历史取回到忽略目录。文件已存在时跳过此步。

~~~powershell
python -c "from pathlib import Path; import subprocess; p=Path('处理文件lng_kb/泄漏细则测试用例.jsonl'); p.parent.mkdir(exist_ok=True); p.open('xb').write(subprocess.check_output(['git','show','180677a^:处理文件/泄漏细则测试用例.jsonl']))"
~~~

~~~powershell
$env:PYTHONPATH=$PWD.Path
$env:PYTHONDONTWRITEBYTECODE='1'
python -m pytest -q --deselect tests/test_a2a_postgres_integration.py
python -c "from pathlib import Path; assert max(len(p.read_bytes().splitlines()) for p in Path('app').rglob('*.py')) <= 230"
git diff --check
~~~

真实驱动、DDL 和场站联调留待现场验收，步骤见 [README](README.md)。
