# Administrator Operation Log Implementation Plan

> **For agentic workers:** Execute inline with `executing-plans`; apply `test-driven-development` for behavior changes and `verification-before-completion` for delivery.

**Goal:** 超级管理员能安全查询所有管理员的后台操作记录。

**Architecture:** SQLite 保存管理员身份快照与安全请求元数据；统一 ASGI 审计结合路由和权限依赖识别后台操作，执行前记录待核实状态，完成后记录结果。独立查询接口和前端模块实现只读筛选、分页与详情。

**Tech Stack:** FastAPI、SQLite、原生 JavaScript/CSS、pytest、Node test、Playwright CLI。

## Global Constraints

- 仅超级管理员可读取日志，不能下放权限，不能清空或修改历史。
- 不保存请求/响应正文、密码、令牌、卡密、Cookie 或原始异常。
- 管理员改名或删除后保留身份快照；备份恢复不覆盖现有操作历史。
- 数据库版本 60 → 61；每页 20 条；默认变更与敏感操作，支持全部操作。
- 保留当前工作区无关改动，仅部署本次提交文件；完成后关闭本次启动的本地进程。

### Task 1: Durable capture and query

**Files:** `app/services/admin_audit.py`（存储和查询）、`app/services/admin_audit_middleware.py`（统一捕获）、`app/routes/admin_audit.py`（只读 root 接口）、`app/db.py`、`app/main.py`、`app/services/admin_access.py`、`tests/test_admin_audit.py`。

**Interfaces:** `/api/admin/operation-logs` 返回 `{items,total,page,page_size}`；`/filters` 返回管理员快照、模块、类别和结果；`/{id}` 返回安全详情。服务提供 `initialize(db)`、`begin(actor, operation)`、`finish(id,status,duration_ms)` 和分页查询。

- [x] 编写接口行为测试：root 读取、普通管理员拒绝、管理员创建/密码查看/失败请求、非 admin 路径课程管理、分页和脱敏。运行 `.venv/bin/python -m pytest tests/test_admin_audit.py -q`，确认缺失接口导致失败。
- [x] 增加 schema 61 的独立日志表与时间/管理员索引；新增只读接口，查询参数限制长度、枚举、时间范围与页大小，稳定以 `(created,id)` 倒序分页。
- [x] ASGI 中间件预匹配路由模板及依赖标记，使用有效会话获取管理员快照，不读取上传或响应正文；执行前写入日志，完成时更新结果。显式覆盖直播主持管理操作及管理员登录退出，排除学员交互与心跳。
- [x] 日志不可写时返回可操作的 503 并阻止尚未执行的动作；已执行动作完成日志失败时保留待核实状态与安全错误记录，不伪造回滚。测试流式响应和异常路径。
- [x] 运行新增测试及 `tests/test_administrator_management.py`、`tests/test_admin_module_access.py`、`tests/test_admin_permissions.py`；修复实际回归。

### Task 2: Root-only UI

**Files:** `app/static/admin-operation-logs.js`、`app/static/admin-operation-logs.css`、`app/static/admin-access.js`、`app/static/app.js`、`app/static/index.html`、`tests/admin_operation_logs.test.mjs`、`tests/administrator_management.test.mjs`。

**Interfaces:** `refreshOperationLogs()` 进入/刷新；`clearOperationLogs()` 清理异步请求与详情弹框。仅 root 的 `adminAllowedViews()` 包含 `operationLogs`，位于系统设置前。

- [x] 编写前端行为测试：导航隔离、筛选重置分页、翻页、详情、错误重试及旧请求隔离；运行 `node --test tests/admin_operation_logs.test.mjs`，确认功能缺失。
- [x] 实现独立页面：标题、筛选表单、结果表格、分页与详情 dialog；选择器、时间和状态清晰可读，按钮间距与全站一致；移动端筛选分行、表格内部滚动。
- [x] 接入导航、页面清理及缓存版本；详情使用 textContent，不使用原始 HTML。
- [x] 执行 Node 相关用例与脚本语法检查，验证失败重试和退出页面后的异步响应不会恢复受限内容。

### Task 3: Recovery, verification and release

**Files:** `tests/test_admin_audit.py`、`tests/test_backups.py`、`docs/administrator-operation-logs.md`、`README.md`，以及本计划进度。

- [x] 测试迁移幂等、管理员改名/删除保留记录、备份恢复保留日志且不导入旧历史；保留现有备份模块格式，日志作为本机独立历史不进入可覆盖表清单。
- [x] 记录日志字段、覆盖范围、上线起算、待核实状态、时区及只读规则。
- [x] 启动独立临时配置和数据目录的本地测试服务，通过 Playwright 检查 root、普通管理员以及窄屏页面，结束后关闭浏览器和服务。
- [ ] 运行相关 Python/Node 测试和 `git diff --check`，审阅提交仅包含本次修改，然后提交、推送。
- [ ] 核验远端部署版本及原文件哈希；备份数据库与代码，部署提交字节，重启 `scu.service`，检查 schema、HTTP 健康、日志权限和线上静态资源哈希，清除临时凭据文件。

## Verification evidence

- Python: 118 passed across audit, administrator management, module permissions and backup tests; 52 passed for email authentication and single-session login behavior (170 total).
- Node: 30 passed across audit UI, administrator forms, editor flows, backup UI and password accessibility.
- Browser: root list, pagination, detail dialog, desktop 1440px, mobile 390px (no document overflow), ordinary administrator navigation and direct-route rejection. QA browser and port 8023 stopped; temporary data removed.
- Existing baseline: `tests/admin_mobile_accounts.test.mjs` has two failures (role label and “最近更新” text assertions); the same failures reproduce using only committed files before this change.

## 用户追加：日志删除

- [x] 增加仅 root 可用的待删数量预览与原子删除接口，支持单条、批量和完整时间范围。
- [x] 确认数量变化时拒绝删除，固定记录上界排除确认后的新日志，保留本次清理记录。
- [x] 增加当前页选择、删除数量提示与站内确认，支持空尾页回退及移动端内部滚动。
- [ ] 完成后端、前端、浏览器验收并同步 Git 与远端服务。

## 用户追加：具体操作名称

- [x] 按管理接口资源、命令细化名称，读取时兼容历史通用名称；补记用户、管理员、积分规则和课程信息编辑的字段名称。
- [x] 验证飞书身份连接与断开仅限 root，身份授权卡片初始隐藏后仅向 root 显示。
- [ ] 验证全部已审计管理接口均有具体名称并部署。
