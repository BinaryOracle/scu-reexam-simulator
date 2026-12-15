import {adminAllowedViews, FRONTEND_VIEW_ORDER, revokedAdminPermissions} from './admin-access.js?v=20261206-admin-audit-v1';
import {refreshOperationLogs,clearOperationLogs} from './admin-operation-logs.js?v=20261206-admin-audit-delete-v1';
import {setupAdministratorManagement,refreshAdministrators,clearAdministrators} from './administrator-management.js?v=20261206-admin-access-v1';
import { refreshLive, clearLive, allowLiveNavigation, liveActive } from "./live.js?v=20261215-sync-v1";
import { api, state, requireAuthenticatedUser } from "./api.js?v=20261122-session-guard-v1";
import { renderHeaderPoints, refreshHeaderPoints } from "./header-points.js?v=20261206-v1";
import { $, notify, run, confirmAction } from "./ui.js?v=20261114-ui-v17";
import {
  refreshInterviews,
  startInterview,
  configureInterviewMode,
  allowNavigation,
  hasUnsavedWork,
  pauseInterviewAudio,
  clearInterviewState,
} from "./interview.js?v=20261208-research-voices";
import {
  refreshContests,
  createContest,
  clearContestState,
  suspendContestWorkspace,
  setupContestCreation,
  requestJudgeSubmit,
} from "./contest.js?v=20261207-workspace-cases-v1";
import { clearVisiblePasswords, refreshUsers, refreshQuestionBank, refreshLuoguSettings, refreshFeishuSettings, refreshModelSettings, refreshBackupModules, setupAdmin } from "./admin.js?v=20261208-research-voices";
import { refreshProfile, refreshReferrals, refreshVouchers, refreshInterviewShop, setupCredits } from "./credits.js?v=20261208-interview-quota";
import { clearProfilePassword } from "./profile-account.js?v=20261122-profile-load-guard-v1";

import { refreshTraining, clearTraining, selectTrainingSection } from "./training.js?v=20261206-header-points-v1";
import { refreshTrainingAdmin, clearTrainingAdmin } from "./training-admin.js?v=20261206-training-admin-heading-v2";

import { clearTransfers } from "./credit-transfers.js?v=20261205-floating-replay-v1";
import { refreshHome, refreshAnnouncementsAdmin, setupHome, showPendingAnnouncementReminder } from "./home.js?v=20261215-dock";
import { refreshHomeLayoutAdmin } from "./home-layout.js?v=20261215-dock";
import { isAppRouteHash, readAppRoute, writeAppRoute, writeAppViewRoute } from "./view-route.mjs?v=20261115-navigation-v3";

import { refreshCoding, clearCoding, configureCodingBridge } from "./coding.js?v=20261209-question-session-v1.20261215-list";
import { refreshCodingAdmin, clearCodingAdmin } from "./coding-admin.js?v=20261209-question-session-v1";
import { refreshTrends } from "./trends.js?v=20261206-admin-access-v1";

import { refreshPackageStore, refreshPackageManagement } from './package-interests.js?v=20261207-package-cleanup-clear-v3';

configureCodingBridge(requestJudgeSubmit);

const views = {
  live: { label: "课程", refresh: refreshLive },
  home: { label: "备考首页", refresh: refreshHome },
  trends: { label: "热点趋势", refresh: refreshTrends },
  announcementsAdmin: { label: "公告管理", refresh: refreshAnnouncementsAdmin },
  homeLayoutAdmin: { label: "首页编排", refresh: refreshHomeLayoutAdmin },
  coding: { label: "算法带刷", refresh: refreshCoding },
  codingAdmin: { label: "带刷题库", refresh: refreshCodingAdmin },
  training: { label: "每日训练", refresh: refreshTraining },
  trainingAdmin: { label: "训练题库", refresh: refreshTrainingAdmin },
  servicePackages: { label: "套餐管理", refresh: refreshPackageManagement },
  packageStore: { label: "服务套餐", refresh: refreshPackageStore },
  administrators: { label: "管理员管理", refresh: refreshAdministrators },
  operationLogs: { label: "操作日志", refresh: refreshOperationLogs },
  users: { label: "用户管理", refresh: refreshUsers },
  questionBank: { label: "面试题库", refresh: refreshQuestionBank },
  vouchers: { label: "积分与卡密", refresh: refreshVouchers },
  systemSettings: { label: "系统设置", refresh: async () => { await Promise.all([refreshLuoguSettings(), refreshFeishuSettings(), refreshModelSettings(), ...(state.user.is_superadmin ? [refreshBackupModules()] : [])]); } },
  profile: { label: "个人主页", refresh: refreshProfile },
  referrals: { label: "邀请返利", refresh: refreshReferrals },
  interview: {
    label: state.adminMode ? "面试记录" : "模拟面试",
    refresh: async () => {
      await refreshInterviews();
      try { await refreshInterviewShop(); }
      catch { notify("积分购买信息暂时无法加载，请稍后刷新。", "error"); }
    },
  },
  contest: {
    label: "上机考试",
    refresh: refreshContests,
  },
  adminDenied: { label: "后台管理", refresh: async () => {} },
};
let currentView = null;
function configureSidebar() {
  let collapsed = false;
  try { collapsed = localStorage.getItem("scu-sidebar-collapsed") === "1"; }
  catch (error) { /* Storage may be disabled; the current page still supports toggling. */ }
  document.body.classList.toggle("sidebar-collapsed", collapsed);
  syncSidebarToggle();
  window.addEventListener("interview-layout-changed", syncSidebarToggle);
  window.addEventListener("resize", syncSidebarToggle);
  window.addEventListener("resize", revealActiveNavigation);
  $("sidebarToggle").addEventListener("click", () => {
    if (document.body.classList.contains("interview-immersive")) {
      if (window.matchMedia("(max-width: 620px)").matches) {
        document.body.classList.toggle("interview-shell-open");
        syncSidebarToggle();
      }
      return;
    }
    const isCollapsed = document.body.classList.toggle("sidebar-collapsed");
    try { localStorage.setItem("scu-sidebar-collapsed", isCollapsed ? "1" : "0"); }
    catch (error) { /* Keep the current layout when browser storage is unavailable. */ }
    syncSidebarToggle();
  });
  for (const item of document.querySelectorAll(".nav-item")) {
    item.title = item.querySelector(".nav-label")?.textContent || "";
    item.setAttribute("aria-label", item.title);
  }
}
function revealActiveNavigation() {
  if (!window.matchMedia("(max-width: 620px)").matches) return;
  const item = document.querySelector(".sidebar .nav-item.active");
  const navigation = item?.closest("nav");
  if (!item || !navigation) return;
  const itemBounds = item.getBoundingClientRect();
  const navigationBounds = navigation.getBoundingClientRect();
  const delta = itemBounds.left < navigationBounds.left
    ? itemBounds.left - navigationBounds.left
    : itemBounds.right > navigationBounds.right
      ? itemBounds.right - navigationBounds.right
      : 0;
  if (delta) navigation.scrollBy({ left: delta, behavior: "instant" });
}
function syncSidebarToggle() {
  const immersive = document.body.classList.contains("interview-immersive");
  const menuOpen = document.body.classList.contains("interview-shell-open");
  const collapsed = immersive
    ? !menuOpen
    : document.body.classList.contains("sidebar-collapsed");
  const control = $("sidebarToggle");
  control.hidden = immersive && !window.matchMedia("(max-width: 620px)").matches;
  control.textContent = immersive
    ? menuOpen ? "×" : "☰"
    : collapsed ? "›" : "‹";
  control.title = immersive
    ? menuOpen ? "关闭菜单" : "打开菜单"
    : collapsed ? "展开侧边栏" : "收起侧边栏";
  control.setAttribute("aria-label", control.title);
  control.setAttribute("aria-expanded", String(!collapsed));
}

function allowedViews(user = requireAuthenticatedUser()) {
  if (state.adminMode) return adminAllowedViews(user);
  const views = ["home", "packageStore", "referrals", "training", "trends", "coding", "live", "profile"];
  if (user.can_interview) views.push("interview");
  if (user.can_exam) views.push("contest");
  return views;
}
function configureAccess() {
  const user = requireAuthenticatedUser();
  renderHeaderPoints();
  const allowed = allowedViews(user);
  for (const item of document.querySelectorAll("[data-view]"))
    item.hidden = !allowed.includes(item.dataset.view);
  $("managementTools").hidden = !(state.adminMode && user.is_admin);
  $('exportBackup').closest('.panel').hidden = !user.is_superadmin;
  $('backupRestoreStatus').closest('.panel').hidden = !user.is_superadmin;
  const navigation = document.querySelector('.sidebar nav');
  const order = state.adminMode ? adminAllowedViews(user) : FRONTEND_VIEW_ORDER;
  for (const view of order) { const item = navigation.querySelector(`[data-view="${view}"]`); if(item) navigation.append(item); }
  $("frontendEntry").hidden = !state.adminMode;
  $("identity").textContent = user.username;
  $("avatar").textContent = user.username.slice(0, 1).toUpperCase();
  $("roleLabel").textContent = state.adminMode
    ? user.is_admin
      ? user.is_superadmin ? "超级管理员" : "后台管理员"
      : "普通用户"
    : "用户工作台";
  return allowed;
}
async function show(view, force = false, { historyMode = "push", authenticatedUser = null } = {}) {
  if (!force && !allowNavigation()) return;
  if (view !== "live" && liveActive() && !await allowLiveNavigation()) return;
  if (view !== "contest") suspendContestWorkspace();
  clearVisiblePasswords();
  clearAdministrators();
  clearOperationLogs();
  clearProfilePassword();
  clearTransfers();
  const user = authenticatedUser || await api("/me");
  state.user = user;
  const allowed = configureAccess();
  const selected = allowed.includes(view) ? view : allowed[0];
  if (historyMode !== "none") writeAppViewRoute(selected, Object.keys(views), { replace: historyMode === "replace" });
  document.body.classList.toggle("interview-immersive", selected === "interview" && !$("interviewDetail").hidden && $("interviewDetail").dataset.immersive === "true");
  document.body.classList.toggle("contest-immersive", selected === "contest" && document.body.dataset.contestWorkspace === "true" && !state.adminMode);
  document.body.classList.toggle("coding-immersive", selected === "coding" && /^#view=coding\/question\/\d+$/.test(location.hash));
  document.body.classList.remove("interview-shell-open");
  syncSidebarToggle();
  if (selected !== currentView) { pauseInterviewAudio(); clearTraining(); clearTrainingAdmin(); clearCoding(); clearCodingAdmin(); }
  if (selected !== "live") clearLive();
  currentView = selected;
  for (const [key, value] of Object.entries(views)) {
    $(key).hidden = key !== selected;
    const item = document.querySelector(`[data-view="${key}"]`);
    item?.classList.toggle("active", key === selected);
    if (key === selected) item?.setAttribute("aria-current", "page");
    else item?.removeAttribute("aria-current");
    if (key === selected) {
      $("pageLabel").textContent = value.label;
      document.title = `${value.label} · 知序${state.adminMode ? "后台" : ""}`;
    }
  }
  revealActiveNavigation();
  window.scrollTo({ top: 0, behavior: "instant" });
  await views[selected].refresh();
}
async function enterWorkspace() {
  const sessionToken = state.token;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    state.user = await api("/me", { signal: controller.signal });
  } catch (error) {
    if (error.name === "AbortError")
      throw new Error("连接服务超时。请确认服务已启动后刷新页面。");
    throw error;
  } finally {
    clearTimeout(timeout);
  }
  clearInterviewState();
  clearContestState();
  clearTraining();
  clearTrainingAdmin(); clearCoding(); clearCodingAdmin(); clearLive({ preserveRestore: true });
  $("login").hidden = true;
  $("app").hidden = false;
  $("today").textContent = new Date().toLocaleDateString("zh-CN", {
    month: "long",
    day: "numeric",
    weekday: "long",
  });
  configureInterviewMode();
  configureAccess();
  const fallback = state.adminMode ? "users" : "home";
  const route = readAppRoute(location.hash, Object.keys(views), fallback);
  window.stopWorkspaceRestore?.();
  document.documentElement.classList.remove("session-restoring");
  if (route !== "live") document.documentElement.classList.remove("live-restoring");
  try {
    await show(route, false, { historyMode: "replace", authenticatedUser: state.user });
  } catch (error) {
    if (state.token !== sessionToken) return;
    if (!state.user) {
      state.token = null;
      sessionStorage.removeItem("token");
      $("app").hidden = true;
      $("login").hidden = false;
      notify(error.message, "error");
      return;
    }
    notify(`工作台已恢复，但首屏内容加载失败：${error.message}。可点击当前栏目重试。`, "error");
  }
  if (!state.adminMode && currentView !== "home") void showPendingAnnouncementReminder();
}
function configureShell() {
  document.body.classList.toggle("admin-mode", state.adminMode);
  if (!state.adminMode) return;
  document.querySelector(".sidebar-caption").textContent = "管理与配置";
  document.querySelector(".sidebar .brand").href = "/admin";
  document.querySelector(".sidebar .brand-subtitle").textContent =
    "后台管理系统";
  document.querySelector(".breadcrumb").textContent = "管理工作台";
  $("workspaceLabel").textContent = "平台管理空间";
  document.querySelector(".login-card h2").textContent = "登录管理后台";
  document.querySelector(".login-description").textContent =
    "使用管理员账号，管理用户、题库与上机考试。";
  document.querySelector(".login-story .brand-subtitle").textContent =
    "后台管理系统";
  for (const item of document.querySelectorAll("[data-view]")) {
    // The icon and arrow keep their own elements; labels use a text node or span.
    const label = [...item.childNodes].find(
      (node) => node.nodeType === Node.TEXT_NODE && node.textContent.trim(),
    );
    if (label) label.textContent = views[item.dataset.view].label;
    const span = item.querySelector(".nav-label");
    if (span) span.textContent = views[item.dataset.view].label;
  }
  $("contestTitleHeading").replaceChildren(
    document.createTextNode("上机考试"),
    Object.assign(document.createElement("span"), {
      textContent: ".",
      className: "heading-dot",
    }),
  );
}
document.addEventListener("navigate-view", event => {
  const target = event.detail?.view;
  if (!target || !views[target]) return;
  if (event.detail.section && target === "training") selectTrainingSection(event.detail.section);
  void show(target).then(() => {
  }).catch(error => notify(error.message, "error"));
});
window.addEventListener("popstate", () => {
  if (!state.user) return;
  if (!isAppRouteHash(location.hash)) return;
  const fallback = state.adminMode ? "users" : "home";
  const route = readAppRoute(location.hash, Object.keys(views), fallback);
  if (!allowNavigation()) {
    writeAppRoute(currentView || fallback, { replace: true });
    return;
  }
  void show(route, true, { historyMode: "none" }).catch(error => notify(error.message, "error"));
});
let loginMethod = state.adminMode ? "password" : "email";
const emailAuthBase = state.adminMode ? "/auth/admin/email" : "/auth/email";
let codeRequestPending = false;
let codeCooldownUntil = 0;
let emailCooldownTimer = null;
function selectLoginMethod(method) {
  loginMethod = method;
  const email = method === "email";
  $("loginForm").dataset.loginMethod = method;
  $("emailLoginFields").hidden = !email;
  $("emailLoginFields").disabled = !email;
  $("passwordLoginFields").hidden = email;
  $("passwordLoginFields").disabled = email;
  $("emailLoginMethod").setAttribute("aria-pressed", String(email));
  $("passwordLoginMethod").setAttribute("aria-pressed", String(!email));
  $("loginError").hidden = true;
}
function syncCodeButton() {
  const seconds = Math.max(0, Math.ceil((codeCooldownUntil - Date.now()) / 1000));
  $("sendEmailCode").disabled = codeRequestPending || seconds > 0;
  $("sendEmailCode").textContent = codeRequestPending ? "发送中…" : seconds ? `${seconds} 秒后重发` : "获取验证码";
  if (!seconds && emailCooldownTimer) {
    clearInterval(emailCooldownTimer);
    emailCooldownTimer = null;
  }
}
function startCodeCooldown(seconds) {
  codeCooldownUntil = Date.now() + seconds * 1000;
  clearInterval(emailCooldownTimer);
  emailCooldownTimer = setInterval(syncCodeButton, 1000);
}
for (const [id, method] of [["emailLoginMethod", "email"], ["passwordLoginMethod", "password"]])
  $(id).addEventListener("click", () => selectLoginMethod(method));
$("sendEmailCode").addEventListener("click", async () => {
  const email = $("loginEmail");
  if (!email.reportValidity() || codeRequestPending || codeCooldownUntil > Date.now()) return;
  const requestedEmail = email.value.trim();
  codeRequestPending = true;
  email.readOnly = true;
  syncCodeButton();
  $("loginError").hidden = true;
  $("emailCodeStatus").hidden = true;
  try {
    const result = await api(`${emailAuthBase}/code`, { method: "POST", body: JSON.stringify({ email: requestedEmail }) });
    startCodeCooldown(result.retry_after || 60);
    $("emailCodeStatus").textContent = `验证码已发送至 ${requestedEmail}，请查收邮件。`;
    $("emailCodeStatus").hidden = false;
    if (loginMethod === "email") $("loginCode").focus();
  } catch (error) {
    if (error.retryAfterSeconds) startCodeCooldown(error.retryAfterSeconds);
    $("loginError").textContent = error.retryAfterSeconds
      ? `请求过于频繁，请在 ${error.retryAfterSeconds} 秒后重试`
      : error.message;
    $("loginError").hidden = false;
  } finally {
    codeRequestPending = false;
    email.readOnly = false;
    syncCodeButton();
  }
});
selectLoginMethod(loginMethod);
if (state.adminMode) {
  $("loginInvitationFields").hidden = true;
  $("loginInvitationCode").disabled = true;
  $("loginEmail").placeholder = "请输入已绑定的管理员邮箱";
  $("loginAccountNote").textContent = "支持管理员账号密码或已绑定的管理员邮箱验证码登录。此入口不注册新账号，普通用户请返回前台。";
}

$("loginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const control = $("loginButton");
  if (control.disabled) return;
  control.disabled = true;
  control.classList.add("busy-label");
  $("loginError").hidden = true;
  $("loginMethods").querySelectorAll("button").forEach(button => { button.disabled = true; });
  try {
    const email = loginMethod === "email";
    const result = await api(email ? `${emailAuthBase}/login` : "/login", {
      method: "POST",
      body: JSON.stringify(email ? {
        email: $("loginEmail").value.trim(),
        code: $("loginCode").value,
        invitation_code: state.adminMode ? undefined : $("loginInvitationCode").value.trim() || null,
      } : {
        username: $("username").value,
        password: $("password").value,
      }),
    });
    if (state.adminMode && !result.is_admin)
      throw new Error("当前账号没有后台管理权限，请返回前台登录。");
    state.token = result.token;
    sessionStorage.setItem("token", state.token);
    $("password").value = "";
    $("loginCode").value = "";
    $("loginInvitationCode").value = "";
    $("notification").hidden = true;
    await enterWorkspace();
  } catch (error) {
    $("loginError").textContent = error.message;
    $("loginError").hidden = false;
  } finally {
    control.disabled = false;
    control.classList.remove("busy-label");
    $("loginMethods").querySelectorAll("button").forEach(button => { button.disabled = false; });
  }
});
$("togglePassword").addEventListener("click", () => {
  const visible = $("password").type === "password";
  $("password").type = visible ? "text" : "password";
  $("togglePassword").textContent = visible ? "隐藏" : "显示";
  $("togglePassword").setAttribute(
    "aria-label",
    visible ? "隐藏密码" : "显示密码",
  );
});
async function logout() {
  if (!allowNavigation()) return;
  if (!await allowLiveNavigation()) return;
  if (hasUnsavedWork() && !await confirmAction("有尚未保存的面试内容或已选择的 PPT，退出后需要重新准备。", { title: "退出登录？", confirmText: "退出登录" })) return;
  await api("/logout", { method: "POST" });
  clearOperationLogs();
  clearProfilePassword();
  clearTransfers();
  clearInterviewState();
  clearContestState();
  clearTraining();
  clearTrainingAdmin(); clearCoding(); clearCodingAdmin(); clearLive();
  sessionStorage.removeItem("token");
  state.token = null;
  renderHeaderPoints();
  location.reload();
}
for (const id of ["logout", "profileLogout"]) $(id).addEventListener("click", event => run(logout, event.currentTarget));
for (const item of document.querySelectorAll("[data-view]"))
  item.addEventListener("click", () =>
    run(() => show(item.dataset.view), item),
  );
$("newInterview").addEventListener("click", (event) =>
  run(startInterview, event.currentTarget),
);
for (const [id, action] of [
  ["refreshInterviews", refreshInterviews],
  ["refreshContests", refreshContests],
  ["refreshUsers", refreshUsers],
]) {
  $(id).addEventListener("click", (event) => run(action, event.currentTarget));
}
setupContestCreation();
document.querySelectorAll("#luoguTutorial .dialog-close").forEach(button => button.addEventListener("click", () => $("luoguTutorial").close()));
$("contestForm").addEventListener("submit", (event) => {
  event.preventDefault();
  run(createContest, $("contestForm").querySelector('[type="submit"]'));
});
window.addEventListener("beforeunload", (event) => {
  if (hasUnsavedWork()) {
    event.preventDefault();
    event.returnValue = "";
  }
});
window.addEventListener("account-access-updated", () =>
  run(() => show(currentView, false, { historyMode: "none" })),
);
let updatingAccess = false;
window.addEventListener("focus", refreshHeaderPoints);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") void refreshHeaderPoints();
});
window.addEventListener("session-expired", () => {
  clearOperationLogs();
  document.documentElement.classList.remove("session-restoring", "live-restoring");
  clearProfilePassword();
  clearTransfers();
  state.token = null;
  state.user = null;
  renderHeaderPoints();
  sessionStorage.removeItem("token");
  clearInterviewState();
  clearContestState();
  clearTraining();
  clearTrainingAdmin(); clearCoding(); clearCodingAdmin(); clearLive();
  for (const dialog of document.querySelectorAll("dialog[open]"))
    dialog.close();
  $("app").hidden = true;
  $("login").hidden = false;
  document.title = "登录 · 知序";
  $("emailCodeStatus").hidden = true;
  $("loginError").textContent = "登录状态已失效；同一账号仅允许一处登录，请重新登录。";
  $("loginError").hidden = false;
});
window.addEventListener("account-session-ended", event => {
  clearOperationLogs();
  clearProfilePassword();
  clearTransfers();
  $("loginEmail").value = event.detail.deleted ? "" : state.user?.email || "";
  $("username").value = event.detail.deleted ? "" : state.user?.username || "";
  if (event.detail.deleted && state.user) {
    const prefix = `scu:${state.user.id}:`;
    try {
      for (const storage of [localStorage, sessionStorage]) {
        const keys = [];
        for (let index = 0; index < storage.length; index++) {
          const key = storage.key(index);
          if (key?.startsWith(prefix)) keys.push(key);
        }
        for (const key of keys) storage.removeItem(key);
      }
    } catch (error) { /* Restricted browser storage does not prevent clearing the authenticated page. */ }
  }
  state.token = null;
  state.user = null;
  renderHeaderPoints();
  sessionStorage.removeItem("token");
  clearInterviewState();
  clearContestState();
  clearTraining();
  clearTrainingAdmin(); clearCoding(); clearCodingAdmin(); clearLive();
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  currentView = null;
  $("app").hidden = true;
  $("login").hidden = false;
  $("loginError").hidden = true;
  $("password").value = "";
  $("loginCode").value = "";
  $("loginInvitationCode").value = "";
  $("emailCodeStatus").hidden = true;
  document.title = "登录 · 知序";
  notify(event.detail.message);
});
window.addEventListener("access-denied", async () => {
  if (updatingAccess || !state.user) return;
  updatingAccess = true;
  try {
    const previousUser = state.user;
    const user = await api('/me');
    const revoked = revokedAdminPermissions(previousUser,user);
    const allowed = state.adminMode ? adminAllowedViews(user) : allowedViews(user);
    state.user = user;
    configureAccess();
    if (state.adminMode) {
      for (const key of Object.keys(views)) if (!allowed.includes(key)) {
        const node = $(key); if(node) node.hidden = true;
      }
      for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
      clearAdministrators(); clearOperationLogs(); clearTrainingAdmin(); clearCodingAdmin();
      if (!allowed.includes(currentView)) {
        // Drop the detached restricted content before displaying the next granted view.
        for (const node of document.querySelectorAll('#userList,#questionBankList,#interviewList,#contestList,#administratorRows')) node.replaceChildren();
        clearLive();
        await show(allowed[0], true, {historyMode:'replace',authenticatedUser:user});
        notify('后台权限已变更，已更新可访问的栏目。','error');
      } else notify('此操作未获授权，请联系超级管理员。','error');
    } else if (revoked.length) {
      for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
      if(currentView === 'live' && revoked.includes('courses')) {
        clearLive();
        writeAppRoute('live', {replace:true});
        await refreshLive();
      } else if(currentView === 'coding' && revoked.includes('coding')) {
        clearCoding();
        await refreshCoding();
      } else if(currentView === 'trends' && revoked.includes('trends')) await refreshTrends();
      notify('管理权限已变更，已更新当前页面。学习功能可继续使用。','error');
    }
  } catch (error) { notify(error.message, 'error'); }
  finally { updatingAccess = false; }
});
configureShell();
configureSidebar();
setupAdmin();
setupAdministratorManagement();
setupCredits();
const inviteFromLink = new URLSearchParams(location.search).get('invite');
if (inviteFromLink && $('loginInvitationCode')) {
  $('loginInvitationCode').value = inviteFromLink.slice(0, 32);
  $('loginInvitationCode').closest('details').open = true;
}
$("avatar").addEventListener("click", () => run(() => show("profile")));
$("openRedeemProfile").addEventListener("click", () => run(() => show("profile")));
$("profileBack").addEventListener("click", event => run(() => show(null), event.currentTarget));
window.addEventListener("open-profile", () => run(() => show("profile")));
setupHome();
if (state.token)
  enterWorkspace().catch((error) => {
    notify(`无法恢复工作台：${error.message}。请重新登录。`, "error");
    state.token = null;
    sessionStorage.removeItem("token");
    $("app").hidden = true;
    $("login").hidden = false;
    document.documentElement.classList.remove("session-restoring", "live-restoring");
  });
