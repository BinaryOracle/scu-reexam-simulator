/** Searchable participant selection, isolated from contest problem editing. */
import { api, state } from "./api.js?v=20261122-session-guard-v1";
import { $, el, button } from "./ui.js?v=20261114-ui-v17";
import { filterRosterUsers, toggleFilteredRosterSelection } from "./roster-selection.mjs?v=20261205-roster-search-toggle-v2";

let selected = new Set();
let users = [];
let packages = [];
let query = "";
let packageFilter = "";
let loaded = false;
let turn = 0;
let owner = null;
let legacy = false;

function render() {
  const root = $("contestParticipants"); root.replaceChildren(); root.className = "full-width contest-roster";
  const heading = el("div", "", "contest-roster-heading");
  const count = el("span", `已选 ${selected.size} / ${users.length} 位`, "contest-roster-count"); heading.append(el("h3", "参赛用户"), count); root.append(heading);
  root.append(el("p", legacy ? "历史比赛原为所有用户开放；本次保存后按以下名单授权。管理员默认可查看和管理比赛。" : "仅选中用户可进入比赛和查看赛后题目；管理员默认可查看和管理比赛。", "field-help"));
  if (!loaded) { root.append(el("p", "正在加载用户名单…", "muted")); return; }
  const tools = el("div", "", "contest-roster-tools");
  const packageSelect = el("select", "", "contest-roster-package");
  packageSelect.setAttribute("aria-label", "按套餐服务筛选参赛用户");
  const allPackages = el("option", "所有用户"); allPackages.value = ""; packageSelect.append(allPackages);
  for (const item of packages) {
    const option = el("option", `${item.name}${item.enabled ? "" : "（已下架）"} · ${users.filter(user => user.package_ids?.includes(item.id)).length} 人`);
    option.value = String(item.id); packageSelect.append(option);
  }
  packageSelect.value = packageFilter;
  const search = el("input", "", "contest-roster-search"); search.type = "search"; search.placeholder = "搜索用户名、邮箱、飞书或微信手机号"; search.setAttribute("aria-label", "按用户名、邮箱、飞书手机号或微信手机号搜索参赛用户"); search.value = query;
  const list = el("div", "", "contest-roster-list"); list.setAttribute("aria-label", "可参加比赛的用户");
  const filtered = () => filterRosterUsers(users.filter(user =>
    !packageFilter || user.package_ids?.includes(Number(packageFilter))), query);
  let batchButton;
  const draw = () => {
    list.replaceChildren(); count.textContent = `已选 ${selected.size} / ${users.length} 位`;
    const matches = filtered();
    if (batchButton) batchButton.textContent = matches.length && matches.every(user => selected.has(user.id)) ? "取消选择筛选结果" : "选择筛选结果";
    for (const user of matches) {
      const label = el("label", "", "contest-roster-user");
      const check = el("input", "", "contest-roster-checkbox"); check.type = "checkbox"; check.checked = selected.has(user.id);
      label.dataset.selected = String(check.checked);
      check.setAttribute("aria-label", `允许 ${user.username} 参加比赛`);
      check.addEventListener("change", () => {
        if (check.checked) selected.add(user.id); else selected.delete(user.id);
        label.dataset.selected = String(check.checked);
        draw();
      });
      const identity = el("span", "", "contest-roster-user-identity");
      identity.append(el("span", user.username.slice(0, 1).toLocaleUpperCase(), "contest-roster-user-avatar"));
      const copy = el("span", "", "contest-roster-user-copy");
      copy.append(el("strong", user.username));
      const details = [user.email, user.feishu_mobile ? `飞书 ${user.feishu_mobile}` : "", user.wechat_contact ? `微信 ${user.wechat_contact}` : "", !user.is_active ? "账号已停用" : ""].filter(Boolean);
      if (details.length) copy.append(el("small", details.join(" · ")));
      identity.append(copy);
      const state = el("span", check.checked ? "已选择" : "", "contest-roster-user-state");
      label.append(check, identity, state); list.append(label);
    }
    if (!matches.length) list.append(el("p", "没有匹配的用户", "muted"));
  };
  packageSelect.addEventListener("change", () => { packageFilter = packageSelect.value; draw(); });
  search.addEventListener("input", () => { query = search.value.trim(); draw(); });
  const actions = el("div", "", "contest-roster-actions");
  batchButton = button("选择筛选结果", () => { toggleFilteredRosterSelection(selected, filtered()); draw(); }, "text-button");
  actions.append(batchButton);
  tools.append(packageSelect, search, actions);
  root.append(tools, list); draw();
}

export async function loadContestRoster(cid = null) {
  const current = ++turn, token = state.token; owner = token; loaded = false; selected.clear(); query = ""; packageFilter = ""; legacy = false; render();
  try {
    const [accounts, roster, catalog] = await Promise.all([api("/admin/contest-participants"), cid ? api(`/admin/contests/${cid}/participants`) : Promise.resolve({ participant_ids: [] }), api("/admin/service-packages")]);
    if (current !== turn || token !== state.token) return false;
    users = accounts; packages = catalog; selected = new Set(roster.participant_ids); legacy = Boolean(roster.legacy_open); loaded = true; render();
    return true;
  } catch (error) {
    if (current !== turn || token !== state.token) return false;
    $("contestParticipants").replaceChildren(el("p", error.message, "form-error"), button("重新加载名单", () => loadContestRoster(cid), "button secondary"));
    throw error;
  }
}
export function resetContestRoster() { turn++; selected.clear(); query = ""; packageFilter = ""; legacy = false; loaded = false; render(); }
export function contestParticipantIds() {
  if (!loaded || owner !== state.token) throw new Error("参赛名单尚未加载完成，请展开比赛表单后重试");
  return [...selected];
}
export function setupContestRoster() {
  $("contestForm").closest("details").addEventListener("toggle", () => {
    if ($("contestForm").closest("details").open && (!loaded || owner !== state.token)) void loadContestRoster().catch(error => {
      // The loader keeps the failure and retry control in the form.
    });
  });
}
