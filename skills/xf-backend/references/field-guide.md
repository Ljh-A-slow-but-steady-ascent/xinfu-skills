# 一次工单确认的可移植写法

信肤里的医生确认可抽象为「有人接受先前产生的一份建议，并留下可复查的版本与回执」。下面以工单为例。沿用目标框架的事务和冲突语义，示例采用 PostgreSQL 的 READ COMMITTED 语义和单库业务写入。

## 接口约定

`POST /orders/{order_id}/confirm` 携带 `Idempotency-Key`、`expected_revision` 和 `proposal_id`。服务端绑定租户与操作者。业务回执按作用域、动作和请求键唯一，保存规范化业务输入的指纹。不同请求抢同一旧版本，只有一个能提交。

```sql
-- 在一个事务里。先按授权对象锁定短时业务行，同对象的提交按顺序处理。
SELECT id, revision, status
FROM work_orders
WHERE tenant_id = :tenant AND id = :order
FOR UPDATE;

-- 读到已有回执时，核对操作者、权限和请求指纹再重放。
SELECT receipt_id, request_digest, committed_revision
FROM receipts
WHERE tenant_id = :tenant AND order_id = :order
  AND actor_id = :actor AND action = 'confirm' AND request_key = :key;

-- 仅在尚无回执，且建议归属、状态和基础版本有效时执行。
UPDATE work_orders
SET revision = revision + 1, status = 'confirmed'
WHERE tenant_id = :tenant AND id = :order
  AND status = 'pending' AND revision = :expected
RETURNING revision;
```

以上是服务分支中的语句片段。查询不到授权对象即按项目约定退出。同键不同载荷或更新影响零行返回冲突。建议内容若可变，按不可变的修订读取或对其加锁，并遵守固定锁顺序。成功后在同一事务插入回执、业务事件和确有需要的待投递记录，提交成功再发送响应。回执加唯一约束 `(tenant_id, order_id, actor_id, action, request_key)`。只读或低争用路径不必机械套用行锁。

## 迟到结果

修改输入时，在同一事务递增修订号、清空当前结果指针并登记新任务。建立任务和发件箱记录后才提交。若采用惰性读，当前结果查询必须按活动任务和当前修订过滤。等待期间显示处理中，旧结果只在明确的历史视图中出现。前端也要拒绝晚返回的旧查询响应。

```sql
UPDATE work_orders
SET current_result_id = :result, analysis_status = 'completed'
WHERE tenant_id = :tenant AND id = :order
  AND revision = :input_revision AND active_job_id = :job
  AND analysis_status = 'running';
```

示例假定作业已从排队切为运行态。完成时在同一事务保存结果和当前指针，结果记录按任务去重。更新零行时，保留历史结果或按策略丢弃，禁止无条件再写。撤销任务时清空活动任务或更改状态，使迟到回调失去更新资格。

## 从外面验证

| 注入条件 | 业务可观察结果 |
|---|---|
| 两个独立连接，同键同载荷并发 | 同一个回执，版本只增一次，事件一份 |
| 首次提交已成功，响应丢失 | 重试命中原回执，避免误报旧版本 |
| 同键改载荷，或同版本不同键提交 | 冲突；已提交内容保持有效 |
| 回执写入前抛出异常 | 重读工单仍是旧版本，无孤立事件 |
| 保存新输入，先挂起新任务 | 立即重开显示新修订正在处理，旧结果只出现在历史区 |
| 模型等待期间换了输入或取消 | 旧结果无法成为当前结果 |
| 提交后进程崩溃，恢复投递 | 消费者按事件 ID 去重，外部操作使用对端的幂等或对账接口 |

对流式查询另查首个增量、最终消息和落库内容是否一致，断开时的资源释放及恢复。只记录必要的版本、耗时、状态和关联 ID。

参考 [ECC Backend Patterns](https://github.com/affaan-m/ECC/tree/main/skills/backend-patterns) 的服务与事务边界，以及 [Superpowers TDD](https://github.com/obra/superpowers/tree/main/skills/test-driven-development) 中用先失败的行为验证修复的办法。
