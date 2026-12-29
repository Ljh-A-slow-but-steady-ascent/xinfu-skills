# 信肤知识图谱工作台

本机工作台入口为 http://127.0.0.1:8501/#knowledge 。打开 [固定视觉验收条目](http://127.0.0.1:8501/#knowledge?entity=ORPHA%3A178551&node=ORPHA%3A171901) 可直接对照疾病名称、单条关系和来源。工具栏可切换一跳和两跳、筛选实体与医学关系。点击节点旁的加号或双击节点可展开，点击关系或关联表行可锁定证据。

## 启动

按[部署教程](DEPLOYMENT.md)准备工作台和公共知识库，然后在项目根目录执行下列命令。

```bash
bash scripts/run_web.sh
```

## 改动文件

| 文件 | 作用 |
| --- | --- |
| `frontend/src/KnowledgeGraph.jsx` | 病名标题、目录、检索、筛选、关联表和证据联动。临床确认沿用原病例组件。 |
| `frontend/src/graph/GraphCanvas.jsx` | 画布、图例、紧凑工具栏和布局设置。 |
| `frontend/src/graph/scene.js` | PixiJS 绘图、D3 布局、节点与边命中、标签避让、固定双节点排版、键盘及指针交互、镜头与坐标缓存。 |
| `frontend/src/graph/terms.js`、`frontend/src/graph/atlas.css` | 类型名称、颜色、半径、临床工作台字号及响应式布局。 |
| `frontend/src/App.jsx` | 上一阶段的图谱链接、浏览历史与图像候选定位。 |
| `frontend/package.json`、`frontend/package-lock.json` | 上一阶段引入的 PixiJS 8，继续使用 D3-force。 |
| `backend/app/services/knowledge/graph_views.py`、`backend/app/api/knowledge_routes.py` | 上一阶段的只读目录和局部图投影，复用已发布的实体、原始边方向与证据编号。视觉精修沿用这些接口。 |
| `backend/tests/test_graph_views.py`、`scripts/verify_graph_interactions.cjs` | 子图回归和真实浏览器验收，包括录屏、交互与病例写入次数检查。 |

## 验收与录屏

[图谱操作脚本](../scripts/verify_graph_interactions.cjs) 覆盖全局分组、XP 一跳和两跳、缩放、悬停 BCC、点风险边、打开 GeneReviews 来源、反向浏览并返回原视角，以及在验收病例中确认瘢痕形成。末段为 ORPHA:178551 的宽屏、940 px、390 px 与键盘展开。录制使用专门创建的教学病例，完成后清理。

[浏览器实测](../artifacts/graph-review/measurements.json) 保存首次可交互耗时、各视图实际节点和边数、缩放时显示的标签数、拖动帧间隔与双节点画布高度。[分批展开实测](../artifacts/graph-review/batched-drag.json) 使用 HP:0001250 的两跳视图连续展开七批，记录目标机 Chromium 中的实际拖动表现。帧间隔由交互期间的 requestAnimationFrame 采样。

复跑录屏需先在隔离测试库中启动工作台并配置测试账号。脚本会创建并清理就诊，在 `artifacts/graph-review/` 生成本机录屏和测量结果。

```bash
set -a
source .env
set +a
npm install --prefix .local/graph-check playwright
.local/graph-check/node_modules/.bin/playwright install chromium
export PLAYWRIGHT_MODULE="$PWD/.local/graph-check/node_modules/playwright"
node scripts/verify_graph_interactions.cjs
```
