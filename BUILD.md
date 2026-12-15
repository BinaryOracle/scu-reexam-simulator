# 知序 · 构建与部署

[项目首页](README.md) · [更新现有服务器](#更新现有服务器) · [新机安装](#新机安装) · [公网与直播](#公网与直播) · [验收](#验收) · [回退](#回退)

适用环境：单台 Ubuntu 24.04 或 26.04、systemd、系统 Python 3.12+、Git 和 sudo。使用一个 Uvicorn worker 运行应用与定时任务。前端是随仓库分发的静态资源，无需 npm 构建。**Git 只提供代码和内置资源。恢复原站需另备数据库、密钥、配置和媒体文件。**

## 更新现有服务器

应用已运行在 `/srv/scu/current`、私有配置位于 `/etc/scu/config.toml` 时，走这条路径。更新期间会短暂停服，请避开直播、录制、考试和大文件上传。

登录服务器，以普通部署账号在主目录准备**独立源码副本**，只需一次：

```bash
git clone --branch master --single-branch https://github.com/BinaryOracle/scu-reexam-simulator.git ~/scu-release
```

每次更新（包括第一次接管原有部署）执行以下一条命令：

```bash
sh ~/scu-release/deploy/linux/update.sh --judge
```

不使用本地评测的站点去掉 `--judge`。脚本从 GitHub 快进到 `origin/master`，拒绝本地脏改动和未发布提交。请勿在 `current` 内拉代码，也不要把开发机数据库传入生产目录。

| 阶段 | 自动操作 | 验收标志 |
| --- | --- | --- |
| 构建 | 按提交导出应用和资源，创建版本专属虚拟环境，安装依赖并执行 `pip check` | 打印完整提交号及版本路径 |
| 预检 | 用临时 SQLite 验证初始化、管理员登录、前后台和静态资源；可选实际编译运行四种语言 | `自检通过`，评测显示 `Accepted` |
| 切换 | 停止应用，备份 SQLite、密钥和配置，记录旧版本；以服务账号执行迁移，再切换 `current` | 打印备份目录；旧代码保留 |
| 启动 | 启用并启动 `scu.service`，检查本机 API 和 systemd | `部署成功` 和完整提交号 |

原来是普通目录的 `current` 会改名保留在 `releases/previous-…`。脚本以私有配置指定的数据库为准，旧目录下同名的 `data/app.db` 不会覆盖正式库。已有 Nginx、证书、LiveKit、Egress 和自定义 systemd 配置沿用原设置。首次接管前确认服务使用下表路径，特别是挂载的数据盘。

| 路径 | 用途 |
| --- | --- |
| `~/scu-release` | Git 工作副本，用于快进和发布 |
| `/srv/scu/releases/<时间>-<版本>` | 当前及历史程序和各自的 `.venv` |
| `/srv/scu/current` | systemd 使用的当前版本入口 |
| `/etc/scu/config.toml` | 服务器私有配置，更新时保留 |
| `/srv/scu/data` | 正式库 `app.db`、配套 `password-view.key`、录音、演示文稿、课程与回放 |
| `/srv/scu/backups/<时间>-<版本>` | 升级前数据库快照、配置、配套密钥和 `previous` 路径；不含媒体和外部服务凭据 |

## 新机安装

在空白主机上准备系统 Python、Git、网络和足够的磁盘空间。保留一个版本、一个新版本、数据库快照、媒体和转码临时文件所需容量。域名、TLS 和媒体服务按下一节单独接入。

```bash
sudo apt-get update
sudo apt-get install -y git python3 ca-certificates curl
git clone --branch master --single-branch https://github.com/BinaryOracle/scu-reexam-simulator.git ~/scu-release
sh ~/scu-release/deploy/linux/update.sh --bootstrap --judge
```

`--bootstrap` 安装 venv、FFmpeg、LibreOffice、中文字体，创建 `scu` 用户和数据目录。带 `--judge` 时还会安装或使用 Docker，并把服务账号加入 Docker 组；只在允许该账号管理 Docker 的主机启用。镜像构建需要访问容器仓库和 Alpine 软件源。暂时只部署课程和训练时，直接用 `--bootstrap`，以后可再次运行 `--bootstrap --judge` 补装。

首次安装在终端输入两遍管理员密码（至少 12 个字符），用户名 `root`。应用只监听 `127.0.0.1:8000`。可先从自己的电脑开 SSH 隧道（替换示例地址），再访问 [管理后台](http://127.0.0.1:18000/admin)。

```bash
ssh -N -L 18000:127.0.0.1:8000 ubuntu@your-server
```

新配置默认关闭趋势自动刷新和邮件发送。使用 `sudoedit /etc/scu/config.toml` 修改现有节；先设好通知收件人、商店地址和模型服务，再开启相应功能。需要环境变量时在 `sudo systemctl edit scu.service` 中增加 `[Service]` 和 `EnvironmentFile=/etc/scu/scu.env`，该文件由 root 持有，权限 0600。保存后执行 `sudo systemctl daemon-reload` 和 `sudo systemctl restart scu`。详见[邮件登录](docs/email-login.md)、[课程配置](docs/live-classroom.md)和[部署参数](docs/deployment.md)。

**迁移旧站到新主机**：先恢复原 `/etc/scu/config.toml`、完整 `/srv/scu/data`、外置密钥与服务环境文件，再执行上述带 `--bootstrap` 的命令。确保 `scu` 能读私有配置、能读写数据目录，跨机器请按新机实际 UID/GID 还原权限。只拿到后台导出的 ZIP 时，先安装空站，再按照[数据恢复说明](docs/backups.md)导入。

## 公网与直播

新服务器先完成主应用验收。公网使用 HTTPS；已经有正常工作的反向代理、证书和媒体服务时直接跳到[验收](#验收)。发布脚本只管理应用和所选评测镜像，不代办域名、证书、邮件或云服务账号。

### 网站入口

将域名指向主机，开放 TCP 80、443。以下示例用于**新的域名站点**，先把 `study.example.org` 换为自己的域名。现有同名站点请复用原配置。

```bash
sudo apt-get install -y nginx certbot python3-certbot-nginx
cd ~/scu-release
sed -e 's/ default_server//g' -e 's/server_name _;/server_name study.example.org;/' deploy/linux/scu-app.conf | sudo tee /etc/nginx/sites-available/scu-app >/dev/null
sudo ln -s /etc/nginx/sites-available/scu-app /etc/nginx/sites-enabled/scu-app
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d study.example.org --redirect
sudo certbot renew --dry-run
curl -fsS https://study.example.org/api/speech-settings
```

纯 IP 站点使用[IP 证书与续期示例](deploy/linux/README.md#ip-证书与-nginx)，务必替换示例地址、重定向目标和证书路径。HTTPS 模板的 `http2 on;` 需与主机 Nginx 版本匹配。插件来源应设为实际网站的 HTTPS 来源，变更后重新下载插件。

### 实时课堂与回放

录播视频、课程讲义和附件无需媒体集群。实时课堂需要 LiveKit 和 Redis，服务端自动录制再接 Egress。已有独立媒体服务时，按下表核对；新搭建时按[公网媒体服务配置与 Compose 示例](docs/deployment.md#规划主机与域名)准备域名、配置和卷，再按[启动媒体服务](docs/deployment.md#配置公网-livekit-与-egress)操作。入口脚本已安装主应用，请跳过手册中重复的应用安装步骤。

| 位置 | 要填什么 |
| --- | --- |
| `[live].url` | 浏览器可达的 `wss://media.example.org`，代理支持 WebSocket 升级 |
| `[live].api_url` | 应用访问 LiveKit 的 HTTP(S) 地址，同机可用 `http://127.0.0.1:7880` |
| `[live].credentials_file` | 私有 JSON 文件的绝对路径，包含 `LIVEKIT_API_KEY` 与 `LIVEKIT_API_SECRET`，与媒体服务一致；也可用服务环境变量 |
| LiveKit webhook | 指向应用的 `/api/live/webhook`，媒体节点必须能访问，签名使用同一组凭据 |
| Egress | 与 LiveKit 共用 Redis；`/out` 挂载至应用可读的 `/srv/scu/data/live/recordings`。确认共享卷可写后再将 `[live].recording_enabled` 改为 `true` |

按实际 RTC、TURN 配置开放媒体端口。修改配置后重启 `scu`，再完成两台设备入会、发言、屏幕共享、结束录制、回放拖动的检查。详见[直播与录制说明](docs/live-classroom.md)。Mac 本机演示使用 `.venv/bin/python scripts/live_local.py start`，结束用 `stop`；本机回环方案不用于公网。

## 验收

```bash
sudo systemctl is-active scu.service
sudo cat /srv/scu/current/.deployed-revision
git -C ~/scu-release rev-parse HEAD
curl -fsS http://127.0.0.1:8000/api/speech-settings
sudo journalctl -u scu.service -n 60 --no-pager
```

两个提交号应相同，API 返回含 `preset` 的 JSON。在浏览器打开原站点，检查管理员登录、学员端题库和原有课程、图片与视频。打开一份 PPT 验证转换与中文字体。使用本地评测时，可单独执行：

```bash
sudo -u scu sh -c 'cd /srv/scu/current && SCU_CONFIG=/etc/scu/config.toml TMPDIR=/srv/scu/data/judge-tmp .venv/bin/python -m scripts.check_judge --run'
```

### 构建自检与指定版本

在装好依赖的仓库根目录运行 `.venv/bin/python deploy/linux/deploy.py --check`。该命令不监听端口，不连接实际业务库。指定已审核的提交部署时，在另一份独立检出中执行 `git switch --detach <完整提交号>`，然后运行 `sudo /usr/bin/python3 deploy/linux/deploy.py --judge`。直接调用 Python 只发布当前已提交版本，不会主动拉取 GitHub。不要将旧程序直接指向更高版本的数据库。

## 回退

**构建或自检失败**：尚未切换应用。修复网络、磁盘或配置后重试。**数据库备份失败**：脚本会尝试启动原服务，核实 `systemctl is-active scu`。**迁移或启动失败**：服务保持停止，先看日志和输出的备份路径。迁移可能已提交，旧代码和新库不能随意组合。

1. 暂停访问并执行 `sudo systemctl stop scu`。保留失败现场：当前代码、私有配置、数据目录、密钥和可能存在的 SQLite `-wal`、`-shm` 文件，复制到另一安全位置。
2. 打开这次 `/srv/scu/backups/<时间>-<版本>/previous`。如果原来是普通目录且切换前已失败，旧目录仍在 `current`，无需替换。首次空站安装没有上一版本。
3. 若已发生迁移，按需从同批快照恢复数据库、配置与配套密钥，并还原独立备份中的相应媒体。先移走故障库及其 WAL/SHM；恢复后的数据库和密钥由 `scu:scu` 持有、权限 0600，配置为 `root:scu`、0640。恢复快照会丢失之后的新写入，先核对业务时间。
4. 若 `current` 确认是软链接且 `previous` 指向完整旧版本，可用以下命令换回（替换示例路径）。重启后再按上节验收。旧版若没有 `.deployed-revision`，以其原部署记录核对。

```bash
sudo ln -s /srv/scu/releases/替换为上一版本目录 /srv/scu/rollback-next
sudo test -x /srv/scu/rollback-next/.venv/bin/uvicorn && sudo test -L /srv/scu/current && sudo mv -Tf /srv/scu/rollback-next /srv/scu/current
sudo systemctl start scu
```

| 现象 | 优先检查 |
| --- | --- |
| 新库空白、数据盘或密钥缺失 | 停止发布，核对挂载和 `/etc/scu/config.toml`；恢复配套密钥，不要生成替代文件 |
| 数据库版本高于程序 | 使用对应或更新的代码，或连同数据恢复；不要手改 `user_version` |
| `docker_unreachable` / `image_incompatible` | 检查 Docker 服务、服务账号组、镜像和 `TMPDIR`，见[评测排查](deploy/linux/README.md#隔离样例评测) |
| 502、页面一直加载 | 先直接测试本机 API，再查应用日志、Nginx 配置和静态资源版本 |
| 能进直播但无画面，或没有回放 | 分别核对媒体端口、订阅、Egress 状态、共享卷和 webhook 回调 |

定期将完整数据、密钥与外部配置备份到另一台机器。脚本保留历史版本和发布快照，确认回退窗口结束后再清理旧版本，勿删除 `current` 正在指向的目录。
