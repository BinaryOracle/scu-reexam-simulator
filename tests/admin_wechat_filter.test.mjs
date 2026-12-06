import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const [adminSource, htmlSource] = await Promise.all([
  readFile(new URL("../app/static/admin.js", import.meta.url), "utf8"),
  readFile(new URL("../app/static/index.html", import.meta.url), "utf8"),
]);

const appSource = await readFile(new URL("../app/static/app.js", import.meta.url), "utf8");

test("refreshes the cached admin module after adding Feishu mobile input filtering", () => {
  assert.match(appSource, /admin\.js\?v=20261206-feishu-filter-v1/);
});

test("admin account list filters by WeChat handle or phone", () => {
  assert.match(htmlSource, /id="userWechatSearch"[^>]*按微信号或微信手机号筛选/);
  assert.match(adminSource, /\$\("userWechatSearch"\)\.addEventListener\("input", renderUsers\)/);
  const start = adminSource.indexOf("function filteredUsers()");
  const end = adminSource.indexOf("\nasync function exportUsers()", start);
  assert.ok(start >= 0 && end > start);
  const fields = {
    userSearch: "",
    userEmailSearch: "",
    userFeishuMobileSearch: "",
    userWechatSearch: "wx_can",
    userReferrerSearch: "",
    userPackageSearch: "all",
    userStatus: "all",
    userRoleFilter: "all",
    userRebateFilter: "all",
  };
  const context = vm.createContext({
    accounts: [
      { username: "candidate", wechat_contact: "wx_candidate", package_purchases: [] },
      { username: "other", wechat_contact: "13800138000", package_purchases: [] },
    ],
    servicePackages: [],
    $: id => ({ value: fields[id] }),
  });
  vm.runInContext(`${adminSource.slice(start, end)}\nglobalThis.filteredUsers = filteredUsers;`, context);
  assert.deepEqual(Array.from(context.filteredUsers(), user => user.username), ["candidate"]);
  fields.userWechatSearch = "13800138000";
  assert.deepEqual(Array.from(context.filteredUsers(), user => user.username), ["other"]);
  fields.userWechatSearch = "no-match";
  assert.deepEqual(Array.from(context.filteredUsers()), []);
});

test("admin account list filters Feishu mobile as the user types", () => {
  assert.match(htmlSource, /id="userFeishuMobileSearch"[^>]*按飞书手机号筛选/);
  assert.match(adminSource, /\$\("userFeishuMobileSearch"\)\.addEventListener\("input", renderUsers\)/);
  const start = adminSource.indexOf("function filteredUsers()");
  const end = adminSource.indexOf("\nasync function exportUsers()", start);
  const fields = {
    userSearch: "", userEmailSearch: "", userFeishuMobileSearch: "1380",
    userWechatSearch: "", userReferrerSearch: "", userPackageSearch: "all",
    userStatus: "all", userRebateFilter: "all",
  };
  const context = vm.createContext({
    accounts: [
      { username: "matched", feishu_mobile: "13800138000", package_purchases: [] },
      { username: "other", feishu_mobile: "13900139000", package_purchases: [] },
      { username: "empty", feishu_mobile: "", package_purchases: [] },
    ],
    $: id => ({ value: fields[id] }),
  });
  vm.runInContext(`${adminSource.slice(start, end)}\nglobalThis.filteredUsers = filteredUsers;`, context);
  assert.deepEqual(Array.from(context.filteredUsers(), user => user.username), ["matched"]);
  fields.userFeishuMobileSearch = "";
  assert.deepEqual(Array.from(context.filteredUsers(), user => user.username), ["matched", "other", "empty"]);
});

test("admin account list filters by selected package ID", () => {
  assert.match(htmlSource, /<select id="userPackageSearch"[^>]*按套餐名称筛选/);
  assert.match(adminSource, /\$\("userPackageSearch"\)\.addEventListener\("change", renderUsers\)/);
  const start = adminSource.indexOf("function filteredUsers()");
  const end = adminSource.indexOf("\nasync function exportUsers()", start);
  const fields = {
    userSearch: "", userEmailSearch: "", userFeishuMobileSearch: "",
    userWechatSearch: "", userReferrerSearch: "", userPackageSearch: "all",
    userStatus: "all", userRoleFilter: "all", userRebateFilter: "all",
  };
  const context = vm.createContext({
    accounts: [
      { username: "one", package_purchases: [{ package_id: 1 }] },
      { username: "two", package_purchases: [{ package_id: 2 }] },
      { username: "none", package_purchases: [] },
    ],
    servicePackages: [{ id: 1, name: "基础套餐" }, { id: 2, name: "基础套餐 Plus" }],
    $: id => ({ value: fields[id] }),
  });
  vm.runInContext(`${adminSource.slice(start, end)}\nglobalThis.filteredUsers = filteredUsers;`, context);
  assert.deepEqual(Array.from(context.filteredUsers(), user => user.username), ["one", "two", "none"]);
  fields.userPackageSearch = "2";
  assert.deepEqual(Array.from(context.filteredUsers(), user => user.username), ["two"]);
});

test("package filter options are rebuilt from the current package catalog", () => {
  const start = adminSource.indexOf("function syncUserPackageFilter()");
  const end = adminSource.indexOf("\nexport async function refreshUsers()", start);
  let select = { value: "2", options: [], replaceChildren(...options) { this.options = options; } };
  const context = vm.createContext({
    servicePackages: [{ id: 1, name: "基础套餐" }, { id: 2, name: "进阶套餐" }],
    $: () => select,
    el: (_tag, text) => ({ textContent: text, value: "" }),
  });
  vm.runInContext(`${adminSource.slice(start, end)}\nglobalThis.syncUserPackageFilter = syncUserPackageFilter;`, context);
  context.syncUserPackageFilter();
  assert.deepEqual(select.options.map(option => [option.value, option.textContent]), [
    ["all", "全部套餐"], ["1", "基础套餐"], ["2", "进阶套餐"],
  ]);
  assert.equal(select.value, "2");
  select.value = "2";
  context.servicePackages = [{ id: 1, name: "基础套餐" }];
  context.syncUserPackageFilter();
  assert.equal(select.value, "all");
});
