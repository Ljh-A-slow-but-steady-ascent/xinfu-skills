# 信肤部署指南

以下步骤面向 Linux 新机器，在仓库根目录执行。先启动就诊工作台和随仓库提供的小型图谱，再按需求接入模型、正式知识库与公网访问。

## 1. 准备代码与运行环境

准备 Git、Bash、curl、ripgrep、uv、Node.js 24、npm、pnpm 和 Docker Compose v2。以下示例使用 PostgreSQL 18 与 pgvector，数据库只监听宿主机回环地址的 55438 端口。已有 PostgreSQL 时可直接创建两个数据库并在知识库安装 `vector` 与 `pg_trgm` 扩展。

```bash
git clone https://github.com/Ljh-A-slow-but-steady-ascent/Xinfu.git
cd Xinfu
uv venv --python 3.11 .local/web
uv pip install --python .local/web/bin/python -r requirements.txt -r deploy/dsh/requirements.txt
npm --prefix frontend ci
cp -n .env.example .env
chmod 600 .env
```

## 2. 创建业务库与知识库

首次创建容器时，在当前 Bash 会话输入一个独立的数据库管理员密码。Compose 会创建 `xinfu_knowledge` 并持久化到命名卷。下列两个应用角色与业务库只需创建一次。

```bash
read -rsp 'PostgreSQL 管理密码：' XINFU_POSTGRES_PASSWORD
export XINFU_POSTGRES_PASSWORD
docker compose -f deploy/knowledge.compose.yaml up -d --wait
docker compose -f deploy/knowledge.compose.yaml exec knowledge psql -U xinfu -d xinfu_knowledge
```

在 psql 中执行。两次 `\password` 分别交互设置应用密码。建议选不同的随机字母数字串，便于写入连接 URL。

```sql
CREATE ROLE xinfu_app LOGIN;
\password xinfu_app
CREATE DATABASE xinfu_clinical OWNER xinfu_app;
CREATE ROLE xinfu_kb LOGIN;
\password xinfu_kb
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
GRANT CONNECT ON DATABASE xinfu_knowledge TO xinfu_kb;
GRANT USAGE, CREATE ON SCHEMA public TO xinfu_kb;
\q
```

编辑根目录的 `.env`，替换下列占位内容。取消知识库连接所在行的注释，每个变量只保留一行。密码含 URL 保留字符时，连接串内的密码部分需百分号编码。

```dotenv
DERMAGUARD_DATABASE_URL=postgresql+psycopg://xinfu_app:CLINICAL_PASSWORD@127.0.0.1:55438/xinfu_clinical
XINFU_KNOWLEDGE_DSN=postgresql+psycopg://xinfu_kb:KNOWLEDGE_PASSWORD@127.0.0.1:55438/xinfu_knowledge
XINFU_ADMIN_USERNAME=xinfu_admin
XINFU_ADMIN_PASSWORD=REPLACE_WITH_LOGIN_PASSWORD
XINFU_ADMIN_NAME=信肤管理员
XINFU_NETWORK_MODE=hospital
```

工作台启动时自动创建业务表。指定用户名尚未注册且用户名和密码均非空时，系统会初始化登录账号。已有账号的密码保存在业务库中，修改启动变量不会重置其密码。容器重启沿用已有数据卷与原管理员密码。

## 3. 导入图谱并打开工作台

命令行导入工具读取进程环境。以下命令只提取知识库连接变量，适用于上面的无引号配置。首次在新库运行种子导入会激活随仓库提供的图谱，已有正式发布版的库应跳过这一步。

```bash
export XINFU_KNOWLEDGE_DSN="$(sed -n 's/^XINFU_KNOWLEDGE_DSN=//p' .env)"
.local/web/bin/python -m scripts.import_knowledge --example --graph-only
bash scripts/run_web.sh
```

启动脚本编译前端，由单个 FastAPI 进程提供页面与 API。保持该终端运行，另开终端检查服务。

```bash
curl -fsS http://127.0.0.1:8501/health
curl -fsSI http://127.0.0.1:8501/ | rg -i 'x-xinfu-workspace'
```

健康接口应返回 `{"status":"ok"}`，首页响应头应包含 `X-Xinfu-Workspace: static`。打开 [工作台](http://127.0.0.1:8501/)，点击登录并输入初始化的账号和登录密码。进入医学知识库，搜索「色素性干皮病」查看图谱。可在 [接口文档](http://127.0.0.1:8501/docs) 查看当前路由。

已有工作台占用 8501 时，脚本会复用它。修改配置或更新源码后先停止原进程，再执行启动脚本。前端开发可另开终端执行 `npm --prefix frontend run dev`，从 5173 端口访问，接口转发至 8501。

## 4. 启用病例助手与证据插件

安装仓库锁定的 DeepSeek Harness。命令会在 `data/dsh` 装配 `xinfu-clinical` 和 `xinfu-general`。如需自定义目录，在安装终端和服务环境同时设置同一绝对路径的 `XINFU_DSH_HOME`。

```bash
bash deploy/dsh/install-profile.sh
export DSH_HOME="${XINFU_DSH_HOME:-$PWD/data/dsh}"
.local/web/bin/dsh --version
.local/web/bin/dsh --profile xinfu-clinical --dump-config >/dev/null
.local/web/bin/dsh --profile xinfu-general --dump-config >/dev/null
```

CLI 预期为 `0.2.2-rc.2`。在 `.env` 中配置 `DEEPSEEK_API_KEY`、`XINFU_DSH_MODEL_URL`、`XINFU_DSH_MODEL` 和 `XINFU_DSH_DEEP_MODEL`，重启工作台后从病例助手新建一次对话。模型端点需要兼容 Anthropic Messages。院内模式可使用回环服务，跨机器用内网 IP 和 HTTPS。使用官方服务时，参考 [DSH 安装与端点配置](DSH_CLINICAL.md) 明确启用对应出口。密钥仅保存在部署环境。

## 5. 按需启用专科能力

### 皮损图文推理

当前部署将 Python 3.14 视觉进程与 Python 3.11 Web 服务分开，使用 PyTorch 2.10 和 CUDA 12.8。以下安装命令适用于配有兼容 NVIDIA 驱动的 Linux 主机，依赖见[视觉服务清单](../deploy/vision-requirements.txt)。在 [DermFM-Zero 模型页](https://huggingface.co/redlessone/DermFM-Zero) 获得访问权限后，用同一账号在终端登录。以下命令只下载视觉主干、适配器和文本配置，文件版本和校验值见 [模型清单](../models/manifest.json)。

```bash
uv venv --python 3.14 .local/dermfm-zero
uv pip install --python .local/dermfm-zero/bin/python --torch-backend=cu128 -r deploy/vision-requirements.txt
.local/dermfm-zero/bin/python -c 'import torch, torchvision; print(torch.__version__, torch.version.cuda, torch.cuda.is_available())'
.local/dermfm-zero/bin/hf auth login
.local/dermfm-zero/bin/python scripts/download_models.py --only dermfm adapters text
.local/dermfm-zero/bin/python scripts/download_models.py --only dermfm adapters text --verify
```

默认视觉解释器是 Web 环境同级的 `.local/dermfm-zero/bin/python`，其他路径可用 `DERMAGUARD_VISION_PYTHON` 指定。重启后在就诊详情上传一张获得授权的皮损照片并执行分析，检查候选结果与材料的关联。

### 训练观察

[30 轮回放记录](../artifacts/training/pad_replay/image_text/validation_replay.json)随代码提供。样本墙读取 `data/pad_ufes20/images/` 下的原图。可将 [PAD-UFES-20 v1](https://doi.org/10.17632/zr7vgbcyr2.1) 的公开图片按原文件名放入该目录。如果使用 DermFM 作者提供的多模态压缩包，确认其中包含 `multimodal_finetune/PAD/images/` 和 `multimodal_finetune/PAD/meta/`，再用下面的命令一并导入训练划分。

```bash
.local/dermfm-zero/bin/python scripts/prepare_pad_ufes20.py --archive /path/to/multimodal_finetune.zip
```

### LightRAG 检索、重排和表型排序

完整检索还需公开语料、独立的向量与重排服务以及已发布索引。准备含 PyTorch、Transformers 的推理环境和 [BGE-M3 权重](https://huggingface.co/BAAI/bge-m3/tree/5617a9f61b028005a4858fdac845db406aefb181)（含 `pytorch_model.bin`）、[BGE Reranker v2-M3 权重](https://huggingface.co/BAAI/bge-reranker-v2-m3/tree/main)（含 `model.safetensors`）。保留相应配置和分词器文件。以下使用已装好视觉依赖的环境，分别在两个终端启动。仓库向量服务使用 CUDA，重排可选 `--device cpu`。

```bash
.local/dermfm-zero/bin/python -m scripts.serve_embeddings .local/models/bge-m3 --port 8101
.local/dermfm-zero/bin/python -m scripts.serve_reranker .local/models/bge-reranker-v2-m3 --port 8100 --device cuda
```

把下列三个变量的赋值写入 `.env`（去掉行首的 `export `），在导入终端保留前面设置的 `XINFU_KNOWLEDGE_DSN`。确认两个健康接口返回各自的模型名，再生成索引。

```bash
export XINFU_LIGHTRAG_EMBED_URL=http://127.0.0.1:8101/v1
export XINFU_LIGHTRAG_RERANK_URL=http://127.0.0.1:8100/v2/rerank
export XINFU_LIGHTRAG_RERANK_MODEL=BAAI/bge-reranker-v2-m3
curl -fsS http://127.0.0.1:8101/health
curl -fsS http://127.0.0.1:8100/health
.local/web/bin/python -m scripts.import_knowledge --download-only
.local/web/bin/python -m scripts.import_literature --pages 1 --page-size 8
.local/web/bin/python -m scripts.import_knowledge --offline --literature data/knowledge/literature
```

上例从第一批文献开始。正式部署的语料范围取决于导入内容。隔离网络可在联网更新机下载公开数据后转入目标机。检索角色配置、导入更多资料及原文回查见 [院内知识服务](HOSPITAL_WORKSPACE.md) 与 [知识发布](KNOWLEDGE_UPGRADE.md)。

表型排序还需 Java 17+。执行 `.local/web/bin/python -m scripts.prepare_lirical`，把输出的 `XINFU_LIRICAL_JAR` 和 `XINFU_LIRICAL_DATA` 设置到 `.env`。重启后核对一项表型并查看排序任务与结果版本。

### 扫描件与公开 PDF

扫描件识别使用 Tesseract、对应语言包和 Poppler 的 `pdfinfo`、`pdftoppm`。系统安装简体中文和英文语言包后，可设置 `XINFU_OCR_LANG=eng+chi_sim`。公开 PDF 的图文解析采用独立环境。

```bash
uv venv --python 3.11 .local/docling
uv pip install --python .local/docling/bin/python -r deploy/docling-requirements.txt
```

在 `.env` 中将 `XINFU_DOCLING_PYTHON` 指向上述环境中 Python 的绝对路径，重启工作台。

## 6. 获取公网 HTTPS 地址

先完成回环地址的健康检查和账号登录，再按照 [公网访问与隧道配置](PUBLIC_ACCESS.md) 建立独立的对外实例，配置 HTTPS 地址并从外部网络验收。
