# 信肤 Agentic RAG 切换记录

## 当前入口

医生在知识图谱点击「查看依据」，工作台调用 `POST /v1/knowledge/agentic-evidence`。DSH `xinfu-clinical` 调用 `xinfu_evidence`，工具委托 LightRAG `aquery_llm()` 完成关键词提取、mix 召回、重排和流式综述。目标机的关键词和综述角色均使用 DeepSeek Flash，向量与重排服务在本机。原文片段和原生引用编号绑定当前发布版本。执行事件与综述增量沿用 `GET /v1/agent/runs/{run_id}/stream`。

上线前，这个入口直接调用 `POST /v1/knowledge/lightrag/search`。原入口也能查到 LightRAG 结果，但图谱摘要和出版物片段在同一文献列表中，片段回查优先采用当时的活动索引。已发布索引包含 263 个片段和 43 份文档，索引号为 `c4fa823ff780bd2e0f2d9385`。

病例入口需要已登录医生拥有该病例，并点击「使用本次就诊的已确认表型查找依据」。DSH 先通过独立的 `xinfu_case` 读取该就诊确认的表型，再用确认存在的 HPO 线索检索公共资料。授权和病例 ID 绑定在该次请求。患者叙述、身份和图像留在业务系统中，检索工具只接受当前请求绑定的病例。

## 引用与出处

- 论文引用保存文档 ID、文档版本、片段 ID、索引版本、原文摘录、章节或页码。按 `GET /v1/knowledge/chunks/{chunk_id}?index_version=...` 读取固定发布版本。
- 图谱引用以包含知识版本和边 ID 的 `GR1:` 引用定位，原始出处可以通过 `/v1/knowledge/graph/evidence/{id}?version=...` 回查。来源区分 HPO 权威注释、Orphanet 权威记录、文献整理关系与明确标记为抽取的关系。本次活动索引的临床关系来自图谱整理，文献索引内另外有文档结构关系。
- 历史报告以只读方式提供已保存的引用、摘录和原文定位。旧版无版本片段链接沿用旧读取规则。

## 部署

工作台检索入口固定使用 DSH。应用服务通过 systemd 用户服务启动，可用仓库的 `deploy/dsh/install-profile.sh` 恢复固定版 DSH profile。

显式取证入口可按 `.env.example` 配置两个 LightRAG 角色，复用 `DEEPSEEK_API_KEY`。使用 DeepSeek 官方端点时，关键词与综述输入接受出站校验。病例助手的最终文本继续由 DSH 会话生成。

```bash
systemctl --user restart xinfu-workbench
```

医生检索由 DSH 单次编排。原图像接口需要证据时直接读取同一套公共发布索引，不在内部启动第二个 Agentic RAG 循环。现场确认检索索引由单个工作台进程打开，未发现重复运行的构建进程或定时任务。发布仍通过 `scripts/import_knowledge.py` 显式执行，历史版本留作报告回查。

## 验收记录

- 疾病用例以 ORPHA:910 为入口。旧结果混有图谱摘要及同篇论文的宽泛章节。新入口经 DSH 找到 PMC13347383 的 XP 章节，可以在当前登录页看到归档原文。
- 表型用例以确认存在的 HP:0000992 为检索线索。旧入口按该表型查到同篇论文的其他疾病章节。新入口读取当前就诊确认线索，查找该表型的证据和原文。
- 验收使用隔离数据验证活动索引切换后的归档引用回查，以及资料包归属和病例访问隔离。
- 浏览器执行和服务端证据校验整理于 [验收记录](../artifacts/agentic-rag-verification.json)。

## 本机向量服务

设置 `XINFU_LIGHTRAG_EMBED_URL=http://127.0.0.1:8101/v1` 后，新建的密集索引使用 BAAI/bge-m3。用户服务 `xinfu-embedding.service` 从本机文件加载固定版本的权重。现行向量检索使用 BGE-M3。历史 IlhaEmbed 发布版本的片段和引用仍按旧版本号读取。

`scripts/import_knowledge.py --reembed-published --prepare-only` 用当前发布的语料准备新索引。验证完成后，同命令去掉 `--prepare-only` 可切换活动版本。共享知识库的实例需要在切换前部署新索引目录及编码器配置。
