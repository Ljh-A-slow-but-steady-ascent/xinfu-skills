# 信肤皮肤病知识库

## 开源方案比较

GitHub 星标为目标机查询时的快照（2026-11-24）。医学用途和数据处理能力分别评估。

| 项目 | 星标 | 信肤采用的做法 |
| --- | ---: | --- |
| [SPOKE KG-RAG](https://github.com/BaranziniLab/KG_RAG) | 950 | 从问题定位医学概念，再提取与问题相关的图谱上下文。 |
| [Medical-Graph-RAG](https://github.com/ImprintLab/Medical-Graph-RAG) | 844 | 关系统一保留来源，回答引用到原文。论文发表于 [ACL 2025](https://aclanthology.org/2025.acl-long.1381/)。 |
| [PrimeKG](https://github.com/mims-harvard/PrimeKG) | 841 | 分来源处理，统一疾病编号和数据模型。本轮沿用此建库结构。 |
| [Monarch Ingest / Koza](https://github.com/monarch-initiative/monarch-ingest) | 25 | 将标准映射与疾病描述分别处理，使用 SSSOM 的明确等价映射。Monarch 项目提供了[构建流程](https://monarch-app.monarchinitiative.org/KG-Build-Process/kg-build-process/)。 |

## 数据和转换

- **正文库**取自美国国家医学图书馆 MedlinePlus。输入为[健康主题发布包](https://medlineplus.gov/xml.html)和[遗传病汇总 XML](https://medlineplus.gov/about/developers/geneticsdatafilesapi/)。每个文件整体下载、校验 SHA-256 后在本地筛选。仅使用 NLM 允许复用的主题摘要和遗传病章节。页面标示 NLM 来源及[使用条款](https://medlineplus.gov/about/using/usingcontent/)中的公开领域状态。
- **肤科范围**由健康主题官方分组与遗传病标题规则确定。健康主题按官方编号去重。遗传病关联要求同名病种，避免把宽泛别名归为亚型。使用 MeSH 编号辅助链接时，只取具有唯一主题描述符的健康主题。
- **标准病种**使用固定的 [Mondo v2026-11-03](https://github.com/monarch-initiative/mondo/tree/v2026-11-03) 本体和 SSSOM 对照。保留 ORPHA 和工作台已有病种 ID，新增独立的常见疾病实体。等价索引仅收录目标命名空间中由 SSSOM 明确标为 `skos:exactMatch` 的对照。
- **版本与溯源**使用 NLM 文档 ID、文档内容哈希、章节、片段 ID、原文 URL 和知识库发布版本。段落长度按现有 LightRAG 嵌入预算处理。有标准病种 ID 的资料在 LightRAG 内作为病种到资料的索引关联，类型为 `health topic disease reference`。原有疾病风险边、患者事实和文献出处继续使用各自的数据类型。

## 重建与发布

在目标机的仓库根目录执行。当前环境所用的图谱基础版本和医学文献目录沿用现有配置。

```bash
set -a
source .env
set +a
.local/web/bin/python -m scripts.import_knowledge --offline --dermatology-graph --graph-only --prepare-only
.local/web/bin/python -m scripts.import_medlineplus --offline
.local/web/bin/python -m scripts.import_knowledge --offline --dermatology-graph \
  --literature data/knowledge/literature --prepare-only
```

确认预构建版本后，去掉最后一条命令的 `--prepare-only`。索引已经成功构建时会复用该版本，并在同一数据库事务切换图谱与索引指针。既有报告引用使用已保存的原索引版本读取。

工作台入口为 [医学知识库 → 资料库](http://127.0.0.1:8501/#items)。支持按中英文名称、病种 ID 和资料类别筛选。

## 目标机验收

- 已发布索引 `d4ab204722a4bfb497e2e895`。公共知识索引由 43 份资料、263 个片段扩大到 140 份资料、677 个片段。增量为 55 份皮肤健康主题、42 份遗传病资料，合计 414 个片段。
- Mondo 对齐 16 个皮肤病主题，增加 8 个疾病实体和 45 项 SSSOM 精确对照。35 份 MedlinePlus 资料已链接到图谱实体。
- 预发布使用同一组 7 个中文查询检索新旧 LightRAG 索引。新版均返回预先指定的 MedlinePlus 主题，通过项包括银屑病、玫瑰痤疮、寻常痤疮、白癜风、色素性干皮病、营养不良型大疱性表皮松解症和基底细胞癌（对应官方 Skin Cancer 主题）。这个检查衡量新资料的可检索性。
- 目标机浏览器验收了中文筛选、NLM 原文定位和 DeepSeek Harness 的「查看依据」。银屑病引文带有新索引版本，旧版引文也按其原索引版本成功读取。
