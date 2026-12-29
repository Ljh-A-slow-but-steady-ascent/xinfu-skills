# 契约、执行与恢复

## 信肤的分工样例

| 能力 | 交给谁 | 业务保留什么 |
|---|---|---|
| 助手会话 | DSH 的启动、恢复、工具注册和事件流 | 谁能恢复哪个对象的哪次会话，何时另开对话 |
| 取证页 | LightRAG 的检索、重排和可用的回答流 | 获准的查询词、版本化原文、摘要失败后可继续使用的片段 |
| 有无某表型 | 医生确认后的业务服务 | 确认人、版本、排序快照、缺如与未知的区别 |

在信肤的一次适配中，通用工具传输缺少执行调用标识。保留框架本身的工具注册，补充一次调用的上下文绑定。若新版本已提供该标识，就移除这一层。实际实现先看同版本签名，其他项目无需使用 DSH 或 LightRAG。

## 可移植的工具契约例子

```yaml
name: draft_inspection
caller_input: [observation_ids, proposed_action]
host_context: [actor, workspace, order_id, expected_revision, call_id]
reads: [authorized_observations, manual_revision]
writes: [proposal]
returns: [proposal_id, base_revision, source_refs]
on_timeout: lookup_by_call_id
on_stale_revision: return_conflict_and_current_revision
on_cancel: stop_new_work_and_reconcile_receipt
```

以上为字段范例。具体注册方式服从目标 SDK。读取手册的工具无需申请修改工单的权限。提交动作如果支持重试，先用同一业务幂等键查已完成结果，校验同键载荷一致。新请求由唯一约束与版本条件共同控制，提交和回执同一事务；存在外部写入时采用目标系统可重放的投递与对账机制。

## 画出一次冲突

1. 甲读取版本 8 发起分析，乙提交版本 9。
2. 版本 8 的分析先后到两次。验证版本 9 的界面、数据库和重开页面都没有被覆盖。
3. 乙提交时丢失网络响应，重试同一请求，取得同一回执。对另一对象或不同载荷复用同键应检测冲突。
4. 在获准的隔离样本上更换对象，验证先前工具上下文和缓存不可串用。

参考 [Vercel Composition Patterns](https://github.com/vercel-labs/agent-skills/tree/main/skills/composition-patterns) 关于分离接口与状态实现的办法。服务端的授权、事务与幂等由业务系统定义。
