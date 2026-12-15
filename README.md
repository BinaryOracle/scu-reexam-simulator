<p align="center">
  <img src="docs/images/zhixu.png" alt="知序 · 复试模拟系统，桌面端备考首页与移动端算法带刷" width="100%">
</p>

<h1 align="center">知序 · 四川大学计算机复试模拟系统</h1>

<p align="center">
  用一套自部署的工作台，串起课程、每日练习、限时机试与模拟面试。
</p>
<p align="center">
  <strong><a href="BUILD.md">一键部署</a></strong>　·　<a href="#本地体验">本地体验</a>　·　<a href="docs/live-classroom.md">课程与直播</a>　·　<a href="docs/backups.md">数据迁移</a>
</p>

---

## 从今天的练习开始

想试一道算法题，可以直接打开**算法带刷**，修改样例并运行。想练习临场表达，可以带着自己的 PPT 进入**模拟面试**，结束后按环节回听。学员端从 `/` 进入，管理员从 `/admin` 维护内容与权限。

| 学习场景 | 可以做什么 | 使用说明 |
| :--- | :--- | :--- |
| **课程与直播** | 按章节学习，在同一课时看视频、读 Markdown、下载附件或加入直播。支持进度续播、章节与小节预览。 | [课程组织与直播](docs/live-classroom.md) |
| **每日训练** | 选面试、软件工程或人工智能篇章，先作答再看参考答案。完成一轮后按题回顾，标记还需练习的内容。 | [训练与自评](docs/daily-training.md) |
| **算法带刷** | 从阶段题单、CSP 历年题和专题集合中选题，查看提交、收藏与学习进度。 | [题库说明](docs/coding-catalog.md) |
| **上机考试** | 建赛、组卷、分配分值与参赛资格，控制成绩和排名展示。 | [评测环境](docs/shared-judge.md) |
| **模拟面试** | 上传演示文稿，按环节计时练习；结束后按记录回听录音、复盘回答。 | [计时规则](docs/interview-timing.md) |

## 在同一屏读题、写代码、看结果

![上机工作区：左边题面与提交记录，右边编辑器及测试用例](docs/images/workspace.jpg)

**运行用例**只检验当前输入，适合调试；**提交评测**才会生成正式提交。比赛结束后仍可运行公开样例。本地评测共用 Docker 镜像，支持 C++11、C++20、C 和 Python 3。外部平台题目的提交方式见[浏览器插件说明](browser-extension/README.md)。

## 带着自己的 PPT 练习面试

![模拟面试：环节导航、专家问答、演示文稿与计时器](docs/images/interview.jpg)

先确定陈述时间，再用真实演示文稿练习。复盘时，可以把录音与当时的题目放在一起，找出需要补充的项目细节。麦克风和屏幕共享请使用本机回环地址或 HTTPS。

<details>
<summary><strong>管理端 · 课程、账号与运营</strong></summary>

- **课程**：按章、节维护内容，设置封面、公开范围、套餐授权及积分价格。上传录播、讲义和附件即可开课；实时互动另接 LiveKit，自动录播另接 Egress。
- **账号**：按职责分配[后台权限](docs/admin-access.md)，配置[邮箱登录](docs/email-login.md)，由超级管理员查看[操作日志](docs/administrator-operation-logs.md)。
- **运营**：管理题目审核、打卡和周榜奖励、[积分、卡密与转赠](docs/credits-and-vouchers.md)。运营规则以后台配置为准。
- **迁移**：在「系统设置 → 数据备份与恢复」导出业务数据。跨主机迁移请连同媒体与配套密钥一起备份，详见[恢复步骤](docs/backups.md)。

</details>

## 本地体验

使用 Python 3.12 或 3.14。静态页面随 FastAPI 提供，运行应用无需 Node.js 构建。

```bash
git clone -b master https://github.com/BinaryOracle/scu-reexam-simulator.git
cd scu-reexam-simulator
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python deploy/linux/deploy.py --check
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 [学员工作台](http://127.0.0.1:8000/) 或 [管理后台](http://127.0.0.1:8000/admin)。本地空库首次初始化账号为 `root`，初始密码为 `root`，请先修改密码。Linux 一键安装会提示单独设置管理员密码。自检只使用临时数据，不占用 8000 端口。

## 部署与维护

**[打开 BUILD.md →](BUILD.md)**　已部署主机可直接更新；新主机会安装系统依赖并创建独立的数据目录。公网 HTTPS、Docker 评测和媒体服务分别验收。

| 组件 | 用途 |
| --- | --- |
| FastAPI · Uvicorn · SQLite | 单机应用、接口与持久化，运行一个 worker |
| LibreOffice · 中文字体 · FFmpeg | PPT、办公文件转换与回放处理 |
| Docker | 算法带刷和比赛共用的本地评测 |
| LiveKit · Redis · Egress | 实时课堂、互动和服务端录播，按需部署 |

配置从 [config.example.toml](config.example.toml) 开始。本地可复制为 `config.toml`，服务器使用 `SCU_CONFIG` 指向私有文件。邮件、模型服务和直播需要各自的配置。课程资料、用户数据库、音频和密钥不随 Git 分发。
