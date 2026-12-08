/** Keep the interview allowance beside the start action in sync with account data. */
import { state } from "./api.js?v=20261122-session-guard-v1";
import { $ } from "./ui.js?v=20261114-ui-v18";

export function renderInterviewQuota() {
  const user = state.user;
  $("interviewQuota").hidden = !user || state.adminMode;
  if (!user || state.adminMode) return;
  $("interviewQuotaValue").textContent = user.is_admin
    ? "不限"
    : user.interview_credits.toLocaleString("zh-CN");
  $("interviewQuotaUnit").textContent = user.is_admin ? "次数" : "次";
  $("interviewQuotaHint").textContent = user.is_admin
    ? "管理员可直接开始"
    : "正式开始时扣除 1 次";
  $("interviewQuota").classList.toggle("is-empty", !user.is_admin && user.interview_credits === 0);
}
