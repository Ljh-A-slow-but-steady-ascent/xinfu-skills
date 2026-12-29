# 给信肤分配公网 HTTPS 地址

[信肤官网](https://mm7vde54a34hpnsn3ygxavn2o4.srv.us/) · [进入独立体验空间](https://mm7vde54a34hpnsn3ygxavn2o4.srv.us/?trial=1#workbench) · [本地部署](DEPLOYMENT.md)

下面以 Linux、OpenSSH 和 [srv.us](https://docs.srv.us/) 为例。公网请求通过 SSH 反向隧道到达本机的 `127.0.0.1:8502`。无需路由器端口映射、购买域名或自行签发证书。

**先把公开环境和诊室分开。** 在单独的工作目录按[部署教程](DEPLOYMENT.md)安装信肤，创建专用的 PostgreSQL 库、账号和附件目录。使用公开教学材料，保留登录鉴权，清空院内 FHIR 配置。HTTPS 在隧道服务商处终止。诊室的 8501、数据库、模型服务均不对外转发。

## 1. 在本机启动公开实例

以下命令都在公开实例的仓库根目录执行。在第一个终端启动服务。

```bash
DERMAGUARD_UI_PORT=8502 DERMAGUARD_NO_BROWSER=1 bash scripts/run_web.sh
```

在第二个终端检查应用。正常时会看到 `{"status":"ok"}`。打开 [本机公开实例](http://127.0.0.1:8502/) 确认使用的是公开环境的账号和数据。

```bash
curl -fsS http://127.0.0.1:8502/health
```

## 2. 领取自己的地址

首次运行时生成一把专供无人值守隧道使用的密钥。保留它，后续重连和迁机都要用同一把。

```bash
install -d -m 700 "$HOME/.ssh"
key="$HOME/.ssh/xinfu-srv-us"
if [ ! -e "$key" ]; then
  ssh-keygen -t ed25519 -f "$key" -N '' -C xinfu-srv-us
fi
chmod 600 "$key"
ssh -F /dev/null -T -o IdentitiesOnly=yes -o IdentityAgent=none \
  -o ExitOnForwardFailure=yes -o ServerAliveInterval=10 -o ServerAliveCountMax=3 \
  -i "$key" -R 1:127.0.0.1:8502 nomatch@srv.us
```

首次连接时核对并接受主机指纹。终端会打印以 `1:` 开头的 HTTPS 地址。保持 SSH 窗口打开，在第三个终端粘贴这个地址，并用手机移动网络打开首页。

```bash
read -r -p '粘贴 SSH 返回的 HTTPS 地址 ' PUBLIC_URL
PUBLIC_URL="${PUBLIC_URL%/}"
curl -fsS "$PUBLIC_URL/health"
```

把公开实例 `.env` 中的 `XINFU_PUBLIC_URL` 设为上述 HTTPS 根地址，重启应用后即可在「管理与扩展」查看。地址不带查询串、账号、密码或页面锚点。这个配置只控制工作台显示，SSH 连接负责转发。

根据 [srv.us 的地址规则](https://docs.srv.us/)，地址与密钥和隧道编号（这里是 `1`）关联。保留两者即可在断线后重新接回原地址。不同部署者会得到各自的地址。电脑关机、休眠或 SSH 断开期间地址不可用。服务商没有承诺永久保留域名。

## 3. 让服务自动重连

先在前两个终端分别按 Ctrl+C 停止手动启动的应用和 SSH。在第三个终端保留刚才验证过的 `PUBLIC_URL`，首次安装时执行以下命令。用户服务使用已经构建的 `frontend/dist` 和根目录的 `.env`。

```bash
(
  set -eu
  [[ "$PUBLIC_URL" =~ ^https://[a-z0-9-]+\.srv\.us$ ]]
  test -x .local/web/bin/python
  test -f frontend/dist/index.html
  units="$HOME/.config/systemd/user"
  install -d -m 700 "$units"
  sed "s|@PROJECT_ROOT@|$PWD|g" deploy/xinfu-public-app.service.in > "$units/xinfu-public-app.service"
  install -m 644 deploy/xinfu-public-fixed-tunnel.service "$units/"
  sed -e "s|@PROJECT_ROOT@|$PWD|g" -e "s|@PUBLIC_URL@|$PUBLIC_URL|g" \
    deploy/xinfu-public-tunnel-health.service.in > "$units/xinfu-public-tunnel-health.service"
  install -m 644 deploy/xinfu-public-tunnel-health.timer "$units/"
  systemctl --user daemon-reload
  systemctl --user enable --now xinfu-public-app.service xinfu-public-fixed-tunnel.service xinfu-public-tunnel-health.timer
)
```

需要退出桌面后仍在后台运行时，可由管理员执行 `sudo loginctl enable-linger "$USER"`。同时确保 PostgreSQL 和所需的模型服务随机器启动。更新前端后执行 `npm --prefix frontend run build`，再执行 `systemctl --user restart xinfu-public-app.service`。

## 4. 排查连接与停用

```bash
curl -fsS http://127.0.0.1:8502/health
curl -fsS "$PUBLIC_URL/health"
systemctl --user status xinfu-public-app xinfu-public-fixed-tunnel xinfu-public-tunnel-health.timer
journalctl --user -u xinfu-public-app -u xinfu-public-fixed-tunnel -u xinfu-public-tunnel-health -n 60 --no-pager
```

| 现象 | 处理 |
| --- | --- |
| 本机健康检查失败 | 先查应用日志、数据库连接、8502 端口和构建目录。 |
| 本机正常，公网出现 `No tunnel available` | 核对地址、密钥和隧道编号。执行 `systemctl --user restart xinfu-public-fixed-tunnel`，从日志读取重新分配的地址。 |
| `Host key verification failed` | 用同一系统用户按第 2 步前台连接并核对指纹，保留主机密钥校验。 |
| 能进首页，无法免登录体验 | 访客空间需要额外的数据库模板、模型和隔离进程，见[访客部署](../deploy/trial.md)。普通登录可单独使用。 |

[健康检查脚本](../scripts/check_public_tunnel.sh)在本机正常且公网连续三次失败后重连隧道。要撤下公网入口并保留本机实例，停掉定时器和隧道即可。

```bash
systemctl --user disable --now xinfu-public-tunnel-health.timer xinfu-public-fixed-tunnel.service
```
