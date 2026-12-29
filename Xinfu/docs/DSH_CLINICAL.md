# 信肤临床 Agent 迁移

`xinfu-clinical` 由官方 `sdk-minimal` profile 创建，再安装 `xinfu-clinical-bundle`。SDK 与 Linux 运行时固定在 PyPI 的 `0.2.2rc2`，CLI 版本为 `0.2.2-rc.2`。同版本官方示例采用 `ctx.tools.register(defineTool(...))`，定义输入属性、返回值 schema 和 Native 渲染。Profile 通过 `dsh plugin add file:…` 装配 bundle。

`xinfu-general` 使用同一 SDK 和流式转发插件，加载独立的通用系统提示词。其 profile 禁用所有信肤临床工具。安装脚本同时装配两个 profile。

- [同版本工具示例](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.2/docs/user/develop/basic/tool.md)
- [同版本 profile 与 bundle 安装示例](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.2/docs/user/develop/basic/publish.md)
- [同版本 Python SDK 示例](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.2/python/sdk/examples/minimal.py)

## 插件

| 插件 | 输入和依赖 | 返回、读写与时限 |
| --- | --- | --- |
| 病例 `xinfu_case` | 当前医生、已关联病例、病例库 | 读病例版本、确认状态和当前排序。医生确认后写表型。读取 8 秒 |
| 视觉 `xinfu_visual` | 当前任务的图像或文字、既有视觉 worker 与候选映射 | 返回证据包、`candidate_set`、任务与原推理模式。写当前执行的证据包。125 秒 |
| 证据 `xinfu_evidence` | 已授权的证据包或医学检索词、MCP 图谱和本地检索 | 返回有方向的关系、来源 ID、定位、摘录和工作台链接。写本次执行的引用。35 秒 |
| 表型 `xinfu_phenotype` | 已关联病例、HPO、可选疾病实体和待核对 HPO ID | 返回建议与排序状态，创建待确认事项。医生确认后提交该病例快照的排序任务。12 秒 |

[插件清单](../deploy/dsh/xinfu-clinical/plugins.json)包含工具参数、依赖、权限、超时与失败状态。模型侧只有上述四项工具。FastAPI 根据会话身份建立一次性本机桥接权限，并把关联病例、原始图像和任务模式留在 Python 侧。DSH 记录保存在专用工作目录。临床 profile 禁用了模型侧文件、Shell、MCP 资源工具、会话日志上传与包清单上传，SDK 进程禁用遥测。

工作台使用 SDK 的 `session.event` 原生事件实时显示模型处理、工具选择、工具执行和完成状态。FastAPI 按流推送当前执行，前端用调用 ID 对齐 dsh 的开始与结果事件及信肤插件实际返回的证据。页面的临床工具卡继续使用工作台组件。

深度模式以 `reasoning_effort=high` 提交。固定版 SDK 的 JSON-RPC 会话通知在结算时携带完整 reasoning 块，实时帧由 Cordis 的 `agent/assistant-stream` 事件送达。信肤 bundle 只从这个事件转发 `reasoning-delta` 和块结束标记，以每次执行独立的临时 NDJSON 文件桥接到 FastAPI。流式接口增加 `reasoning` 字段，在思考内容增长时发送更新，结算后把完整内容保存在该执行记录。工作台在独立折叠区展示「模型思考」，输出时自动展开，结算后的记录可手动展开。

四个工具共享决策摘要参数 `purpose` 和可选的 `basis_id`。前端在原生调用事件出现时呈现「本步目的」，在插件返回后呈现「本步发现」。只有同次执行上下文中已经取得的证据能显示为「沿用证据」，并可打开对应的工作台来源。

待确认表型保存在病例所属的执行记录中。病例插件用身份及版本核对确认动作，病例内容或确认记录变更后需要重新提交核对。LIRICAL 使用病例版本、知识版本和医生确认表型计算任务快照。旧任务即使晚结束，只更新自己的历史记录。

## 目标机启动

以下命令在仓库根目录运行。现有目标机已安装指定 SDK、运行时和 profile。重新部署时需要 Node 24 与 pnpm，只有安装外部 bundle 的步骤需要 pnpm。

```bash
uv pip install --python .local/web/bin/python -r deploy/dsh/requirements.txt
deploy/dsh/install-profile.sh
```

安装后在项目根目录校验两个 profile。直接调用 Python 发行版的 DSH 命令时需指定 `DSH_HOME`。

```bash
export DSH_HOME="${XINFU_DSH_HOME:-$PWD/data/dsh}"
.local/web/bin/dsh --version
.local/web/bin/dsh --profile xinfu-clinical --dump-config >/dev/null
.local/web/bin/dsh --profile xinfu-general --dump-config >/dev/null
```

配置 `XINFU_DSH_MODEL_URL` 为可用的 Anthropic Messages 兼容模型根地址。医院网络模式默认要求本地或合规院内端点。独立工作台经显式配置 `XINFU_DSH_ALLOW_OFFICIAL=1` 可使用官方 `https://api.deepseek.com/anthropic`，只开放这个地址。标准和增强模式使用 `deepseek-flash`，深度模式使用 `deepseek-v4-pro`。通过服务环境或本机 `.env` 提供 `DEEPSEEK_API_KEY`。已有 OpenAI 兼容地址的部署请单独配置上述变量。使用目标机的视觉 Python 环境和已获授权的 DermFM 权重，先确认 `DERMAGUARD_VISION_PYTHON` 指向可执行文件且骨干 checkpoint 存在。

FastAPI 启动时使用 DSH 编排就诊与对话。使用单 FastAPI worker 运行，以便恢复视觉任务与表型排序队列。

```bash
.local/web/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8501
```

使用 systemd 部署时，在服务环境配置模型地址与 profile 后运行 `systemctl --user restart xinfu-workbench`。

## 就诊验证

启动工作台，配置本地视觉服务、Tesseract、已发布的 LightRAG 与 LIRICAL。脚本使用独立验收病例和随模型仓库提供的公开皮损照片，依次验证扫描件摘录、真实视觉推理、病例证据、表型追问和两次排序、病历提交与回执重取。脚本结束后删除本次验收病例。

```bash
node scripts/verify_dsh_workbench.cjs
```

通过环境变量提供 `XINFU_ADMIN_USERNAME` 和 `XINFU_ADMIN_PASSWORD`。运行机器上的 Playwright 可通过 `PLAYWRIGHT_MODULE` 指定，`XINFU_WORKBENCH_URL` 默认是 `http://127.0.0.1:8501`。

历史报告按所属医生通过 `GET /v1/reports`、`GET /v1/reports/{report_id}` 回查。旧报告中的索引版本与原文定位继续使用 [引用接口](AGENTIC_RAG.md#引用与出处)。
