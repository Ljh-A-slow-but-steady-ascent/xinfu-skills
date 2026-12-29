# 免登录体验部署

体验入口和已登录工作台共用前端。每位访客运行独立的 FastAPI 进程，使用专属 PostgreSQL 角色、数据库、DSH 目录、LightRAG 工作目录及上传目录。PAD 公开病例从图像与公开元数据创建。医学知识模板固定为公开发布版本 891a7f8f51445041e3c01231。

新访客的初始病例由 `backend/app/trial/showcase.json` 指定。原图放在 `data/pad_ufes20/images/`，写入病例前会核对 SHA-256。更换样本时，将核验过的清单同时发布到工作台与公网应用目录，新开的空间即可使用该病例。已打开的就诊继续使用进入时的记录。

## 准备访客运行环境

基础工作台和 HTTPS 隧道可独立运行。要启用「立即体验」，主机还需安装 Bubblewrap（`bwrap`），支持非特权用户命名空间，并备齐以下本地资源。

- [数据库初始化脚本](../backend/app/trial/provision.py) 使用 `.local/sys/usr/lib/postgresql/18/bin/` 下的 PostgreSQL 18 工具。准备与脚本中 `GRAPH`、`CORPUS`、`BUNDLES` 一致的已审核公开知识版本、LightRAG 目录和原文附件。使用自己的发布版本时，同步更新这些标识及片段总数校验（当前为 677），在新的访客数据目录中准备模板。
- [沙箱挂载清单](../backend/app/trial/sandbox.py) 列出了访客进程依赖的模型、Python 环境、Java、LIRICAL、本体数据和文献目录。先按[部署教程](../docs/DEPLOYMENT.md)安装对应服务及 DSH profiles，再逐项核对挂载路径。私有密钥、预建数据库、原始影像、权重和索引均不随源码发布。
- 下例在[公网实例](../docs/PUBLIC_ACCESS.md)的仓库中运行。公开应用与资源分目录部署时，在资源目录操作，并将 `--service-env` 指向实际公开应用的 `.env`。

## 创建隔离数据库

首次准备需要同版本 PostgreSQL、pgvector 和现有公开医学知识数据。访客数据库位于独立集群，接受私有 Unix socket 上的 SCRAM 认证。数据库端口号为 55439。

```bash
install -d -m 700 ~/.config/systemd/user/xinfu-public-app.service.d
sed "s|@PROJECT@|$PWD|g" deploy/xinfu-trial-db.service.in > ~/.config/systemd/user/xinfu-trial-db.service
systemctl --user daemon-reload
systemctl --user enable --now xinfu-trial-db.service
.local/web/bin/python -m backend.app.trial.provision seed --project "$PWD" --service-env "$PWD/.env"
```

将当前前后端部署至公网服务工作目录后，启用入口。

```bash
sed "s|@PROJECT@|$PWD|g" deploy/xinfu-public-trial.conf.in > ~/.config/systemd/user/xinfu-public-app.service.d/trial.conf
systemctl --user daemon-reload
systemctl --user restart xinfu-public-app.service
```

默认可同时容纳 4 位访客。闲置 60 分钟或累计 4 小时后回收。退出即时销毁数据库、会话和文件。容量和期限分别通过 XINFU_TRIAL_CAPACITY、XINFU_TRIAL_IDLE_SECONDS、XINFU_TRIAL_LIFETIME_SECONDS 设置。磁盘按每个预建库约 562 MiB 规划，另加访客上传量和 PostgreSQL 工作空间。准备任务只复制固定公开版本，使用过的访客数据库会销毁，新访客领取全新库。

普通回滚时移除上述 trial.conf，重载用户服务并重启公网应用。当前访客会中断，已登录工作台使用独立业务库。停用前可先让会话自然过期，或在维护窗口退出活动访客。
