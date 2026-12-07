import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const adminSource = await readFile(new URL("../app/static/admin.js", import.meta.url), "utf8");
const styleSource = await readFile(new URL("../app/static/style.css", import.meta.url), "utf8");
const creditsStyleSource = await readFile(new URL("../app/static/credits.css", import.meta.url), "utf8");
const htmlSource = await readFile(new URL("../app/static/index.html", import.meta.url), "utf8");
const packageInterestsSource = await readFile(new URL("../app/static/package-interests.js", import.meta.url), "utf8");

test("package enquiry collects WeChat ID, WeChat mobile, and Feishu mobile separately", () => {
  assert.match(packageInterestsSource, /wechatIdLabel\.append\(el\('span', '微信号'\)/);
  assert.match(packageInterestsSource, /wechatMobileLabel\.append\(el\('span', '微信手机号'\)/);
  assert.match(packageInterestsSource, /const feishuMobile = el\('input'\); feishuMobile\.required = true/);
  assert.match(packageInterestsSource, /wechat_id: idValue, wechat_mobile: phoneValue, feishu_mobile: feishuValue/);
  assert.match(packageInterestsSource, /微信联系方式和飞书手机号已保存到账号资料/);
});

test("mobile account cards label each field and keep actions in the same card", () => {
  for (const label of ["用户", "邀请者", "套餐服务", "返利", "密码", "积分", "功能权限", "账号状态", "操作"])
    assert.ok(adminSource.includes(`"${label}"`), `missing mobile label ${label}`);
  assert.match(adminSource, /text\.append\(email\)/);
  assert.match(adminSource, /text\.append\(role\)/);
  assert.match(styleSource, /\.account-table tbody tr \{[^}]*display: grid/s);
  assert.match(styleSource, /\.account-table thead \{ display: none; \}/);
  assert.match(styleSource, /\.account-cell-label \{ display: block/);
  assert.match(styleSource, /\.account-table td \{ grid-column: 1 \/ -1; \}/);
  assert.match(adminSource, /referrer\.classList\.toggle\("account-referrer-empty-cell", !hasReferrer\)/);
  assert.match(styleSource, /\.account-table td\.account-referrer-empty-cell \{[^}]*display: flex;[^}]*align-items: stretch;/);
  assert.match(adminSource, /wrap\.setAttribute\("aria-label", "用户账号列表"\)/);
});

test("desktop account table keeps core columns fixed while secondary columns scroll", () => {
  assert.match(adminSource, /"用户信息",\s*"密码",\s*"功能权限",\s*"账号状态",\s*"飞书手机号",\s*"微信号",\s*"微信手机号",\s*"邀请者",\s*"套餐服务",\s*"返利",\s*"积分",\s*"操作"/);
  assert.match(adminSource, /row\.append\(name, password, permissions, active, feishuMobile, wechatId, wechatMobile, referrer, service, rebate, pointsCell, actions\)/);
  assert.match(styleSource, /\.account-table th:nth-child\(-n\+4\), \.account-table td:nth-child\(-n\+4\) \{ position: sticky/);
  assert.match(styleSource, /\.account-table th:nth-child\(4\), \.account-table td:nth-child\(4\) \{ left: 555px/);
  assert.match(styleSource, /\.account-table \{ width: 1947px; min-width: 1947px; table-layout: fixed/);
  assert.match(styleSource, /\.account-table-wrap::-webkit-scrollbar-thumb/);
  assert.doesNotMatch(creditsStyleSource, /\.account-table \{ width: 100%; table-layout: fixed/);
  assert.doesNotMatch(creditsStyleSource, /\.account-table th:last-child[\s\S]*?right: 0/);
});

test("WeChat ID, WeChat mobile, and Feishu mobile are edited independently", () => {
  assert.match(adminSource, /accountContactEditor\(user, "飞书手机号"[\s\S]*?"feishu_mobile", "tel"\)/);
  assert.match(adminSource, /accountContactEditor\(user, "微信号"[\s\S]*?"wechat_id"\)/);
  assert.match(adminSource, /accountContactEditor\(user, "微信手机号"[\s\S]*?"wechat_mobile", "tel"\)/);
  assert.match(adminSource, /最近更新/);
});

test("account permissions are independent and report the changed permission state", () => {
  assert.match(adminSource, /permissionCell\("can_training", "每日训练权限", "每日训练"\)/);
  assert.match(adminSource, /permissionCell\("can_coding", "算法题带刷权限", "算法带刷"\)/);
  assert.match(adminSource, /saveUserFields\(user, \{ \[key\]: next \}, `\$\{user\.username\} 的\$\{label\}已\$\{next \? "开启" : "关闭"\}。`\)/);
  assert.match(adminSource, /account-status-button \$\{enabled \? "active" : "inactive"\}/);
});

test("purchase details stay available and rebate settlement occupies its own column", () => {
  assert.match(adminSource, /purchaseSummaryButton\(user/);
  assert.match(adminSource, /openPurchaseDetails\(user, \{ manage: true/);
  assert.match(adminSource, /accountCell\("邀请者", "account-referrer-cell"\)/);
  assert.match(adminSource, /account-referrer-empty/);
  assert.doesNotMatch(adminSource, /referrer\.append\(statusButton\)/);
  assert.match(adminSource, /accountCell\("返利", "account-rebate-cell"\)/);
  assert.match(adminSource, /rebate\.append\(statusButton\)/);
  assert.match(adminSource, /statusButton\.disabled = user\.rebate_status !== "pending"/);
  assert.doesNotMatch(adminSource, /serviceInput|purchase-service`/);
  assert.match(styleSource, /\.account-rebate-state\.pending \{[^}]*background: #edf8f1/);
  assert.match(styleSource, /\.account-rebate-state\.redeemed \{[^}]*background: #efeeeb/);
  assert.match(styleSource, /\.account-referrer-empty \{[^}]*text-align: left/);
});

test("account deletion requires package removal and confirms local deletion after Feishu cleanup failure", () => {
  assert.match(adminSource, /if \(!confirmLocalDeletionAfterFailure && \(user\.package_purchases \|\| \[\]\)\.length\) \{[\s\S]*?先在.*?套餐服务明细中移除全部套餐/);
  assert.match(adminSource, /failedFeishuCleanupUsers\.has\(user\.id\)/);
  assert.match(adminSource, /error\.message\.startsWith\("飞书清理任务失败："\)/);
  assert.match(adminSource, /再次点击「删除用户」/);
  assert.match(adminSource, /飞书群聊或组织清理仍有失败记录[\s\S]*飞书侧残留成员不会自动移除/);
  assert.match(adminSource, /confirm_failed_feishu_cleanup=true/);
  assert.match(adminSource, /catch \(error\) \{[\s\S]*?notify\(error\.message, "error"\);/);
});

test("admin rebate status control uses the same compact sizing as the referral page", () => {
  assert.match(styleSource, /\.referral-rebate-state, \.account-rebate-state \{ display: inline-flex; justify-content: center; min-width: 72px; padding: 6px 9px; border: 1px solid transparent; border-radius: 5px; font-size: 10px; white-space: nowrap; \}/);
  assert.match(styleSource, /\.account-rebate-cell \.account-rebate-state \{ margin: 0; \}/);
  assert.doesNotMatch(styleSource, /\.account-rebate-cell \.account-rebate-state \{[^}]*min-height:/);
});

test("user export requests an Excel workbook for only the filtered accounts", () => {
  assert.match(htmlSource, /id="exportUsers"/);
  assert.match(adminSource, /function filteredUsers\(\)/);
  assert.match(adminSource, /fetch\("\/api\/admin\/users\/export"/);
  assert.match(adminSource, /userPackageSearch/);
  assert.match(adminSource, /user_ids: users\.map\(user => user\.id\)/);
  assert.match(adminSource, /用户列表-\$\{new Date\(\)\.toISOString\(\)\.slice\(0, 10\)\}\.xlsx/);
  assert.match(adminSource, /已导出当前筛选的 Excel 用户列表/);
});

test("account management toolbar and table adapt to narrow viewports", () => {
  assert.match(styleSource, /\.account-filters \{ display: grid; grid-template-columns: repeat\(4, minmax\(0, 1fr\)\);/);
  assert.match(styleSource, /\.account-table \{ width: 1947px; min-width: 1947px; table-layout: fixed/);
  assert.match(styleSource, /@media \(max-width: 620px\) \{\s*\.account-toolbar \{ padding: 17px/);
});

test("a saved account permission stays visible when refreshing the user list fails", async () => {
  const user = { id: 7, username: "candidate", can_training: true };
  const notices = [], calls = [];
  const start = adminSource.indexOf("async function saveUserFields(user, fields, successMessage)");
  const end = adminSource.indexOf("\nexport async function refreshQuestionBank()", start);
  assert.ok(start >= 0 && end > start);
  const context = vm.createContext({
    accounts: [user],
    api: async (...args) => { calls.push(args); return {}; },
    renderUsers: () => { calls.push(["render"]); },
    refreshUsers: async () => { throw new Error("temporary read failure"); },
    notify: (...args) => notices.push(args),
  });
  vm.runInContext(`${adminSource.slice(start, end)}\nglobalThis.save = saveUserFields;`, context);

  await context.save(user, { can_training: false }, "candidate 的每日训练权限已关闭。");

  assert.equal(user.can_training, false);
  assert.equal(calls[0][0], "/admin/users/7");
  assert.equal(calls[0][1].method, "PATCH");
  assert.deepEqual(JSON.parse(calls[0][1].body), { can_training: false });
  assert.ok(calls.some(([kind]) => kind === "render"));
  assert.equal(notices.length, 1);
  assert.equal(notices[0][1], "info");
  assert.match(notices[0][0], /已关闭。.*当前状态已更新.*刷新用户列表/s);
});

test("account status filter keeps its label and controls readable on narrow screens", () => {
  assert.ok(styleSource.includes("flex: 0 0 132px;\n  width: 132px;\n  min-width: 0;"));
  assert.ok(styleSource.includes("flex: 0 1 132px;\n    width: auto;\n    max-width: 100%;"));
  assert.ok(styleSource.includes("@media (max-width: 420px)"));
  assert.ok(styleSource.includes("grid-template-columns: minmax(0, 1fr);\n    align-items: stretch;"));
  assert.ok(styleSource.includes(".account-filters select {\n    width: 100%;\n    flex: initial;"));
});

test("mobile administrator navigation keeps readable labels in a horizontal rail", () => {
  const navigation = styleSource.slice(styleSource.indexOf(".admin-mode .sidebar nav {", styleSource.indexOf("@media (max-width: 620px)")), styleSource.indexOf(".admin-mode .sidebar-nav-group"));
  assert.match(navigation, /display: flex/);
  assert.match(navigation, /overflow-x: auto/);
  assert.match(navigation, /flex: 0 0 72px/);
  assert.match(navigation, /font-size: 11px/);
  assert.match(navigation, /scroll-snap-align: start/);
});
