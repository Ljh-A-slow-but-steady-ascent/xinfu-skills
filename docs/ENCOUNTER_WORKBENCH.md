# 信肤就诊工作台

## 目标机启动

从仓库根目录执行下列命令。目标机当前的 `xinfu-workbench` 用户服务已经使用同一 ASGI 入口和 8501 端口。

```bash
export PATH="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH"
node .local/npm/package/bin/npm-cli.js --prefix frontend run build
systemctl --user restart xinfu-workbench
```

手动启动时，先停止占用该端口的用户服务，再运行：

```bash
.local/web/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8501
```

现有登录与 `.env` 配置继续生效。`XINFU_ENCOUNTER_SIM=1` 开放模拟院内入口，设为 `0` 后重启可关闭入口及新启动请求。已有虚构就诊和回执仍可查阅。初诊与复诊使用同一虚构患者，拥有各自的就诊号和状态。

OCR 使用本机 Tesseract 与 Poppler。新环境可安装 `tesseract-ocr`、`tesseract-ocr-eng`、`tesseract-ocr-chi-sim` 和 `poppler-utils`，并按需设置 `XINFU_TESSERACT`、`XINFU_OCR_LANG=eng+chi_sim`。目标机也能使用仓库本地工具目录中的 Tesseract。图谱沿用已发布的 LightRAG 索引及 DeepSeek Harness。照片样例使用公开教学图和归档推理分数，其他照片由本机视觉插件处理。

## 操作路径

1. 打开工作台，启动模拟初诊 `SIM-DERM-0101`。进入「材料与病灶」，选择模拟转诊单，点击「提取病史文字」。
2. 选择 *A small lesion was noticed on the left cheek three months ago.*。证据面板定位第 1 页并高亮原文。点击「确认入病历」后，从时间线和现病史都可回到同一原页。
3. 选择公开教学皮损样例，点击「结合病史查依据」。在局部图选择一条关系读取出处，或在联合检索结果里打开文献原文及生成过程。收起后重新打开图谱可继续查看已选关系。
4. 在表型面板按现有事实计算一次排序，再确认新表型。两次计算结束后，比对真实变化，并打开两次排序的输入和版本。
5. 在报告页选择关联照片并生成草稿，或从病例证据发起有出处草稿。草稿审核、报告字段及已引用的病史原页可在就诊页访问。
6. 回到病历，点击「确认并提交病历」及「确认提交病历」。对同一个版本重取回执，返回同一个编号。就诊页的「专注视图」开关复用这条操作路径。

## 数据与接口

- `POST /v1/hospital/simulation/visits/{visit_number}/launch` 以当前医生和模拟就诊号恢复原来的病例。
- `GET /v1/encounters/{case_id}` 汇合当前病历版本、独立材料、医生操作、表型快照、报告和回执。原始材料和 OCR 原图通过当前登录授权读取。
- `POST /v1/encounters/{case_id}/submit` 以病例与版本为幂等键冻结确认稿。已接收版本可重复请求。首次提交过期版本返回 409。
- `GET /v1/extensions` 从插件清单及 DeepSeek 临床运行时使用的工作流定义反查插件和 Skills 的关系。公开文献发布与病例附件分别走各自鉴权、存储和处理接口。

## 目标机验收

- 初诊 `SIM-DERM-0101` 已完成本地 OCR、原文定位、医生确认、报告审核和提交。最终版本回执为 `SIM-RCPT-A2C7F86FD1C47426`，刷新与重复请求返回同一回执。
- 局部图谱检索返回可打开的原文链接，关闭并重开后保留所选关系。已审核报告 `RPT_0a5dc4177e3a` 保存了 8 条引用及 DeepSeek Harness 执行 ID。
- 复诊使用实际 LIRICAL 2.4.2 计算两份输入快照。确认新表型后，对比表高亮了 20 行排名变化。
- Chromium 在 390 px 宽度成功定位 OCR 原页，患者及就诊标识可见。后端 216 项测试、前端 14 项测试和生产构建通过。
