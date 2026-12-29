# Xinfu Skills · 信肤开发方法库与临床工作台

[15 个技能](skills/) · [使用指南](使用指南.md) · [信肤源码](Xinfu/) · [在线体验](https://mm7vde54a34hpnsn3ygxavn2o4.srv.us/?trial=1#workbench) · [部署指南](Xinfu/docs/DEPLOYMENT.md)

信肤是面向基层皮肤科的临床工作台。医生从一张皮损照片出发，结合病史核对表型、查看候选排序的变化，再沿知识图谱查到文献原文。我们将开发过程中的选型、实现、评测和展示方法整理成 15 个中文 Agent Skills，每个技能都能独立使用。

## 安装技能

下载[独立技能包](https://github.com/Ljh-A-slow-but-steady-ascent/xinfu-skills/releases/download/v1.0.0/xinfu-skills.zip)，解压后在含 `install.py` 的目录运行下面两条 Python 命令。需要信肤源码时，可以直接克隆整个仓库。

```bash
git clone https://github.com/Ljh-A-slow-but-steady-ascent/xinfu-skills.git
cd xinfu-skills
python3 install.py
python3 install.py --check
```

安装器只读取技能目录和清单，使用 Python 3.9+ 标准库。Windows 可用 `py -3` 代替 `python3`。默认安装到 Codex 用户级技能目录。可使用 `--only` 按需安装，或用 `--dest` 指定其他兼容客户端的技能目录。

```bash
python3 install.py --only xf-ideation xf-stack-selection xf-system-design xf-backend
```

## 按任务选择

| 任务 | 技能 |
|---|---|
| 选题与系统设计 | [项目总控](skills/xf-studio/SKILL.md) · [头脑风暴](skills/xf-ideation/SKILL.md) · [系统设计](skills/xf-system-design/SKILL.md) · [框架选型](skills/xf-stack-selection/SKILL.md) · [开源技能调研](skills/xf-skill-research/SKILL.md) |
| 开发与验证 | [插件式架构](skills/xf-native-architecture/SKILL.md) · [后端编码](skills/xf-backend/SKILL.md) · [迭代排错](skills/xf-iteration/SKILL.md) · [模型与检索评测](skills/xf-evaluation/SKILL.md) |
| 产品与视觉 | [工作流设计](skills/xf-workflow-design/SKILL.md) · [界面主题](skills/xf-visual-design/SKILL.md) · [论文流程与模块图](skills/xf-paper-figures/SKILL.md) |
| 项目展示 | [产品定位](skills/xf-positioning/SKILL.md) · [路演 PPT](skills/xf-pitch-deck/SKILL.md) · [演示视频](skills/xf-demo-video/SKILL.md) |

## 在信肤里看实现

[跟着一次就诊看系统](Xinfu/项目.md) · [系统架构](Xinfu/docs/images/01-orchestration.svg) · [核心计算](Xinfu/docs/images/02-mechanisms.svg) · [公网访问](Xinfu/docs/PUBLIC_ACCESS.md)

[![信肤工作台中的知识图谱与文献原文](Xinfu/docs/images/graph.png)](Xinfu/docs/GRAPH_WORKSPACE.md)

| 开发任务 | 对应技能 | 项目实现 |
|---|---|---|
| 用 DeepSeek Harness 调用临床工具 | [插件式架构](skills/xf-native-architecture/SKILL.md) | [临床插件与工作流](Xinfu/deploy/dsh/xinfu-clinical/) |
| 从图谱关系回查文献 | [后端编码](skills/xf-backend/SKILL.md) | [LightRAG 证据检索](Xinfu/backend/app/services/knowledge/) |
| 让图谱、表格和证据联动 | [工作流设计](skills/xf-workflow-design/SKILL.md) | [图谱交互](Xinfu/frontend/src/graph/) |
| 比较检索效果和延迟 | [模型与检索评测](skills/xf-evaluation/SKILL.md) | [评测报告与逐题记录](Xinfu/artifacts/retrieval-evaluation/) |

运行工作台时，在仓库根目录执行 `cd Xinfu`，从[部署指南](Xinfu/docs/DEPLOYMENT.md)第一步的 `uv venv` 开始。工作台可以独立部署。

## 示例

> 用 $xf-studio 看当前项目，选一条值得改进的真实用户任务。先评估已有框架能承担什么，再提出一套最小可行方案，给出验收办法。

> 用 $xf-paper-figures 从实际代码提取数据流和关键模块，分别绘制系统编排图与计算机制图。

[系统编排示例](skills/xf-paper-figures/references/01-orchestration.svg) · [计算机制示例](skills/xf-paper-figures/references/02-mechanisms.svg) · [图像来源与署名](skills/xf-paper-figures/references/field-guide.md)

## 许可

本仓库的原创代码和技能采用 [MIT 许可证](LICENSE)。第三方代码、模型、数据集与图片沿用各自的许可和署名要求，详见[信肤项目说明](Xinfu/README.md)和[技能参考来源](skills/xf-skill-research/references/field-guide.md)。
