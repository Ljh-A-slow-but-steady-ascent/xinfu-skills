# 院内工作台与 LightRAG

浏览器打开 [门诊病历模板](http://127.0.0.1:8501/#outpatient/new) 或 [色素性干皮病图谱](http://127.0.0.1:8501/#knowledge?entity=ORPHA%3A910)。病历库和对话附件菜单均可进入门诊模板。图谱支持节点拖动、背景平移、滚轮缩放、复位、全屏、键盘选择与双击切换中心。

## 数据与网络

| 运行位置 | 输入与输出 | 连接方式 |
| --- | --- | --- |
| 医生浏览器 | 填写初诊、复诊，浏览病例和报告 | 通过院内同源工作台访问。病例请求禁止 HTTP 缓存，临床页面限制跨站资源和脚本加载。登录和对话草稿按标签页保存，退出时清除。 |
| 院内工作台 | 患者档案、结构化就诊记录、照片、报告、表型、LIRICAL、工具审计 | 当前病例由创建者访问。生产部署以反向代理提供院内 HTTPS，服务继续绑定回环地址。数据库和影像目录需持久化并纳入院内备份。 |
| 院内知识服务 | PostgreSQL 医学本体、来源和版本，LightRAG 发布索引、本机 BGE-M3 | 在线查询只读已发布资料。患者记录、报告与知识库隔离。上传到审核区的文件由独立流程处理。 |
| 院内接口 | 医院 FHIR R4、推理服务器、可选 Docling 或 MinerU 服务 | FHIR 与语言模型端点使用管理员配置的固定回环或私网 IP。跨主机使用 HTTPS。临床 HTTP 客户端禁用环境代理和重定向。 |
| 公网更新机 | HPO、ORDO、Orphadata 发布包，Europe PMC 题录及许可全文 | 运维人员在无患者库、影像目录、临床密钥的独立机器上获取资料，转移公开发布包到院内。医生可主动在新标签页打开来源链接。 |

院内模式是默认值，可显式设置 `XINFU_NETWORK_MODE=hospital`。已有公网模型密钥不启用临床出站。公网搜索、网页抓取和天气工具在临床工作流关闭。开发模式用于独立环境的提供方适配器测试。生产网络应在防火墙仅放行获准的院内数据库、模型和 FHIR 端点。实际域名、医院 CA、机构授权范围及备份恢复由接入医院联调。

## 门诊模板与院内预填

模板记录就诊类型、患者身份、主诉、现病史、既往史、过敏史、皮损部位与形态、分布、专科查体、辅助检查、评估、随访计划。就诊记录存独立 JSON 字段。旧病例首次打开时新增字段为空，已有图文记录的病灶测量和症状也可编辑。保存同一次就诊会更新原记录，单独新建复诊可保留上一次记录。医生可在病例助手生成关联就诊的可编辑文档。历史报告保留原始证据引用供回查。

通过以下配置启用「读取就诊信息」。`<用户ID>` 是信肤服务端的医生账号 ID。

| 变量 | 内容 |
| --- | --- |
| XINFU_FHIR_URL | R4 服务根地址，例如院内 `https://10.20.0.8/fhir` |
| XINFU_FHIR_VISIT_IDENTIFIER_SYSTEM | 本院门诊号所在的 Encounter.identifier.system |
| XINFU_FHIR_TOKEN_<用户ID> | 医院为该账号授予限定读取范围的令牌 |

医生输入就诊资源编号后，服务先读 Encounter，再按 subject 引用读 Patient。门诊号取自院方指定的标识系统，年龄优先按就诊日期计算。可核对修改后保存到信肤。读取结果不向 HIS 写回。接口可用性测试使用回环模拟服务器和分账号令牌。医院侧授权、单点登录和报告回写需按实际接口实施。

## LightRAG 发布与解析

使用 HKUDS `lightrag-hku==1.5.8` 的 Python SDK，默认本地 NetworkX、NanoVectorDB 与 JSON 存储。LightRAG 混合检索使用本地向量模型匹配实体、关系和正文。PostgreSQL 保管完整的有向本体、证据定位和可追溯版本，并为未配置向量索引的库提供关键词查询。查询不会将病例写入 LightRAG。公开文献投影和完整本体分别统计。

联网更新机可执行以下命令，公开源下载无需病例库或临床密钥。

```bash
python -m scripts.import_knowledge --download-only --directory data/knowledge/releases
python -m scripts.import_literature --directory data/knowledge/literature --pages 1 --page-size 8
```

院内可导入已获准使用的单篇公开文献。下例中的文件路径、来源、标题、版本和许可应替换成实际值。Markdown、DOCX 或 textpack 可用 Native，本机默认禁用 Markdown 外链图片下载。PDF 或扫描件指定 `--parser docling` 或 `--parser mineru`，须预先部署相应院内解析服务。MinerU 使用 `MINERU_API_MODE=local` 和 `MINERU_LOCAL_ENDPOINT`，Docling 使用 `DOCLING_ENDPOINT`。

```bash
set -a
source .env
set +a
.local/web/bin/python -m scripts.import_public_document public-guide.docx \
  --title "资料标题" --source "https://publisher.example/guide" --version "出版日期" --license "原文许可" --parser native
.local/web/bin/python -m scripts.import_knowledge --offline --literature data/knowledge/literature
```

解析保留正文、表格、公式、图版和父章节定位。图版经登录后在本地读取。每个内容项与原文区块建立来源关系，视觉描述用于检索，原文引用仍定位到出版物。并发发布使用临时目录和原子重命名。解析或抽取失败时，既有发布版本可继续查询。当前随公开语料导入了 Marttinen 等人文献的 Table 1 并保留原表定位、许可及署名。[原文](https://doi.org/10.1002/ccr3.73135)

## 四个模型角色

| 角色 | 信肤中的调用位置 | 配置 |
| --- | --- | --- |
| EXTRACT | 公开资料发布时，LightRAG 抽取实体与语义关系 | XINFU_EXTRACT_LLM_MODEL |
| KEYWORDS | LightRAG 查询提取高低层关键词 | XINFU_KEYWORDS_LLM_MODEL |
| QUERY | 已读证据的整理与最终回答 | XINFU_QUERY_LLM_MODEL |
| VLM | 离线入库时读取公开文献图版，将视觉描述关联至原文区块 | XINFU_VLM_LLM_MODEL |

角色可共用 `XINFU_LOCAL_LLM_URL` 和 `XINFU_LOCAL_LLM_TOKEN`，或用同前缀的 `_URL`、`_TOKEN` 单独配置。EXTRACT 和 KEYWORDS 适合低延迟非推理模型，QUERY 可选较强的模型，VLM 需要支持图片输入。DeepSeek 官方的发布角色由 `XINFU_LIGHTRAG_ALLOW_PUBLIC_INGEST` 单独开启。只有原始 PDF 的 SHA-256 匹配 `XINFU_PUBLIC_INGEST_SHA256` 时，发布流程才会向该端点发送片段和图版。患者材料通过病例服务在本机处理。其他公开资料继续按本体、原文及文献结构建索引。模型解释在图版卡片的「图版解读」内查看，原文及定位由 Docling 提供。

[LightRAG 官方仓库及版本说明](https://github.com/HKUDS/LightRAG) · [HL7 FHIR R4 Encounter](https://hl7.org/fhir/R4/encounter.html)

### 文献召回与重排

工作台的 DSH 证据检索和图谱节点的相关资料使用 LightRAG 的原生 `mix` 检索。原问题和医生选中的实体进入 SDK 的 `mix` 查询。若已配置 KEYWORDS 角色，SDK 提取高低层关键词。否则使用现有实体同义名称和问题。PostgreSQL 仍提供带方向和出处的医学关系，图谱路径不再扩写文献查询。文献结果按 SDK 重排保序，引用仍按发布版本读取。

原生策略需要配置院内 Cohere 兼容重排端点 `XINFU_LIGHTRAG_RERANK_URL`（完整 URL，如 `http://127.0.0.1:8100/v2/rerank`）、`XINFU_LIGHTRAG_RERANK_MODEL` 和可选的 `XINFU_LIGHTRAG_RERANK_TOKEN`。模型返回 0 至 1 的相关性分数。先用领域问题校准 `XINFU_LIGHTRAG_RERANK_MIN_SCORE`，再切换入口。SDK 的 `TOP_K` 控制实体和关系召回，`CHUNK_TOP_K` 控制段落召回与保留量。重排端点失败时，该请求返回错误，避免将未重排候选作为原生策略的结果展示。


信肤可在本机运行 BAAI BGE v2-M3。将官方 `model.safetensors`、模型配置与 tokenizer 文件放在同一目录，用已安装 PyTorch 与 Transformers 的环境启动回环服务并确认 `GET /health` 返回就绪。

```bash
.local/reranker/bin/python -m scripts.serve_reranker .local/models/bge-reranker-v2-m3 --device cuda --port 8100
```

模型名填 `BAAI/bge-reranker-v2-m3`。模型卡标称约 6 亿参数，FP32 权重文件为 2.27 GB，服务在 CUDA 上按 FP16 加载。阈值需结合实际语料和查询校准。 [BAAI 官方发布文件](https://huggingface.co/BAAI/bge-reranker-v2-m3/tree/main)

「医学知识库 → 资料库」统一浏览当前发布的指南摘要、MedlinePlus 主题与遗传病内容、期刊和公开文档。片段关系从同一发布版本读取，支持同页或同章、同一出版物、共享图谱实体和图谱关系来源。点中连接查看关联依据，点片段打开该版本的归档原文。

### 工作台的本机 PDF 解析

在「管理与扩展 → 服务与配置 → 文献解析与发布」或 [本机文献解析页](http://127.0.0.1:8501/#publications) 查看原始图版、几何表格和正文，点击检索命中可高亮原页位置。面板显示的入库数来自当前 PostgreSQL 发布版本，检索直接使用该版本的 LightRAG mix，全库排名保留原顺序。登录后可以从同页选择带文字层的公开 PDF，填写题名、作者、年份、许可和出版来源，查看解析、建立索引及发布状态。来源 URL 用于署名和跳转。PDF、预览及解析资产保存在本机。

在工作台根目录创建隔离的解析环境，使用既有的本地嵌入模型及已配置的知识库数据库。

```bash
uv venv --python 3.11 .local/docling
uv pip install --python .local/docling/bin/python -r deploy/docling-requirements.txt
```

本机 Docling 使用 NativePdfPipeline 读取 PDF 文字层和位图。pdfplumber 根据原页行线恢复表格。扫描件的 OCR 和无线表格的模型识别不属于此解析配置。可用 XINFU_DOCLING_PYTHON 指定解析环境。发布流程复用公开文献语料及本地索引构建器。

已运行的公开样本由 Philipp Tschandl、Cliff Rosendahl 和 Harald Kittler 发表于 2018 年，文章采用 CC BY 4.0。工作台保留原件，预览经过缩放与 WebP 转码，片段可定位回原页。Table 1 的原表说明及其列出的各数据集许可均随引用保留。[论文](https://doi.org/10.1038/sdata.2018.161) · [原始 PDF](https://pmc-oa-opendata.s3.amazonaws.com/PMC6091241.1/PMC6091241.1.pdf) · [Docling NativePdfPipeline](https://docling-project.github.io/docling/usage/advanced_options/)

本地和公网实例共享公共知识数据库时，应共享 `XINFU_LIGHTRAG_PUBLISH_ROOT` 和 `XINFU_PUBLIC_DOCUMENTS_ROOT`。每个服务进程用独立的 `XINFU_LIGHTRAG_ROOT`，首次检索新版本时从发布目录复制索引。病例、对话和图片使用对应实例的业务数据库及存储。
