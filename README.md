# Xinfu Skills · 信肤开发方法库

从选题、框架选型和后端开发，到论文制图与项目答辩，15 个可独立使用的中文 Agent Skills。每个技能附有具体场景、操作方法和验收示例。

[完整使用指南](使用指南.md) · [技能目录](skills/) · [开源参考](skills/xf-skill-research/references/field-guide.md)

## 快速安装

在 GitHub 上选择 **Code → Download ZIP**，解压后进入含 `install.py` 的目录。也可以克隆仓库后在根目录运行以下命令。安装器使用 Python 3.9+ 标准库。

```bash
python3 install.py
python3 install.py --check
```

Windows 可用 `py -3` 代替 `python3`。默认安装到 Codex 用户级技能目录。可使用 `--only` 按需安装，或用 `--dest` 指定其他兼容客户端的技能目录。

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

## 示例

> 用 $xf-studio 看当前项目，选一条值得改进的真实用户任务。先评估已有框架能承担什么，再提出一套最小可行方案，给出验收办法。

> 用 $xf-paper-figures 从实际代码提取数据流和关键模块，分别绘制系统编排图与计算机制图。

[系统编排示例](skills/xf-paper-figures/references/01-orchestration.svg) · [计算机制示例](skills/xf-paper-figures/references/02-mechanisms.svg) · [图像来源与署名](skills/xf-paper-figures/references/field-guide.md)
