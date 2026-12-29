# 开源参照与选择记录

2026-12-29 查询 GitHub 仓库级 stars，数据取整。链接指向当次核查的提交或具体文件。数值反映社区关注，不能估计某个子技能的成功率。此包采用独立编写的中文工作流程，原项目的代码、字体、主题和媒体若要复用，按对应版本和文件检查许可。

| 上游与当时关注度 | 具体取法 | 需要替换的假设 |
|---|---|---|
| [Superpowers · 头脑风暴](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/brainstorming/SKILL.md) 与 [排错](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/systematic-debugging/SKILL.md) ≈34.5 万 | 了解现状再发散，找首次异常边界，用原问题复测 | 单点改动可省去完整项目流程 |
| [ECC · Search First](https://github.com/affaan-m/ECC/blob/b5aa19e15c8fd370319ea22f8d1104d42aa0af34/skills/search-first/SKILL.md) 与 [后端模式](https://github.com/affaan-m/ECC/blob/b5aa19e15c8fd370319ea22f8d1104d42aa0af34/skills/backend-patterns/SKILL.md) ≈33.1 万 | 查现有实现、判断复用深度、按事务划分写入 | 当前项目的框架、数据模型、并发语义优先 |
| [Anthropic · Skill Creator](https://github.com/anthropics/skills/blob/719bc4d770751e89b8937629f83a2f87bcdef070/skills/skill-creator/SKILL.md) 与 [Frontend Design](https://github.com/anthropics/skills/blob/719bc4d770751e89b8937629f83a2f87bcdef070/skills/frontend-design/SKILL.md) ≈21.3 万 | 用带真实输入的任务评技能，从行业材料找视觉方向 | 运行环境的工具和评测路径各异 |
| [Impeccable](https://github.com/pbakaus/impeccable/blob/814eac1833422d0d17069e36d81cffcf32acd73e/.agents/skills/impeccable/SKILL.md) ≈13.2 万 | 区分操作、阅读与介绍页面，先评后修 | 实测用户任务决定优先级 |
| [Hallmark](https://github.com/nutlope/hallmark/blob/04977e15f3dfd6ee4b74c887dac3eb52665d6c92/skills/hallmark/SKILL.md) ≈7.4 万 | 从主题到字体、交互、设计变量一起落地 | 不同语言和专业场景要校正字宽与密度 |
| [Marketing Skills · Copywriting](https://github.com/coreyhaines31/marketingskills/blob/47035bbd89c1b472dc54c011189d234d68e9c234/skills/copywriting/SKILL.md) ≈6.9 万 | 判断原稿完成度和目标读者再重写 | 研究答辩适合用实验或实物替代营销承诺 |
| [Vercel · Composition](https://github.com/vercel-labs/agent-skills/blob/18e8440f8e9eebe072fe1617bf19af957e942a97/skills/composition-patterns/SKILL.md) ≈3.7 万 | 共享状态接口，按用途组合组件 | 在目标工程里使用对应框架的惯用实现 |
| [归藏 PPT](https://github.com/op7418/guizang-ppt-skill/blob/93d21bf4a73a851907a6eb00acbf30618236667a/SKILL.md) ≈3.2 万 | Style B 的网格、单色强调、章节和演讲节奏 | 网页演示与可编辑 PPTX 分别验收 |
| [Remotion · 时序](https://github.com/remotion-dev/skills/blob/f5a5c35113cc558a1cadb5c2c1201adbdba368e3/skills/remotion-markup/timing.md) 和 [转场](https://github.com/remotion-dev/skills/blob/f5a5c35113cc558a1cadb5c2c1201adbdba368e3/skills/remotion-markup/transitions.md) ≈1.1 万 | 按帧安排内容与转场重叠 | 已有录屏工作流可以只采用时间轴方法 |

## 如何验证下一项选择

举例，项目希望「模型选择清晰，弹窗里也可读」。选择器组件用同一组长短名称，在相同视口、缩放与主题下测试打开、键盘选择、关闭和刷新。改进的判断来自选项是否完整、选中值是否一致、关闭后焦点是否返回。表面相似度不能代替这四个测试。

制作新技能时，让另一位执行者只拿技能目录与新任务。例如「压缩一份港口物流路演到六页，保留原始地图与运单复核案例」。查看它是否沿用原任务数据、压缩到指定篇幅、实际内嵌地图。再给「只把第二页日期改掉」，检查它是否误触发大规模重写。按错误修改触发描述、关键规则或脚本，并保留通过的反例。
