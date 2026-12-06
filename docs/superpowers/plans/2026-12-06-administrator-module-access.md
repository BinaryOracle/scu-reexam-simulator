# 管理员模块授权 Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development to implement the independent service, account, and UI tasks, then review their combined changes.

**Goal:** Add superadministrator-only administrator management, enforce per-administrator backend module grants, and regroup navigation.

**Architecture:** A shared permission catalog and SQLite grant table determine effective permissions on every authenticated request. Account management separates administrator APIs from ordinary-user APIs; frontend navigation and module controls consume the same effective grants.

**Tech Stack:** FastAPI, SQLite, Pydantic, browser ES modules, pytest/TestClient, Node test runner, Playwright CLI.

## Global Constraints

- Preserve unrelated worktree edits and existing account IDs/history.
- Existing administrators receive all module grants exactly once; new administrators default to none. Superadministrator always has all grants.
- Administrator management, backups/restore, and existing sensitive Feishu OAuth operations remain superadministrator-only.
- Ordinary-user APIs cannot create, promote, modify, reveal credentials for, or delete administrator accounts.
- Enforce actual reads and writes, including elevated operations outside /api/admin; retain student learning and classroom interaction.
- Frontend navigation: home, trends, courses, daily training, algorithm practice, interview, contest, store, referrals. Backend groups: content/question banks together, users/administrators/packages/credits below, system settings last.
- No additional approval gate: the user approved implementation and navigation adjustments.
- Push committed task changes, back up remote files/database, deploy and restart scu.service, verify external HTTP/static resources, close started local services/browsers.

### Task 1: Permission catalog, storage and request enforcement

**Files:** create `app/services/admin_access.py`; modify `app/services/auth.py`, `app/db.py`, affected route modules, `app/main.py`, course/live/contest authorization helpers; add `tests/test_admin_module_access.py`.

**Interfaces:** `MODULES` catalog entries include id, label, group, view; `PERMISSION_IDS` contains the 13 approved identifiers; `effective_permissions(db, user)` returns grant IDs; `has_permission(user, permission)` reads effective admin_permissions; `require_permission(permission)` produces a FastAPI dependency; `superadministrator` validates root. SQLite table: `admin_permissions(user_id REFERENCES users(id) ON DELETE CASCADE, permission TEXT, PRIMARY KEY(user_id,permission))`. Public account responses include `admin_permissions` list.

- [x] Write failing API tests for an ordinary administrator with no grants: GET `/api/admin/home-layout` must be 403, not 200; grant home_layout and expect 200; revoke without logging out and expect 403 again.
- [x] Implement transactional migration and per-request effective grants, then run `.venv/bin/python -m pytest tests/test_admin_module_access.py -q`.
- [x] Wire all 13 module management reads/writes; cover course/live and comment paths and implicit admin visibility. Add narrow picker reads for users/packages/contests where needed and document exact paths to frontend implementer.
- [x] Add parameterized forbidden-read/write cases, unknown/duplicate permission rejection and migration-restart tests; run related authorization/course/contest tests.

### Task 2: Administrator accounts and backup integration

**Files:** create `app/routes/administrators.py` and focused service if needed; modify `app/routes/admin.py`, `app/main.py`, `app/services/backups.py`, `app/services/backup_restore.py`; add account/backup tests and update obsolete role tests.

**Interfaces:** root-only GET `/api/admin/administrators/modules`, GET/POST `/api/admin/administrators`, PATCH/DELETE `/api/admin/administrators/{uid}`, POST `/api/admin/administrators/{uid}/password`, POST `/api/admin/administrators/{uid}/reveal-password`. Create accepts username,password,email,is_active,admin_permissions; update accepts username,email,is_active,admin_permissions. Reuse existing hashing, vault encryption and account deletion. Root identity stays immutable except username/email/password.

- [x] Write failing tests: a root-created administrator uses the new endpoint; normal admin gets 403; ordinary users listing excludes administrators even for root; legacy user creation is_admin=true and promotion fail.
- [x] Implement account CRUD with closed Pydantic payloads, ID checks and transaction-scoped grant changes; session invalidation on password reset/disable; forbid root deletion/disable/permission changes.
- [x] Include admin_permissions in account backups and restore rules. Test new backup roundtrip and old archive missing the table fails closed rather than granting all.
- [x] Run `.venv/bin/python -m pytest tests/test_administrator_management.py tests/test_admin_roles_v2.py tests/test_admin_permissions.py tests/test_backups.py -q` using existing test filenames if backup suites differ.

### Task 3: Administrator UI and navigation regrouping

**Files:** create `app/static/administrator-management.js`, dedicated CSS/access module as needed; modify `app/static/admin.js`, `app/static/app.js`, `app/static/index.html`, dependent module management controls; add `tests/administrator_management.test.mjs` and navigation checks.

**Interfaces:** named `setupAdministratorManagement()`, `refreshAdministrators()`, `clearAdministrators()`; user.admin_permissions determines module access; administrator endpoint fields match Task 2. Administrator UI is a new `administrators` view.

- [x] Write failing frontend tests for superadministrator-only administrator view, permitted/zero-grant route behavior, reordered menus, absence of administrator creation and role controls in users view.
- [x] Build compact administrator list with search/status, account/password/delete actions; form permission groups with select-all/clear, count, pending/error state; preserve current-root session behavior on credential changes.
- [x] Update user-only statistics and forms; replace full-module fetches with picker dependencies so limited grants work. Reconcile forbidden responses by clearing restricted views and rereading /me.
- [x] Reorder frontend and backend menus by requested grouping; ensure system settings last. Update affected cache import chain.
- [x] Run focused Node tests and inspect 1440px/390px views with real browser using temporary isolated database.

### Task 4: Combined review, verification and deployment

**Files:** document module behavior and API changes in `docs/admin-access.md`; update affected existing account/backup docs; review all changed production code.

- [x] Review each task for approved scope and security; fix concrete findings with covering tests. Check route inventory for unguarded privileged endpoints and frontend implicit administrator controls.
- [x] Run focused Python auth/accounts/backup/course/contest suites and Node navigation/admin suites; run syntax/diff checks. Test actual UI and revoked-session flow on isolated temporary app.
- [ ] Commit only task-owned files and push to `codex/initial-system`.
- [ ] Read deployed revision and compare remote hashes against committed base; preserve concurrent releases. Back up files and SQLite consistently, deploy committed bytes, restart scu.service, verify /api/me and entrypoint/static health. Do not expose credentials in output.
- [ ] Stop temporary local server/browser and remove temporary authentication scripts; report deployed revision and verification evidence.

## 验证记录

- 账号管理新测试先确认缺少接口，再实现；备份新增测试先确认缺少授权表，再实现完整备份及拒绝无效授权。
- 授权、账号、积分、备份、课程、直播、套餐、比赛和系统集成检查：235 passed，6 条既有依赖弃用警告。
- 前端管理员、导航、比赛、课程、公告与缓存检查：57 passed；最后修复独立授权依赖及前台撤权后定向 Node 检查 9 passed。
- 桌面与 390px 手机浏览器检查：管理员创建、课程单模块菜单、同会话撤权跳转、零授权页面、前台课程后紧接每日训练。修正搜索框被状态下拉挤窄的问题。
- 审查发现直播签名播放、webhook 授权读取、比赛套餐选项、套餐图片及前台撤权清理等问题，逐项补充回归检查；最终复审后再部署。

- 最终复审已关闭全部已知问题；套餐图片同时检查读取权限与保存前引用权限，禁止通过新描述引用扩大权限。

- 最后一次修改后的授权与套餐定向检查：47 passed；同一代码的前端检查：57 passed。Python 编译、JavaScript 语法和暂存差异空白检查通过。
