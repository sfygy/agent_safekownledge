> 路径注记：正文保留当时位置，参见[迁移对照](../../README.md)。

# LNG-105 单会话记忆现场演示与 A/B 对比

**先演 A，再演 B。** 只打开记忆开关时，默认 1200 字节预算使本批 10 条历史全部落在窗口外。把两个对照进程的预算都设为 8192 后，ON 正确补全 2/2 个明确指代，换题、多设备、新会话 3/3 保持原问。A 的目标巡检条款从向量 Top-5 外升至第 1，B 保持第 1。两边各 10/10 轮均为 answered，这个状态本身无法判断是否答对设备。

## 环境、迁移与证据

- 基线 58fe462。Docker lng-opengauss 7.0.0，127.0.0.1:54329，agents 库 PG 兼容，safeqa；lng-milvus 本机 19530，clause_chunks_eval 统计 903 条，BGE-M3 本地编码。kb_leaf 共 903 条且均为现行。选题依据包括 kb-safety-2026-926e3d9f7324 的储罐巡检，以及 kb-safety-2026-b91352e1643d 同列 LNG 储罐和低温泵的主要设备清单。
- 任务描述中的 session_memory_turns 在本版本实际名为 **safeqa.session_turns**。以 omm 在 agents 连续执行 sql/migrations/002_session_turns.sql 两次，首次建表，第二次跳过已有关系，两次授权成功。主键为 (user_id, session_id, turn_no)，唯一键为 (user_id, session_id, source_message_id)。与 SessionTurns 的倒序读取和按消息写入一致。核实 agents_user 有 SELECT、INSERT，实际 store 连接角色相同。
- 迁移前、第二次执行后和清理后，kb_leaf、a2a_tasks、a2a_messages、a2a_artifacts 依次均为 903、28、44、133 行。只清理本次生成的消息所属任务、关联行和演示用户轮次，session_turns 留空保留。未修改知识库或既有表结构。
- 两批均按 OFF → ON 顺序跑，每批 5 个场景 × 2 个开关，共 10 个独立会话、20 次真实 submit/run。每轮新 messageId，组内 user_id 和 session_id 固定，业务 task_id 为空。停用 L2 规划与执行，subject_selector 为空。两批共 40 次结论模型请求均成功并返回非空结论，模型不参与改写。表中使用首条引用摘录，方便排除模型措辞波动。通道 Task 状态均为 TASK_STATE_INPUT_REQUIRED，可继续输入。只读核对大脑适配器的消息和 artifact 消费逻辑，改动只写本地日志，未改字段，未做大脑联调。
- 默认预算批次 ON 写入 10 行，每行 1252–1534 字节。SessionTurns._window 按序列化 UTF-8 整轮取舍，首条超限即停止，10 次读取均为空，所有 Top-5 与首引同 OFF。以下为 8192 批次，唯一组间变量为 LNG_MEMORY_ENABLED。OFF 写入 0 行，ON 写入 10 行，每行 1298–1632 字节。5 次非首轮前 recent 返回缓存中的同一元组。关闭 store、重建服务后，空缓存回读 A 两轮与原窗口序列化一致。另起进程回读 A/B/C/D/新会话分别为 2/3/2/2/1 条，再读命中同一对象。
- 向量排名取实际 search_vectors 经 openGauss 回查后的前五名。每格依次为 leaf_id、文档索引、定位和 Milvus 原分数（五位小数）。最终首引由关键词与向量共同筛选，可能不在向量前五。不同问句的分数不代表正确率。两侧相同的前置轮检索排名与首引一致，逐组展开末轮。原文与文档名保留入库字形，摘录截至 65 字并合并换行。

## 对照脚本与实测结果

### A 单设备指代

1. LNG储罐有哪些安全要求？
2. 它如何检查？

|轮次与开关|实际送检问句|answer_status|首引 leaf_id 与原文开头|记忆窗口条数|
|---|---|---|---|---|
|1 OFF|LNG储罐有哪些安全要求？|answered|kb-safety-2026-aa52958335dd · 在OBE期间及之后,储罐系统应能继续运行。|—|
|1 ON|LNG储罐有哪些安全要求？|answered|kb-safety-2026-aa52958335dd · 在OBE期间及之后,储罐系统应能继续运行。|1|
|2 OFF|它如何检查？|answered|kb-safety-2026-ba9c8dc621bd · 第六十八条 安全生产监督检查人员应当将检查的时间、地点、内容、发现的问题及其处理情况，作出书面记录，并由检查人员和被检查单位的负责|—|
|2 ON|LNG储罐如何检查？|answered|kb-safety-2026-926e3d9f7324 · 巡检应至少包含以下内容: 检查LNG储罐的液位、压力等参数是否正常。 ---- 检查1NG加注机、LNG低温泵、卸车增压器、EAG|2|

末轮向量排名

|排名|OFF|ON|
|---|---|---|
|1|kb-safety-2026-11fb95eb9cc0 · D1 · 9.8.6 · 0.63549|kb-safety-2026-926e3d9f7324 · D2 · 5.4.1.4 · 0.70316|
|2|kb-safety-2026-cb45adf72a2a · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行6 · 0.59911|kb-safety-2026-0b1ee1dccb19 · D2 · 6.3.1 · 0.69054|
|3|kb-safety-2026-b2a9f9e6968b · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行2 · 0.59222|kb-safety-2026-5bfe85032149 · D3 · （二）数据采集·3、运行期数据·（1）设备设施运行数据·第8页表格1·源行3 · 0.67870|
|4|kb-safety-2026-f659a9b2804d · D2 · 附录 A·行1 · 0.59164|kb-safety-2026-2f272260e89c · D3 · （一）LNG接收站基本情况·2、工艺概况·（2）LNG储存系统 · 0.67323|
|5|kb-safety-2026-8606795dbe10 · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行5 · 0.58818|kb-safety-2026-049000dc1bfa · D1 · 8.2.2.6 · 0.66269|

改善。OFF 首引讲监督检查人员的书面记录，未指向储罐。ON 用上一轮唯一设备替换“它”，巡检条款进入首位且成为首引，明确检查液位、压力。

### B 隔轮回指

1. LNG储罐有哪些安全要求？
2. 阀门有哪些安全要求？
3. 那上上轮的设备如何检查？

|轮次与开关|实际送检问句|answer_status|首引 leaf_id 与原文开头|记忆窗口条数|
|---|---|---|---|---|
|1 OFF|LNG储罐有哪些安全要求？|answered|kb-safety-2026-aa52958335dd · 在OBE期间及之后,储罐系统应能继续运行。|—|
|1 ON|LNG储罐有哪些安全要求？|answered|kb-safety-2026-aa52958335dd · 在OBE期间及之后,储罐系统应能继续运行。|1|
|2 OFF|阀门有哪些安全要求？|answered|kb-safety-2026-ad3dc2292b11 · 管道或阀门应恢复至常温,方可进行作业。|—|
|2 ON|阀门有哪些安全要求？|answered|kb-safety-2026-ad3dc2292b11 · 管道或阀门应恢复至常温,方可进行作业。|2|
|3 OFF|那上上轮的设备如何检查？|answered|kb-safety-2026-926e3d9f7324 · 巡检应至少包含以下内容: 检查LNG储罐的液位、压力等参数是否正常。 ---- 检查1NG加注机、LNG低温泵、卸车增压器、EAG|—|
|3 ON|LNG储罐如何检查？|answered|kb-safety-2026-926e3d9f7324 · 巡检应至少包含以下内容: 检查LNG储罐的液位、压力等参数是否正常。 ---- 检查1NG加注机、LNG低温泵、卸车增压器、EAG|3|

末轮向量排名

|排名|OFF|ON|
|---|---|---|
|1|kb-safety-2026-926e3d9f7324 · D2 · 5.4.1.4 · 0.59400|kb-safety-2026-926e3d9f7324 · D2 · 5.4.1.4 · 0.70316|
|2|kb-safety-2026-27b007fc89cc · D2 · 5.4.1.2 · 0.58963|kb-safety-2026-0b1ee1dccb19 · D2 · 6.3.1 · 0.69054|
|3|kb-safety-2026-6c6f8e4adfcb · D1 · 10.1.4 · 0.58423|kb-safety-2026-5bfe85032149 · D3 · （二）数据采集·3、运行期数据·（1）设备设施运行数据·第8页表格1·源行3 · 0.67870|
|4|kb-safety-2026-5f52559a2035 · D1 · 8.2.1.1 · 0.58291|kb-safety-2026-2f272260e89c · D3 · （一）LNG接收站基本情况·2、工艺概况·（2）LNG储存系统 · 0.67323|
|5|kb-safety-2026-7b6c5ed41e73 · D1 · 9.8.13 · 0.58233|kb-safety-2026-049000dc1bfa · D1 · 8.2.2.6 · 0.66269|

首位持平。ON 按“上上轮的设备”取倒数第二轮的 LNG 储罐，跳过阀门。目标条款在 OFF 已排第一，分数从 0.59400 变为 0.70316，首引相同。

### C 明确换题

1. LNG储罐有哪些安全要求？
2. 换个话题，阀门有哪些安全要求？

|轮次与开关|实际送检问句|answer_status|首引 leaf_id 与原文开头|记忆窗口条数|
|---|---|---|---|---|
|1 OFF|LNG储罐有哪些安全要求？|answered|kb-safety-2026-aa52958335dd · 在OBE期间及之后,储罐系统应能继续运行。|—|
|1 ON|LNG储罐有哪些安全要求？|answered|kb-safety-2026-aa52958335dd · 在OBE期间及之后,储罐系统应能继续运行。|1|
|2 OFF|换个话题，阀门有哪些安全要求？|answered|kb-safety-2026-ad3dc2292b11 · 管道或阀门应恢复至常温,方可进行作业。|—|
|2 ON|换个话题，阀门有哪些安全要求？|answered|kb-safety-2026-ad3dc2292b11 · 管道或阀门应恢复至常温,方可进行作业。|2|

末轮向量排名

|排名|OFF|ON|
|---|---|---|
|1|kb-safety-2026-ad3dc2292b11 · D1 · 10.5.3 · 0.69695|kb-safety-2026-ad3dc2292b11 · D1 · 10.5.3 · 0.69695|
|2|kb-safety-2026-75fd40aa098e · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行7 · 0.66468|kb-safety-2026-75fd40aa098e · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行7 · 0.66468|
|3|kb-safety-2026-21e8d1482c29 · D1 · 6.4.3.3 · 0.66172|kb-safety-2026-21e8d1482c29 · D1 · 6.4.3.3 · 0.66172|
|4|kb-safety-2026-d5989799f24d · D1 · 8.2.1.2 · 0.66145|kb-safety-2026-d5989799f24d · D1 · 8.2.1.2 · 0.66145|
|5|kb-safety-2026-a6b8b36d221a · D1 · 6.4.2.3 · 0.65416|kb-safety-2026-a6b8b36d221a · D1 · 6.4.2.3 · 0.65416|

持平。换题标志与明确新设备共同出现，未带入储罐，排名和首引一致。

### D 多设备歧义

1. LNG储罐和低温泵有哪些安全要求？
2. 它如何检查？

|轮次与开关|实际送检问句|answer_status|首引 leaf_id 与原文开头|记忆窗口条数|
|---|---|---|---|---|
|1 OFF|LNG储罐和低温泵有哪些安全要求？|answered|kb-safety-2026-bdd99d143bfa · LNG车辆加注站应做好储罐、低温泵泵池等压力容器的特种设备技术档案管理,其内容应符合 TSG R0004—2009 中 6. 4|—|
|1 ON|LNG储罐和低温泵有哪些安全要求？|answered|kb-safety-2026-bdd99d143bfa · LNG车辆加注站应做好储罐、低温泵泵池等压力容器的特种设备技术档案管理,其内容应符合 TSG R0004—2009 中 6. 4|1|
|2 OFF|它如何检查？|answered|kb-safety-2026-ba9c8dc621bd · 第六十八条 安全生产监督检查人员应当将检查的时间、地点、内容、发现的问题及其处理情况，作出书面记录，并由检查人员和被检查单位的负责|—|
|2 ON|它如何检查？|answered|kb-safety-2026-ba9c8dc621bd · 第六十八条 安全生产监督检查人员应当将检查的时间、地点、内容、发现的问题及其处理情况，作出书面记录，并由检查人员和被检查单位的负责|2|

末轮向量排名

|排名|OFF|ON|
|---|---|---|
|1|kb-safety-2026-11fb95eb9cc0 · D1 · 9.8.6 · 0.63549|kb-safety-2026-11fb95eb9cc0 · D1 · 9.8.6 · 0.63549|
|2|kb-safety-2026-cb45adf72a2a · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行6 · 0.59911|kb-safety-2026-cb45adf72a2a · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行6 · 0.59911|
|3|kb-safety-2026-b2a9f9e6968b · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行2 · 0.59222|kb-safety-2026-b2a9f9e6968b · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行2 · 0.59222|
|4|kb-safety-2026-f659a9b2804d · D2 · 附录 A·行1 · 0.59164|kb-safety-2026-f659a9b2804d · D2 · 附录 A·行1 · 0.59164|
|5|kb-safety-2026-8606795dbe10 · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行5 · 0.58818|kb-safety-2026-8606795dbe10 · D3 · （五）完整性评价·1、法定检验情况·（8）仪表检验·第16页表格8·源行5 · 0.58818|

边界。首问抽出 LNG储罐、泵两个设备，未启用选择器，规则保留“它”。排名与首引一致，但监督检查记录无法消除设备歧义。现场应追问用户具体指哪台设备。

### C 补测 · 新会话

1. 它多久检查一次

|轮次与开关|实际送检问句|answer_status|首引 leaf_id 与原文开头|记忆窗口条数|
|---|---|---|---|---|
|1 OFF|它多久检查一次|answered|kb-safety-2026-44d1afac9868 · 仪表监控系统接地宜每半年进行一次检查和测量。|—|
|1 ON|它多久检查一次|answered|kb-safety-2026-44d1afac9868 · 仪表监控系统接地宜每半年进行一次检查和测量。|1|

末轮向量排名

|排名|OFF|ON|
|---|---|---|
|1|kb-safety-2026-5cc397deac15 · D2 · 5.4.1.3 · 0.68534|kb-safety-2026-5cc397deac15 · D2 · 5.4.1.3 · 0.68534|
|2|kb-safety-2026-44d1afac9868 · D1 · 9.8.11 · 0.67694|kb-safety-2026-44d1afac9868 · D1 · 9.8.11 · 0.67694|
|3|kb-safety-2026-6fcb2707d4da · D1 · 9.8.8 · 0.66806|kb-safety-2026-6fcb2707d4da · D1 · 9.8.8 · 0.66806|
|4|kb-safety-2026-c376b25a6f4a · D1 · 9.9.4 · 0.64829|kb-safety-2026-c376b25a6f4a · D1 · 9.9.4 · 0.64829|
|5|kb-safety-2026-5bebd7464591 · D1 · 9.4.4 · 0.64748|kb-safety-2026-5bebd7464591 · D1 · 9.4.4 · 0.64748|

边界。沿用用户、更换会话后无历史，未补入设备。两边均引用仪表监控系统接地条款，不能据此推断用户所指设备的周期。

### 文档索引

- D1　Q_GGW 04008.3—2024油气管道安全规范 第3部分：LNG接收站
- D2　SYㄍT 6934-2013 液化天然气(LNG)车辆加注站运行规程
- D3　深圳LNG接收站资产完整性管理方案-2025年度-V3版-1

## 适用范围

规则依赖 answered 历史和唯一主体，显式指代走 _REFERENCE，省略式追问须匹配 _FOLLOW。换题、实时标记或已含设备等新实体时跳过补全。本次换题样例同时含新设备，未独立实跑实时场景。后续优先评估历史摘要压缩和窗口字节预算，再考虑让 LLM 仅从候选主体中选择。无法确认时要求澄清，保留规则校验和引用核验。样本量小，不能外推总体命中率。

## 现场复现

在子工作树根目录打开 PowerShell。先确认两个容器在线，使用同一终端执行下列代码。脚本在同一 Python 进程内分别构造 OFF 和 ON 服务，复用已加载的 BGE-M3。它直接调用 A2A TaskService，绕过 HTTP 和大脑。每次运行都会生成新的演示用户并写入演示数据，记下输出的用户 ID 供查表使用。仅在本地演示库运行。

```powershell
docker ps --filter name=lng --format '{{.Names}} {{.Ports}}'
$python = 'G:\实习工作\lng_fastapi\.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
@'
from dotenv import load_dotenv
import logging, os, uuid
load_dotenv('G:/实习工作/lng_fastapi/.env', override=True)
os.environ.update(A2A_STORE_BACKEND='opengauss', L2_PLANNER_ENABLED='false',
                  L2_EXECUTOR_ENABLED='false', LNG_MEMORY_TOKEN_BUDGET='8192')
from app.config import load_settings
from app.a2a.router import build_store
from app.a2a.service import TaskService, knowledge_executor
from tests.test_session_memory import request
import app.retrieval as retrieval

logger = logging.getLogger('app.a2a')
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
handler.addFilter(lambda event: event.getMessage().startswith('session memory rewrite'))
logger.addHandler(handler)
logger.propagate = False
vector_search = retrieval.search_vectors

def show_hits(*args, **kwargs):
    hits = vector_search(*args, **kwargs)
    for rank, hit in enumerate(hits[:5], 1):
        print(rank, hit['leaf_id'], hit['locator'], round(hit['score'], 5))
    return hits

def answer(data):
    print('送检', data['step_input']['question'])
    result = knowledge_executor(data)
    worker = result.artifact_data
    output = worker.get('output') or {}
    print(output.get('answer_status'), output.get('conclusion') or worker.get('speech'))
    return result

retrieval.search_vectors = show_hits
user = 'live105' + uuid.uuid4().hex
print('演示用户', user)
first = 'LNG储罐有哪些安全要求？'
groups = [
    [first, '它如何检查？'],
    [first, '阀门有哪些安全要求？', '那上上轮的设备如何检查？'],
    [first, '换个话题，阀门有哪些安全要求？'],
    ['LNG储罐和低温泵有哪些安全要求？', '它如何检查？'],
    ['它多久检查一次'],
]
for mode in ('false', 'true'):
    os.environ['LNG_MEMORY_ENABLED'] = mode
    settings = load_settings()
    store = build_store(settings)
    try:
        service = TaskService(store, executor=answer, settings=settings)
        for index, questions in enumerate(groups):
            session = user + mode + str(index)
            for question in questions:
                print(mode, index, question)
                message = request(uuid.uuid4().hex, question, user_id=user,
                                  session_id=session, business_task_id='')
                sub = service.submit(message)
                assert sub.execute
                service.run(sub.view.id, sub.data)
    finally:
        store.close()
'@ | & $python -u -
```

控制台仅筛选改写 INFO，预期 A、B 各一条，例如 `session memory rewrite: '它如何检查？' -> 'LNG储罐如何检查？'`。带数字、域名、一般英文或敏感关键词的改写会显示 `[redacted]`。如需验证默认预算问题，把脚本中的 8192 改成 1200 后重新运行。

将下方占位符替换成此次演示用户。查表只显示轮号和字节数，OFF 应无记录。

```powershell
"SELECT session_id,turn_no,octet_length(turn_json) FROM safeqa.session_turns WHERE user_id='替换为演示用户' ORDER BY session_id,turn_no;" | docker exec -i lng-opengauss su - omm -c 'gsql -d agents'
```
