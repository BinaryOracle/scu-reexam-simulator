/** Superadministrator account and module grant editor. */
import { api, state } from "./api.js?v=20261122-session-guard-v1";
import {
  $,
  el,
  button,
  notify,
  confirmAction,
} from "./ui.js?v=20261114-ui-v17";
let accounts = [],
  modules = [],
  revision = 0,
  dialog = null;
const hidePasswords = new Set();
function concealPasswords() {
  for (const hide of hidePasswords) hide();
  hidePasswords.clear();
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) concealPasswords();
});
const endpoint = "/admin/administrators";
export function clearAdministrators() {
  concealPasswords();
  revision++;
  accounts = [];
  modules = [];
  dialog?.close();
  dialog?.remove();
  dialog = null;
  $("administratorRows")?.replaceChildren();
}
function field(label, type, value = "") {
  const wrap = el("label", label, "administrator-field");
  const input = el("input");
  input.type = type;
  input.value = value;
  wrap.append(input);
  return { wrap, input };
}
function editor(account = null) {
  dialog?.remove();
  const accountDialog = el("dialog", "", "account-dialog administrator-dialog");
  dialog = accountDialog;
  const form = el("form");
  const header = el("div", "", "dialog-header");
  header.append(
    el("h2", account ? "编辑管理员" : "新增管理员"),
    button(
      "×",
      () => {
        if (!save.disabled) accountDialog.close();
      },
      "icon-button",
    ),
  );
  form.append(header);
  const body = el("div", "", "dialog-body");
  const grid = el("div", "", "administrator-fields");
  const username = field("用户名", "text", account?.username || "");
  username.input.required = true;
  username.input.maxLength = 200;
  const email = field("邮箱（可选）", "email", account?.email || "");
  const password = field("初始密码", "password");
  password.input.autocomplete = "new-password";
  password.input.minLength = 1;
  password.input.maxLength = 4096;
  password.input.required = !account;
  const active = field("启用账号", "checkbox");
  active.input.checked = account?.is_active ?? true;
  active.input.disabled = Boolean(account?.is_superadmin);
  grid.append(
    username.wrap,
    email.wrap,
    ...(!account ? [password.wrap] : []),
    active.wrap,
  );
  body.append(grid);
  const grantHeader = el("div", "", "administrator-grant-toolbar");
  const count = el("span");
  const checks = [];
  const updateCount = () => {
    count.textContent = account?.is_superadmin
      ? "全部后台权限"
      : `已选 ${checks.filter((c) => c.checked).length} / ${modules.length} 个模块`;
  };
  grantHeader.append(el("strong", "后台模块授权"), count);
  body.append(grantHeader);
  if (account?.is_superadmin)
    body.append(
      el("p", "超级管理员始终拥有全部后台权限，不能停用或删除。", "muted"),
    );
  else {
    const tools = el("div", "", "administrator-grant-actions");
    for (const [label, selected] of [
      ["全选", true],
      ["清空", false],
    ])
      tools.append(
        button(
          label,
          () => {
            checks.forEach((c) => (c.checked = selected));
            updateCount();
          },
          "text-button",
        ),
      );
    body.append(tools);
    const groups = el("div", "", "administrator-grant-groups");
    for (const group of ["内容与教学", "用户与运营", "平台配置"]) {
      if (!modules.some((module) => module.group === group)) continue;
      const section = el("fieldset");
      section.append(el("legend", group));
      for (const module of modules.filter((m) => m.group === group)) {
        const option = field(module.label, "checkbox");
        option.input.value = module.id;
        option.input.checked =
          account?.admin_permissions?.includes(module.id) || false;
        option.input.addEventListener("change", updateCount);
        checks.push(option.input);
        section.append(option.wrap);
      }
      groups.append(section);
    }
    body.append(
      groups,
      el(
        "p",
        "授权包含该模块现有查看与管理操作；零授权账号可保存，稍后再配置。",
        "muted",
      ),
    );
  }
  updateCount();
  const error = el("p", "", "form-error");
  error.hidden = true;
  error.setAttribute("role", "alert");
  body.append(error);
  form.append(body);
  const footer = el("div", "", "dialog-footer");
  const save = el("button", "保存管理员", "button primary");
  save.type = "submit";
  footer.append(
    button("取消", () => {
      if (!save.disabled) accountDialog.close();
    }),
    save,
  );
  form.append(footer);
  accountDialog.append(form);
  document.body.append(accountDialog);
  accountDialog.addEventListener("cancel", (event) => {
    if (save.disabled) event.preventDefault();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (save.disabled) return;
    save.disabled = true;
    save.textContent = "保存中…";
    error.hidden = true;
    try {
      const payload = {
        username: username.input.value.trim(),
        email: email.input.value.trim() || null,
        is_active: active.input.checked,
      };
      if (!account?.is_superadmin)
        payload.admin_permissions = checks
          .filter((c) => c.checked)
          .map((c) => c.value);
      if (!account) payload.password = password.input.value;
      const result = await api(
        account ? `${endpoint}/${account.id}` : endpoint,
        { method: account ? "PATCH" : "POST", body: JSON.stringify(payload) },
      );
      accountDialog.close();
      password.input.value = "";
      if (account?.id === state.user.id) {
        state.user = { ...state.user, ...result };
        window.dispatchEvent(new Event("account-access-updated"));
      }
      try {
        await refreshAdministrators();
        notify("管理员已保存");
      } catch {
        notify("管理员已保存，但列表刷新失败，请点击刷新重新读取。", "error");
      }
    } catch (reason) {
      error.textContent = reason.message;
      error.hidden = false;
    } finally {
      save.disabled = false;
      save.textContent = "保存管理员";
    }
  });
  accountDialog.addEventListener("close", () => {
    password.input.value = "";
  });
  accountDialog.showModal();
  username.input.focus();
}
function passwordEditor(account) {
  dialog?.remove();
  const accountDialog = el("dialog", "", "account-dialog administrator-dialog");
  dialog = accountDialog;
  const form = el("form");
  const body = el("div", "", "dialog-body");
  body.append(el("h2", `重置 ${account.username} 的密码`));
  const password = field("新密码", "password");
  const confirm = field("确认密码", "password");
  for (const input of [password.input, confirm.input]) {
    input.required = true;
    input.minLength = 1;
    input.maxLength = 4096;
    input.autocomplete = "new-password";
  }
  body.append(
    password.wrap,
    confirm.wrap,
    el("p", "保存后该账号需要重新登录。", "muted"),
  );
  const error = el("p", "", "form-error");
  error.hidden = true;
  error.setAttribute("role", "alert");
  body.append(error);
  const save = el("button", "保存密码", "button primary");
  save.type = "submit";
  body.append(
    button("取消", () => {
      if (!save.disabled) accountDialog.close();
    }),
    save,
  );
  form.append(body);
  accountDialog.append(form);
  document.body.append(accountDialog);
  accountDialog.addEventListener("cancel", (event) => {
    if (save.disabled) event.preventDefault();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (save.disabled) return;
    error.hidden = true;
    if (password.input.value !== confirm.input.value) {
      error.textContent = "两次输入的密码不一致";
      error.hidden = false;
      return;
    }
    save.disabled = true;
    try {
      await api(`${endpoint}/${account.id}/password`, {
        method: "POST",
        body: JSON.stringify({ password: password.input.value }),
      });
      accountDialog.close();
      if (account.id === state.user.id)
        window.dispatchEvent(
          new CustomEvent("account-session-ended", {
            detail: { message: "密码已更新，请重新登录。" },
          }),
        );
      else notify("密码已重置");
    } catch (reason) {
      error.textContent = reason.message;
      error.hidden = false;
    } finally {
      save.disabled = false;
    }
  });
  accountDialog.addEventListener("close", () => {
    password.input.value = "";
    confirm.input.value = "";
  });
  accountDialog.showModal();
}
function render() {
  concealPasswords();
  const target = $("administratorRows");
  const search = $("administratorSearch").value.trim().toLowerCase();
  const status = $("administratorStatus").value;
  const filtered = accounts.filter(
    (a) =>
      `${a.username} ${a.email || ""}`.toLowerCase().includes(search) &&
      (status === "all" || a.is_active === (status === "active")),
  );
  target.replaceChildren();
  if (!filtered.length) {
    target.append(el("p", "没有符合条件的管理员。", "empty-state"));
    return;
  }
  for (const account of filtered) {
    const row = el("article", "", "administrator-row");
    const identity = el("div", "", "administrator-identity");
    identity.append(
      el("strong", account.username),
      el("span", account.email || "未设置邮箱", "muted"),
      el(
        "small",
        `${account.is_superadmin ? "超级管理员" : "管理员"} · ${account.is_active ? "启用" : "停用"}`,
      ),
    );
    const grants = el("details", "", "administrator-grants");
    grants.append(
      el(
        "summary",
        account.is_superadmin
          ? "全部后台权限"
          : account.admin_permissions?.length
            ? `已授权 ${account.admin_permissions.length} 个模块`
            : "暂未授权",
      ),
    );
    grants.append(
      el(
        "p",
        account.is_superadmin
          ? "全部后台模块"
          : modules
              .filter((m) => account.admin_permissions?.includes(m.id))
              .map((m) => m.label)
              .join("、") || "请编辑账号配置模块权限。",
      ),
    );
    const actions = el("div", "", "administrator-actions");
    const secret = el("span", "••••••••", "administrator-password");
    const reveal = button("显示密码", async () => {
      if (secret.dataset.visible) {
        secret.textContent = "••••••••";
        delete secret.dataset.visible;
        reveal.textContent = "显示密码";
        return;
      }
      const result = await api(`${endpoint}/${account.id}/reveal-password`, {
        method: "POST",
      });
      if (!secret.isConnected || document.hidden || $("administrators").hidden)
        return;
      secret.textContent = result.password;
      secret.dataset.visible = "true";
      reveal.textContent = "隐藏密码";
      const hide = () => {
        secret.textContent = "••••••••";
        delete secret.dataset.visible;
        reveal.textContent = "显示密码";
        hidePasswords.delete(hide);
      };
      hidePasswords.add(hide);
      setTimeout(hide, 15000);
    });
    actions.append(
      secret,
      reveal,
      button("编辑账号与权限", () => editor(account)),
      button("重置密码", () => passwordEditor(account)),
    );
    if (!account.is_superadmin)
      actions.append(
        button(
          "删除",
          async () => {
            if (
              !(await confirmAction(
                `永久删除管理员“${account.username}”及其账号数据？`,
                { title: "删除管理员？", danger: true, confirmText: "删除" },
              ))
            )
              return;
            await api(`${endpoint}/${account.id}`, { method: "DELETE" });
            await refreshAdministrators();
            notify("管理员已删除");
          },
          "text-button danger",
        ),
      );
    row.append(identity, grants, actions);
    target.append(row);
  }
}
export async function refreshAdministrators() {
  if (!state.user?.is_superadmin) {
    clearAdministrators();
    return;
  }
  const turn = ++revision;
  const [users, catalog] = await Promise.all([
    api(endpoint),
    api(`${endpoint}/modules`),
  ]);
  if (turn !== revision) return;
  accounts = users;
  modules = catalog;
  render();
}
export function setupAdministratorManagement() {
  const root = $("administrators");
  const heading = el("div", "", "page-heading");
  const title = el("div");
  title.append(el("div", "ACCOUNT ACCESS", "eyebrow"), el("h1", "管理员管理"));
  heading.append(
    title,
    button("新增管理员", () => editor(), "button primary"),
  );
  const toolbar = el("div", "", "administrator-toolbar");
  const search = el("input");
  search.id = "administratorSearch";
  search.type = "search";
  search.placeholder = "搜索用户名或邮箱";
  search.setAttribute("aria-label", "搜索管理员");
  const status = el("select");
  status.id = "administratorStatus";
  status.setAttribute("aria-label", "账号状态");
  for (const [value, label] of [
    ["all", "全部状态"],
    ["active", "启用"],
    ["inactive", "停用"],
  ]) {
    const option = el("option", label);
    option.value = value;
    status.append(option);
  }
  toolbar.append(search, status, button("刷新", refreshAdministrators));
  for (const control of [search, status])
    control.addEventListener("input", render);
  const rows = el("div");
  rows.id = "administratorRows";
  root.append(
    heading,
    el("p", "独立维护管理员账号，为每位管理员分配需要的后台模块。", "muted"),
    toolbar,
    rows,
  );
}
