# 信肤框架原生能力审计

审计范围为医生工作台、病例助手、DSH 临床插件、公共资料检索与发布，以及对外 MCP 入口。以仓库锁定的 DeepSeek Harness SDK `0.2.2rc2` 和 LightRAG `1.5.8` 为准。检查了当前调用路径与目标机配置。

## 本轮收敛的调用路径

| 入口 | 本轮使用的原生能力 | 信肤保留的适配 |
| --- | --- | --- |
| 图谱「查看依据」、病例「结合病史查依据」 | DSH 用 `defineTool` 注册并调度取证工具。工具发起一次 LightRAG `aquery_llm`，由其 `keyword` 角色抽取关键词，运行 `mix` 召回与重排，再由 `query` 角色输出综述流 | 串接授权后的疾病和表型，绑定索引版本。将 LightRAG 返回的引用编号映射到可打开的归档片段，将生成增量桥接到原有工作台流 |
| 病例助手多轮对话 | 同一病例、同一对话和同一模型路线优先调用 DSH `resume_session`，保留 DSH 原生工具调用和回答流 | 校验当前医生与病例归属，遮蔽本地记录内容。换模型或建立新会话时提供必要的已脱敏前文。病例编辑和对话恢复继续使用工作台的业务版本 |
| MCP `search_evidence`、`search_graph_rag` | 直接调用活动版本的 LightRAG `aquery_data`，使用原生 `mix` 和重排。删去旧证据会话和图谱路径扩写 | MCP stdio 使用 SDK 索引的独立本地快照。`read_evidence` 接受搜索返回的 `index_version`，按该版本回查文献，其余关系原文仍按 `GR1:` 中的版本读取 |
| 公开 PDF 发布和单篇检索 | 用 LightRAG 的 `vlm` 角色描述图版，用 SDK `ainsert` 和 `extract` 角色抽取公开文献中的实体和关系。单篇检索使用活动索引的 `mix` 与重排 | 本机 Docling 保留图版、表格、页码和原页坐标。图版解读作为索引派生字段，引用仍打开 Docling 原始记录。外部抽取只处理按 SHA-256 核验的公开 PDF |

查依据页面的综述由 LightRAG 生成一次，DSH 在工具完成后结束当前任务。病例助手按自己的 DSH 会话合成回答。关键词或综述服务失败时，工作台优先保留可读证据。参考 [LightRAG 查询适配](../backend/app/services/knowledge/light_index.py)、[DSH 会话适配](../backend/app/harness/dsh_runtime.py)。

## 仍需收敛的实现

| 部分 | 代码审计结果 | 进一步收敛的落点 |
| --- | --- | --- |
| 单篇 PDF 候选范围 | 固定版 `QueryParam` 没有文档范围字段。文献页从重排后的全库结果选取本篇，保留原排名 | 本篇结果受全库候选预算影响。原文、图表和页内定位可独立浏览。见 [文献接口](../backend/app/api/publication_routes.py) |
| DSH 与 Python 的工具传输 | 固定版原生 MCP 客户端为工具添加 `mcp__<server>__` 前缀，`tools/call` 转发工具参数和取消信号。源码未把 DSH 的 `execution.callId` 转发到 MCP 服务端。临床执行始终绑定当前请求、病例授权和工具调用 ID | 继续通过 Cordis `defineTool` 接受调度，使用每次执行的回环令牌传递病例上下文。助手流使用 DSH `agent/assistant-stream` 和现有工作台转发。见 [临床 bundle](../deploy/dsh/xinfu-clinical/index.js) |
| 工作台执行记录 | DSH 保存原生会话，信肤还保留一份面向业务的状态和工具事件投影，用于病例归属、证据打开、历史查阅和任务恢复 | 继续以 DSH 原生事件作为运行事实来源，业务投影仅保存所需外键、状态和引用。见 [DSH 运行时](../backend/app/harness/dsh_runtime.py) |

## 插件式适配边界

- DSH 负责会话、工具选择、执行事件和对话生成。LightRAG 负责关键词、索引、召回、重排和取证页的带引用生成。
- 病例归属、医生确认、病历版本、OCR 原页坐标、LIRICAL 排序和原文定位由现有业务服务承接。
- 对外模型接入沿用现有的出站检查。取证流使用公开问题和获准的结构化线索。照片、就诊原文和附件由本地工具处理。

## 公开文献索引验收

本机和公网工作台共用版本 `891a7f8f51445041e3c01231`，含 140 份文献、677 条归档片段。BGE-M3 向量和现有本机重排模型用于召回。用 HAM10000 的公开论文实测 4 张图版描述和 61 条 SDK 抽取记录。SDK 图谱从 172 个实体、129 条关系增至 612 个实体、791 条关系，包含文献抽取和既有整理关系。三个片段触及模型的抽取输出长度上限，原文和坐标逐条核验可回查。[论文原文](https://pmc.ncbi.nlm.nih.gov/articles/PMC6091241/)

| 检索目标 | 原文定位 | 全库排名 |
| --- | --- | --- |
| 扫描皮肤镜图像的边框与色彩校正 | 第 3 页图 2 | 2 |
| 公开皮肤镜图像数据集比较 | 第 5 页表 1 | 1 |
| 灰度世界假设和直方图校正 | 第 6 页图 3 | 2 |

本机与公网浏览器均验证了图版解读、检索命中后的原页定位及旧版本引用读取。MCP stdio 在工作台运行期间验证 `search_evidence`、`search_graph_rag` 及同一片段的新旧版本回查。完整就诊验证了本地 OCR、照片分析、出处、医生确认后的两轮排序，以及病历提交和幂等回执。

如需恢复前一个活动检索版本，在仓库根目录执行以下命令。两个工作台在下一次检索时读取共同的发布指针。历史资料链接继续按 URL 携带的版本解析。

```bash
set -a
source .env
set +a
.local/web/bin/python - <<'PY'
from sqlalchemy import text
from backend.app.services.knowledge.retrieval import activate_index
from backend.app.services.knowledge.store import knowledge_store

with knowledge_store().engine.begin() as connection:
    connection.execute(text('SELECT pg_advisory_xact_lock(79438202)'))
    activate_index(connection, 'b3afa688d4c911b02b1a0481')
PY
```
