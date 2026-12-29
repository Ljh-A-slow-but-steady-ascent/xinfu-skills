# 信肤知识图谱与病例表型排序

入口为「医学知识库 → 知识图谱」和就诊的「表型」页。公开图谱支持中文、英文、别名、数据集标注和标准编号搜索。左侧图谱、右侧关联表及原文出处可双向定位，关系详情保留主体和客体的原始方向。

在目标机的项目目录运行 `bash scripts/run_web.sh`，打开 [本机工作台](http://127.0.0.1:8501/)。

## 全新知识库初始化

Web 环境需要 Python 3.11，前端构建需要仓库 Vite 版本兼容的 Node.js。图谱和检索使用支持 pgvector 与 pg_trgm 的 PostgreSQL，排序用 Java 17+。保持一个 Web 服务进程和一个既有视觉 worker。表型排序队列为单线程，单次 Java 进程最多分配 4 GiB 堆。公共索引的向量由本机 BGE-M3 服务计算。

```bash
uv venv --python 3.11 .local/web
uv pip install --python .local/web/bin/python -r requirements.txt huggingface-hub
npm --prefix frontend ci
npm --prefix frontend run build

# 可使用已有 PostgreSQL，或启动单机容器。
# 先在当前 shell 设置 XINFU_POSTGRES_PASSWORD 和 XINFU_KNOWLEDGE_DSN。
docker compose -f deploy/knowledge.compose.yaml up -d --wait

# 可先发布示例图谱，保留现有 Markdown 和检索接口。
.local/web/bin/python -m scripts.import_knowledge --example --graph-only

# 采集第一批欧洲 PMC 题录及许可全文，继续运行即从上次游标接着处理。
.local/web/bin/python -m scripts.import_literature --pages 1 --page-size 8

.local/web/bin/python -m scripts.import_knowledge --literature data/knowledge/literature
.local/web/bin/python -m scripts.prepare_lirical
```

配置本机 BGE-M3 向量服务、LightRAG 重排服务、PostgreSQL DSN 和 LIRICAL 路径。部署设置见 [Agentic RAG](AGENTIC_RAG.md#本机向量服务)。目录、索引和引用都按发布版本读取。

```bash
.local/web/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8501
```

`--offline` 从已下载的固定发布包导入。选择 `--lexical-only` 即可构建仅关键词的索引。更新论文时再次运行采集命令和图谱导入命令。导入成功后原子切换版本，旧版本及片段仍可读取。同版本重复执行复用数据库记录。升级本体时更新导入器固定版本及校验值，并把与该版本配套的 HPO 数据目录交给 LIRICAL。安装脚本记录了 LIRICAL CLI 启动所需的基因映射和转录本辅助文件校验值。病例输入为 phenotype-only，不提供 VCF。排序使用固定的 HPO 及 HPOA，带 Orphanet 注释，全库评估。图谱目录及皮肤相关列表只用于浏览。

## LightRAG 与有向图谱联合检索

当前 SDK、公开文档解析、院内接口和部署方式见[院内工作台](HOSPITAL_WORKSPACE.md)。下列导入规模为历史首批图谱与文献，后续多模态文档按版本增量发布。

打开 BCC、XP 或 DEB 条目，使用图谱关联表查看关系出处，或用「查看依据」通过 DSH 检索已发布的 LightRAG 索引。检索入口为 `POST /v1/knowledge/agentic-evidence`。图谱关系引用使用 `GR1:` 编号，资料片段携带索引版本及原文页码或章节。

就诊中可由已确认表型和所选照片候选查找公共资料。确认表型后启动 LIRICAL 排序，候选之间的信息增益用于选择下一步追问。确认追问后，工作台对比两轮排名，并可查看各轮输入和版本。

## 导入覆盖与存储

| 来源 | 固定版本 | 本机导入 |
| --- | --- | --- |
| HPO 本体 | 2025-11-24 | 19,903 个 HPO 编号 |
| HPO 疾病注释 | 2025-11-24 | 12,848 个病种编号，276,017 条注释 |
| ORDO | 4.8 | 11,456 个 ORPHA 编号，包括病种和分类目录，其中 9,686 个病种条目 |
| Orphadata 疾病–表型关联 | 2025-12 | 4,337 个病种编号，115,878 条关联 |
| 汇总图谱 | `xinfu-2026.11.1-hpo-2025-11-24-ordo-4.8-orpha-2025-12` | 18,241 个病种条目，419,108 条关系，423,173 条来源记录 |
| 图谱目录与阅读 | 同上 | 154 个默认罕见皮肤病条目，6,819 个病种有可读摘要或说明，其余可查看结构化来源 |
| 文献检索 | IlhaEmbed `1668c2f` | 41 份记录，200 个片段。其中 Europe PMC 8 篇，4 篇保留许可全文，4 篇保留题录及可取得的摘要 |
| LIRICAL 实跑 | 2.4.2 · HPO 2025-11-24 | 实际评估 12,848 个病种 |

病种条目数按数据库内部编号统计，保留 ORPHA、OMIM 和其他来源编号与交叉引用。不同来源的关系各保留证据定位。已验证 PAD 6/6 和 HAM 7/7 标签、SCC 与 Bowen 病、akiec 与 bkl，以及十项描述匹配的任务与标签隔离。

首批发布时的占用测量取整如下。固定发布包约 114 MiB，Europe PMC 原始材料约 456 KiB，LIRICAL 数据约 291 MiB，PostgreSQL 知识库约 0.53 GiB，其中图谱表索引约 192 MiB，已建全文检索及向量索引占数 MiB。训练与模型独立统计，公开权重目录约 148 MiB，含已下载适配器和仓库训练记录的目录约 61 MiB。

## 开发入口和回归

- 图谱 API 位于 `/v1/knowledge/graph`，病例表型、Phenopacket 和排序位于 `/v1/cases/{case_id}/phenotypes` 与 `/v1/cases/{case_id}/phenotype-rankings`。
- MCP 和对话 Agent 共用 `query_knowledge_graph`、`read_graph_evidence`、`suggest_case_phenotypes`、`rank_case_phenotypes`。本地 stdio 客户端须设置拥有相应病例的 `XINFU_MCP_USER_ID` 才能调用病例工具。
- 历史 Markdown 引用保留原片段 ID。工作台中的「依据」链接读取片段正文及其原文位置。
- 测试覆盖标签覆盖率、反向边不改方向、源定位、重复导入、待核对及无效 HPO 输入、旧任务晚到及报告引用。测试中的并发时序用固定 runner 控制。真实排序另经浏览器和 Java CLI 验证。

```bash
.local/web/bin/python -m pytest -q backend/tests tests/test_model_assets.py
node --test frontend/src/*.test.js
npm --prefix frontend run build
```
