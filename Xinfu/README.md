# 信肤 · 面向基层皮肤科的可信智能体

[在线访问](https://mm7vde54a34hpnsn3ygxavn2o4.srv.us/)　·　[免登录体验](https://mm7vde54a34hpnsn3ygxavn2o4.srv.us/?trial=1#workbench)　·　[跟着病例看系统](项目.md)　·　[部署教程](docs/DEPLOYMENT.md)　·　[获取公网 HTTPS 地址](docs/PUBLIC_ACCESS.md)

信肤把皮损照片、病史、表型、医学文献和就诊文档放在同一次就诊里。医生可以沿病程时间线回看照片和测量值，核对新线索如何改变候选排序，再从图谱关系打开文献原文。

[![信肤官网与一次皮肤科就诊的五个环节](docs/images/landing.png)](https://mm7vde54a34hpnsn3ygxavn2o4.srv.us/)

## 从一张皮损照片开始

打开[独立体验空间](https://mm7vde54a34hpnsn3ygxavn2o4.srv.us/?trial=1#workbench)，选择预置的鼻部皮损就诊。点击图片可放大查看。

| 皮损分析 | 病例助手 |
| :--- | :--- |
| [![就诊材料中的鼻部照片和图像候选](docs/images/analysis.png)](docs/images/analysis.png) | [![关联当前就诊的病例助手与可编辑文档](docs/images/assistant.png)](docs/images/assistant.png) |
| 从照片查看候选，再点「结合病史查依据」。 | 关联就诊、追问病史，生成文档并保存版本。 |
| **知识图谱** | **训练观察** |
| [![基底细胞癌的局部图谱与原文](docs/images/graph.png)](docs/images/graph.png) | [![PAD 训练曲线和固定观察样本](docs/images/training.png)](docs/images/training.png) |
| 选中关系，核对方向、来源和对应原文。 | 回放 30 轮训练，观察同一批样本的预测变化。 |

在「表型」页，医生核对系统推荐的追问，确认后自动重排。每轮排序都关联当时的病例版本。医生可以回到时间线，查看哪次录入改变了结果。

## 模型与系统架构

**DeepSeek Harness** 管理会话、工具调用和流式事件。临床 Skills 按任务组合病例、视觉、证据和表型插件。FastAPI 在访问就诊时校验归属和版本，PostgreSQL 分开保存业务记录与公共知识。

[![图一，临床工作台、DeepSeek Harness 与四类场景插件的编排架构](docs/images/01-orchestration.svg)](docs/images/01-orchestration.svg)

## 核心计算流程

**DermFM-Zero** 支持皮损图像与临床文本编码。**LightRAG** 联合检索实体关系和文献片段，BGE-M3 负责向量召回，BGE Reranker 对片段重排。**LIRICAL** 根据医生确认的表型更新候选排序，信息增益用于选择下一条追问。

[![图二，视觉语言模型双编码器、LightRAG 联合检索与表型追问重排](docs/images/02-mechanisms.svg)](docs/images/02-mechanisms.svg)

[项目介绍与技术栈](项目介绍.md) · [临床插件](docs/DSH_CLINICAL.md) · [引用与版本](docs/AGENTIC_RAG.md) · [检索对比实验](artifacts/retrieval-evaluation/评测报告.md)

## 部署与访问

先按[本地部署教程](docs/DEPLOYMENT.md)准备 Python 3.11、Node.js、PostgreSQL 和 pgvector。以下命令从源码安装并构建工作台。

```bash
git clone https://github.com/Ljh-A-slow-but-steady-ascent/Xinfu.git
cd Xinfu
uv venv --python 3.11 .local/web
uv pip install --python .local/web/bin/python -r requirements.txt -r deploy/dsh/requirements.txt
npm --prefix frontend ci
cp -n .env.example .env
chmod 600 .env
```

在 `.env` 填入业务库连接 `DERMAGUARD_DATABASE_URL`、初始账号 `XINFU_ADMIN_USERNAME` 和密码 `XINFU_ADMIN_PASSWORD`。按需配置知识库、模型和 DSH，再启动服务。

```bash
bash scripts/run_web.sh
```

打开 [本机工作台](http://127.0.0.1:8501/)，在另一个终端执行 `curl -fsS http://127.0.0.1:8501/health`。模型权重、公开语料索引与访客数据库需要分别准备。

| 部署目标 | 操作指南 |
| --- | --- |
| 从空库启动，配置模型与检索 | [环境安装、初始化和验证](docs/DEPLOYMENT.md) |
| 为独立公开实例获取 HTTPS 链接 | [密钥、SSH 反向隧道、自动重连与排障](docs/PUBLIC_ACCESS.md) |
| 为每位访客创建独立空间 | [免登录体验部署](deploy/trial.md) |
| 在院内配置网络和就诊读取 | [院内工作台](docs/HOSPITAL_WORKSPACE.md) |
| 导入医学资料、发布图谱与索引 | [知识库与表型排序](docs/KNOWLEDGE_UPGRADE.md) |

## 开发与验证

前端热更新使用 `npm --prefix frontend run dev`。开发服务在 5173 端口转发业务请求至 8501。[接口文档](http://127.0.0.1:8501/docs)由本机服务提供。

后端测试使用独立 PostgreSQL 测试库。预装 `vector` 和 `pg_trgm`，授予测试用户创建 schema 的权限，在当前终端设置 `XINFU_TEST_DATABASE_URL` 后运行。

```bash
.local/web/bin/python -m pytest -q backend/tests tests/test_model_assets.py
node --test frontend/src/*.test.js
npm --prefix frontend run build
```

## 许可与素材

信肤代码使用 [MIT 许可](LICENSE)。[DermFM-Zero](third_party/DermFM-Zero/) 保留上游许可。图中的公开皮损样本来自 Pacheco 等的 [PAD-UFES-20 v1](https://doi.org/10.17632/zr7vgbcyr2.1)，按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 使用，部分样本经过缩放、裁切或分块。首页摄影为 Thomas Bresson 的 [Vallée brouillard](https://commons.wikimedia.org/wiki/File:Vallee-brouillard.jpg)，按 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) 取景。另见[主题与字体来源](frontend/public/dusk/credits.html)。
